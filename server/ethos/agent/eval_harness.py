"""Automated Agent Evaluation & Regression Harness (00.34.0 v)."""

import time
from typing import Any, Callable, Dict, List


class AgentEvalHarness:
    """Runs benchmark tasks against a GeneralAIAgent instance to measure accuracy and latency."""

    def run_suite(self, tasks: List[Dict[str, Any]]) -> Dict[str, Any]:
        results: List[Dict[str, Any]] = []
        passed = 0
        total_ms = 0.0
        for t in tasks:
            name = str(t.get("name") or "unnamed_task")
            fn: Callable[[], bool] = t["fn"]
            t0 = time.perf_counter()
            ok = False
            err = ""
            try:
                ok = bool(fn())
            except Exception as exc:
                err = str(exc)
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            total_ms += ms
            if ok:
                passed += 1
            results.append({"name": name, "passed": ok, "latency_ms": ms, "error": err})
        total = len(tasks)
        return {
            "ok": passed == total,
            "passed": passed,
            "total": total,
            "pass_rate_pct": round((passed / total) * 100.0, 2) if total else 100.0,
            "avg_latency_ms": round(total_ms / total, 2) if total else 0.0,
            "results": results,
        }
