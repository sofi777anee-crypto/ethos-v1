"""Tests for concurrent multi-agent orchestration: parallelism, roles, budgets, cancellation, and cross-verification."""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import LLMResponse, MockLLMProvider
from agent.multi_agent import (
    BudgetTracker,
    MultiAgentOrchestrator,
    get_agent_context,
)


class FakeRoleRunner:
    def __init__(
        self,
        *,
        sleep: float = 0.0,
        reviewer_approved: bool = True,
        tester_passed: bool = True,
        fail_roles=(),
        respect_cancel: bool = False,
        coder_fail: bool = False,
    ):
        self.sleep = sleep
        self.reviewer_approved = reviewer_approved
        self.tester_passed = tester_passed
        self.fail_roles = set(fail_roles)
        self.respect_cancel = respect_cancel
        self.coder_fail = coder_fail
        self.calls = []
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def __call__(self, role, prompt):
        ctx = get_agent_context()
        with self.lock:
            self.calls.append((role, prompt, time.perf_counter(), ctx.role if ctx else ""))
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.respect_cancel:
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    rem = ctx.budget.remaining_seconds() if ctx else None
                    if (ctx and ctx.cancel_event.is_set()) or (rem is not None and rem <= 0):
                        raise RuntimeError("cancelled_by_budget_or_peer")
                    if self.sleep and time.monotonic() > deadline - 3.0 + self.sleep:
                        break
                    time.sleep(0.01)
            elif self.sleep:
                time.sleep(self.sleep)
            if role in self.fail_roles:
                raise RuntimeError(f"{role}_boom")
            low = prompt.lower()
            if role == "reviewer":
                return json.dumps({
                    "approved": bool(self.reviewer_approved),
                    "issues": [] if self.reviewer_approved else ["review failed"],
                    "final_report": "ok" if self.reviewer_approved else "not ok",
                })
            if role == "researcher":
                return json.dumps({"findings": "facts", "constraints": ["c1"], "plan": ["step"]})
            if role == "coder":
                if self.coder_fail:
                    return json.dumps({"summary": "failed", "files_modified": [], "status": "failed"})
                return json.dumps({"summary": "implemented", "files_modified": ["out.py"], "status": "ok"})
            if role == "tester":
                return json.dumps({
                    "passed": bool(self.tester_passed), "tests": ["unit"],
                    "issues": [] if self.tester_passed else ["test failed"],
                })
            return json.dumps({"summary": f"ok:{prompt[:30]}"})
        finally:
            with self.lock:
                self.active -= 1


