"""Tests for observability (telemetry, lessons, audit), dataset export, and safe self-improvement with rollback."""

import json
import tempfile
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import LLMResponse, MockLLMProvider, ToolCall
from agent.memory import Message
from agent.rl_export import TrajectoryStore
from agent.self_improve import SelfImprover


class TrajectoryAndDatasetTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = TrajectoryStore(self.root)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_trajectory_capture_quality_filtering_and_dataset_exports(self):
        good_messages = [
            Message(role="user", content="Fix the add() bug in calculator.py"),
            Message(role="assistant", content="I fixed add() to return the sum and verified the unit test passes successfully."),
        ]
        meta = {"turn_id": "t1", "cost_usd": 0.012, "tool_calls": 3, "model": "test"}
        # Same successful run twice -> duplicates must be filtered on export.
        self.store.record_run("Fix the add() bug in calculator.py", good_messages[-1].content, good_messages, [], metadata=meta)
        self.store.record_run("Fix the add() bug in calculator.py", good_messages[-1].content, good_messages, [], metadata=meta)
        # Another successful run without metadata and short answer.
        short_messages = [Message(role="user", content="قل مرحبا"), Message(role="assistant", content="مرحبا")]
        self.store.record_run("قل مرحبا", "مرحبا", short_messages, [])
        # Failed run with DPO reflection pair.
        failed_messages = [Message(role="user", content="Fix calculator tests"), Message(role="assistant", content="Done")]
        self.store.record_run(
            "Fix calculator tests", "Done", failed_messages,
            [{"source": "auto_critic", "assessment": "revise", "rejected_response": "wrong draft", "thought": "tests failed"}],
            had_errors=True, metadata={"cost_usd": 0.02}, failure_reason="tests_failed",
        )
        stats = self.store.dataset_stats()
        self.assertEqual(stats["sft_records"], 3)
        self.assertEqual(stats["sft_unique"], 2)
        self.assertEqual(stats["sft_with_metadata"], 2)
        self.assertEqual(stats["failure_records"], 1)
        self.assertEqual(stats["dpo_records"], 1)

        sft_out = self.root / "exports" / "sft.jsonl"
        res = self.store.export_dataset(sft_out, format="sft")
        self.assertEqual(res["records"], 2)
        self.assertEqual(res["filtered"], 1)
        rows = [json.loads(line) for line in sft_out.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["messages"][0]["role"] == "user" and r["messages"][-1]["role"] == "assistant" for r in rows))
        self.assertTrue(any((r.get("metadata") or {}).get("turn_id") == "t1" for r in rows))

        eval_out = self.root / "exports" / "eval.jsonl"
        ev = self.store.export_dataset(eval_out, format="eval")
        self.assertEqual(ev["records"], 2)
        eval_rows = [json.loads(line) for line in eval_out.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(all({"id", "prompt", "expected"} <= set(r) for r in eval_rows))

        curated_out = self.root / "exports" / "curated.jsonl"
        cur = self.store.export_dataset(curated_out, format="curated")
        self.assertEqual(cur["records"], 1)
        curated = json.loads(curated_out.read_text(encoding="utf-8").strip())
        self.assertEqual(curated["metadata"]["turn_id"], "t1")

        fail_out = self.root / "exports" / "failures.jsonl"
        fr = self.store.export_dataset(fail_out, format="failures")
        self.assertEqual(fr["records"], 1)
        fail_row = json.loads(fail_out.read_text(encoding="utf-8").strip())
        self.assertEqual(fail_row["failure_reason"], "tests_failed")

        dpo_out = self.root / "exports" / "dpo.jsonl"
        dr = self.store.export_dataset(dpo_out, format="dpo")
        self.assertEqual(dr["records"], 1)
        dpo_row = json.loads(dpo_out.read_text(encoding="utf-8").strip())
        self.assertEqual(dpo_row["rejected"], "wrong draft")
        self.assertEqual(dpo_row["rejected_critique"], "tests failed")
        self.assertEqual(dpo_row["chosen"], "Done")

        lessons = self.store.retrieve_similar_lessons("Fix calculator tests", limit=5)
        self.assertTrue(lessons)
        self.assertTrue(any(l.get("source") == "failure" for l in lessons))
        self.assertTrue(any("tests_failed" in l.get("solution_hint", "") for l in lessons))


class TelemetryObservabilityIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_agent_records_failures_extracts_lessons_and_exports_observability(self):
        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأفحص الملف المطلوب.")
            last = (messages[-1].content if messages else "") or ""
            if "[session_title]" in last:
                return LLMResponse(content="إصلاح ملف مفقود")
            user_texts = [m.content or "" for m in messages if m.role == "user"]
            if any("موجود" in t for t in user_texts):
                return LLMResponse(content="تمت المهمة البسيطة بنجاح.")
            tool_msgs = [m for m in messages if m.role == "tool"]
            if not tool_msgs:
                return LLMResponse(tool_calls=[ToolCall(
                    id="read-missing", name="read_workspace_file", arguments={"path": "missing.py"},
                )])
            return LLMResponse(content="تعذر العثور على الملف المطلوب.")

        agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock", model="mock", workspace_dir=self.workspace,
                data_dir=self.data_dir, enable_reflection=False, max_iterations=4,
            ),
            llm=MockLLMProvider(handler),
        )
        try:
            response = agent.run("أصلح الخطأ البرمجي في ملف missing.py")
            self.assertIn("تعذر", response)
            summary = agent.telemetry.summary()
            self.assertGreaterEqual(summary["tool_errors"], 1)
            self.assertGreaterEqual(summary["turns_recorded"], 1)
            self.assertEqual(summary["tools_breakdown"].get("read_workspace_file"), 1)
            dashboard = agent.telemetry.failure_dashboard()
            self.assertTrue(dashboard["failing_tools"])
            self.assertEqual(dashboard["failing_tools"][0]["tool"], "read_workspace_file")
            self.assertTrue(any(s["kind"] == "tool" and not s["ok"] for s in agent.telemetry.steps))
            self.assertTrue(any(t["tool_errors"] >= 1 for t in agent.telemetry.turn_history))

            # Lessons extracted from failures are persisted in long-term memory.
            lessons = agent.long_term_memory.search("", category="lesson", limit=10)
            self.assertTrue(lessons, "expected telemetry lesson in long-term memory")
            self.assertTrue(any("read_workspace_file" in l["content"] or "لم يتم العثور" in l["content"] or "missing" in l["content"] for l in lessons))
            self.assertEqual(lessons[0]["source"], "auto_telemetry")
            self.assertIn("lesson:tool:read_workspace_file", agent.telemetry.lessons_emitted)
            events = [e["event_type"] for e in agent.event_bus.get_events()]
            self.assertIn("lessons_extracted", events)

            # Failure trajectory captured; successful turn is captured separately as SFT.
            self.assertGreaterEqual(agent.trajectory_store.dataset_stats()["failure_records"], 1)
            agent.run("اكتب تقريراً موجزاً عن حالة المشروع الموجود")
            stats = agent.trajectory_store.dataset_stats()
            self.assertGreaterEqual(stats["sft_records"], 1)

            # Observability/audit tools.
            report = json.loads(agent.tools.execute("observability_report", {"limit": 5}))
            self.assertIn("failure_dashboard", report)
            self.assertTrue(report["recent_turns"])
            fl = json.loads(agent.tools.execute("failure_lessons", {"limit": 3}))
            self.assertTrue(fl["lessons"])
            audit = json.loads(agent.tools.execute("audit_log_verify", {"limit": 20}))
            self.assertTrue(audit["ok"], audit)
            self.assertGreaterEqual(audit["entries"], 1)
            self.assertTrue(any(e.get("tool") == "read_workspace_file" for e in audit["entries_sample"]))
            exported = json.loads(agent.tools.execute("export_training_data", {
                "filename": "exports/eval.jsonl", "format": "eval",
            }))
            self.assertEqual(exported["status"], "exported")
            self.assertTrue((self.workspace / "exports" / "eval.jsonl").is_file())
        finally:
            agent.shutdown()


class SelfImproverTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.project = self.root / "project"
        self.data_dir = self.root / "data"
        (self.project / "tests").mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        self.source = self.project / "calc.py"
        self.original = "def add(a, b):\n    return a + b\n"
        self.source.write_text(self.original, encoding="utf-8")
        (self.project / "tests" / "test_calc.py").write_text(
            "import unittest\nfrom calc import add\n\n"
            "class CalcTests(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf-8",
        )
        self.eval_calls = []
        self.eval_responses = []

        def eval_runner(path):
            self.eval_calls.append(str(path))
            if self.eval_responses:
                response = self.eval_responses.pop(0)
                return response(path) if callable(response) else response
            return {"ok": True, "accuracy_pct": 100.0, "regressed": False}

        self.eval_runner = eval_runner
        self.improver = SelfImprover(self.project, self.data_dir, eval_runner=self.eval_runner)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_rejects_patch_that_breaks_unit_tests_without_changing_file(self):
        broken = "def add(a, b):\n    return a - b\n"
        result = self.improver.propose_and_test_patch(
            "calc.py", broken, reason="wrong fix", test_command="python3 -m unittest discover -s tests -v"
        )
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["stage"], "tests")
        self.assertFalse(result["tests_passed"])
        self.assertIn("فشل الاختبارات", result["error"])
        self.assertFalse(result["rolled_back"])
        self.assertTrue(result["previous_version_intact"])
        self.assertEqual(self.source.read_text(encoding="utf-8"), self.original)
        self.assertEqual(self.eval_calls, [])  # eval not wasted after test failure
        self.assertTrue(Path(result["report_path"]).is_file())
        report = json.loads(Path(result["report_path"]).read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "rejected")
        self.assertEqual(self.improver.history(), [])

    def test_rejects_eval_regression_in_sandbox_before_apply(self):
        self.eval_responses = [{"ok": False, "regressed": True, "accuracy_pct": 55.0}]
        candidate = "def add(a, b):\n    return a + b\n# tweak\n"
        result = self.improver.propose_and_test_patch("calc.py", candidate, reason="regressing patch")
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["stage"], "eval_regression")
        self.assertTrue(result["eval"]["regressed"])
        self.assertFalse(result["eval"]["ok"])
        self.assertIn("انحدار", result["error"])
        self.assertTrue(result["previous_version_intact"])
        self.assertEqual(self.source.read_text(encoding="utf-8"), self.original)
        self.assertEqual(len(self.eval_calls), 1)  # only sandbox eval ran
        self.assertTrue(Path(result["report_path"]).is_file())
        self.assertEqual(self.improver.history(), [])

    def test_post_apply_regression_rolls_back_previous_version_automatically(self):
        # First call (staging) passes; second call (post-apply) regresses.
        self.eval_responses = [
            {"ok": True, "accuracy_pct": 100.0, "regressed": False},
            {"ok": False, "regressed": True, "accuracy_pct": 82.0, "passed": 5, "total": 7},
        ]
        candidate = "def add(a, b):\n    return a + b\n# improved comment\n"
        result = self.improver.propose_and_test_patch("calc.py", candidate, reason="risky improvement")
        self.assertEqual(result["status"], "rolled_back")
        self.assertTrue(result["rolled_back"])
        self.assertTrue(result["restored"])
        self.assertTrue(result["previous_version_intact"])
        self.assertEqual(result["stage"], "post_apply_eval")
        self.assertIn("post-apply", result["error"])
        self.assertTrue(result["post_apply_eval"]["regressed"])
        self.assertEqual(self.source.read_text(encoding="utf-8"), self.original)
        self.assertEqual(len(self.eval_calls), 2)
        self.assertEqual(self.improver.history(), [])
        self.assertFalse(list(self.data_dir.glob("self_improve_backups/*.bak")))

    def test_successful_patch_applies_verified_and_can_be_rolled_back(self):
        candidate = "def add(a, b):\n    return a + b\n# verified patch\n"
        result = self.improver.propose_and_test_patch("calc.py", candidate, reason="safe clarity patch")
        self.assertEqual(result["status"], "applied", result)
        self.assertTrue(result["tests_passed"])
        self.assertTrue(result["eval"]["ok"])
        self.assertTrue(result["post_apply_eval"]["ok"])
        self.assertTrue(result["backup"])
        self.assertFalse(result["rolled_back"])
        self.assertEqual(self.source.read_text(encoding="utf-8"), candidate)
        self.assertEqual(len(self.eval_calls), 2)
        self.assertEqual(len(self.improver.history()), 1)
        status = self.improver.status()
        self.assertEqual(status["applied_patches"], 1)
        self.assertTrue(status["eval_available"])
        self.assertTrue(Path(result["report_path"]).is_file())

        rb = self.improver.rollback_last()
        self.assertEqual(rb["status"], "rolled_back")
        self.assertTrue(rb["restored"])
        self.assertEqual(self.source.read_text(encoding="utf-8"), self.original)
        self.assertEqual(self.improver.history(), [])

    def test_protected_paths_and_unverifiable_patches_are_rejected(self):
        (self.project / ".env").write_text("SECRET=1\n", encoding="utf-8")
        for target in (".env", "../outside.py", "data/x.py", "server/eval_baselines/default.json"):
            res = self.improver.propose_and_test_patch(target, "x = 1\n")
            self.assertEqual(res["status"], "rejected", target)
            self.assertEqual(res["stage"], "policy", target)
            self.assertTrue(res["previous_version_intact"])
        self.assertEqual((self.project / ".env").read_text(encoding="utf-8"), "SECRET=1\n")
        self.assertEqual(self.eval_calls, [])

        plain_project = self.root / "plain"
        plain_project.mkdir()
        (plain_project / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
        improver = SelfImprover(plain_project, self.root / "plain_data")
        rejected = improver.propose_and_test_patch("app.py", "VALUE = 2\n")
        self.assertEqual(rejected["status"], "rejected")
        self.assertEqual(rejected["stage"], "verification_unavailable")
        self.assertEqual((plain_project / "app.py").read_text(encoding="utf-8"), "VALUE = 1\n")

    def test_eval_runner_exception_is_a_rejected_regression(self):
        def boom(path):
            raise RuntimeError("eval crashed")

        self.eval_responses = [boom]
        res = self.improver.propose_and_test_patch("calc.py", "def add(a, b):\n    return a + b\n# x\n")
        self.assertEqual(res["status"], "rejected")
        self.assertEqual(res["stage"], "eval_regression")
        self.assertFalse(res["eval"]["ok"])
        self.assertIn("eval crashed", res["eval"].get("error", ""))
        self.assertEqual(self.source.read_text(encoding="utf-8"), self.original)


if __name__ == "__main__":
    unittest.main()
