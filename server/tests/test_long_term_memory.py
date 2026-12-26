"""Tests for long-term semantic/episodic memory, conflict resolution and context loading."""

import json
import tempfile
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import LLMResponse, MockLLMProvider
from agent.long_term_memory import (
    LongTermMemoryStore,
    auto_summarize_session,
    extract_durable_facts,
    summarize_messages,
)
from agent.memory import Message, SessionStore


class LongTermMemoryConflictTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.db_path = self.root / "long_term_memory.db"
        self.store = LongTermMemoryStore(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_conflict_by_key_supersedes_older_and_preserves_history(self):
        first = self.store.remember(
            "المحرر المفضل هو VS Code",
            scope="user", category="preference", key="editor", source="tool",
        )
        self.assertEqual(first["status"], "added")
        second = self.store.remember(
            "المحرر المفضل هو Neovim",
            scope="user", category="preference", key="editor", source="tool",
        )
        self.assertEqual(second["status"], "updated")
        self.assertTrue(second["conflict_resolved"])
        self.assertEqual(len(second["superseded"]), 1)
        old_id = first["memory"]["id"]
        new_id = second["memory"]["id"]
        self.assertEqual(second["superseded"][0]["id"], old_id)
        self.assertEqual(second["superseded"][0]["superseded_by"], new_id)

        active = self.store.search("المحرر", scope="user")
        self.assertEqual([m["content"] for m in active], ["المحرر المفضل هو Neovim"])
        all_versions = self.store.search("المحرر", scope="user", include_inactive=True, limit=10)
        self.assertEqual({m["id"] for m in all_versions}, {old_id, new_id})

        history = self.store.history(new_id)
        self.assertEqual([m["id"] for m in history["superseded"]], [old_id])
        self.assertEqual(history["memory"]["content"], "المحرر المفضل هو Neovim")
        old_chain = self.store.history(old_id)
        self.assertEqual(old_chain["superseded_by"]["id"], new_id)
        self.assertFalse(old_chain["memory"]["active"])
        self.assertTrue(old_chain["memory"]["valid_to"])

    def test_similarity_and_contradicting_preferences_resolve_without_key(self):
        self.assertEqual(
            self.store.remember(
                "The user prefers dark mode in all applications",
                scope="user", category="preference",
            )["status"],
            "added",
        )
        similar = self.store.remember(
            "The user prefers light mode in all applications",
            scope="user", category="preference",
        )
        self.assertEqual(similar["status"], "updated")
        self.assertEqual(len(similar["superseded"]), 1)

        # Polar opposite preference about the same object is treated as a conflict.
        self.assertEqual(
            self.store.remember("أفضل القهوة السوداء", scope="user", category="preference")["status"],
            "added",
        )
        changed = self.store.remember("أكره القهوة السوداء", scope="user", category="preference")
        self.assertEqual(changed["status"], "updated")
        self.assertEqual(len(changed["superseded"]), 1)

    def test_complementary_facts_are_not_superseded(self):
        self.assertEqual(
            self.store.remember("أفضل القهوة السوداء", scope="user", category="preference")["status"],
            "added",
        )
        self.assertEqual(
            self.store.remember("أفضل الشاي الأخضر", scope="user", category="preference")["status"],
            "added",
        )
        active = self.store.search("أفضل", scope="user", limit=10)
        self.assertEqual(len(active), 2)
        self.assertEqual(self.store.stats()["memories_superseded"], 0)

    def test_persistence_fts_and_arabic_normalization_across_reopen(self):
        self.store.remember(
            "أفضل استخدام Python لتحليل البيانات",
            scope="user", category="preference", tags="python,تحليل",
        )
        self.store.remember(
            "The deployment pipeline uses Docker and GitHub Actions",
            scope="user", category="fact", key="deployment",
        )
        self.store.remember(
            "يجب تشغيل الاختبارات قبل الرفع",
            scope="user", category="instruction", tags=["ci"],
        )
        # Re-open the DB to simulate an application restart.
        reopened = LongTermMemoryStore(self.db_path)
        arabic = reopened.search("افضل البيانات", scope="user")
        self.assertEqual(len(arabic), 1)
        self.assertIn("Python", arabic[0]["content"])
        english = reopened.search("docker pipeline", scope="user")
        self.assertTrue(any("Docker" in m["content"] for m in english))
        by_tag = reopened.search("", scope="user", tags="ci")
        self.assertEqual([m["content"] for m in by_tag], ["يجب تشغيل الاختبارات قبل الرفع"])
        # No matching query must not resurrect superseded facts.
        self.assertEqual(reopened.search("كيانات غير موجودة", scope="user"), [])

    def test_time_range_patch_forget_and_stats(self):
        item = self.store.remember("Release date is Thursday", scope="user", category="fact", key="release")
        mid = item["memory"]["id"]
        self.assertEqual(len(self.store.search("Release", since="2000-01-01", until="2999-12-31")), 1)
        self.assertEqual(len(self.store.search("Release", since="2999-01-01")), 0)
        patched = self.store.patch(mid, content="Release date is Friday", importance=0.9, confidence=0.95)
        self.assertEqual(patched["status"], "patched")
        self.assertEqual(patched["memory"]["content"], "Release date is Friday")
        self.assertAlmostEqual(patched["memory"]["importance"], 0.9)
        # Patched content is re-indexed for FTS.
        self.assertEqual(len(self.store.search("Friday", scope="user")), 1)

        forgotten = self.store.forget(memory_id=mid)
        self.assertEqual(forgotten["status"], "forgotten")
        self.assertEqual(self.store.search("Friday", scope="user"), [])
        history = self.store.history(mid)
        self.assertFalse(history["memory"]["active"])
        stats = self.store.stats()
        self.assertEqual(stats["memories_active"], 0)
        self.assertEqual(stats["memories_total"], 1)

    def test_format_for_prompt_always_exposes_identity_and_respects_budget(self):
        self.store.remember("اسم المستخدم: أحمد", scope="user", category="identity", key="user_name")
        self.store.remember(
            "يحب المستخدم بناء واجهات عربية أنيقة " * 8,
            scope="user", category="preference",
        )
        block = self.store.format_for_prompt("ما اسمي؟", max_chars=220, limit=4)
        self.assertIn("<long_term_memory>", block)
        self.assertIn("أحمد", block)
        self.assertLessEqual(len(block), 380)

    def test_extract_durable_facts_patterns(self):
        arabic = extract_durable_facts("اسمي أحمد وأحب القهوة السوداء")
        contents = {f["content"]: f for f in arabic}
        self.assertIn("اسم المستخدم: أحمد", contents)
        self.assertEqual(contents["اسم المستخدم: أحمد"]["key"], "user_name")
        self.assertIn("أحب القهوة السوداء", contents)
        self.assertEqual(contents["أحب القهوة السوداء"]["category"], "preference")

        explicit = extract_durable_facts("تذكر أن موعد الإطلاق يوم الخميس")
        self.assertEqual(explicit[0]["content"], "موعد الإطلاق يوم الخميس")
        self.assertEqual(explicit[0]["source"], "explicit_user")

        instructions = extract_durable_facts("لا تستخدم React في هذا المشروع")
        self.assertEqual(instructions[0]["category"], "instruction")
        positive = extract_durable_facts("دائماً استخدم TypeScript")
        self.assertEqual(positive[0]["content"], "دائماً استخدم TypeScript")

        # Questions and short chatter must not store anything.
        self.assertEqual(extract_durable_facts("هل تحب القهوة؟"), [])
        self.assertEqual(extract_durable_facts("ok"), [])


class EpisodicSummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.sessions = SessionStore(self.root / "sessions.db")
        self.store = LongTermMemoryStore(self.root / "long_term_memory.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def _fill_session(self, sid, count=4):
        for i in range(count):
            self.sessions.log_message(sid, Message(role="user", content=f"سؤال {i}: بناء موقع مقهى بالعربية"))
            self.sessions.log_message(sid, Message(role="assistant", content=f"تم إنجاز خطوة {i} لنشر الموقع"))

    def test_auto_summary_confidence_sources_and_update_on_new_messages(self):
        sid = self.sessions.new_session(title="auto summary")
        self._fill_session(sid, count=2)  # 4 messages: too short for default 6
        too_short = auto_summarize_session(self.sessions, self.store, sid, min_messages=6)
        self.assertTrue(too_short["skipped"])
        self.assertEqual(too_short["reason"], "session_too_short")
        self.assertIsNone(self.store.get_episode(sid))

        self._fill_session(sid, count=2)  # now 8 messages
        result = auto_summarize_session(self.sessions, self.store, sid, min_messages=6, project_id="cafe")
        self.assertFalse(result["skipped"])
        episode = result["episode"]
        self.assertEqual(episode["session_id"], sid)
        self.assertEqual(episode["message_count"], 8)
        self.assertGreater(episode["confidence"], 0.0)
        self.assertLessEqual(episode["confidence"], 1.0)
        self.assertGreaterEqual(len(episode["sources"]), 2)
        self.assertTrue(all("index" in s and "role" in s and "excerpt" in s for s in episode["sources"]))
        self.assertTrue(episode["topics"])
        self.assertIn("مقهى", episode["summary"])
        self.assertEqual(episode["project_id"], "cafe")

        again = auto_summarize_session(self.sessions, self.store, sid, min_messages=6)
        self.assertTrue(again["skipped"])
        self.assertEqual(again["reason"], "up_to_date")

        self._fill_session(sid, count=1)  # 10 messages -> summary refreshed
        updated = auto_summarize_session(self.sessions, self.store, sid, min_messages=6)
        self.assertFalse(updated["skipped"])
        self.assertEqual(updated["episode"]["message_count"], 10)
        # Exactly one episode per session (upsert).
        self.assertEqual(self.store.stats()["episodes"], 1)

    def test_episode_search_by_topic_and_time_range(self):
        sid1 = self.sessions.new_session(title="cafe")
        self._fill_session(sid1, count=3)
        auto_summarize_session(self.sessions, self.store, sid1, min_messages=6, project_id="cafe")
        sid2 = self.sessions.new_session(title="warehouse")
        for i in range(3):
            self.sessions.log_message(sid2, Message(role="user", content=f"مهمة {i}: إدارة مستودع المنتجات"))
            self.sessions.log_message(sid2, Message(role="assistant", content=f"تم تحديث مخزون المنتجات {i}"))
        auto_summarize_session(self.sessions, self.store, sid2, min_messages=6, project_id="warehouse")

        by_topic = self.store.search_episodes("مقهى")
        self.assertEqual([e["session_id"] for e in by_topic], [sid1])
        by_project = self.store.search_episodes("", project_id="warehouse")
        self.assertEqual([e["session_id"] for e in by_project], [sid2])

        # Time-range overlap on an explicitly dated episode.
        self.store.save_episode(
            session_id="dated-session",
            title="إطلاق المنتج",
            summary="مناقشة خطة إطلاق المنتج الجديد",
            topics=["إطلاق", "منتج"],
            started_at="2026-01-10T10:00:00+00:00",
            ended_at="2026-01-10T12:00:00+00:00",
            confidence=0.8,
            sources=[{"index": 0, "role": "user", "excerpt": "خطة الإطلاق"}],
        )
        inside = self.store.search_episodes("إطلاق", since="2026-01-10", until="2026-01-10")
        self.assertEqual([e["session_id"] for e in inside], ["dated-session"])
        self.assertEqual(self.store.search_episodes("إطلاق", since="2026-01-11"), [])
        self.assertEqual(self.store.search_episodes("إطلاق", until="2026-01-09"), [])

    def test_summarize_empty_messages_is_safe(self):
        summary = summarize_messages([], session_id="empty")
        self.assertEqual(summary["message_count"], 0)
        self.assertEqual(summary["confidence"], 0.0)
        self.assertEqual(summary["sources"], [])


class AgentLongTermMemoryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        self.prompts = []
        self.answers = []

        def handler(messages, system_prompt, tools):
            self.prompts.append(system_prompt)
            if "[session_title]" in (messages[-1].content if messages else ""):
                return LLMResponse(content="عنوان")
            return LLMResponse(content=self.answers.pop(0) if self.answers else "تم التنفيذ بنجاح.")

        self.llm = MockLLMProvider(handler)
        self.agents = []

    def tearDown(self):
        for agent in self.agents:
            agent.shutdown()
        self.temp_dir.cleanup()

    def _new_agent(self):
        cfg = AgentConfig(
            provider="mock", model="mock",
            workspace_dir=self.workspace, data_dir=self.data_dir,
            enable_reflection=False,
        )
        agent = GeneralAIAgent(config=cfg, llm=self.llm)
        self.agents.append(agent)
        return agent

    def test_facts_persist_across_restart_and_conflicts_update_injected_prompt(self):
        first = self._new_agent()
        first.run("اسمي أحمد وأحب القهوة السوداء")
        contents = {f["content"] for f in first.long_term_memory.search("", scope="user", limit=20)}
        self.assertIn("اسم المستخدم: أحمد", contents)
        self.assertIn("أحب القهوة السوداء", contents)

        # Simulate restart: a brand new agent + session over the same profile data.
        second = self._new_agent()
        self.prompts.clear()
        second.run("ما اسمي؟")
        prompt = self.prompts[-1]
        self.assertIn("<long_term_memory>", prompt)
        self.assertIn("أحمد", prompt)

        # A contradicting new name supersedes the old one and future prompts update.
        second.run("اسمي خالد")
        active_identities = second.long_term_memory.search("", scope="user", category="identity")
        self.assertEqual([f["content"] for f in active_identities], ["اسم المستخدم: خالد"])
        self.assertGreaterEqual(second.long_term_memory.stats()["memories_superseded"], 1)

        third = self._new_agent()
        self.prompts.clear()
        third.run("من أنا؟")
        prompt = self.prompts[-1]
        self.assertIn("خالد", prompt)
        self.assertNotIn("أحمد", prompt)

    def test_explicit_remember_statement_is_durable_and_searchable(self):
        agent = self._new_agent()
        agent.run("تذكر أن موعد الإطلاق يوم الخميس")
        hits = agent.long_term_memory.search("موعد الإطلاق", scope="user")
        self.assertEqual(hits[0]["content"], "موعد الإطلاق يوم الخميس")
        self.assertEqual(hits[0]["source"], "explicit_user")

        tool_out = json.loads(agent.tools.execute(
            "long_term_memory_manage",
            {"action": "remember", "content": "Deploy target is staging", "key": "deploy_target", "category": "fact"},
        ))
        self.assertEqual(tool_out["status"], "added")
        conflict = json.loads(agent.tools.execute(
            "long_term_memory_manage",
            {"action": "remember", "content": "Deploy target is production", "key": "deploy_target", "category": "fact"},
        ))
        self.assertEqual(conflict["status"], "updated")
        self.assertEqual(len(conflict["superseded"]), 1)
        found = json.loads(agent.tools.execute(
            "long_term_memory_manage", {"action": "search", "query": "deploy target"}
        ))
        self.assertEqual([f["content"] for f in found["items"]], ["Deploy target is production"])
        history = json.loads(agent.tools.execute(
            "long_term_memory_manage",
            {"action": "history", "memory_id": conflict["memory"]["id"]},
        ))
        self.assertEqual(history["superseded"][0]["content"], "Deploy target is staging")
        forgotten = json.loads(agent.tools.execute(
            "long_term_memory_manage",
            {"action": "forget", "memory_id": conflict["memory"]["id"]},
        ))
        self.assertEqual(forgotten["status"], "forgotten")
        self.assertEqual(
            json.loads(agent.tools.execute("long_term_memory_manage", {"action": "search", "query": "deploy target"}))["items"],
            [],
        )

    def test_long_session_auto_summarized_with_confidence_sources_and_recall(self):
        agent = self._new_agent()
        self.answers = [
            "سأبني موقع مقهى كامل الملفات وأتحقق منه.",
            "تم إنشاء صفحة المقهى وتنسيقها.",
            "تم نشر موقع المقهى والتحقق من روابطه.",
            "تمت إضافة قائمة القهوة إلى الموقع.",
            "تم اختبار نموذج الطلب على الجوال.",
            "اكتمل موقع المقهى بنجاح.",
        ]
        for i in range(3):
            agent.run(f"الخطوة {i} في مشروع موقع مقهى النخبة")
        episode = agent.long_term_memory.get_episode(agent.session_id)
        self.assertIsNotNone(episode)
        self.assertGreaterEqual(episode["message_count"], 6)
        self.assertGreater(episode["confidence"], 0.0)
        self.assertLessEqual(episode["confidence"], 1.0)
        self.assertGreaterEqual(len(episode["sources"]), 2)
        self.assertTrue(episode["sources"][0]["excerpt"])

        # Session search and episodic tool expose the summary.
        search = json.loads(agent.tools.execute("session_search", {"query": "مقهى"}))
        self.assertTrue(any(e["session_id"] == agent.session_id for e in search["episodes"]))
        episodes = json.loads(agent.tools.execute(
            "long_term_memory_manage", {"action": "episodes", "query": "مقهى"}
        ))
        self.assertGreaterEqual(episodes["count"], 1)
        recall = json.loads(agent.tools.execute("recall_memory", {"query": "مقهى", "max_chars": 1200}))
        self.assertIn("facts", recall)
        self.assertIn("episodes", recall)
        self.assertLessEqual(recall["used_chars"], 1200 + 200)
        # The episodic summary is also injected into later turns of the same agent.
        self.prompts.clear()
        agent.run("أكمل موقع مقهى النخبة")
        self.assertIn("<episodic_memory>", self.prompts[-1])
        self.assertIn("مقهى", self.prompts[-1])

    def test_project_memory_autoloads_from_workspace_and_resolves_conflicts(self):
        project_dir = self.workspace / "shop-app"
        project_dir.mkdir()
        (project_dir / "package.json").write_text("{}", encoding="utf-8")

        agent = self._new_agent()
        # No explicit project_id: the workspace layout (package.json) identifies shop-app.
        learned = json.loads(agent.tools.execute(
            "project_memory_learn",
            {"category": "preference", "content": "Use Tailwind CSS for shop-app"},
        ))
        self.assertEqual(learned["status"], "added")
        second = json.loads(agent.tools.execute(
            "project_memory_learn",
            {"category": "preference", "content": "Use React 18 for shop-app", "key": "framework"},
        ))
        self.assertEqual(second["status"], "added")
        conflict = json.loads(agent.tools.execute(
            "project_memory_learn",
            {"category": "preference", "content": "Use Vue 3 for shop-app", "key": "framework"},
        ))
        self.assertEqual(conflict["status"], "updated")
        self.assertEqual(len(conflict["superseded"]), 1)

        recalled = json.loads(agent.tools.execute("project_memory_recall", {"query": "shop-app"}))
        self.assertEqual(recalled["project_id"], "shop-app")
        recalled_contents = [i["content"] for i in recalled["items"]]
        self.assertIn("Use Tailwind CSS for shop-app", recalled_contents)
        self.assertIn("Use Vue 3 for shop-app", recalled_contents)
        self.assertNotIn("Use React 18 for shop-app", recalled_contents)

        # A fresh agent working in the same workspace gets project memory automatically
        # in its turn prompt without any manual project assignment.
        fresh = self._new_agent()
        self.prompts.clear()
        fresh.run("أكمل صفحة shop-app")
        prompt = self.prompts[-1]
        self.assertIn('<project_learned_memory project_id="shop-app">', prompt)
        self.assertIn("Use Vue 3 for shop-app", prompt)
        self.assertNotIn("Use React 18 for shop-app", prompt)

    def test_explicit_session_project_overrides_workspace_detection(self):
        project_dir = self.workspace / "shop-app"
        project_dir.mkdir()
        (project_dir / "package.json").write_text("{}", encoding="utf-8")
        agent = self._new_agent()
        agent.project_memory.learn("proj_explicit", "fact", "Explicit project uses PostgreSQL")
        agent.project_memory.learn("shop-app", "fact", "Detected project uses SQLite")
        profile_file = self.data_dir / "profile_state.json"
        profile_file.write_text(
            json.dumps({"projects": [{"id": "proj_explicit", "name": "Explicit"}],
                        "session_projects": {agent.session_id: "proj_explicit"}}),
            encoding="utf-8",
        )
        self.prompts.clear()
        agent.run("أكمل صفحة shop-app")
        prompt = self.prompts[-1]
        self.assertIn('project_id="proj_explicit"', prompt)
        self.assertIn("PostgreSQL", prompt)
        self.assertNotIn("Detected project uses SQLite", prompt)

    def test_memory_tools_are_always_available_in_scoped_catalog(self):
        agent = self._new_agent()
        names = {t.name for t in agent.tools.list_tools()}
        self.assertIn("long_term_memory_manage", names)
        self.assertIn("recall_memory", names)
        scoped = agent.tools.scoped_for_task("اكتب سكربت Python بسيط")
        scoped_names = {t.name for t in scoped.list_tools()}
        for required in ("long_term_memory_manage", "memory_manage", "recall_memory", "session_search"):
            self.assertIn(required, scoped_names)
        stats = json.loads(agent.tools.execute("long_term_memory_manage", {"action": "stats"}))
        self.assertTrue(stats["fts5"])
        self.assertIn("memories_active", stats)


if __name__ == "__main__":
    unittest.main()
