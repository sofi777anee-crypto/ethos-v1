"""Tests for context/cost/speed intelligence: routing, smart context budgeting, unified cache invalidation, and per-step telemetry."""

import json
import tempfile
import unittest
from pathlib import Path

from agent.cache import LLMCache, UnifiedCache
from agent.cache import CacheHub
from agent.config import AgentConfig
from agent.context_budget import ContextBudgetManager, estimate_tokens
from agent.core import GeneralAIAgent
from agent.llm import LLMResponse, MockLLMProvider, ToolCall
from agent.memory import Message
from agent.persistent_cache import PersistentToolCache, SemanticQueryCache
from agent.router import ModelRouter
from agent.telemetry import SessionTelemetry


class RouterTests(unittest.TestCase):
    def test_route_classifies_simple_vs_complex_and_phase(self):
        router = ModelRouter(fast_model="fast-m", strong_model="strong-m")
        simple = router.route("مرحبا", phase="execute")
        self.assertEqual(simple["tier"], "fast")
        self.assertEqual(simple["model"], "fast-m")
        self.assertIn(simple["intent"], ("simple", "general"))

        summarize = router.route("لخص هذا النص القصير من فضلك", phase="execute")
        self.assertEqual(summarize["tier"], "fast")

        code = router.route("def add(a, b):\n    return a + b\nأصلح هذا الخطأ البرمجي", phase="execute")
        self.assertEqual(code["tier"], "strong")
        self.assertEqual(code["model"], "strong-m")
        self.assertEqual(code["intent"], "code")

        research = router.route("ابحث في المصادر وقارن بين الخيارات مع المراجع", phase="execute")
        self.assertEqual(research["tier"], "strong")
        self.assertEqual(research["intent"], "research")

        self.assertEqual(router.route("مرحبا", phase="plan")["tier"], "strong")
        self.assertEqual(router.route("مرحبا", phase="reflect")["tier"], "strong")
        self.assertEqual(router.route("مرحبا", phase="compress")["tier"], "fast")
        self.assertEqual(router.route("مرحبا", phase="summarize")["tier"], "fast")
        self.assertEqual(router.route("مرحبا", phase="execute", iteration=3)["tier"], "strong")
        self.assertEqual(router.route("مرحبا", phase="execute", budget_remaining_usd=0.0)["tier"], "fast")
        self.assertEqual(router.select_model("مرحبا"), "fast-m")
        self.assertEqual(router.select_for_phase("مرحبا", phase="reflect"), "strong-m")