class MultiAgentOrchestratorTests(unittest.TestCase):
    def test_parallel_workers_are_faster_than_sequential_and_cross_verified(self):
        # Generous timing window: a loaded CI runner can add scheduling latency
        # to thread startup. A fully sequential run (3 workers + 3 reviewers)
        # would take 6 * 0.4s = 2.4s, while parallel execution takes ~0.8s.
        runner = FakeRoleRunner(sleep=0.4)
        orch = MultiAgentOrchestrator(runner, max_workers=4)
        tasks = ["task A", "task B", "task C"]
        t0 = time.perf_counter()
        outcome = orch.run_parallel(tasks, role="worker", verify=True, max_workers=3)
        elapsed = time.perf_counter() - t0
        self.assertTrue(outcome["ok"], outcome)
        self.assertTrue(outcome["verified"], outcome)
        self.assertFalse(outcome["cancelled"])
        self.assertEqual(len(outcome["results"]), 3)
        for item in outcome["results"]:
            self.assertTrue(item["ok"])
            self.assertTrue(item["verified"])
            self.assertTrue(item["review"]["approved"])
        self.assertGreaterEqual(runner.max_active, 2)
        self.assertLess(elapsed, 1.4, f"parallel run too slow: {elapsed:.2f}s")
        self.assertGreaterEqual(elapsed, 0.35)
        worker_calls = [c for c in runner.calls if c[0] == "worker"]
        reviewer_calls = [c for c in runner.calls if c[0] == "reviewer"]
        self.assertEqual(len(worker_calls), 3)
        self.assertEqual(len(reviewer_calls), 3)
        # Contextvar role/budget reached every worker.
        self.assertTrue(all(c[3] == "worker" for c in worker_calls))

    def test_aggregate_verification_and_review_rejection(self):
        runner = FakeRoleRunner()
        orch = MultiAgentOrchestrator(runner)
        agg = orch.run_parallel(["a", "b"], role="researcher", verify="aggregate")
        self.assertTrue(agg["ok"], agg)
        self.assertTrue(agg["verified"])
        self.assertEqual(agg["review"].get("mode"), "aggregate")
        self.assertEqual([c for c in runner.calls if c[0] == "reviewer"].__len__(), 1)

        rejecting = FakeRoleRunner(reviewer_approved=False)
        bad = MultiAgentOrchestrator(rejecting).run_parallel(["a"], role="worker", verify=True)
        self.assertFalse(bad["ok"])
        self.assertFalse(bad["verified"])
        self.assertFalse(bad["results"][0]["verified"])
        self.assertFalse(bad["results"][0]["review"]["approved"])

        # A verification tool that fails also rejects the results.
        tool_rejected = MultiAgentOrchestrator(
            FakeRoleRunner(), verifier=lambda ctx: {"passed": False, "reason": "checks failed"}
        ).run_parallel(["a", "b"], role="worker", verify="aggregate")
        self.assertFalse(tool_rejected["ok"])
        self.assertFalse(tool_rejected["verified"])

    def test_pipeline_roles_parallel_reviewer_tester_and_cross_verification(self):
        runner = FakeRoleRunner(sleep=0.0)
        verified_by_tool = []

        def verifier(context):
            verified_by_tool.append(context)
            return {"passed": True, "files_checked": ["out.py"]}

        orch = MultiAgentOrchestrator(runner, verifier=verifier, max_workers=4)
        res = orch.run_pipeline("Build a verified feature")
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["verified"], res)
        self.assertFalse(res["cancelled"])
        self.assertEqual(set(res["roles_executed"]), {"researcher", "coder", "reviewer", "tester"})
        self.assertEqual(res["handoffs"]["researcher"]["findings"], "facts")
        self.assertTrue(res["handoffs"]["reviewer"]["approved"])
        self.assertTrue(res["handoffs"]["tester"]["passed"])
        self.assertTrue(verified_by_tool)
        self.assertIn("budget", res)

        # Reviewer rejection prevents acceptance.
        bad_review = MultiAgentOrchestrator(FakeRoleRunner(reviewer_approved=False), verifier=verifier)
        rej = bad_review.run_pipeline("goal")
        self.assertFalse(rej["ok"])
        self.assertFalse(rej["verified"])
        self.assertEqual(rej.get("error"), "verification_failed")

        # Tester subagent failure prevents acceptance too.
        bad_test = MultiAgentOrchestrator(FakeRoleRunner(tester_passed=False))
        rej2 = bad_test.run_pipeline("goal")
        self.assertFalse(rej2["ok"])
        self.assertFalse(rej2["verified"])

        # A failed coder stage cancels the pipeline before review.
        coder_fail = FakeRoleRunner(coder_fail=True)
        rej3 = MultiAgentOrchestrator(coder_fail).run_pipeline("goal")
        self.assertFalse(rej3["ok"])
        self.assertFalse(rej3["verified"])
        self.assertNotIn("reviewer", rej3["roles_executed"])

    def test_budget_exhaustion_triggers_collective_cancellation_without_leaks(self):
        before_threads = {t.ident for t in threading.enumerate()}
        runner = FakeRoleRunner(sleep=0.4, respect_cancel=True)
        budget = BudgetTracker(max_seconds=0.15)
        orch = MultiAgentOrchestrator(runner, max_workers=4, budget=budget)
        t0 = time.perf_counter()
        outcome = orch.run_parallel(["a", "b", "c", "d"], role="worker", verify=False, max_workers=4)
        elapsed = time.perf_counter() - t0
        self.assertFalse(outcome["ok"])
        self.assertTrue(outcome["cancelled"])
        self.assertTrue(outcome["budget"]["exceeded"])
        self.assertLess(elapsed, 1.2, f"cancellation was not prompt: {elapsed:.2f}s")
        self.assertTrue(all((not r["ok"]) or r.get("cancelled") or r.get("verified") is False for r in outcome["results"]))
        # Worker threads must be done after the call returns.
        time.sleep(0.05)
        after_threads = {t.ident for t in threading.enumerate()}
        self.assertFalse(after_threads - before_threads - {threading.current_thread().ident})

        # Per-agent budget caps a single worker even when the parent budget is larger.
        runner2 = FakeRoleRunner(sleep=0.35, respect_cancel=True)
        parent = BudgetTracker(max_seconds=5.0)
        orch2 = MultiAgentOrchestrator(runner2, max_workers=2, budget=parent)
        orch2.per_agent_seconds = 0.12
        t0 = time.perf_counter()
        out2 = orch2.run_parallel(["slow"], role="worker", verify=False)
        self.assertLess(time.perf_counter() - t0, 1.0)
        self.assertFalse(out2["ok"])
        self.assertTrue(out2["cancelled"])
        item_budget = (out2["results"][0].get("budget") or {}) if out2.get("results") else {}
        self.assertTrue(any("time>" in r for r in (item_budget.get("exceeded") or []) + (out2["budget"].get("exceeded") or [])))

    def test_hard_worker_failure_cancels_peers(self):
        runner = FakeRoleRunner(sleep=0.4, respect_cancel=True, fail_roles={"worker"})
        orch = MultiAgentOrchestrator(runner, max_workers=3)
        # Fail only one specific call by wrapping the runner.
        calls = {"n": 0}
        lock = threading.Lock()

        def flaky(role, prompt):
            with lock:
                calls["n"] += 1
                idx = calls["n"]
            if idx == 1:
                time.sleep(0.05)
                raise RuntimeError("worker exploded")
            return runner(role, prompt)

        orch.subagent_runner = flaky
        t0 = time.perf_counter()
        outcome = orch.run_parallel(["x", "y", "z"], role="worker", verify=False, max_workers=3)
        self.assertFalse(outcome["ok"])
        self.assertTrue(outcome["cancelled"])
        self.assertLess(time.perf_counter() - t0, 1.2)


class CoreMultiAgentIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        (self.workspace / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأنفذ المهمة.")
            last = (messages[-1].content if messages else "") or ""
            low = last.lower()
            if "[session_title]" in last:
                return LLMResponse(content="عنوان المهمة")
            if "[role: researcher]" in low:
                return LLMResponse(content=json.dumps({"findings": "facts", "constraints": [], "plan": ["step"]}, ensure_ascii=False))
            if "[role: coder" in low:
                return LLMResponse(content=json.dumps({"summary": "implemented", "files_modified": ["calc.py"], "status": "ok"}, ensure_ascii=False))
            if "[role: reviewer]" in low:
                return LLMResponse(content=json.dumps({"approved": True, "issues": [], "final_report": "approved"}, ensure_ascii=False))
            if "[role: tester]" in low:
                return LLMResponse(content=json.dumps({"passed": True, "tests": ["unit"], "issues": []}, ensure_ascii=False))
            if "[role: worker]" in low:
                return LLMResponse(content=json.dumps({"summary": f"done:{last[-20:]}"}, ensure_ascii=False))
            return LLMResponse(content="تمت المهمة بنجاح.")

        self.agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock", model="mock", workspace_dir=self.workspace,
                data_dir=self.data_dir, enable_reflection=False, max_iterations=4,
            ),
            llm=MockLLMProvider(handler),
        )

    def tearDown(self):
        self.agent.shutdown()
        self.temp_dir.cleanup()

    def test_multi_agent_pipeline_tool_runs_verified_roles(self):
        raw = self.agent.tools.execute("multi_agent_pipeline", {"goal": "Build and verify calc"})
        res = json.loads(raw)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["verified"], res)
        self.assertEqual(set(res["roles_executed"]), {"researcher", "coder", "reviewer", "tester"})
        self.assertTrue(res["handoffs"]["reviewer"]["approved"])
        self.assertTrue(res["handoffs"]["tester"]["passed"])
        self.assertTrue(res["verification"]["passed"])
        self.assertIn("calc.py", res["verification"]["files_checked"])
        # Subagent runs are tracked with status/role and events use string event types.
        self.assertTrue(self.agent.subagent_runs)
        self.assertTrue(all(r["status"] == "completed" for r in self.agent.subagent_runs))
        events = [e["event_type"] for e in self.agent.event_bus.get_events()]
        self.assertIn("subagent_start", events)
        self.assertIn("multi_agent_handoff_completed", events)

    def test_parallel_delegate_and_delegate_role_tools(self):
        raw = self.agent.tools.execute("parallel_delegate", {
            "tasks_json": json.dumps(["task one", "task two"], ensure_ascii=False),
            "role": "worker", "verify": True,
        })
        outcome = json.loads(raw)
        self.assertTrue(outcome["ok"], outcome)
        self.assertTrue(outcome["verified"], outcome)
        self.assertEqual(len(outcome["results"]), 2)
        self.assertTrue(all(r["verified"] for r in outcome["results"]))
        self.assertTrue(all(r["status"] == "completed" for r in outcome["results"]))

        delegated = self.agent.tools.execute("delegate_task", {"task": "Investigate X", "role": "researcher"})
        self.assertIn("facts", delegated)


if __name__ == "__main__":
    unittest.main()
