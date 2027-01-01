import http.client
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

from agent.checkpoints import CheckpointStore
from agent.config import AgentConfig
from agent.core import GeneralAIAgent, _fallback_plan_steps, _task_is_nontrivial, should_auto_plan
from agent.llm import LLMResponse, MockLLMProvider, ToolCall
from agent.planner import TaskPlanner
from agent.server import create_http_server

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent"


class CheckpointStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name) / "data"
        self.store = CheckpointStore(self.data)

    def tearDown(self):
        self.temp.cleanup()

    def test_config_autonomy_defaults(self):
        cfg = AgentConfig(provider="mock", model="mock")
        self.assertTrue(cfg.auto_plan_enabled)
        self.assertEqual(cfg.auto_plan_min_steps, 3)
        self.assertEqual(cfg.plan_gate_max_retries, 3)
        self.assertEqual(cfg.auto_review_rounds, 1)
        self.assertEqual(cfg.confirmation_timeout_seconds, 120)

    def test_save_load_per_session_and_legacy_latest(self):
        payload = {"session_id": "s1", "goal": "Build site", "status": "active",
                   "plan": {"steps": [{"step_id": 1, "status": "in_progress"}]}}
        path = self.store.save("s1", payload)
        self.assertTrue(path.is_file())
        self.assertEqual(self.store.load_latest("s1")["session_id"], "s1")
        self.assertEqual(self.store.load_latest()["session_id"], "s1")
        self.assertTrue((self.data / "checkpoints" / "latest.json").is_file())

    def test_new_task_preserves_older_resumable_task(self):
        self.store.save("s1", {"session_id": "s1", "goal": "Old", "status": "active",
                               "plan": {"steps": [{"step_id": 1, "status": "pending"}]}})
        self.store.save("s2", {"session_id": "s2", "goal": "New", "status": "active",
                               "plan": {"steps": [{"step_id": 1, "status": "pending"}]}})
        resumable = self.store.list_resumable()
        self.assertEqual({r["session_id"] for r in resumable}, {"s1", "s2"})
        self.assertEqual(self.store.load_latest("s1")["goal"], "Old")

    def test_completed_task_not_resumable_but_loadable(self):
        self.store.save("done", {"session_id": "done", "goal": "Done", "status": "completed",
                                 "plan": {"steps": [{"step_id": 1, "status": "completed"}]}})
        self.assertEqual(self.store.list_resumable(), [])
        self.assertEqual(self.store.load_latest("done")["goal"], "Done")

    def test_unsafe_session_id_is_sanitized_and_roundtrips(self):
        path = self.store.save("../evil/id", {"session_id": "../evil/id", "goal": "Safe",
                                              "status": "active",
                                              "plan": {"steps": [{"step_id": 1, "status": "pending"}]}})
        self.assertEqual(path.parent, self.data / "checkpoints")
        self.assertEqual(self.store.load_latest("../evil/id")["goal"], "Safe")

    def test_missing_or_corrupt_latest_returns_none(self):
        self.assertIsNone(self.store.load_latest())
        ckpt_dir = self.data / "checkpoints"
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        (ckpt_dir / "latest.json").write_text("{not json", encoding="utf-8")
        self.assertIsNone(self.store.load_latest())


class PlannerBudgetRestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.planner = TaskPlanner(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def test_restore_budget_preserves_tools_and_cost_and_resets_elapsed(self):
        self.planner.create_plan("goal", ["one", "two"])
        self.planner.tick_budget(elapsed_seconds=30, tool_calls=4, cost_usd=1.25)
        self.planner.restore_budget({
            "tool_calls": 4, "cost_usd": 1.25,
            "limits": {"max_seconds": 100, "max_tool_calls": 10, "max_cost_usd": 5.0},
        })
        metrics = self.planner.get_plan()["metrics"]
        self.assertEqual(metrics["tool_calls"], 4)
        self.assertEqual(metrics["cost_usd"], 1.25)
        self.assertEqual(metrics["elapsed_seconds"], 0.0)
        state = self.planner.check_budget()
        self.assertEqual(state["budget"]["max_tool_calls"], 10)
        self.assertEqual(state["used"]["tool_calls"], 4)


class AutoPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        ws, data = root / "ws", root / "data"
        ws.mkdir(); data.mkdir()
        self.agent = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=ws,
                               data_dir=data, enable_reflection=False),
            llm=MockLLMProvider(),
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_should_auto_plan_skips_casual_and_accepts_complex(self):
        self.assertFalse(should_auto_plan("مرحبا كيف حالك؟", {"intent": "casual_or_qa"}))
        self.assertTrue(should_auto_plan("ابنِ موقعاً كاملاً لمتجر إلكتروني", {"intent": "code_and_files"}))
        self.assertTrue(should_auto_plan("ابحث وحلل مصادر هذا الموضوع", {"intent": "research_and_media"}))

    def test_should_auto_plan_skips_empty_and_trivial_requests(self):
        self.assertFalse(should_auto_plan("", {"intent": "code_and_files"}))
        self.assertFalse(should_auto_plan("   ", {"intent": "general_task"}))
        self.assertFalse(should_auto_plan("اكتب ملف", {"intent": "code_and_files"}))
        self.assertFalse(should_auto_plan("/fast ابن موقع", {"intent": "code_and_files"}))
        self.assertTrue(should_auto_plan(
            "خطط ونفذ نظام إدارة مهام كامل مع واجهة وتقارير",
            {"intent": "general_task"},
        ))
        self.assertTrue(_task_is_nontrivial("ابنِ موقعاً كاملاً لمتجر إلكتروني"))
        self.assertFalse(_task_is_nontrivial("اكتب ملف"))

    def test_fallback_plan_steps_cover_intents(self):
        for intent in ("code_and_files", "research_and_media", "general_task", "action_followup"):
            steps = _fallback_plan_steps({"intent": intent}, "ابنِ موقعاً لمتجر")
            self.assertGreaterEqual(len(steps), 3)
            self.assertTrue(all(isinstance(s, str) and s.strip() for s in steps))

    def test_bootstrap_creates_plan_with_fallback(self):
        plan = self.agent._bootstrap_auto_plan("ابنِ موقعاً لمتجر", {"intent": "code_and_files"})
        self.assertIsNotNone(plan)
        self.assertGreaterEqual(len(plan["steps"]), 3)
        self.assertEqual(self.agent.planner.get_plan()["goal"], "ابنِ موقعاً لمتجر")

    def test_bootstrap_uses_model_json_and_reuses_active_plan(self):
        calls = {"count": 0}

        def handler(messages, system_prompt, tools):
            calls["count"] += 1
            if "[auto_plan]" in (system_prompt or ""):
                return LLMResponse(content=json.dumps({
                    "steps": [
                        "تحليل المتطلبات",
                        "إنشاء الملفات",
                        "التحقق من النتائج",
                        "تسليم المشروع",
                    ]
                }, ensure_ascii=False))
            return LLMResponse(content="ok")

        self.agent.llm = MockLLMProvider(handler)
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e))
        plan = self.agent._bootstrap_auto_plan(
            "ابنِ موقعاً كاملاً لمتجر إلكتروني", {"intent": "code_and_files"}
        )
        self.assertEqual(len(plan["steps"]), 4)
        self.assertEqual(plan["steps"][0]["title"], "تحليل المتطلبات")
        created = [e for e in events if e.event_type == "plan_created"]
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].payload["goal"], "ابنِ موقعاً كاملاً لمتجر إلكتروني")
        self.assertEqual(created[0].payload["step_count"], 4)
        self.assertIsInstance(created[0].payload["steps"], list)
        self.assertEqual(len(created[0].payload["steps"]), 4)
        self.assertEqual(
            [s["title"] for s in created[0].payload["steps"]],
            ["تحليل المتطلبات", "إنشاء الملفات", "التحقق من النتائج", "تسليم المشروع"],
        )
        reused = self.agent._bootstrap_auto_plan(
            "ابنِ موقعاً كاملاً لمتجر إلكتروني", {"intent": "code_and_files"}
        )
        self.assertEqual(reused["goal"], plan["goal"])
        self.assertEqual(calls["count"], 1)
        self.assertEqual(
            len([e for e in events if e.event_type == "plan_created"]), 1
        )

    def test_incomplete_plan_gate_nudges_and_emits_incomplete_when_exhausted(self):
        self.agent.planner.create_plan("goal", ["step one", "step two"])
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        # a scripted provider that never calls tools or updates the plan
        self.agent.llm = MockLLMProvider(
            handler=lambda messages, system_prompt, tools: LLMResponse(content="done")
        )
        reply = self.agent.run("اكمل المهمة")
        self.assertIn("plan_incomplete", events)
        self.assertEqual(self.agent.planner.get_plan_summary()["status"], "active")
        self.assertTrue(any(s["status"] != "completed" for s in self.agent.planner.get_plan_summary()["steps"]))
        self.assertEqual(events.count("plan_gate_nudge"), 3)
        self.assertIn("done", reply)
        self.assertIn("غير مكتملة", reply)

    def test_run_auto_bootstraps_complex_task_with_autonomy_instruction(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.config.provider = "openai"
        seen = {"autonomy": False, "plan_prompt": False}

        def handler(messages, system_prompt, tools):
            sp = system_prompt or ""
            if "[auto_plan]" in sp:
                seen["plan_prompt"] = True
                return LLMResponse(content=json.dumps({
                    "steps": ["الخطوة الأولى", "الخطوة الثانية", "الخطوة الثالثة"]
                }, ensure_ascii=False))
            if "[execution_intro]" in sp:
                return LLMResponse(content="سأبني الموقع المطلوب وأتحقق منه.")
            if "[Autonomy]" in sp:
                seen["autonomy"] = True
            return LLMResponse(content="تم إنجاز ما يمكن إنجازه.")

        self.agent.llm = MockLLMProvider(handler)
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        self.agent.run("ابنِ موقعاً كاملاً لمتجر إلكتروني")
        self.assertTrue(seen["plan_prompt"])
        self.assertTrue(seen["autonomy"])
        self.assertIn("plan_created", events)
        self.assertEqual(self.agent.planner.get_plan_summary()["goal"], "ابنِ موقعاً كاملاً لمتجر إلكتروني")

    def test_recovery_injects_directive_and_emits_replanned(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.planner.create_plan("goal", ["step one", "step two"])

        state = {"calls": 0}

        def handler(messages, system_prompt, tools):
            state["calls"] += 1
            if state["calls"] == 1:
                return LLMResponse(
                    content="",
                    tool_calls=[
                        ToolCall(id="c1", name="calculator", arguments={"expression": "1/0"}),
                        ToolCall(id="c2", name="calculator", arguments={"expression": "2/0"}),
                    ],
                )
            return LLMResponse(content="تعذر إكمال الخطوة.")

        self.agent.llm = MockLLMProvider(handler)
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e))
        self.agent.run("اكمل المهمة")
        event_names = [e.event_type for e in events]
        self.assertIn("planner_recovery", event_names)
        self.assertIn("plan_replanned", event_names)
        user_msgs = [m.content for m in self.agent.conversation.get_messages() if m.role == "user"]
        self.assertTrue(any("[Dynamic Re-Planner]" in (c or "") for c in user_msgs))
        # Proves the observe_action recovery directive itself was injected,
        # not just the generic consecutive-tool-error fallback text.
        self.assertTrue(
            any(
                "أعيدت الخطة إلى المراجعة" in (c or "")
                and "الخطوة الحالية الآن" in (c or "")
                for c in user_msgs
            )
        )
        self.assertGreaterEqual(self.agent.planner.get_plan_summary()["revision"], 2)
        replanned = [e for e in events if e.event_type == "plan_replanned"]
        self.assertTrue(replanned)
        self.assertIsInstance(replanned[-1].payload["steps"], list)
        self.assertGreaterEqual(len(replanned[-1].payload["steps"]), 1)


class SelfReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        ws, data = root / "ws", root / "data"
        ws.mkdir(); data.mkdir()
        self.agent = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=ws,
                               data_dir=data, enable_reflection=False, auto_review_rounds=1),
            llm=MockLLMProvider(),
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_autonomous_tool_turn_runs_self_review_event(self):
        self.agent.planner.create_plan("goal", ["one"])
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        # Force critic to accept while disabling provider reflection default.
        self.agent.critic.reflect_on_response = lambda **kwargs: {
            "passed": True, "action": "accept", "critique": "", "improved_response": "", "next_instruction": ""
        }
        self.agent.run("write a file")
        self.assertIn("self_review_started", events)
        self.assertIn("self_review_completed", events)

    def test_review_skipped_for_casual_fast_turn(self):
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        self.agent.run("مرحبا")
        self.assertNotIn("self_review_started", events)

    def test_review_skipped_when_auto_review_rounds_zero(self):
        self.agent.config.auto_review_rounds = 0
        self.agent.planner.create_plan("goal", ["one"])
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        self.agent.run("write a file")
        self.assertNotIn("self_review_started", events)

    def test_revise_finalizes_improved_response(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.planner.create_plan("goal", ["one"])
        self.agent.llm = MockLLMProvider(
            handler=lambda messages, system_prompt, tools: LLMResponse(content="draft reply")
        )
        self.agent.critic.reflect_on_response = lambda **kwargs: {
            "passed": False, "action": "revise", "critique": "polish",
            "improved_response": "improved reply", "next_instruction": ""
        }
        reply = self.agent.run("write a file")
        self.assertIn("improved reply", reply)

    def test_continue_tools_injects_instruction_and_retries(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.config.auto_review_rounds = 2
        self.agent.planner.create_plan("goal", ["one"])
        calls = {"count": 0}

        def handler(messages, system_prompt, tools):
            calls["count"] += 1
            return LLMResponse(content=f"draft {calls['count']}")

        self.agent.llm = MockLLMProvider(handler=handler)
        reviews = {"count": 0}

        def fake_review(**kwargs):
            reviews["count"] += 1
            if reviews["count"] == 1:
                return {"passed": False, "action": "continue_tools", "critique": "need tool",
                        "improved_response": "", "next_instruction": "call calculator"}
            return {"passed": True, "action": "accept", "critique": "",
                    "improved_response": "", "next_instruction": ""}

        self.agent.critic.reflect_on_response = fake_review
        self.agent.run("write a file")
        self.assertEqual(reviews["count"], 2)
        user_msgs = [m.content for m in self.agent.conversation.get_messages() if m.role == "user"]
        self.assertTrue(any("call calculator" in (c or "") for c in user_msgs))

    def test_review_error_emits_failed_completed_and_delivers(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.planner.create_plan("goal", ["one"])
        self.agent.llm = MockLLMProvider(
            handler=lambda messages, system_prompt, tools: LLMResponse(content="final draft")
        )

        def boom(**kwargs):
            raise RuntimeError("critic down")

        self.agent.critic.reflect_on_response = boom
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e))
        reply = self.agent.run("write a file")
        self.assertIn("final draft", reply)
        completed = [e for e in events if e.event_type == "self_review_completed"]
        self.assertEqual(len(completed), 1)
        self.assertFalse(completed[0].payload["passed"])
        self.assertEqual(completed[0].payload["action"], "accept")
        self.assertIn("error", completed[0].payload)

    def test_real_critic_non_json_emits_error_and_delivers(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.planner.create_plan("goal", ["one"])

        def handler(messages, system_prompt, tools):
            if any("Self-Reflection Critic" in (m.content or "") for m in messages):
                return LLMResponse(content="not valid json")
            return LLMResponse(content="final draft")

        self.agent.llm = MockLLMProvider(handler)
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e))
        reply = self.agent.run("write a file")
        self.assertIn("final draft", reply)
        completed = [e for e in events if e.event_type == "self_review_completed"]
        self.assertEqual(len(completed), 1)
        payload = completed[0].payload
        self.assertFalse(payload["passed"])
        self.assertEqual(payload["action"], "accept")
        self.assertIn("error", payload)
        self.assertTrue(payload.get("error"))

    def test_real_critic_provider_exception_emits_error_and_delivers(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.planner.create_plan("goal", ["one"])

        def handler(messages, system_prompt, tools):
            if any("Self-Reflection Critic" in (m.content or "") for m in messages):
                raise RuntimeError("provider down")
            return LLMResponse(content="final draft")

        self.agent.llm = MockLLMProvider(handler)
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e))
        reply = self.agent.run("write a file")
        self.assertIn("final draft", reply)
        completed = [e for e in events if e.event_type == "self_review_completed"]
        self.assertEqual(len(completed), 1)
        payload = completed[0].payload
        self.assertFalse(payload["passed"])
        self.assertEqual(payload["action"], "accept")
        self.assertIn("provider down", payload.get("error", ""))

    def test_review_runs_on_synthesize_limit_path(self):
        self.agent.config.max_iterations = 1
        self.agent.planner.create_plan("goal", ["one"])
        state = {"main_calls": 0}

        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأنفذ المطلوب.")
            state["main_calls"] += 1
            if state["main_calls"] == 1:
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCall(id="c1", name="calculator", arguments={"expression": "1+1"})],
                )
            return LLMResponse(content="synthesized final")

        self.agent.llm = MockLLMProvider(handler)
        self.agent.critic.reflect_on_response = lambda **kwargs: {
            "passed": True, "action": "accept", "critique": "", "improved_response": "", "next_instruction": ""
        }
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        reply = self.agent.run("write a file")
        self.assertIn("self_review_started", events)
        self.assertIn("self_review_completed", events)
        self.assertIn("synthesized final", reply)

    def test_deterministic_verification_passed_to_critic(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.planner.create_plan("goal", ["one"])
        state = {"main_calls": 0}

        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأكتب الملفات.")
            state["main_calls"] += 1
            if state["main_calls"] == 1:
                return LLMResponse(
                    content="",
                    tool_calls=[ToolCall(
                        id="w1", name="write_workspace_file",
                        arguments={"path": "out.txt", "content": "hello world"},
                    )],
                )
            return LLMResponse(content="draft final")

        self.agent.llm = MockLLMProvider(handler)
        self.agent.critic.verify_requirements = lambda user_input, draft_text: {
            "passed": False, "missing_files": ["report.txt"], "placeholders": [],
            "issues": ["Missing requested file in workspace: report.txt"],
        }
        captured = {}

        def fake_review(**kwargs):
            captured.update(kwargs)
            return {"passed": False, "action": "accept", "critique": "issues",
                    "improved_response": "", "next_instruction": ""}

        self.agent.critic.reflect_on_response = fake_review
        self.agent.run("write report.txt and out.txt")
        verify_result = captured["verify_result"]
        self.assertFalse(verify_result["passed"])
        self.assertIn("Missing requested file in workspace: report.txt", verify_result["issues"])
        self.assertEqual(verify_result["requirements"]["missing_files"], ["report.txt"])
        self.assertIn("out.txt", verify_result["modified_files"])

    def test_standard_reflection_prevents_double_review(self):
        self.agent.config.enable_reflection = True
        self.agent.config.plan_gate_max_retries = 0
        self.agent.planner.create_plan("goal", ["one"])
        self.agent.llm = MockLLMProvider(
            handler=lambda messages, system_prompt, tools: LLMResponse(content="draft")
        )
        reviews = {"count": 0}

        def fake_review(**kwargs):
            reviews["count"] += 1
            return {"passed": True, "action": "accept", "critique": "",
                    "improved_response": "", "next_instruction": ""}

        self.agent.critic.reflect_on_response = fake_review
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        self.agent.run("write a file")
        self.assertEqual(reviews["count"], 1)
        self.assertIn("reflection_completed", events)
        self.assertNotIn("self_review_started", events)

    def test_continue_tools_normalized_when_no_iteration_budget(self):
        self.agent.config.max_iterations = 1
        self.agent.planner.create_plan("goal", ["one"])
        self.agent.llm = MockLLMProvider(
            handler=lambda messages, system_prompt, tools: LLMResponse(content="draft")
        )
        self.agent.critic.reflect_on_response = lambda **kwargs: {
            "passed": False, "action": "continue_tools", "critique": "more",
            "improved_response": "", "next_instruction": "use tool"
        }
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e))
        reply = self.agent.run("write a file")
        completed = [e for e in events if e.event_type == "self_review_completed"]
        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0].payload["action"], "accept")
        self.assertIn("draft", reply)


class CheckpointResumeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        ws, data = root / "ws", root / "data"
        ws.mkdir(); data.mkdir()
        self.agent = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=ws,
                               data_dir=data, enable_reflection=False),
            llm=MockLLMProvider(),
        )
        self.agent.planner.create_plan("finish report", ["draft", "review"])
        self.agent.run("start")

    def tearDown(self):
        self.temp.cleanup()

    def test_checkpoint_contains_resume_fields_and_restores_budget(self):
        self.agent.planner.tick_budget(elapsed_seconds=20, tool_calls=3, cost_usd=0.5)
        self.agent.save_checkpoint(name="latest")
        cp = self.agent.checkpoint_store.load_latest(self.agent.session_id)
        self.assertIn("budget_snapshot", cp)
        self.assertEqual(cp["budget_snapshot"]["tool_calls"], 3)
        res = self.agent.restore_checkpoint_for_resume(self.agent.session_id)
        self.assertTrue(res["ok"])
        self.assertFalse(res["forked"])
        metrics = self.agent.planner.get_plan()["metrics"]
        self.assertEqual(metrics["elapsed_seconds"], 0.0)
        self.assertEqual(metrics["tool_calls"], 3)

    def test_newer_messages_after_checkpoint_fork_instead_of_overwrite(self):
        sid = self.agent.session_id
        self.agent.save_checkpoint(name="latest")
        self.agent.run("a later unrelated message")
        res = self.agent.restore_checkpoint_for_resume(sid)
        self.assertTrue(res["ok"])
        self.assertTrue(res["forked"])
        self.assertNotEqual(self.agent.session_id, sid)
        old_msgs = self.agent.session_store.get_session_messages(sid)
        self.assertTrue(any("later unrelated message" in str(m.get("content")) for m in old_msgs))

    def test_parent_tenant_cannot_resume_other_session(self):
        other = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=self.agent.config.workspace_dir,
                               data_dir=self.agent.config.data_dir, enable_reflection=False),
            llm=MockLLMProvider(),
        )
        res = other.restore_checkpoint_for_resume("missing-session")
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("error"))

    def test_checkpoint_payload_has_resume_metadata_and_lists_resumable(self):
        sid = self.agent.session_id
        self.agent._turn_modified_files = ["out.txt", "/tmp/outside-secret.txt"]
        self.agent._last_turn_snapshot_id = "snap-7"
        self.agent.save_checkpoint(name="latest")
        cp = self.agent.checkpoint_store.load_latest(sid)
        self.assertEqual(cp["goal"], "finish report")
        self.assertEqual(cp["status"], "active")
        self.assertEqual(cp["active_turn_state"], "active")
        self.assertEqual(cp["active_step_id"], 1)
        self.assertEqual(cp["modified_files"], ["out.txt"])
        self.assertEqual(cp["last_turn_snapshot_id"], "snap-7")
        self.assertIn("limits", cp["budget_snapshot"])
        self.assertIn("saved_at", cp)
        resumable = self.agent.resumable_tasks()
        self.assertIn(sid, {item["session_id"] for item in resumable})

    def test_fork_copies_checkpoint_conversation_and_plan_into_fork(self):
        sid = self.agent.session_id
        self.agent.save_checkpoint(name="latest")
        self.agent.run("a later unrelated message")
        res = self.agent.restore_checkpoint_for_resume(sid)
        self.assertTrue(res["ok"])
        self.assertTrue(res["forked"])
        self.assertEqual(res["checkpoint_session_id"], sid)
        self.assertEqual(res["session_id"], self.agent.session_id)
        self.assertEqual(res["remaining_steps"], 2)
        fork_msgs = self.agent.session_store.get_session_messages(self.agent.session_id)
        fork_contents = [str(m.get("content")) for m in fork_msgs]
        self.assertTrue(any("start" in c for c in fork_contents))
        self.assertFalse(any("later unrelated message" in c for c in fork_contents))
        self.assertEqual(self.agent.planner.get_plan()["goal"], "finish report")

    def test_finalization_marks_completed_checkpoint_not_resumable(self):
        sid = self.agent.session_id
        self.agent.planner.update_step(1, "completed")
        self.agent.planner.update_step(2, "completed")
        self.agent.run("ok")
        cp = self.agent.checkpoint_store.load_latest(sid)
        self.assertEqual(cp["status"], "completed")
        self.assertEqual(cp["active_turn_state"], "completed")
        self.assertNotIn(sid, {item["session_id"] for item in self.agent.resumable_tasks()})

    def test_legacy_checkpoint_payload_still_loads(self):
        sid = self.agent.session_id
        legacy_path = self.agent.config.data_dir / "checkpoints" / "legacy.json"
        legacy_path.write_text(json.dumps({
            "session_id": sid,
            "frozen_system_prompt": "legacy prompt",
            "messages": [{"role": "user", "content": "old message"}],
            "plan": {
                "goal": "legacy goal",
                "status": "active",
                "steps": [{"step_id": 1, "title": "legacy step", "status": "pending"}],
            },
        }, ensure_ascii=False), encoding="utf-8")
        self.agent.load_checkpoint(legacy_path)
        self.assertEqual(self.agent.session_id, sid)
        self.assertEqual(self.agent._frozen_system_prompt, "legacy prompt")
        self.assertEqual(self.agent.conversation.get_messages()[0].content, "old message")
        self.assertEqual(self.agent.planner.get_plan()["goal"], "legacy goal")

    def test_restore_rejects_other_workspace_and_invalid_checkpoint(self):
        other = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock",
                               workspace_dir=Path(self.temp.name) / "other-ws",
                               data_dir=self.agent.config.data_dir, enable_reflection=False),
            llm=MockLLMProvider(),
        )
        res = other.restore_checkpoint_for_resume(self.agent.session_id)
        self.assertFalse(res["ok"])
        self.assertIn("workspace", res.get("error", "").lower())

        sid = self.agent.session_id
        self.agent.checkpoint_store.session_path(sid).write_text("{broken", encoding="utf-8")
        res = self.agent.restore_checkpoint_for_resume(sid)
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("error"))

    def test_real_tool_round_persists_updated_budget_usage_in_checkpoint(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.config.auto_review_rounds = 0
        state = {"calls": 0}

        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأنفذ الطلب.")
            state["calls"] += 1
            if state["calls"] == 1:
                return LLMResponse(
                    tool_calls=[ToolCall(id="t1", name="calculator", arguments={"expression": "1+1"})]
                )
            return LLMResponse(content="تم التنفيذ.")

        self.agent.llm = MockLLMProvider(handler)
        self.agent.run("write a file")
        sid = self.agent.session_id
        plan_metrics = self.agent.planner.get_plan()["metrics"]
        self.assertGreaterEqual(plan_metrics["tool_calls"], 1)
        cp = self.agent.checkpoint_store.load_latest(sid)
        self.assertEqual(cp["budget_snapshot"]["tool_calls"], plan_metrics["tool_calls"])
        self.assertEqual(cp["budget_snapshot"]["cost_usd"], plan_metrics["cost_usd"])
        res = self.agent.restore_checkpoint_for_resume(sid)
        self.assertTrue(res["ok"])
        restored = self.agent.planner.get_plan()["metrics"]
        self.assertEqual(restored["tool_calls"], plan_metrics["tool_calls"])
        self.assertEqual(restored["elapsed_seconds"], 0.0)

    def test_finalization_persists_changed_plan_state_for_active_task(self):
        self.agent.config.plan_gate_max_retries = 0
        self.agent.config.auto_review_rounds = 0
        sid = self.agent.session_id
        self.agent.save_checkpoint(name="latest")
        self.agent.planner.update_step(1, "completed")
        self.agent.run("ok")
        cp = self.agent.checkpoint_store.load_latest(sid)
        self.assertEqual(cp["plan"]["steps"][0]["status"], "completed")

    def test_restore_rebinds_session_scoped_collaborators_on_fork_and_cross_session(self):
        root = Path(self.temp.name)
        iso_ws, iso_data = root / "iso-ws", root / "iso-data"
        iso_ws.mkdir(); iso_data.mkdir()
        agent = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=iso_ws,
                               data_dir=iso_data, enable_reflection=False,
                               conversation_isolated=True),
            llm=MockLLMProvider(),
        )
        old_sid = agent.session_id
        self.assertEqual(agent.webapp_host.route_prefix, f"/apps/{old_sid}/")
        self.assertEqual(agent.game_sandbox.route_prefix, f"/games/{old_sid}/")
        self.assertEqual(
            agent.telemetry.persistence_path,
            iso_data / f"usage_{old_sid}.json",
        )
        agent.save_checkpoint(name="latest")
        res = agent.restore_checkpoint_for_resume(old_sid, fork=True)
        self.assertTrue(res["ok"])
        self.assertTrue(res["forked"])
        new_sid = agent.session_id
        self.assertNotEqual(new_sid, old_sid)
        self.assertEqual(agent.webapp_host.route_prefix, f"/apps/{new_sid}/")
        self.assertEqual(agent.game_sandbox.route_prefix, f"/games/{new_sid}/")
        self.assertEqual(
            agent.telemetry.persistence_path,
            iso_data / f"usage_{new_sid}.json",
        )

        other = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=iso_ws,
                               data_dir=iso_data, enable_reflection=False,
                               conversation_isolated=True),
            llm=MockLLMProvider(),
        )
        self.assertNotEqual(other.session_id, old_sid)
        res2 = other.restore_checkpoint_for_resume(old_sid)
        self.assertTrue(res2["ok"])
        self.assertFalse(res2["forked"])
        self.assertEqual(other.session_id, old_sid)
        self.assertEqual(other.webapp_host.route_prefix, f"/apps/{old_sid}/")
        self.assertEqual(other.game_sandbox.route_prefix, f"/games/{old_sid}/")
        self.assertEqual(
            other.telemetry.persistence_path,
            iso_data / f"usage_{old_sid}.json",
        )

    def test_restore_fails_when_planner_restore_budget_raises(self):
        sid = self.agent.session_id
        self.agent.save_checkpoint(name="latest")
        self.agent.planner.create_plan("current goal", ["x"])
        original = self.agent.planner.restore_budget

        def boom(snapshot):
            raise RuntimeError("budget boom")

        self.agent.planner.restore_budget = boom
        try:
            res = self.agent.restore_checkpoint_for_resume(sid)
        finally:
            self.agent.planner.restore_budget = original
        self.assertFalse(res["ok"])
        self.assertIn("budget boom", res.get("error", ""))
        self.assertEqual(self.agent.planner.get_plan()["goal"], "current goal")

    def test_restore_fails_when_planner_save_raises(self):
        sid = self.agent.session_id
        self.agent.save_checkpoint(name="latest")
        original = self.agent.planner._save

        def boom(plan):
            raise RuntimeError("save boom")

        self.agent.planner._save = boom
        try:
            res = self.agent.restore_checkpoint_for_resume(sid)
        finally:
            self.agent.planner._save = original
        self.assertFalse(res["ok"])
        self.assertIn("save boom", res.get("error", ""))

    def test_restore_rejects_existing_session_checkpoint_from_other_profile(self):
        other_data = Path(self.temp.name) / "other-data"
        other_data.mkdir()
        other = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock",
                               workspace_dir=self.agent.config.workspace_dir,
                               data_dir=other_data, enable_reflection=False),
            llm=MockLLMProvider(),
            session_store=self.agent.session_store,
            initial_session_id=self.agent.session_id,
        )
        res = other.restore_checkpoint_for_resume(self.agent.session_id)
        self.assertFalse(res["ok"])
        self.assertIn("checkpoint", res.get("error", "").lower())

    def test_resume_task_session_id_and_fork_flag_wires_restore(self):
        sid = self.agent.session_id
        self.agent.save_checkpoint(name="latest")
        self.agent.config.plan_gate_max_retries = 0
        self.agent.config.auto_review_rounds = 0
        self.agent.llm = MockLLMProvider(
            handler=lambda messages, system_prompt, tools: LLMResponse(content="resumed reply")
        )
        reply = self.agent.resume_task("continue", session_id=sid, fork=True)
        self.assertIn("resumed reply", reply)
        self.assertTrue(self.agent.session_id != sid)
        fork_msgs = self.agent.session_store.get_session_messages(self.agent.session_id)
        self.assertTrue(any("start" in str(m.get("content")) for m in fork_msgs))
        old_msgs = self.agent.session_store.get_session_messages(sid)
        self.assertFalse(any("resumed reply" in str(m.get("content")) for m in old_msgs))

    def test_legacy_checkpoint_resets_turn_modified_files_and_snapshot(self):
        sid = self.agent.session_id
        self.agent._turn_modified_files = ["stale.txt"]
        self.agent._last_turn_snapshot_id = "stale-snap"
        legacy_path = self.agent.config.data_dir / "checkpoints" / "legacy-clean.json"
        legacy_path.write_text(json.dumps({
            "session_id": sid,
            "frozen_system_prompt": "legacy prompt",
            "messages": [],
            "plan": {"goal": "legacy", "status": "active",
                     "steps": [{"step_id": 1, "title": "s", "status": "pending"}]},
        }), encoding="utf-8")
        self.agent.load_checkpoint(legacy_path)
        self.assertEqual(self.agent._turn_modified_files, [])
        self.assertIsNone(self.agent._last_turn_snapshot_id)

    def test_failed_status_does_not_mark_active_turn_state_completed(self):
        plan = self.agent.planner._normalise_plan({
            "goal": "failed goal",
            "status": "failed",
            "steps": [{"step_id": 1, "title": "s", "status": "failed"}],
        })
        self.agent.planner._save(plan)
        self.agent.save_checkpoint(name="latest")
        cp = self.agent.checkpoint_store.load_latest(self.agent.session_id)
        self.assertEqual(cp["status"], "failed")
        self.assertEqual(cp["active_turn_state"], "failed")