class ContextBudgetTests(unittest.TestCase):
    def test_smart_budget_preserves_paths_decisions_errors_and_prunes_tools(self):
        mgr = ContextBudgetManager(max_context_tokens=1200)
        messages = [Message(role="user", content="الهدف: بناء متجر إلكتروني كامل")]
        for i in range(8):
            messages.append(Message(role="assistant", content=f"نص عام طويل غير مهم {i} " * 12))
            messages.append(Message(role="user", content=f"متابعة عادية رقم {i} " * 8))
        messages.append(Message(role="assistant", content=(
            "قررنا استخدام SQLite بدلاً من ملفات JSON. الملفات المهمة: "
            "projects/shop/index.html و projects/shop/css/styles.css."
        )))
        messages.append(Message(role="tool", name="run_tests", content=(
            "Traceback (most recent call last):\n  File \"projects/shop/js/app.js\"\n"
            "Error: boom\n" + ("noise line\n" * 200)
        )))
        messages.append(Message(role="user", content="راجع https://example.com/docs ثم أكمل"))
        last_user = Message(role="user", content="الخطوة الأخيرة: اختبر الواجهة")
        last_assistant = Message(role="assistant", content="سأختبر الواجهة الآن")
        messages += [last_user, last_assistant]

        res = mgr.enforce_budget("أنت وكيل مفيد ونظام صارم.", messages, max_tokens=1200)
        self.assertLessEqual(res["used_tokens"], res["max_tokens"], res)
        self.assertGreater(res["trimmed_count"], 0)
        self.assertGreaterEqual(res["saved_tokens"], 0)
        self.assertGreater(res["pruned_tool_outputs"], 0)
        joined = "\n".join(getattr(m, "content", "") for m in res["messages"])
        self.assertIn("projects/shop/index.html", joined)
        self.assertIn("SQLite", joined)
        self.assertIn("Traceback", joined)
        self.assertIn("https://example.com/docs", joined)
        # Latest messages remain intact.
        self.assertEqual(res["messages"][-1].content, last_assistant.content)
        self.assertEqual(res["messages"][-2].content, last_user.content)

    def test_digest_preserves_important_lines_when_important_messages_are_dropped(self):
        mgr = ContextBudgetManager(max_context_tokens=2000)
        msgs = [
            Message(
                role="assistant",
                content=(
                    f"قرار رقم {i}: المشروع يستخدم ملف projects/m{i}.py ونستخدم قاعدة SQLite "
                    "للتخزين الدائم ونتجنب ملفات JSON المتعددة تماما في كل الحالات"
                ),
            )
            for i in range(20)
        ]
        msgs += [Message(role="user", content="الخطوة الأخيرة"), Message(role="assistant", content="تم")]
        res = mgr.enforce_budget("system", msgs, max_tokens=500)
        self.assertLessEqual(res["used_tokens"], 500)
        self.assertGreater(res["trimmed_count"], 0)
        self.assertTrue(res["digest"], res)
        self.assertIn("<context_digest>", res["digest"])
        self.assertIn("projects/m0.py", res["digest"])
        self.assertIn("SQLite", res["digest"])
        self.assertTrue(res["preserved_items"])
        self.assertTrue(any("<context_digest>" in (getattr(m, "content", "") or "") for m in res["messages"]))

    def test_budget_under_limit_is_untouched(self):
        mgr = ContextBudgetManager(max_context_tokens=24000)
        msgs = [Message(role="user", content="مرحبا"), Message(role="assistant", content="أهلاً")]
        res = mgr.enforce_budget("system", msgs)
        self.assertEqual(res["messages"], msgs)
        self.assertEqual(res["trimmed_count"], 0)
        self.assertEqual(res["saved_tokens"], 0)
        self.assertEqual(res["digest"], "")


class UnifiedCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_unified_cache_namespaces_ttl_tags_prefix_and_stats(self):
        cache = UnifiedCache(self.root / "unified.db", default_ttl=100.0)
        cache.put("read", "file:a", {"content": "old"}, tags=["workspace", "file"], now_ts=100.0)
        cache.put("search", "q:ethos", ["result"], tags=["search"], now_ts=100.0)
        cache.put("tool", "web_search:abc", "cached-output", ttl=10.0, now_ts=100.0)
        self.assertEqual(cache.get("read", "file:a", now_ts=110.0), {"content": "old"})
        self.assertEqual(cache.get("search", "q:ethos", now_ts=110.0), ["result"])
        self.assertEqual(cache.get("tool", "web_search:abc", now_ts=105.0), "cached-output")
        self.assertIsNone(cache.get("tool", "web_search:abc", now_ts=120.0))  # expired
        self.assertIsNone(cache.get("read", "missing", now_ts=110.0))

        stats = cache.stats()
        self.assertEqual(stats["by_namespace"].get("read"), 1)
        self.assertGreaterEqual(stats["session_hits"], 3)

        self.assertEqual(cache.invalidate(namespace="search"), 1)
        self.assertIsNone(cache.get("search", "q:ethos", now_ts=110.0))
        self.assertEqual(cache.get("read", "file:a", now_ts=110.0), {"content": "old"})
        self.assertEqual(cache.invalidate(tags=["file"]), 1)
        self.assertIsNone(cache.get("read", "file:a", now_ts=110.0))
        cache.put("tool", "prefix:1", "v1", now_ts=110.0)
        cache.put("tool", "prefix:2", "v2", now_ts=110.0)
        self.assertEqual(cache.invalidate(key_prefix="prefix:"), 2)
        cache.put("read", "x", 1, now_ts=110.0)
        self.assertEqual(cache.invalidate(all_=True), 1)
        self.assertEqual(cache.stats()["entries"], 0)

    def test_cache_hub_persists_and_invalidates_after_mutation(self):
        shared = self.root / "shared"
        hub = CacheHub(shared)
        hub.put_tool("web_search", {"query": "ethos"}, '{"results": ["ok"]}')
        self.assertEqual(hub.get_tool("web_search", {"query": "ethos"}), '{"results": ["ok"]}')
        # A brand-new hub over the same data dir still hits the persistent cache.
        hub2 = CacheHub(shared)
        self.assertEqual(hub2.get_tool("web_search", {"query": "ethos"}), '{"results": ["ok"]}')
        hub2.put_read("workspace:file", "cached read")
        hub2.put_search("query", ["hit"])
        hub2.semantic.put("What is X?", "answer", model="m", now_ts=100.0)
        hub2.llm.put("k", "m", {"content": "x"})
        self.assertEqual(hub2.get_read("workspace:file"), "cached read")
        self.assertEqual(hub2.get_search("query"), ["hit"])

        inv = hub2.invalidate_after_mutation(tool_name="write_workspace_file")
        self.assertGreaterEqual(inv["unified"], 3)
        self.assertGreaterEqual(inv["tools"], 1)
        self.assertGreaterEqual(inv["semantic"], 1)
        self.assertIsNone(hub2.get_tool("web_search", {"query": "ethos"}))
        self.assertIsNone(hub2.get_read("workspace:file"))
        self.assertIsNone(hub2.get_search("query"))
        self.assertIsNone(hub2.semantic.get("What is X?", model="m", now_ts=101.0))
        # LLM cache survives workspace mutations unless explicitly invalidated.
        self.assertEqual(hub2.llm.get("k"), {"content": "x"})
        hub2.invalidate_all()
        self.assertIsNone(hub2.llm.get("k"))


class CoreCostAndCacheIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_compress_context_preserves_paths_plan_and_uses_fast_model(self):
        captured = {"models": [], "prompts": []}
        agent_ref = {}

        def handler(messages, system_prompt, tools):
            captured["models"].append(agent_ref["agent"].config.model)
            captured["prompts"].append(system_prompt or "")
            if "[session_title]" in ((messages[-1].content if messages else "") or ""):
                return LLMResponse(content="عنوان")
            return LLMResponse(content="ملخص قصير من النموذج السريع.")

        agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock", model="fast-model", workspace_dir=self.workspace,
                data_dir=self.data_dir, enable_reflection=False,
            ),
            llm=MockLLMProvider(handler),
            model_router=ModelRouter(fast_model="fast-model", strong_model="strong-model"),
        )
        agent_ref["agent"] = agent
        try:
            agent.planner.create_plan("بناء متجر إلكتروني", [
                {"title": "تصميم الصفحة", "depends_on": []},
                {"title": "اختبار الطلب", "depends_on": [1]},
            ])
            for i in range(6):
                agent.conversation.add(Message(role="user", content=f"رسالة قديمة {i} " * 10))
                agent.conversation.add(Message(role="assistant", content=f"رد قديم {i} " * 10))
            agent.conversation.add(Message(
                role="assistant",
                content="قررنا استخدام SQLite. الملف الرئيسي projects/shop/index.html وفشل سابق: Traceback ValueError",
            ))
            for i in range(3):
                agent.conversation.add(Message(role="user", content=f"حديث {i}"))
                agent.conversation.add(Message(role="assistant", content=f"رد حديث {i}"))
            result = agent.compress_context(keep_last=2, use_llm=True)
            self.assertIn("ضغط", result)
            msgs = agent.conversation.get_messages()
            summary = "\n".join(m.content or "" for m in msgs[:-2])
            self.assertIn("projects/shop/index.html", summary)
            self.assertIn("SQLite", summary)
            self.assertIn("Traceback", summary)
            self.assertIn("بناء متجر إلكتروني", summary)
            # Compression phase routes to the fast model and restores the original model.
            self.assertIn("fast-model", captured["models"])
            self.assertEqual(agent.config.model, "fast-model")
            route = agent.telemetry.route_history[-1]
            self.assertEqual(route["tier"], "fast")
            self.assertEqual(route["reason"], "phase_compress")
            events = [e["event_type"] for e in agent.event_bus.get_events()]
            self.assertIn("context_compressed", events)
        finally:
            agent.shutdown()

    def test_agent_cache_hits_and_invalidation_after_workspace_write(self):
        (self.workspace / "data.txt").write_text("old-content", encoding="utf-8")

        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأنفذ الطلب.")
            last = (messages[-1].content if messages else "") or ""
            if "[session_title]" in last:
                return LLMResponse(content="عنوان")
            # Find the latest user instruction (ignore tool messages and reflection/directives).
            user_texts = [m.content or "" for m in messages if m.role == "user" and not (m.content or "").startswith(("[", "تم "))]
            current_user = user_texts[-1] if user_texts else ""
            tail = []
            for m in reversed(messages):
                tail.append(m)
                if m.role == "user" and (m.content or "") == current_user:
                    break
            tail.reverse()
            tool_results = [m for m in tail if m.role == "tool"]
            if "اقرأ" in current_user:
                reads = [m for m in tool_results if m.name == "read_workspace_file"]
                if len(reads) < 2:
                    return LLMResponse(tool_calls=[ToolCall(
                        id=f"read-{len(reads)+1}", name="read_workspace_file", arguments={"path": "data.txt"},
                    )])
                return LLMResponse(content="المحتوى: " + str(reads[-1].content))
            if "اكتب" in current_user:
                writes = [m for m in tool_results if m.name == "write_workspace_file"]
                if not writes:
                    return LLMResponse(tool_calls=[ToolCall(
                        id="write-1", name="write_workspace_file",
                        arguments={"path": "data.txt", "content": "new-content"},
                    )])
                return LLMResponse(content="تم تحديث الملف.")
            return LLMResponse(content="تم.")

        agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock", model="mock", workspace_dir=self.workspace,
                data_dir=self.data_dir, enable_reflection=False, max_iterations=4,
            ),
            llm=MockLLMProvider(handler),
        )
        try:
            first = agent.run("اقرأ ملف data.txt البرمجي وأخبرني بمحتواه")
            self.assertIn("old-content", first)
            self.assertGreaterEqual(agent.telemetry.cache_hits, 1)  # second read in same turn hits memo
            self.assertGreaterEqual(agent.unified_cache.stats()["by_namespace"].get("tool", 0), 1)

            second = agent.run("اكتب المحتوى الجديد في ملف data.txt البرمجي")
            self.assertIn("تحديث", second)
            self.assertEqual((self.workspace / "data.txt").read_text(encoding="utf-8"), "new-content")
            self.assertGreaterEqual(agent.unified_cache.stats()["invalidations"], 1)

            third = agent.run("اقرأ ملف data.txt البرمجي مرة أخرى")
            self.assertIn("new-content", third)
            self.assertNotIn("old-content", third)
            events = [e["event_type"] for e in agent.event_bus.get_events()]
            self.assertIn("cache_invalidated", events)
            self.assertTrue(agent.telemetry.turn_history)
            self.assertTrue(all("duration_ms" in t for t in agent.telemetry.turn_history))
        finally:
            agent.shutdown()

    def test_agent_model_router_records_route_and_telemetry_steps(self):
        prompts_models = []

        def handler(messages, system_prompt, tools):
            prompts_models.append(agent_holder["agent"].config.model)
            if "[session_title]" in ((messages[-1].content if messages else "") or ""):
                return LLMResponse(content="عنوان")
            return LLMResponse(content="إجابة سريعة.")

        agent_holder = {}
        agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock", model="fast-m", workspace_dir=self.workspace,
                data_dir=self.data_dir, enable_reflection=False,
            ),
            llm=MockLLMProvider(handler),
            model_router=ModelRouter(fast_model="fast-m", strong_model="strong-m"),
        )
        agent_holder["agent"] = agent
        try:
            agent.run("مرحبا")
            agent.run("أصلح الخطأ البرمجي في الكود def f(x): return x")
            summary = agent.telemetry.summary()
            self.assertGreaterEqual(summary["route_counts"].get("fast", 0), 1)
            self.assertGreaterEqual(summary["route_counts"].get("strong", 0), 1)
            self.assertIn("strong-m", prompts_models)
            self.assertIn("fast-m", prompts_models)
            self.assertTrue(any(s["kind"] == "llm" for s in summary["recent_steps"]))
            self.assertGreaterEqual(summary["turns_recorded"], 2)
            report = agent.telemetry.report(limit=5)
            self.assertIn("failure_dashboard", report)
            self.assertIn("lessons", report)
            events = [e for e in agent.event_bus.get_events() if e["event_type"] == "model_routed"]
            self.assertTrue(any(e["payload"].get("tier") == "strong" for e in events))
        finally:
            agent.shutdown()

    def test_telemetry_records_per_step_cost_time_routes_cache_and_failures(self):
        tele = SessionTelemetry(persistence_path=self.root / "usage.json")
        tele.record_route("gpt-4o-mini", tier="fast", reason="intent_simple", intent="simple")
        tele.record_route("gpt-4o", tier="strong", reason="intent_code", intent="code")
        turn_id = tele.begin_turn("أصلح الملف")
        tele.record_llm(120.0, 400, 200, input_tokens=1000, output_tokens=500, model="gpt-4o-mini")
        tele.record_tool("read_workspace_file", is_error=False, elapsed_ms=15.0)
        tele.record_tool("run_tests", is_error=True, elapsed_ms=300.0, error="tests_failed")
        tele.record_tool("run_tests", is_error=True, elapsed_ms=250.0, error="tests_failed")
        tele.record_cache(True, "tool")
        tele.record_cache(False, "llm")
        entry = tele.end_turn(True, "", "done")
        self.assertEqual(entry["turn_id"], turn_id)
        self.assertEqual(entry["llm_calls"], 1)
        self.assertEqual(entry["tool_calls"], 3)
        self.assertEqual(entry["tool_errors"], 2)
        self.assertEqual(entry["cache_hits"], 1)
        self.assertGreater(entry["cost_usd"], 0.0)
        summary = tele.summary()
        self.assertEqual(summary["route_counts"], {"fast": 1, "strong": 1})
        self.assertGreater(summary["cache_hit_rate_pct"], 0)
        self.assertTrue(any(s["kind"] == "tool" and s["name"] == "run_tests" and not s["ok"] for s in tele.steps))
        dashboard = tele.failure_dashboard()
        self.assertEqual(dashboard["failing_tools"][0]["tool"], "run_tests")
        self.assertEqual(dashboard["top_failure_reasons"][0]["reason"], "tests_failed")
        self.assertEqual(dashboard["failed_turns"], 0)
        lessons = tele.extract_lessons()
        self.assertTrue(any("run_tests" in l["content"] or "tests_failed" in l["content"] for l in lessons))

        # Persistence across reload.
        reloaded = SessionTelemetry(persistence_path=self.root / "usage.json")
        self.assertEqual(reloaded.summary()["route_counts"], {"fast": 1, "strong": 1})
        self.assertEqual(reloaded.summary()["tools_breakdown"].get("run_tests"), 2)
        self.assertGreaterEqual(len(reloaded.steps), 5)
        self.assertEqual(len(reloaded.turn_history), 1)


if __name__ == "__main__":
    unittest.main()
