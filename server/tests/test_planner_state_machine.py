import json
import tempfile
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import LLMResponse, MockLLMProvider, ToolCall
from agent.planner import TaskPlanner


class PlannerStateMachineUnitTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.ws = self.root / "workspace"
        self.planner = TaskPlanner(self.ws)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_dependencies_are_persisted_and_enforced_in_order(self):
        plan = self.planner.create_plan(
            "بناء تقرير",
            [
                {"title": "جمع البيانات"},
                {"title": "تحليل البيانات", "depends_on": [1]},
                {"title": "كتابة التقرير", "depends_on": [2]},
            ],
        )
        self.assertEqual(plan["status"], "active")
        self.assertEqual(plan["phase"], "act")
        self.assertEqual([s["status"] for s in plan["steps"]], ["in_progress", "pending", "pending"])
        self.assertEqual(plan["steps"][0]["attempts"], 1)
        self.assertTrue(self.planner.json_path.is_file())
        self.assertTrue(self.planner.md_path.is_file())
        self.assertIn("بناء تقرير", self.planner.md_path.read_text(encoding="utf-8"))

        # Depending on an incomplete step is rejected.
        rejected = self.planner.update_step(2, "completed")
        self.assertIn("unmet dependencies", rejected.get("error", ""))
        rejected_start = self.planner.update_step(2, "in_progress")
        self.assertIn("unmet dependencies", rejected_start.get("error", ""))

        done1 = self.planner.update_step(1, "completed")
        self.assertEqual(done1["steps"][0]["status"], "completed")
        self.assertEqual(done1["steps"][1]["status"], "in_progress")
        self.assertEqual(done1["steps"][1]["attempts"], 1)

        done2 = self.planner.update_step(2, "completed")
        self.assertEqual(done2["steps"][2]["status"], "in_progress")
        done3 = self.planner.update_step(3, "completed")
        self.assertEqual(done3["status"], "completed")
        self.assertEqual(done3["phase"], "done")
        summary = self.planner.get_plan_summary()
        self.assertEqual(summary["progress"]["completed"], 3)
        self.assertEqual(self.planner.prompt_block(), "")
        self.assertIn("[x] 3.", self.planner.md_path.read_text(encoding="utf-8"))

        # Reloading from disk keeps the exact state.
        reloaded = TaskPlanner(self.ws).get_plan()
        self.assertEqual(reloaded["status"], "completed")
        self.assertEqual(reloaded["revision"], 1)

    def test_invalid_dependency_graphs_are_rejected(self):
        self.assertIn("error", self.planner.create_plan("g", [{"title": "A", "depends_on": [1]}]))
        self.assertIn("error", self.planner.create_plan("g", [{"title": "A", "depends_on": [9]}]))
        self.assertIn("error", self.planner.create_plan(
            "g", [{"title": "A", "depends_on": [2]}, {"title": "B", "depends_on": [1]}],
        ))
        self.assertIn("error", self.planner.create_plan("g", []))
        self.assertIn("error", self.planner.create_plan("g", "not-json"))

    def test_fail_step_retries_then_blocks_and_replan_preserves_completed(self):
        self.planner.create_plan("g", ["جمع", "تنفيذ"])
        self.planner.update_step(1, "completed")
        self.assertEqual(self.planner.get_plan()["steps"][1]["attempts"], 1)

        r1 = self.planner.fail_step(2, "boom")
        self.assertEqual(r1["revision"], 2)
        self.assertEqual(r1["status"], "active")
        self.assertEqual(r1["steps"][1]["status"], "in_progress")
        self.assertEqual(r1["steps"][1]["attempts"], 2)
        self.assertEqual(r1["replans"][-1]["completed_preserved"], [1])
        self.assertIn("boom", r1["steps"][1]["notes"])

        r2 = self.planner.fail_step(2, "boom2")
        self.assertEqual(r2["steps"][1]["attempts"], 3)
        self.assertEqual(r2["steps"][1]["status"], "in_progress")

        r3 = self.planner.fail_step(2, "boom3")
        self.assertEqual(r3["status"], "blocked")
        self.assertEqual(r3["phase"], "recover")
        self.assertEqual(r3["steps"][1]["status"], "blocked")
        self.assertIn("تجاوز حد المحاولات", r3["steps"][1]["last_error"])

        replanned = self.planner.replan(
            reason="تجربة مسار بديل",
            remaining_steps=[{"title": "مسار بديل", "depends_on": [1]}],
        )
        self.assertEqual(replanned["status"], "active")
        self.assertEqual(replanned["revision"], 5)
        self.assertEqual(replanned["steps"][0]["status"], "completed")
        new_step = replanned["steps"][1]
        self.assertEqual(new_step["step_id"], 3)
        self.assertEqual(new_step["title"], "مسار بديل")
        self.assertEqual(new_step["depends_on"], [1])
        self.assertEqual(new_step["status"], "in_progress")
        self.assertTrue(replanned["replans"][-1]["generated_steps"])
        self.assertEqual(replanned["replans"][-1]["new_steps"], [3])

        completed = self.planner.update_step(3, "completed")
        self.assertEqual(completed["status"], "completed")

    def test_observe_action_detects_repeated_failure_and_auto_replans(self):
        self.planner.create_plan("g", ["جمع", "تنفيذ"])
        self.planner.update_step(1, "completed")  # step 2 in_progress, attempts=1

        first = self.planner.observe_action("calc:1", False, tool="calculator", error="err")
        self.assertFalse(first["needs_recovery"])
        self.assertIsNone(first["directive"])

        second = self.planner.observe_action("calc:1", False, tool="calculator", error="err")
        self.assertTrue(second["needs_recovery"])
        self.assertTrue(second["auto_replanned"])
        self.assertIn("[Dynamic Re-Planner]", second["directive"])

        plan = self.planner.get_plan()
        self.assertEqual(plan["revision"], 2)
        self.assertEqual(plan["steps"][1]["status"], "in_progress")
        self.assertEqual(plan["steps"][1]["attempts"], 2)

        # Success resets consecutive failure counting.
        ok = self.planner.observe_action("calc:2", True, tool="calculator")
        self.assertFalse(ok["needs_recovery"])
        self.assertIsNone(ok["directive"])

    def test_observe_action_without_plan_returns_directive_only(self):
        first = self.planner.observe_action("sig", False, tool="run_linux_command", error="boom")
        self.assertIsNone(first["directive"])
        second = self.planner.observe_action("sig", False, tool="run_linux_command", error="boom")
        self.assertIn("[Dynamic Re-Planner]", second["directive"])
        self.assertFalse(second["auto_replanned"])

    def test_budget_enforcement_and_metrics(self):
        self.planner.create_plan(
            "g",
            ["أ", "ب"],
            budget_seconds=2.0,
            max_tool_calls=3,
            max_cost_usd=0.5,
        )
        budget = self.planner.begin_task_budget()
        self.assertEqual(budget["budget"]["max_tool_calls"], 3)

        self.planner.tick_budget(elapsed_seconds=1.0, tool_calls=2, cost_usd=0.2)
        state1 = self.planner.check_budget()
        self.assertFalse(state1["exceeded"])
        self.assertFalse(self.planner.get_plan()["budget_exceeded"])

        self.planner.tick_budget(elapsed_seconds=1.5, tool_calls=2, cost_usd=0.4)
        state2 = self.planner.check_budget()
        self.assertTrue(state2["exceeded"])
        self.assertEqual(len(state2["reasons"]), 3)
        self.assertTrue(self.planner.get_plan()["budget_exceeded"])
        metrics = self.planner.get_plan()["metrics"]
        self.assertEqual(metrics["tool_calls"], 4)
        self.assertAlmostEqual(metrics["elapsed_seconds"], 2.5)
        self.assertAlmostEqual(metrics["cost_usd"], 0.6)

        updated = self.planner.configure_budget(max_tool_calls=10, max_cost_usd=1.5)
        self.assertEqual(updated["max_tool_calls"], 10)
        self.assertEqual(self.planner.get_plan()["budget"]["max_tool_calls"], 10)

        # Budget tracking without a plan still works per turn.
        plain = TaskPlanner(self.root / "plain")
        plain.begin_task_budget(max_seconds=1.0, max_tool_calls=1, max_cost_usd=0.01)
        plain.tick_budget(elapsed_seconds=1.2, tool_calls=2, cost_usd=0.02)
        plain_state = plain.check_budget()
        self.assertTrue(plain_state["exceeded"])
        self.assertEqual(len(plain_state["reasons"]), 3)


class PlannerAgentIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.ws = self.root / "workspace"
        self.data = self.root / "data"
        self.ws.mkdir()
        self.data.mkdir()
        self.agents = []

    def tearDown(self):
        for agent in self.agents:
            try:
                agent.shutdown()
            except Exception:
                pass
        self.temp_dir.cleanup()

    def _agent(self, handler) -> GeneralAIAgent:
        cfg = AgentConfig(
            provider="mock",
            model="mock",
            workspace_dir=self.ws,
            data_dir=self.data,
            enable_reflection=False,
            max_iterations=8,
        )
        agent = GeneralAIAgent(config=cfg, llm=MockLLMProvider(handler))
        self.agents.append(agent)
        return agent

    def test_planner_tools_expose_dependencies_budget_replan_and_view(self):
        agent = self._agent(lambda *_: LLMResponse(content="ok"))
        created = json.loads(agent.tools.execute("plan_create", {
            "goal": "مهمة متعددة الخطوات",
            "steps_json": json.dumps([
                {"title": "الخطوة الأولى"},
                {"title": "الخطوة الثانية", "depends_on": [1]},
            ], ensure_ascii=False),
            "max_tool_calls": 5,
            "budget_seconds": 30,
        }))
        self.assertEqual(created["budget"]["max_tool_calls"], 5)
        self.assertEqual(created["budget"]["max_seconds"], 30.0)

        summary = json.loads(agent.tools.execute("plan_view", {}))
        self.assertEqual(summary["goal"], "مهمة متعددة الخطوات")
        self.assertEqual(summary["progress"]["total"], 2)
        self.assertEqual(summary["current_step"]["title"], "الخطوة الأولى")

        blocked = json.loads(agent.tools.execute("plan_update_step", {
            "step_id": 2, "status": "completed",
        }))
        self.assertIn("unmet dependencies", blocked.get("error", ""))

        step1 = json.loads(agent.tools.execute("plan_update_step", {
            "step_id": 1, "status": "completed", "notes": "تم",
        }))
        self.assertEqual(step1["steps"][1]["status"], "in_progress")

        replanned = json.loads(agent.tools.execute("plan_replan", {
            "reason": "تغيير الأسلوب",
        }))
        self.assertEqual(replanned["revision"], 2)
        self.assertEqual(replanned["steps"][0]["status"], "completed")
        self.assertEqual(replanned["steps"][1]["status"], "in_progress")

        budget = json.loads(agent.tools.execute("plan_set_budget", {
            "max_cost_usd": 2.5, "max_tool_calls": 9,
        }))
        self.assertEqual(budget["budget"]["max_cost_usd"], 2.5)
        self.assertEqual(budget["budget"]["max_tool_calls"], 9)

    def test_resume_task_restores_checkpoint_plan_and_continues_remaining_step(self):
        agent1 = self._agent(lambda *_: LLMResponse(content="ok"))
        agent1.tools.execute("plan_create", {
            "goal": "إعداد التقرير النهائي",
            "steps_json": json.dumps(["جمع البيانات", "كتابة التقرير"], ensure_ascii=False),
        })
        agent1.tools.execute("plan_update_step", {"step_id": 1, "status": "completed"})
        checkpoint = agent1.save_checkpoint(name="latest")
        self.assertTrue(checkpoint.is_file())
        agent1.shutdown()

        seen = {"system_prompt": "", "calls": 0}

        def handler(messages, system_prompt, tools):
            seen["system_prompt"] = system_prompt
            seen["calls"] += 1
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأستكمل المهمة من حيث توقفت.")
            last = messages[-1]
            if last.role == "user" and "[session_title]" in (last.content or ""):
                return LLMResponse(content="استكمال التقرير")
            tool_names = [m.name for m in messages if m.role == "tool"]
            if "plan_update_step" not in tool_names:
                return LLMResponse(tool_calls=[ToolCall(
                    id="resume-1", name="plan_update_step",
                    arguments={"step_id": 2, "status": "completed", "notes": "اكتملت كتابة التقرير"},
                )])
            return LLMResponse(content="تم استكمال المهمة من النقطة المحفوظة.")

        agent2 = self._agent(handler)
        out = agent2.resume_task()
        self.assertIn("تم استكمال المهمة", out)
        self.assertIn("<active_plan>", seen["system_prompt"])
        self.assertIn("كتابة التقرير", seen["system_prompt"])
        plan = agent2.planner.get_plan()
        self.assertEqual(plan["status"], "completed")
        self.assertEqual([s["status"] for s in plan["steps"]], ["completed", "completed"])
        self.assertEqual(plan["steps"][1]["notes"], "اكتملت كتابة التقرير")

    def test_budget_exhaustion_stops_agent_loop_and_is_reported(self):
        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأنفذ المهمة ضمن الميزانية المحددة.")
            last = messages[-1]
            if last.role == "user" and "[session_title]" in (last.content or ""):
                return LLMResponse(content="مهمة بميزانية")
            if last.role == "user" and "استنفاد ميزانية" in (last.content or ""):
                return LLMResponse(content="تم إيقاف التنفيذ بسبب استنفاد ميزانية المهمة.")
            tool_names = [m.name for m in messages if m.role == "tool"]
            if "plan_create" not in tool_names:
                return LLMResponse(tool_calls=[ToolCall(
                    id="budget-1", name="plan_create",
                    arguments={
                        "goal": "اختبار ميزانية",
                        "steps_json": json.dumps(["خطوة أولى", "خطوة ثانية"], ensure_ascii=False),
                        "max_tool_calls": 1,
                    },
                )])
            calc_count = tool_names.count("calculator")
            if calc_count < 2:
                return LLMResponse(tool_calls=[ToolCall(
                    id=f"budget-calc-{calc_count}", name="calculator",
                    arguments={"expression": "1+1" if calc_count == 0 else "2+2"},
                )])
            return LLMResponse(content="كان يجب ألا يصل التنفيذ إلى هنا.")

        agent = self._agent(handler)
        out = agent.run("خطط ونفذ مهمة بميزانية محدودة")
        self.assertIn("استنفاد ميزانية", out)
        plan = agent.planner.get_plan()
        self.assertTrue(plan["budget_exceeded"])
        self.assertEqual(plan["budget"]["max_tool_calls"], 1)
        self.assertEqual(plan["metrics"]["tool_calls"], 2)
        events = agent.event_bus.get_events()
        self.assertIn("task_budget_exceeded", [e["event_type"] for e in events])
        tool_msgs = [m for m in agent.conversation.get_messages() if m.role == "tool"]
        self.assertEqual([m.name for m in tool_msgs].count("calculator"), 1)

    def test_plan_gate_nudges_once_and_requires_step_update(self):
        agent = self._agent(lambda *_: LLMResponse(content="ok"))
        agent.tools.execute("plan_create", {
            "goal": "مهمة معلقة",
            "steps_json": json.dumps(["إنجاز المهمة"], ensure_ascii=False),
        })

        seen = {"system_prompt": "", "gate_nudges": 0, "plan_created_calls": 0}

        def handler(messages, system_prompt, tools):
            seen["system_prompt"] = system_prompt
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأنجز المهمة المعلقة.")
            last = messages[-1]
            if last.role == "user" and "[session_title]" in (last.content or ""):
                return LLMResponse(content="إنجاز المهمة")
            tool_names = [m.name for m in messages if m.role == "tool"]
            if last.role == "user" and "[Plan Gate]" in (last.content or ""):
                seen["gate_nudges"] += 1
                if "plan_update_step" not in tool_names:
                    return LLMResponse(tool_calls=[ToolCall(
                        id="gate-1", name="plan_update_step",
                        arguments={"step_id": 1, "status": "completed", "notes": "أنجزت"},
                    )])
            if "plan_update_step" in tool_names:
                return LLMResponse(content="تم إنجاز المهمة وتحديث الخطة.")
            seen["plan_created_calls"] += 1
            return LLMResponse(content="سأبدأ التنفيذ لاحقاً.")

        # Replace the placeholder LLM handler with the scripted one.
        agent.llm = MockLLMProvider(handler)
        out = agent.run("نفذ الخطة")
        self.assertIn("تم إنجاز المهمة", out)
        self.assertEqual(seen["gate_nudges"], 1)
        self.assertIn("<active_plan>", seen["system_prompt"])
        self.assertNotIn("سأبدأ التنفيذ لاحقاً", out)
        plan = agent.planner.get_plan()
        self.assertEqual(plan["status"], "completed")
        self.assertEqual(plan["steps"][0]["status"], "completed")
        events = agent.event_bus.get_events()
        self.assertIn("plan_gate_nudge", [e["event_type"] for e in events])


if __name__ == "__main__":
    unittest.main()
