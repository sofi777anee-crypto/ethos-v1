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
