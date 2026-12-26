import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from agent.eval_harness import (
    AgentEvalHarness,
    EvalTask,
    compare_to_baseline,
    load_baseline,
    load_history,
    main,
    render_html_report,
    save_baseline,
)


class _FakeTelemetry:
    def __init__(self):
        self.llm_calls = 0
        self.tool_calls = 0
        self.tool_errors = 0
        self.actual_input_tokens = 0
        self.actual_output_tokens = 0
        self.estimated_cost_usd = 0.0
        self.tools_breakdown = {}

    def record(self, tool, *, cost=0.0, errors=0, tokens=(0, 0)):
        self.llm_calls += 1
        self.tool_calls += 1
        self.tool_errors += errors
        self.tools_breakdown[tool] = self.tools_breakdown.get(tool, 0) + 1
        self.estimated_cost_usd += cost
        self.actual_input_tokens += tokens[0]
        self.actual_output_tokens += tokens[1]


class _FakeAgent:
    def __init__(self):
        self.telemetry = _FakeTelemetry()


class EvalHarnessUnitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_pass_fail_scoring_thresholds_and_telemetry(self):
        agent = _FakeAgent()

        def good():
            agent.telemetry.record("search", cost=0.01, tokens=(10, 5))
            return {"passed": True, "score": 0.8, "details": "mostly ok"}

        def bad():
            agent.telemetry.record("search", cost=0.01, errors=1)
            return False

        def raises():
            raise RuntimeError("boom")

        def too_many_tools():
            for _ in range(3):
                agent.telemetry.record("calc")
            return True

        report = AgentEvalHarness().run_suite(
            [
                EvalTask("good", good, weight=3.0, category="cat", agent=agent),
                EvalTask("bad", bad, weight=1.0, agent=agent),
                EvalTask("raises", raises, weight=1.0, agent=agent),
                EvalTask(
                    "too_many_tools", too_many_tools, weight=1.0, agent=agent,
                    max_tool_calls=1,
                ),
            ],
            suite_name="unit",
            save=False,
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["passed"], 1)
        self.assertEqual(report["total"], 4)
        # Weighted score: (0.8*3 + 0 + 0 + 0) / 6 = 2.4/6 (threshold failure zeroes nothing; score kept)
        self.assertAlmostEqual(report["accuracy_pct"], 40.0)
        self.assertEqual(report["pass_rate_pct"], 25.0)
        self.assertEqual(report["total_tool_calls"], 5)
        self.assertEqual(report["total_tool_errors"], 1)
        self.assertEqual(report["tools_breakdown"], {"calc": 3, "search": 2})
        by_name = {r["name"]: r for r in report["results"]}
        self.assertEqual(by_name["good"]["tools_used"], {"search": 1})
        self.assertAlmostEqual(by_name["good"]["cost_usd"], 0.01)
        self.assertEqual(by_name["good"]["input_tokens"], 10)
        self.assertEqual(by_name["good"]["output_tokens"], 5)
        self.assertIn("RuntimeError: boom", by_name["raises"]["error"])
        self.assertEqual(by_name["raises"]["score"], 0.0)
        self.assertFalse(by_name["too_many_tools"]["passed"])
        self.assertEqual(len(by_name["too_many_tools"]["threshold_failures"]), 1)
        self.assertIn("tool_calls 3 > 1", by_name["too_many_tools"]["threshold_failures"][0])

    def test_threshold_failure_marks_report_not_ok(self):
        report = AgentEvalHarness().run_suite(
            [EvalTask("slow", lambda: time.sleep(0.02) or True, max_latency_ms=1.0)],
            save=False,
        )
        self.assertFalse(report["ok"])
        self.assertFalse(report["results"][0]["passed"])
        self.assertTrue(report["results"][0]["threshold_failures"])

    def test_cost_threshold_failure(self):
        agent = _FakeAgent()

        def costly():
            agent.telemetry.record("search", cost=0.5)
            return True

        report = AgentEvalHarness().run_suite(
            [EvalTask("costly", costly, max_cost_usd=0.1, agent=agent)],
            save=False,
        )
        self.assertFalse(report["ok"])
        self.assertIn("cost_usd", report["results"][0]["threshold_failures"][0])

    def test_duplicate_task_names_rejected(self):
        with self.assertRaises(ValueError):
            AgentEvalHarness().run_suite(
                [EvalTask("dup", lambda: True), EvalTask("dup", lambda: True)],
                save=False,
            )

    def test_history_persistence_and_latest_outputs(self):
        out = self.root / "eval"
        report = AgentEvalHarness(results_dir=out).run_suite(
            [EvalTask("ok", lambda: True), EvalTask("no", lambda: False)],
            suite_name="persist",
        )
        run_json = out / "runs" / f"{report['run_id']}.json"
        run_html = out / "runs" / f"{report['run_id']}.html"
        self.assertTrue(run_json.is_file())
        self.assertTrue(run_html.is_file())
        self.assertTrue((out / "latest.json").is_file())
        self.assertTrue((out / "latest.html").is_file())
        loaded = json.loads((out / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual(loaded["run_id"], report["run_id"])
        history = load_history(out)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["run_id"], report["run_id"])
        self.assertEqual(history[0]["passed"], 1)
        self.assertEqual(history[0]["total"], 2)
        self.assertFalse(history[0]["ok"])

        AgentEvalHarness(results_dir=out).run_suite(
            [EvalTask("ok", lambda: True)], suite_name="persist", save=True,
        )
        history2 = load_history(out)
        self.assertEqual(len(history2), 2)
        self.assertTrue(history2[-1]["ok"])
        self.assertEqual(len(list((out / "runs").glob("*.json"))), 2)

    def test_baseline_save_load_and_regression_detection(self):
        base_path = self.root / "baselines" / "default.json"
        base_report = AgentEvalHarness().run_suite(
            [EvalTask("t1", lambda: True), EvalTask("t2", lambda: True, weight=2.0)],
            suite_name="base",
            save=False,
        )
        saved_path = save_baseline(base_report, base_path)
        self.assertEqual(saved_path, base_path)
        baseline = load_baseline(base_path)
        self.assertEqual(baseline["schema"], "ethos_eval_baseline_v1")
        self.assertEqual(baseline["accuracy_pct"], 100.0)
        self.assertEqual(len(baseline["results"]), 2)

        # Identical run: no regressions, ok stays True.
        same = AgentEvalHarness(baseline_path=base_path).run_suite(
            [EvalTask("t1", lambda: True), EvalTask("t2", lambda: True, weight=2.0)],
            suite_name="base",
            save=False,
        )
        self.assertTrue(same["ok"])
        self.assertFalse(same["regressed"])
        self.assertFalse(same["regression_failed"])
        self.assertEqual(same["baseline_comparison"]["accuracy_delta_pct"], 0.0)

        # Task regression: t1 drops in score and pass flag, t2 fails.
        regressed = AgentEvalHarness(baseline_path=base_path).run_suite(
            [
                EvalTask("t1", lambda: {"passed": False, "score": 0.5}),
                EvalTask("t2", lambda: False, weight=2.0),
            ],
            suite_name="base",
            save=False,
        )
        self.assertFalse(regressed["ok"])
        self.assertTrue(regressed["regressed"])
        self.assertTrue(regressed["regression_failed"])
        comparison = regressed["baseline_comparison"]
        self.assertTrue(comparison["regressed"])
        task_names = {r["task"] for r in comparison["regressions"] if r["type"] == "task"}
        self.assertEqual(task_names, {"t1", "t2"})
        self.assertIn("accuracy", {r["type"] for r in comparison["regressions"]})

        # Accuracy drop under tolerance is allowed.
        tolerant = AgentEvalHarness(
            baseline_path=base_path,
            accuracy_tolerance_pct=50.0,
            fail_on_regression=True,
        ).run_suite(
            [
                EvalTask("t1", lambda: {"passed": True, "score": 0.6}),
                EvalTask("t2", lambda: True, weight=2.0),
            ],
            suite_name="base",
            save=False,
        )
        # Within the accuracy tolerance: not classified as a regression.
        self.assertFalse(tolerant["regressed"])
        self.assertFalse(tolerant["baseline_comparison"]["regressed"])

    def test_accuracy_and_performance_regressions(self):
        baseline = {
            "accuracy_pct": 90.0,
            "avg_latency_ms": 100.0,
            "total_cost_usd": 0.5,
            "results": [
                {"name": "t1", "passed": True, "score": 1.0},
                {"name": "t2", "passed": False, "score": 0.8},
            ],
        }
        current = {
            "accuracy_pct": 85.0,
            "avg_latency_ms": 400.0,
            "total_cost_usd": 2.0,
            "results": [
                {"name": "t1", "passed": True, "score": 1.0},
                {"name": "t2", "passed": False, "score": 0.7},
                {"name": "new_task", "passed": True, "score": 1.0},
            ],
        }
        comparison = compare_to_baseline(
            current,
            baseline,
            accuracy_tolerance_pct=0.0,
            latency_tolerance_pct=50.0,
            cost_tolerance_pct=10.0,
        )
        self.assertTrue(comparison["regressed"])
        reg_types = {r["type"] for r in comparison["regressions"]}
        perf_types = {r["type"] for r in comparison["performance_regressions"]}
        self.assertEqual(reg_types, {"task", "accuracy"})
        self.assertEqual(perf_types, {"latency", "cost"})
        self.assertEqual(comparison["added_tasks"], ["new_task"])
        self.assertEqual(comparison["missing_tasks"], [])

        # Within tolerance: not regressed.
        comparison2 = compare_to_baseline(
            current,
            baseline,
            accuracy_tolerance_pct=10.0,
            latency_tolerance_pct=500.0,
            cost_tolerance_pct=500.0,
        )
        # t2 score drop (0.1) is within the 10% tolerance and perf is within limits.
        self.assertFalse(comparison2["regressed"])
        self.assertEqual(comparison2["performance_regressions"], [])

    def test_html_report_is_rtl_standalone_and_escaped(self):
        report = AgentEvalHarness().run_suite(
            [
                EvalTask("safe", lambda: {"passed": True, "details": "<b>x</b>"}),
                EvalTask("fails", lambda: False),
            ],
            suite_name="html",
            save=False,
        )
        baseline = {
            "accuracy_pct": 100.0,
            "results": [
                {"name": "safe", "passed": True, "score": 1.0},
                {"name": "fails", "passed": True, "score": 1.0},
            ],
        }
        report["baseline_comparison"] = compare_to_baseline(report, baseline)
        report["regressed"] = True
        html = render_html_report(report)
        self.assertIn('dir="rtl"', html)
        self.assertIn('lang="ar"', html)
        self.assertIn("تقرير تقييم", html)
        self.assertIn("safe", html)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", html)
        self.assertNotIn("<b>x</b>", html)
        self.assertIn("مقارنة بـ Baseline", html)
        self.assertIn("fails", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    def test_html_report_without_tasks_and_cli_unknown_suite(self):
        report = AgentEvalHarness().run_suite([], save=False)
        self.assertTrue(report["ok"])
        html = render_html_report(report)
        self.assertIn("لا توجد مهام", html)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["--suite", "does-not-exist", "--no-save"])
        self.assertEqual(code, 2)
        self.assertIn("Unknown eval suite", buf.getvalue())

    def test_cli_update_baseline_then_detect_regression(self):
        out = self.root / "cli_eval"
        baseline = self.root / "baseline.json"
        report_json = self.root / "out" / "report.json"
        report_html = self.root / "out" / "report.html"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main([
                "--suite", "default",
                "--output-dir", str(out),
                "--baseline", str(baseline),
                "--update-baseline",
                "--report", str(report_json),
                "--html", str(report_html),
            ])
        self.assertEqual(code, 0, buf.getvalue())
        summary = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["passed"], 11)
        self.assertEqual(summary["total"], 11)
        self.assertEqual(summary["accuracy_pct"], 100.0)
        self.assertEqual(summary["total_tool_calls"], 27)
        self.assertTrue(baseline.is_file())
        self.assertTrue(report_json.is_file())
        self.assertTrue(report_html.is_file())
        self.assertTrue((out / "latest.json").is_file())
        self.assertTrue((out / "latest.html").is_file())
        self.assertIn('dir="rtl"', report_html.read_text(encoding="utf-8"))
        self.assertEqual(len(load_history(out)), 1)

        # Second run compares against the freshly saved baseline and passes.
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            code2 = main([
                "--suite", "default",
                "--output-dir", str(out),
                "--baseline", str(baseline),
                "--report", str(report_json),
                "--html", str(report_html),
            ])
        self.assertEqual(code2, 0, buf2.getvalue())
        summary2 = json.loads(buf2.getvalue().strip().splitlines()[-1])
        self.assertFalse(summary2["regressed"])
        self.assertEqual(len(load_history(out)), 2)
        report_data = json.loads(report_json.read_text(encoding="utf-8"))
        self.assertEqual(report_data["baseline_comparison"]["accuracy_delta_pct"], 0.0)
        self.assertFalse(report_data["baseline_comparison"]["regressed"])

        # A baseline recording higher accuracy triggers a regression failure (exit 1).
        harder = dict(load_baseline(baseline))
        harder["accuracy_pct"] = 100.5
        harder["results"] = [
            {"name": r["name"], "passed": True, "score": 1.0}
            for r in harder["results"]
        ]
        harder_path = self.root / "harder.json"
        harder_path.write_text(json.dumps(harder, ensure_ascii=False), encoding="utf-8")
        buf3 = io.StringIO()
        with contextlib.redirect_stdout(buf3):
            code3 = main([
                "--suite", "default",
                "--output-dir", str(out),
                "--baseline", str(harder_path),
                "--report", str(report_json),
                "--html", str(report_html),
            ])
        self.assertEqual(code3, 1, buf3.getvalue())
        summary3 = json.loads(buf3.getvalue().strip().splitlines()[-1])
        self.assertFalse(summary3["ok"])
        self.assertTrue(summary3["regressed"])

        # Missing baseline file is a configuration error (exit 2).
        buf4 = io.StringIO()
        with contextlib.redirect_stdout(buf4):
            code4 = main([
                "--suite", "default", "--no-save",
                "--baseline", str(self.root / "missing.json"),
            ])
        self.assertEqual(code4, 2)
        self.assertIn("ملف baseline غير موجود", buf4.getvalue())

        # --no-save without explicit report paths writes nothing to disk.
        quiet_out = self.root / "quiet_eval"
        buf5 = io.StringIO()
        with contextlib.redirect_stdout(buf5):
            code5 = main([
                "--suite", "default", "--no-save",
                "--output-dir", str(quiet_out),
            ])
        self.assertEqual(code5, 0, buf5.getvalue())
        self.assertFalse(quiet_out.exists())
        summary5 = json.loads(buf5.getvalue().strip().splitlines()[-1])
        self.assertEqual(summary5["report_json"], "")
        self.assertEqual(summary5["report_html"], "")

        # Malformed baseline JSON is also a configuration error (exit 2).
        bad_baseline = self.root / "bad_baseline.json"
        bad_baseline.write_text("{not json", encoding="utf-8")
        buf6 = io.StringIO()
        with contextlib.redirect_stdout(buf6):
            code6 = main([
                "--suite", "default", "--no-save",
                "--baseline", str(bad_baseline),
            ])
        self.assertEqual(code6, 2)
        self.assertIn("ملف baseline غير صالح", buf6.getvalue())


if __name__ == "__main__":
    unittest.main()
