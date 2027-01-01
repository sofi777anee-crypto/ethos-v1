import json
import tempfile
import unittest
from pathlib import Path

from agent.checkpoints import CheckpointStore
from agent.config import AgentConfig
from agent.core import GeneralAIAgent, _fallback_plan_steps, _task_is_nontrivial, should_auto_plan
from agent.llm import LLMResponse, MockLLMProvider, ToolCall
from agent.planner import TaskPlanner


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
