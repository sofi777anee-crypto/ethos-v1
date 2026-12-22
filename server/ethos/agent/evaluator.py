"""Automated Agent Trajectory & Benchmark Evaluator (AgentEvals-inspired)."""

import json
from pathlib import Path
from typing import Any, Dict, List


class AgentEvaluator:
    """Computes success rate, reflection recovery rate, tool error rate, and cost scorecards."""

    @staticmethod
    def evaluate_runs(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
        total = len(runs)
        if total == 0:
            return {"total_runs": 0, "success_rate": 0.0, "avg_steps": 0.0, "total_cost_usd": 0.0}
        passed = sum(1 for r in runs if r.get("passed"))
        total_steps = sum(int(r.get("steps", 0)) for r in runs)
        total_errors = sum(int(r.get("tool_errors", 0)) for r in runs)
        total_cost = sum(float(r.get("cost_usd", 0.0)) for r in runs)
        recovered = sum(1 for r in runs if r.get("passed") and int(r.get("reflection_rounds", 0)) > 0)
        return {
            "total_runs": total,
            "passed_runs": passed,
            "success_rate": round((passed / total) * 100.0, 2),
            "avg_steps": round(total_steps / total, 2),
            "total_tool_errors": total_errors,
            "reflection_recoveries": recovered,
            "total_cost_usd": round(total_cost, 6),
        }

    @staticmethod
    def evaluate_sft_file(sft_path: Path) -> Dict[str, Any]:
        if not sft_path.is_file():
            return {"records": 0, "valid": 0, "avg_response_chars": 0.0}
        records = 0
        valid = 0
        total_chars = 0
        for line in sft_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            records += 1
            try:
                obj = json.loads(line)
                msgs = obj.get("messages", [])
                u = any(m.get("role") == "user" and m.get("content") for m in msgs)
                a_msgs = [m.get("content", "") for m in msgs if m.get("role") == "assistant" and m.get("content")]
                if u and a_msgs:
                    valid += 1
                    total_chars += len(a_msgs[-1])
            except Exception:
                continue
        return {
            "records": records,
            "valid": valid,
            "avg_response_chars": round(total_chars / valid, 1) if valid else 0.0,
        }