class _ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        cls.ws = root / "workspace"
        cls.data = root / "data"
        cls.ws.mkdir()
        cls.data.mkdir()
        cls.agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock", model="mock", workspace_dir=cls.ws,
                data_dir=cls.data, enable_reflection=False,
            ),
            llm=MockLLMProvider(),
        )
        cls.server = create_http_server(
            cls.agent, host="127.0.0.1", port=0,
            api_keys=[], enable_cron_worker=False,
        )
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        try:
            cls.server.tenant_manager.shutdown_all()
        except Exception:
            pass
        cls.temp.cleanup()

    def _request(self, method, path, payload=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        req_headers = {"Content-Type": "application/json"}
        req_headers.update(headers or {})
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        try:
            conn.request(method, path, body=body, headers=req_headers)
            response = conn.getresponse()
            raw = response.read()
            return response.status, (json.loads(raw) if raw else {})
        finally:
            conn.close()


class _SSEStream:
    """Minimal raw HTTP SSE client so tests can read events incrementally and disconnect."""

    def __init__(self, port, path, payload, timeout=15, headers=None):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.sock.settimeout(timeout)
        raw = json.dumps(payload).encode("utf-8")
        extra_headers = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
        request = (
            f"POST {path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            "Content-Type: application/json\r\n"
            f"{extra_headers}"
            f"Content-Length: {len(raw)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("utf-8") + raw
        self.sock.sendall(request)
        self._buf = b""
        self.headers = {}
        head = self._read_until(b"\r\n\r\n").decode("utf-8", errors="replace")
        head_lines = head.split("\r\n")
        self.status = int(head_lines[0].split()[1])
        for line in head_lines[1:]:
            if ":" in line:
                key, value = line.split(":", 1)
                self.headers[key.strip().lower()] = value.strip()
        self.json_body = {}
        if self.status != 200:
            length = int(self.headers.get("content-length") or 0)
            while length and len(self._buf) < length:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                self._buf += chunk
            raw_body = self._buf[:length] if length else self._buf
            self._buf = b""
            if raw_body:
                self.json_body = json.loads(raw_body.decode("utf-8"))

    def _read_until(self, marker):
        while marker not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("connection closed before response headers completed")
            self._buf += chunk
        index = self._buf.index(marker)
        head = self._buf[:index]
        self._buf = self._buf[index + len(marker):]
        return head

    def next_event(self):
        while True:
            index = self._buf.find(b"\n\n")
            sep_len = 2
            if index < 0:
                index = self._buf.find(b"\r\n\r\n")
                sep_len = 4
            if index >= 0:
                block = self._buf[:index]
                self._buf = self._buf[index + sep_len:]
                for line in block.decode("utf-8", errors="replace").splitlines():
                    line = line.strip()
                    if line.startswith("data:"):
                        data = line[5:].strip()
                        if data:
                            return json.loads(data)
                continue
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("SSE stream closed")
            self._buf += chunk

    def read_until(self, predicate, limit=200):
        events = []
        for _ in range(limit):
            event = self.next_event()
            events.append(event)
            if predicate(event):
                return events
        raise AssertionError(f"Expected SSE event not found; saw {events}")

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class ServerAutonomyTests(_ServerCase):
    def setUp(self):
        self._orig_handler = self.agent.policy.confirmation_handler
        self._orig_config = {
            "confirmation_timeout_seconds": self.agent.config.confirmation_timeout_seconds,
            "auto_plan_enabled": self.agent.config.auto_plan_enabled,
            "plan_gate_max_retries": self.agent.config.plan_gate_max_retries,
            "auto_review_rounds": self.agent.config.auto_review_rounds,
        }
        self._stream = None
        self.server.pending_confirmations.clear()

    def tearDown(self):
        if self._stream is not None:
            self._stream.close()
            self._stream = None
        for record in list(self.server.pending_confirmations.values()):
            event = record.get("event")
            if event is not None:
                event.set()
        # Wait for background stream threads to release their turn controls and
        # conversation locks before the next test reuses the shared server.
        self._wait_until(self._server_turns_idle, timeout=5.0)
        self.server.pending_confirmations.clear()
        for agent in [self.agent] + list(self.server.tenant_manager._conversation_agents.values()):
            if agent.policy.confirmation_handler is not None:
                agent.policy.confirmation_handler = self._orig_handler
            agent.config.confirmation_timeout_seconds = self._orig_config["confirmation_timeout_seconds"]
            agent.config.auto_plan_enabled = self._orig_config["auto_plan_enabled"]
            agent.config.plan_gate_max_retries = self._orig_config["plan_gate_max_retries"]
            agent.config.auto_review_rounds = self._orig_config["auto_review_rounds"]

    def _server_turns_idle(self):
        agents = [self.agent] + list(self.server.tenant_manager._conversation_agents.values())
        for agent in agents:
            controls = getattr(agent, "_controls", {})
            if controls:
                return False
        for key, lock in list(self.server.tenant_manager._conversation_locks.items()):
            if not lock.acquire(blocking=False):
                return False
            lock.release()
        return True

    def _wait_until(self, predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()

    def _conversation_agent(self, handler=None, tenant_id="default", session_id=None):
        if session_id is None:
            if tenant_id == "default":
                session_id = self.agent.session_id
            else:
                base_agent, _ = self.server.tenant_manager.get_agent_and_lock(tenant_id)
                session_id = base_agent.session_id
        agent, _ = self.server.tenant_manager.get_conversation_agent(tenant_id, session_id)
        if handler is not None:
            agent.llm = MockLLMProvider(handler)
        agent.config.auto_plan_enabled = False
        agent.config.plan_gate_max_retries = 0
        agent.config.auto_review_rounds = 0
        return agent

    @staticmethod
    def _preview_handler(calls, results=None, arguments=None):
        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأجهّز المعاينة.")
            calls["n"] += 1
            if calls["n"] == 1:
                tool_args = arguments if arguments is not None else {
                    "source_dir": "site",
                    "duration_minutes": 5,
                    "api_key": "sk-1234567890abcdef",
                }
                return LLMResponse(
                    tool_calls=[ToolCall(
                        id="pub-1",
                        name="public_preview_start",
                        arguments=tool_args,
                    )]
                )
            if results is not None:
                for message in reversed(messages):
                    if message.role == "tool":
                        results.append(message.content)
                        break
            return LLMResponse(content="تمت المعاينة بعد الموافقة.")
        return handler

    def test_resume_list_and_stream_resume_flag(self):
        status, data = self._request("GET", "/api/sessions/resume")
        self.assertEqual(status, 200, data)
        self.assertIn("resumable", data)
        agent = self._conversation_agent(
            handler=lambda messages, system_prompt, tools: LLMResponse(content="resumed reply")
        )
        sid = agent.session_id
        agent.planner.create_plan("resume goal", ["step one", "step two"])
        agent.save_checkpoint(name="latest")
        status, data = self._request("GET", "/api/sessions/resume")
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("ok"))
        self.assertEqual(data.get("current_session_id"), sid)
        self.assertIn(sid, {item["session_id"] for item in data["resumable"]})
        status, data = self._request("POST", "/api/sessions/resume", {})
        self.assertEqual(status, 200, data)
        self.assertIn("resumable", data)
        self.assertTrue(data.get("resumed"))
        stream = _SSEStream(self.port, "/api/chat/stream", {
            "resume": True,
            "resume_session_id": sid,
            "message": "continue",
            "request_id": "stream-resume-1",
        })
        self._stream = stream
        self.assertEqual(stream.status, 200)
        first = stream.next_event()
        self.assertIn("resumed", first)
        self.assertTrue(first["resumed"]["ok"])
        self.assertEqual(first["resumed"]["session_id"], sid)
        events = stream.read_until(lambda event: event.get("done"))
        self.assertIn("resumed reply", events[-1].get("reply", ""))

    def test_chat_resume_flag_restores_and_reports_errors(self):
        agent = self._conversation_agent(
            handler=lambda messages, system_prompt, tools: LLMResponse(content="chat resumed reply")
        )
        sid = agent.session_id
        agent.planner.create_plan("resume via chat", ["one", "two"])
        agent.save_checkpoint(name="latest")
        status, data = self._request("POST", "/api/chat", {
            "resume": True, "resume_session_id": sid, "message": "continue",
        })
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("resumed", {}).get("ok"))
        self.assertIn("chat resumed reply", data.get("reply", ""))
        status, data = self._request("POST", "/api/chat", {
            "resume": True, "resume_session_id": "missing-session",
        })
        self.assertIn(status, (404, 409), data)
        self.assertIn("error", data)
        status, data = self._request("POST", "/api/chat/stream", {
            "resume": True, "resume_session_id": "missing-session",
        })
        self.assertIn(status, (404, 409), data)
        self.assertIn("error", data)

    def test_chat_confirm_requires_pending_matching_request(self):
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "missing", "approved": True})
        self.assertEqual(status, 404, data)

    def test_confirmation_approve_then_replay_is_rejected(self):
        pending = {"id": "conf-1", "tenant_id": "default", "user_id": "", "session_id": self.agent.session_id,
                   "tool": "public_preview_start", "reason": "publish", "event": threading.Event(),
                   "approved": False, "expires_at": time.time() + 120}
        self.server.pending_confirmations["conf-1"] = pending
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "conf-1", "approved": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(pending["event"].is_set())
        self.assertTrue(pending["approved"])
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "conf-1", "approved": False})
        self.assertIn(status, (404, 409), data)

    def test_confirmation_deny_and_expired_and_mismatch(self):
        for cid, approved_resp in (("conf-2", False),):
            pending = {"id": cid, "tenant_id": "default", "user_id": "", "session_id": self.agent.session_id,
                       "tool": "public_preview_start", "reason": "publish", "event": threading.Event(),
                       "approved": True, "expires_at": time.time() + 120}
            self.server.pending_confirmations[cid] = pending
            status, data = self._request("POST", "/api/chat/confirm",
                                         {"confirmation_id": cid, "approved": approved_resp})
            self.assertEqual(status, 200, data)
            self.assertFalse(pending["approved"])
            self.assertTrue(pending["event"].is_set())
        expired = {"id": "conf-old", "tenant_id": "default", "user_id": "", "session_id": self.agent.session_id,
                   "tool": "public_preview_start", "reason": "publish", "event": threading.Event(),
                   "approved": False, "expires_at": time.time() - 1}
        self.server.pending_confirmations["conf-old"] = expired
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "conf-old", "approved": True})
        self.assertIn(status, (404, 409), data)
        self.assertNotIn("conf-old", self.server.pending_confirmations)
        other = {"id": "conf-other", "tenant_id": "another-tenant", "user_id": "u2", "session_id": "s-other",
                 "tool": "public_preview_start", "reason": "publish", "event": threading.Event(),
                 "approved": False, "expires_at": time.time() + 120}
        self.server.pending_confirmations["conf-other"] = other
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "conf-other", "approved": True})
        self.assertIn(status, (403, 404), data)
        self.assertFalse(other["approved"])
        # Cross-session mismatch (same tenant/user, different conversation).
        same_tenant_other_session = {
            "id": "conf-session", "tenant_id": "default", "user_id": "",
            "session_id": "different-session", "tool": "public_preview_start",
            "reason": "publish", "event": threading.Event(), "approved": False,
            "expires_at": time.time() + 120,
        }
        self.server.pending_confirmations["conf-session"] = same_tenant_other_session
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "conf-session", "approved": True})
        self.assertIn(status, (403, 404), data)
        self.assertFalse(same_tenant_other_session["approved"])

    def test_plan_and_self_review_events_forwarded_to_stream(self):
        holder = {}
        def handler(messages, system_prompt, tools):
            agent = holder["agent"]
            agent.event_bus.emit("plan_created", goal="g", steps=[{"step_id": 1, "status": "pending"}], step_count=1)
            agent.event_bus.emit("plan_updated", goal="g", status="active", revision=2, step_count=1, remaining=1, steps=[])
            agent.event_bus.emit("plan_replanned", goal="g", status="active", revision=3, step_count=1, remaining=1, steps=[])
            agent.event_bus.emit("plan_incomplete", remaining=1, steps=[])
            agent.event_bus.emit("self_review_started", round=1)
            agent.event_bus.emit("self_review_completed", round=1, passed=True, action="accept", critique="ok")
            return LLMResponse(content="تم")
        agent = self._conversation_agent(handler=handler)
        holder["agent"] = agent
        stream = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "plan-events-1",
        })
        self._stream = stream
        self.assertEqual(stream.status, 200)
        events = stream.read_until(lambda event: event.get("done"))
        plan_events = [event["plan"] for event in events if "plan" in event]
        self.assertTrue(any(item.get("goal") == "g" for item in plan_events))
        self.assertTrue(any(event.get("plan_incomplete", {}).get("remaining") == 1 for event in events))
        self.assertTrue(any(event.get("self_review_started", {}).get("round") == 1 for event in events))
        self.assertTrue(any(event.get("self_review_completed", {}).get("passed") is True for event in events))

    def test_stream_confirmation_approve_then_final_reply(self):
        calls = {"n": 0}
        results = []
        agent = self._conversation_agent(handler=self._preview_handler(calls, results))
        stream = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "confirm-stream-1",
        })
        self._stream = stream
        self.assertEqual(stream.status, 200)
        events = stream.read_until(lambda event: "confirmation_required" in event)
        required = events[-1]["confirmation_required"]
        cid = required["id"]
        self.assertEqual(required["tool"], "public_preview_start")
        self.assertTrue(required.get("reason"))
        self.assertEqual(required.get("expires_in"), self._orig_config["confirmation_timeout_seconds"])
        self.assertIn("arguments", required)
        self.assertNotIn("sk-1234567890abcdef", json.dumps(required))
        self.assertIn(cid, self.server.pending_confirmations)
        pending = self.server.pending_confirmations[cid]
        for key in ("id", "tenant_id", "user_id", "session_id", "tool", "reason", "event", "approved", "expires_at"):
            self.assertIn(key, pending)
        self.assertEqual(pending["session_id"], agent.session_id)
        self.assertEqual(pending["tenant_id"], "default")
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": cid, "approved": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("ok"))
        self.assertTrue(data.get("approved"))
        events2 = stream.read_until(lambda event: event.get("done"))
        resolved = [event["confirmation_resolved"] for event in events + events2 if "confirmation_resolved" in event]
        self.assertEqual(resolved, [{"id": cid, "approved": True}])
        self.assertIn("تمت المعاينة بعد الموافقة.", events2[-1].get("reply", ""))
        self.assertNotIn(cid, self.server.pending_confirmations)
        self.assertEqual(calls["n"], 2)
        self.assertTrue(results)
        self.assertNotIn("confirmation_denied", results[0])
        self.assertIs(self.agent.policy.confirmation_handler, self._orig_handler)
        self.assertTrue(self._wait_until(
            lambda: agent.policy.confirmation_handler is self._orig_handler
            and agent.tools.policy is agent.policy
        ))

    def test_stream_confirmation_timeout_auto_denies(self):
        calls = {"n": 0}
        results = []
        agent = self._conversation_agent(handler=self._preview_handler(calls, results))
        agent.config.confirmation_timeout_seconds = 0.3
        stream = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "confirm-timeout-1",
        })
        self._stream = stream
        self.assertEqual(stream.status, 200)
        events = stream.read_until(lambda event: "confirmation_required" in event)
        cid = events[-1]["confirmation_required"]["id"]
        pending = self.server.pending_confirmations[cid]
        events.extend(stream.read_until(lambda event: "confirmation_timeout" in event))
        self.assertEqual(events[-1]["confirmation_timeout"]["id"], cid)
        self.assertTrue(self._wait_until(lambda: cid not in self.server.pending_confirmations))
        self.assertFalse(pending["approved"])
        self.assertTrue(pending["event"].is_set())
        done = stream.read_until(lambda event: event.get("done"))
        self.assertIn("تمت المعاينة بعد الموافقة.", done[-1].get("reply", ""))
        self.assertTrue(results)
        self.assertIn("confirmation_denied", results[0])

    def test_stream_cancel_auto_denies_pending_confirmation(self):
        calls = {"n": 0}
        results = []
        agent = self._conversation_agent(handler=self._preview_handler(calls, results))
        stream = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "confirm-cancel-1",
        })
        self._stream = stream
        self.assertEqual(stream.status, 200)
        events = stream.read_until(lambda event: "confirmation_required" in event)
        cid = events[-1]["confirmation_required"]["id"]
        pending = self.server.pending_confirmations[cid]
        status, data = self._request("POST", "/api/chat/cancel", {"request_id": "confirm-cancel-1"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("accepted"))
        self.assertTrue(self._wait_until(lambda: cid not in self.server.pending_confirmations))
        self.assertFalse(pending["approved"])
        self.assertTrue(pending["event"].is_set())
        tail = stream.read_until(lambda event: event.get("cancelled"))
        self.assertTrue(tail[-1].get("cancelled"))
        self.assertNotIn(cid, self.server.pending_confirmations)
        self.assertTrue(self._wait_until(lambda: self.agent.policy.confirmation_handler is self._orig_handler))

    def test_stream_disconnect_auto_denies_pending_confirmation(self):
        calls = {"n": 0}
        results = []
        agent = self._conversation_agent(handler=self._preview_handler(calls, results))
        stream = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "confirm-disconnect-1",
        })
        self.assertEqual(stream.status, 200)
        events = stream.read_until(lambda event: "confirmation_required" in event)
        cid = events[-1]["confirmation_required"]["id"]
        pending = self.server.pending_confirmations[cid]
        stream.close()
        self.assertTrue(self._wait_until(lambda: cid not in self.server.pending_confirmations, timeout=3.0))
        self.assertFalse(pending["approved"])
        self.assertTrue(pending["event"].is_set())
        self.assertTrue(self._wait_until(lambda: self.agent.policy.confirmation_handler is self._orig_handler, timeout=3.0))

    def test_non_stream_chat_keeps_no_confirmation_handler(self):
        calls = {"n": 0}
        results = []
        agent = self._conversation_agent(handler=self._preview_handler(calls, results))
        status, data = self._request("POST", "/api/chat", {"message": "انشر المعاينة"})
        self.assertEqual(status, 200, data)
        self.assertIn("تمت المعاينة بعد الموافقة.", data.get("reply", ""))
        self.assertTrue(results)
        self.assertIn("confirmation_required", results[0])
        self.assertIs(self.agent.policy.confirmation_handler, self._orig_handler)

    def test_stream_confirmation_redacts_nested_headers_and_tokens(self):
        calls = {"n": 0}
        results = []
        nested_args = {
            "source_dir": "site",
            "duration_minutes": 5,
            "headers": {
                "Authorization": "Basic dXNlcjpwYXNzd29yZA==",
                "X-Api-Key": "short-api-key-123",
                "X-Custom-Token": "custom-token-abc",
                "X-Custom-Header": "sensitive-header-value",
            },
            "auth": {
                "client_secret": "client-secret-999",
                "nested": [{"password": "nested-password", "label": "ok"}],
            },
            "metadata": {
                "request_token": "short-request-token",
                "items": [{"token": "list-token-value"} for _ in range(40)],
                "note": "x" * 1000,
            },
            "tokens": ["first-token", "second-token"],
        }
        agent = self._conversation_agent(
            handler=self._preview_handler(calls, results, arguments=nested_args)
        )
        stream = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "confirm-nested-redact-1",
        })
        self._stream = stream
        self.assertEqual(stream.status, 200)
        events = stream.read_until(lambda event: "confirmation_required" in event)
        required = events[-1]["confirmation_required"]
        serialized = json.dumps(required, ensure_ascii=False)
        for secret in (
            "Basic", "dXNlcjpwYXNzd29yZA==", "short-api-key-123",
            "custom-token-abc", "sensitive-header-value", "client-secret-999",
            "nested-password", "short-request-token", "list-token-value",
            "first-token", "second-token",
        ):
            self.assertNotIn(secret, serialized)
        self.assertEqual(required["arguments"]["source_dir"], "site")
        self.assertLessEqual(len(required["arguments"]["metadata"]["note"]), 201)
        self.assertLessEqual(len(required["arguments"]["metadata"]["items"]), 13)
        cid = required["id"]
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": cid, "approved": False})
        self.assertEqual(status, 200, data)
        tail = stream.read_until(lambda event: event.get("done"))
        self.assertIn("تمت المعاينة بعد الموافقة.", tail[-1].get("reply", ""))
        self.assertTrue(results)
        self.assertIn("confirmation_denied", results[0])
        self.assertTrue(self._wait_until(
            lambda: agent.policy.confirmation_handler is self._orig_handler
            and agent.tools.policy is agent.policy
        ))

    def test_confirmation_argument_and_reason_redaction_helpers(self):
        from agent.server import _sanitize_confirmation_reason, _summarize_confirmation_arguments
        summary = _summarize_confirmation_arguments({
            "headers": {"Authorization": "Basic dXNlcjpwYXNz", "X-Custom": "secret-header"},
            "nested": {"levels": {"deep": {"deeper": {"token": "deep-secret"}}}},
            "items": [{"token": "list-secret", "safe": "ok"} for _ in range(40)],
            "long": "x" * 1000,
        })
        serialized = json.dumps(summary)
        for secret in ("Basic", "dXNlcjpwYXNz", "secret-header", "deep-secret", "list-secret"):
            self.assertNotIn(secret, serialized)
        self.assertLessEqual(len(summary["long"]), 201)
        self.assertLessEqual(len(summary["items"]), 13)
        reason = _sanitize_confirmation_reason("Basic dXNlcjpwYXNz " + "y" * 800)
        self.assertNotIn("Basic", reason)
        self.assertNotIn("dXNlcjpwYXNz", reason)
        self.assertLessEqual(len(reason), 301)

    def test_pending_confirmation_cap_is_per_tenant(self):
        cap = self.server.max_pending_confirmations_per_tenant
        total_cap = self.server.max_pending_confirmations
        self.assertGreater(cap, 0)
        expires = time.time() + 120
        for index in range(cap):
            self.server.pending_confirmations[f"tenant-a-{index}"] = {
                "id": f"tenant-a-{index}", "tenant_id": "default", "user_id": "",
                "session_id": self.agent.session_id, "tool": "public_preview_start",
                "reason": "publish", "event": threading.Event(), "approved": False,
                "expires_at": expires,
            }
        # Tenant A is at its cap and gets denied without creating a new pending record.
        calls_a = {"n": 0}
        results_a = []
        self._conversation_agent(handler=self._preview_handler(calls_a, results_a))
        stream_a = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "cap-tenant-a-1",
        })
        self._stream = stream_a
        self.assertEqual(stream_a.status, 200)
        events_a = stream_a.read_until(lambda event: event.get("done"))
        stream_a.close()
        self._stream = None
        self.assertFalse(any("confirmation_required" in event for event in events_a))
        self.assertTrue(results_a)
        self.assertIn("confirmation_denied", results_a[0])
        self.assertEqual(len(self.server.pending_confirmations), cap)

        # Tenant B can still create and hold a confirmation while tenant A is full.
        calls_b = {"n": 0}
        results_b = []
        agent_b = self._conversation_agent(
            handler=self._preview_handler(calls_b, results_b), tenant_id="tenant-b"
        )
        tenant_b_headers = {"X-Tenant-ID": "tenant-b"}
        stream_b = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "cap-tenant-b-1",
        }, headers=tenant_b_headers)
        self._stream = stream_b
        self.assertEqual(stream_b.status, 200)
        events_b = stream_b.read_until(lambda event: "confirmation_required" in event)
        cid_b = events_b[-1]["confirmation_required"]["id"]
        self.assertIn(cid_b, self.server.pending_confirmations)
        self.assertEqual(self.server.pending_confirmations[cid_b]["tenant_id"], "tenant-b")
        self.assertEqual(self.server.pending_confirmations[cid_b]["session_id"], agent_b.session_id)
        self.assertLessEqual(len(self.server.pending_confirmations), total_cap)
        self.assertEqual(len(self.server.pending_confirmations), cap + 1)
        status, data = self._request(
            "POST", "/api/chat/confirm", {"confirmation_id": cid_b, "approved": False},
            headers=tenant_b_headers,
        )
        self.assertEqual(status, 200, data)
        tail_b = stream_b.read_until(lambda event: event.get("done"))
        self.assertIn("تمت المعاينة بعد الموافقة.", tail_b[-1].get("reply", ""))
        self.assertNotIn(cid_b, self.server.pending_confirmations)
        self.assertTrue(self._wait_until(
            lambda: agent_b.policy.confirmation_handler is self._orig_handler
            and agent_b.tools.policy is agent_b.policy
        ))

    def test_stream_expired_confirmation_pruned_by_confirm_emits_timeout(self):
        calls = {"n": 0}
        results = []
        agent = self._conversation_agent(handler=self._preview_handler(calls, results))
        agent.config.confirmation_timeout_seconds = 5
        stream = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "confirm-expired-prune-1",
        })
        self._stream = stream
        self.assertEqual(stream.status, 200)
        events = stream.read_until(lambda event: "confirmation_required" in event)
        cid = events[-1]["confirmation_required"]["id"]
        pending = self.server.pending_confirmations[cid]
        pending["expires_at"] = time.time() - 1
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": cid, "approved": True})
        self.assertIn(status, (404, 409), data)
        self.assertNotIn(cid, self.server.pending_confirmations)
        events.extend(stream.read_until(lambda event: "confirmation_timeout" in event))
        self.assertEqual(events[-1]["confirmation_timeout"]["id"], cid)
        resolved = [event for event in events if "confirmation_resolved" in event]
        self.assertEqual(resolved, [])
        done = stream.read_until(lambda event: event.get("done"))
        self.assertIn("تمت المعاينة بعد الموافقة.", done[-1].get("reply", ""))
        self.assertTrue(results)
        self.assertIn("confirmation_denied", results[0])
        self.assertFalse(pending["approved"])
        self.assertTrue(pending["event"].is_set())

    def test_stream_zero_confirmation_timeout_denies_immediately(self):
        calls = {"n": 0}
        results = []
        agent = self._conversation_agent(handler=self._preview_handler(calls, results))
        agent.config.confirmation_timeout_seconds = 0
        stream = _SSEStream(self.port, "/api/chat/stream", {
            "message": "انشر المعاينة", "request_id": "confirm-zero-timeout-1",
        }, timeout=2)
        self._stream = stream
        self.assertEqual(stream.status, 200)
        events = stream.read_until(lambda event: event.get("done"))
        required = [event["confirmation_required"] for event in events if "confirmation_required" in event]
        self.assertEqual(len(required), 1)
        self.assertEqual(required[0]["expires_in"], 0)
        self.assertTrue(any(
            event.get("confirmation_timeout", {}).get("id") == required[0]["id"]
            for event in events
        ))
        self.assertFalse(any("confirmation_resolved" in event for event in events))
        self.assertIn("تمت المعاينة بعد الموافقة.", events[-1].get("reply", ""))
        self.assertTrue(results)
        self.assertIn("confirmation_denied", results[0])


class AutonomyWebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "website/ethos/web/index.html").read_text(encoding="utf-8")

    def test_resume_and_confirmation_controls_exist(self):
        for marker in (
            "async function loadResumableTasks()",
            "async function resumeTask(",
            "function handleConfirmationRequired(",
            "async function resolveConfirmation(",
            "/api/sessions/resume",
            "/api/chat/confirm",
            "resume: true",
            "confirmation_required",
            "self_review_completed",
        ):
            self.assertIn(marker, self.html)

    def test_autonomy_web_strings_have_arabic_translations(self):
        for english, arabic in (
            ("Resume task", "استئناف المهمة"),
            ("Approve tool", "الموافقة على الأداة"),
            ("Deny", "رفض"),
            ("This action requires your approval.", "يتطلب هذا الإجراء موافقتك."),
            ("Task resumed in a new branch", "تم استئناف المهمة في فرع جديد"),
        ):
            self.assertIn(f'"{english}": "{arabic}"', self.html)

    def test_autonomy_web_edge_cases_are_wired(self):
        self.assertIn("clearResumableTasks()", self.html)
        self.assertIn("_confirmationResolving", self.html)
        self.assertIn("_queuedConfirmationPayload", self.html)
        self.assertIn("await refreshSessionMeta();", self.html)
        self.assertIn("await loadHistory();", self.html)
        self.assertIn("const hadPlanState = Boolean(state.goal || state.steps.length);", self.html)
        login_source = self.html.split("window.submitAccountModalForm = async function(){", 1)[1].split(
            "window.logoutEthos = async function(){", 1
        )[0]
        self.assertIn("await loadResumableTasks();", login_source)
        logout_source = self.html.split("window.logoutEthos = async function(){", 1)[1].split(
            "async function refreshAuthStatus(){", 1
        )[0]
        self.assertIn("clearResumableTasks();", logout_source)


class AutonomyAppApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = (APP / "data/EthosApi.kt").read_text(encoding="utf-8")
        cls.vm = (APP / "ui/EthosViewModel.kt").read_text(encoding="utf-8")

    def test_api_and_state_support_resume_and_confirmation(self):
        for marker in ("suspend fun confirmChat(", "suspend fun resumeState(", "/api/chat/confirm",
                       "/api/sessions/resume", "resume: Boolean = false", "resume_session_id"):
            self.assertIn(marker, self.api + self.vm)
        for marker in ("PendingConfirmation", "ResumableTask", "currentPlan", "pendingConfirmation",
                       "resumableTasks", "fun resumeTask(", "fun confirmPendingTool(", "fun loadResumableTasks("):
            self.assertIn(marker, self.vm)

    def test_stream_events_update_plan_and_confirmation(self):
        start = self.vm.index("private fun handleReducedStreamEvent(")
        snippet = self.vm[start:start + 6000]
        for marker in ("plan_created", "plan_updated", "confirmation_required", "confirmation_resolved", "plan_incomplete"):
            self.assertIn(marker, snippet)

    def test_resume_confirmation_guards_and_plan_hydration_exist(self):
        for marker in ("confirmingConfirmationId", "suspend fun plan(", "/api/plan",
                       "remainingStepsText(", "hydrateResumedPlan("):
            self.assertIn(marker, self.api + self.vm)
        start = self.vm.index("private fun applyResumableTasks(")
        snippet = self.vm[start:start + 1400]
        self.assertIn("JsonArray(emptyList())", snippet)

    def test_resume_defers_active_session_update_until_resumed_event(self):
        start = self.vm.index("private fun startMessage(")
        snippet = self.vm[start:start + 2600]
        self.assertNotIn("activeConversationId = if (resume", snippet)
        self.assertIn("crossSessionResume", snippet)
        handler = self.vm[self.vm.index("private fun handleReducedStreamEvent("):]
        self.assertIn("if (resumedSid.isNotBlank()) activeConversationId = resumedSid", handler[:5000])


class AutonomyAppUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chat = (APP / "ui/screens/ChatScreen.kt").read_text(encoding="utf-8")
        cls.app = (APP / "ui/EthosApp.kt").read_text(encoding="utf-8")
        cls.theme = (APP / "ui/theme/Theme.kt").read_text(encoding="utf-8")

    def test_chat_shows_plan_resume_and_confirmation(self):
        for marker in ("onResumeTask", "onConfirmTool", "pendingConfirmation", "currentPlan",
                       "resumableTasks", "Approve tool", "Deny", "Resume task"):
            self.assertIn(marker, self.chat)
        self.assertIn("onResumeTask = viewModel::resumeTask", self.app)
        self.assertIn("onConfirmTool = viewModel::confirmPendingTool", self.app)

    def test_autonomy_strings_have_arabic_translations(self):
        for english, arabic in (
            ("Resume task", "استئناف المهمة"),
            ("Approve tool", "الموافقة على الأداة"),
            ("Deny", "رفض"),
            ("This action requires your approval.", "يتطلب هذا الإجراء موافقتك."),
            ("Task resumed in a new branch", "تم استئناف المهمة في فرع جديد"),
            ("Plan in progress", "الخطة قيد التنفيذ"),
            ("Self-review passed", "اجتازت المراجعة الذاتية"),
        ):
            self.assertIn(f'"{english}" to "{arabic}"', self.theme)
