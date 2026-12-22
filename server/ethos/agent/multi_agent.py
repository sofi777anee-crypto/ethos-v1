"""Typed Multi-Agent Handoff Orchestrator: Researcher -> Coder -> Reviewer (00.35.0 v)."""

import json
from typing import Any, Callable, Dict, List, Optional


class MultiAgentOrchestrator:
    """Executes complex goals through isolated, typed role handoffs (Researcher -> Coder -> Reviewer)."""

    def __init__(self, subagent_runner: Callable[[str, str], str]) -> None:
        self.subagent_runner = subagent_runner

    @staticmethod
    def _parse_json_or_wrap(raw: str, fallback_key: str) -> Dict[str, Any]:
        txt = (raw or "").strip()
        if "```json" in txt:
            txt = txt.split("```json", 1)[1].split("```", 1)[0].strip()
        elif "```" in txt:
            txt = txt.split("```", 1)[1].split("```", 1)[0].strip()
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        return {fallback_key: raw.strip()}

    def run_pipeline(self, goal: str, roles: Optional[List[str]] = None) -> Dict[str, Any]:
        active_roles = [r.strip().lower() for r in (roles or ["researcher", "coder", "reviewer"]) if r.strip()]
        handoffs: Dict[str, Any] = {}

        if "researcher" in active_roles:
            res_prompt = (
                f"[Role: Researcher] Investigate this goal and return a concise JSON object with keys "
                f"'findings', 'constraints', and 'plan':\n{goal}"
            )
            raw_r = self.subagent_runner("researcher", res_prompt)
            handoffs["researcher"] = self._parse_json_or_wrap(raw_r, "findings")

        if "coder" in active_roles:
            brief = json.dumps(handoffs.get("researcher", {}), ensure_ascii=False)
            coder_prompt = (
                f"[Role: Coder/Executor] Implement the goal using the Researcher brief below. "
                f"Return JSON with keys 'summary', 'files_modified', and 'status':\n"
                f"Goal: {goal}\nResearcher Brief: {brief}"
            )
            raw_c = self.subagent_runner("coder", coder_prompt)
            handoffs["coder"] = self._parse_json_or_wrap(raw_c, "summary")

        if "reviewer" in active_roles:
            impl = json.dumps(handoffs.get("coder", {}), ensure_ascii=False)
            rev_prompt = (
                f"[Role: Reviewer] Audit the implementation against the goal. "
                f"Return JSON with keys 'approved' (boolean), 'issues' (list), and 'final_report':\n"
                f"Goal: {goal}\nImplementation: {impl}"
            )
            raw_v = self.subagent_runner("reviewer", rev_prompt)
            handoffs["reviewer"] = self._parse_json_or_wrap(raw_v, "final_report")

        return {
            "ok": True,
            "goal": goal,
            "roles_executed": active_roles,
            "handoffs": handoffs,
        }
