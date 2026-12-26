"""Concurrent typed multi-agent orchestration with budgets, cancellation, and cross-verification."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import threading
import time
from typing import Any, Callable, Dict, List, Optional


DEFAULT_ROLES = ("researcher", "coder", "reviewer", "tester")


@dataclass
class BudgetTracker:
    """Thread-safe time / tool-call / cost / token budget shared by parent and child agents."""

    max_seconds: Optional[float] = None
    max_tool_calls: Optional[int] = None
    max_cost_usd: Optional[float] = None
    max_tokens: Optional[int] = None
    parent: Optional["BudgetTracker"] = None
    elapsed_seconds: float = 0.0
    tool_calls: int = 0
    cost_usd: float = 0.0
    tokens: int = 0
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False, compare=False)
    _started_at: float = field(default_factory=time.monotonic, init=False, repr=False, compare=False)

    def spawn_child(
        self,
        *,
        max_seconds: Optional[float] = None,
        max_tool_calls: Optional[int] = None,
        max_cost_usd: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> "BudgetTracker":
        return BudgetTracker(
            max_seconds=max_seconds,
            max_tool_calls=max_tool_calls,
            max_cost_usd=max_cost_usd,
            max_tokens=max_tokens,
            parent=self,
        )

    def remaining_seconds(self) -> Optional[float]:
        remaining = None
        with self._lock:
            if self.max_seconds is not None:
                remaining = max(0.0, float(self.max_seconds) - float(self.elapsed_seconds))
        if self.parent is not None:
            parent_rem = self.parent.remaining_seconds()
            if parent_rem is not None:
                remaining = parent_rem if remaining is None else min(remaining, parent_rem)
        return remaining

    def consume(
        self,
        *,
        seconds: float = 0.0,
        tool_calls: int = 0,
        cost_usd: float = 0.0,
        tokens: int = 0,
    ) -> None:
        with self._lock:
            self.elapsed_seconds += max(0.0, float(seconds))
            self.tool_calls += max(0, int(tool_calls))
            self.cost_usd += max(0.0, float(cost_usd))
            self.tokens += max(0, int(tokens))
        if self.parent is not None:
            self.parent.consume(
                seconds=seconds, tool_calls=tool_calls, cost_usd=cost_usd, tokens=tokens
            )

    def exceeded(self) -> List[str]:
        reasons: List[str] = []
        with self._lock:
            if self.max_seconds is not None and self.elapsed_seconds > float(self.max_seconds) + 1e-9:
                reasons.append(f"time>{self.max_seconds}s")
            if self.max_tool_calls is not None and self.tool_calls > int(self.max_tool_calls):
                reasons.append(f"tool_calls>{self.max_tool_calls}")
            if self.max_cost_usd is not None and self.cost_usd > float(self.max_cost_usd) + 1e-9:
                reasons.append(f"cost>{self.max_cost_usd}")
            if self.max_tokens is not None and self.tokens > int(self.max_tokens):
                reasons.append(f"tokens>{self.max_tokens}")
        if self.parent is not None:
            reasons.extend(self.parent.exceeded())
        return reasons

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            snap = {
                "elapsed_seconds": round(self.elapsed_seconds, 3),
                "tool_calls": self.tool_calls,
                "cost_usd": round(self.cost_usd, 6),
                "tokens": self.tokens,
                "max_seconds": self.max_seconds,
                "max_tool_calls": self.max_tool_calls,
                "max_cost_usd": self.max_cost_usd,
                "max_tokens": self.max_tokens,
                "exceeded": self.exceeded(),
            }
        return snap


@dataclass
class AgentExecutionContext:
    """Context propagated to a subagent runner via contextvars."""

    role: str
    budget: BudgetTracker
    cancel_event: threading.Event
    parent_goal: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


_CURRENT_AGENT_CONTEXT: ContextVar[Optional[AgentExecutionContext]] = ContextVar(
    "ethos_multi_agent_context", default=None
)


def get_agent_context() -> Optional[AgentExecutionContext]:
    return _CURRENT_AGENT_CONTEXT.get()


def set_agent_context(ctx: Optional[AgentExecutionContext]):
    return _CURRENT_AGENT_CONTEXT.set(ctx)


def reset_agent_context(token: Any) -> None:
    try:
        _CURRENT_AGENT_CONTEXT.reset(token)
    except Exception:
        pass


class MultiAgentOrchestrator:
    """Runs typed role handoffs (researcher/coder/reviewer/tester) concurrently with budgets and verification."""

    def __init__(
        self,
        subagent_runner: Callable[[str, str], Any],
        *,
        verifier: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        max_workers: int = 4,
        budget: Optional[BudgetTracker] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> None:
        self.subagent_runner = subagent_runner
        self.verifier = verifier
        self.max_workers = max(1, int(max_workers or 4))
        self.budget = budget or BudgetTracker()
        self.cancel_event = cancel_event or threading.Event()
        self.per_agent_seconds: Optional[float] = None
        self.per_agent_tool_calls: Optional[int] = None

    @staticmethod
    def _parse_json_or_wrap(raw: Any, fallback_key: str) -> Dict[str, Any]:
        if isinstance(raw, dict):
            return dict(raw)
        txt = str(raw or "").strip()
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
        return {fallback_key: str(raw or "").strip()}

    def _cancelled(self) -> bool:
        return self.cancel_event.is_set() or bool(self.budget.exceeded())

    def _cancel_all(self, reason: str = "") -> None:
        self.cancel_event.set()

    def _call_role(
        self,
        role: str,
        prompt: str,
        *,
        parent_goal: str = "",
        child_budget: Optional[BudgetTracker] = None,
    ) -> Dict[str, Any]:
        role_name = (role or "worker").strip().lower()
        if self._cancelled():
            return {
                "ok": False, "cancelled": True, "role": role_name,
                "error": "cancelled_or_budget_exceeded",
                "result": {}, "raw": "", "duration_ms": 0.0,
            }
        budget = child_budget or self.budget.spawn_child(
            max_seconds=self.per_agent_seconds,
            max_tool_calls=self.per_agent_tool_calls,
        )
        ctx = AgentExecutionContext(role=role_name, budget=budget, cancel_event=self.cancel_event, parent_goal=parent_goal)
        token = set_agent_context(ctx)
        t0 = time.perf_counter()
        try:
            raw = self.subagent_runner(role_name, prompt)
            duration = time.perf_counter() - t0
            budget.consume(seconds=duration)
            if isinstance(raw, dict) and raw.get("cancelled"):
                return {
                    "ok": False, "cancelled": True, "role": role_name,
                    "error": str(raw.get("error") or "cancelled"),
                    "result": {}, "raw": raw, "duration_ms": round(duration * 1000, 1),
                }
            result = self._parse_json_or_wrap(raw, "summary")
            exceeded = budget.exceeded()
            if exceeded:
                self._cancel_all("budget_exceeded")
            return {
                "ok": True,
                "cancelled": bool(self.cancel_event.is_set()),
                "role": role_name,
                "result": result,
                "raw": raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False),
                "duration_ms": round(duration * 1000, 1),
                "budget": budget.snapshot(),
                "budget_exceeded": exceeded,
            }
        except Exception as exc:
            duration = time.perf_counter() - t0
            budget.consume(seconds=duration)
            cancelled = self._cancelled() or exc.__class__.__name__ == "TurnCancelled"
            if not cancelled:
                # Collective cancellation when a worker fails hard.
                self._cancel_all("role_failed")
            return {
                "ok": False, "cancelled": cancelled, "role": role_name,
                "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                "result": {}, "raw": "", "duration_ms": round(duration * 1000, 1),
                "budget": budget.snapshot(),
            }
        finally:
            reset_agent_context(token)

    def _review(self, goal: str, subject: Any, *, kind: str = "result") -> Dict[str, Any]:
        prompt = (
            f"[Role: Reviewer] Audit the {kind} against the goal with a strict, evidence-based review. "
            "Return ONLY a JSON object with keys 'approved' (boolean), 'issues' (array), and 'final_report':\n"
            f"Goal: {goal}\n{kind.title()}: {json.dumps(subject, ensure_ascii=False)[:5000]}"
        )
        review = self._call_role("reviewer", prompt, parent_goal=goal)
        result = review.get("result") or {}
        approved = bool(result.get("approved")) if review.get("ok") else False
        return {
            "ok": bool(review.get("ok")),
            "approved": approved,
            "issues": result.get("issues") if isinstance(result.get("issues"), list) else [],
            "final_report": str(result.get("final_report") or result.get("summary") or "")[:2000],
            "cancelled": bool(review.get("cancelled")),
            "error": review.get("error", ""),
            "budget": review.get("budget"),
        }

    def _tool_verification(self, context: Dict[str, Any]) -> Dict[str, Any]:
        if self.verifier is None:
            return {}
        try:
            res = self.verifier(context)
            if isinstance(res, dict):
                passed = bool(res.get("passed") if "passed" in res else res.get("ok"))
                return {"passed": passed, **res}
            return {"passed": bool(res)}
        except Exception as exc:
            return {"passed": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}

    def run_pipeline(self, goal: str, roles: Optional[List[str]] = None) -> Dict[str, Any]:
        active_roles = [r.strip().lower() for r in (roles or list(DEFAULT_ROLES)) if r and r.strip()]
        handoffs: Dict[str, Any] = {}
        executed: List[str] = []
        stage_results: Dict[str, Any] = {}

        def fail_pipeline(reason: str) -> Dict[str, Any]:
            self._cancel_all(reason)
            return {
                "ok": False,
                "verified": False,
                "cancelled": self.cancel_event.is_set(),
                "goal": goal,
                "roles_executed": executed,
                "handoffs": handoffs,
                "error": reason,
                "budget": self.budget.snapshot(),
            }

        if "researcher" in active_roles:
            res_prompt = (
                "[Role: Researcher] Investigate this goal and return a concise JSON object with keys "
                f"'findings', 'constraints', and 'plan':\n{goal}"
            )
            r = self._call_role("researcher", res_prompt, parent_goal=goal)
            stage_results["researcher"] = r
            executed.append("researcher")
            if not r.get("ok"):
                return fail_pipeline(r.get("error") or "researcher_failed")
            handoffs["researcher"] = r.get("result", {})

        coder_ok = True
        if "coder" in active_roles:
            brief = json.dumps(handoffs.get("researcher", {}), ensure_ascii=False)
            coder_prompt = (
                "[Role: Coder/Executor] Implement the goal using the Researcher brief below. "
                "Return JSON with keys 'summary', 'files_modified', and 'status':\n"
                f"Goal: {goal}\nResearcher Brief: {brief}"
            )
            c = self._call_role("coder", coder_prompt, parent_goal=goal)
            stage_results["coder"] = c
            executed.append("coder")
            if not c.get("ok"):
                return fail_pipeline(c.get("error") or "coder_failed")
            handoffs["coder"] = c.get("result", {})
            coder_ok = bool(handoffs["coder"].get("status", "ok") not in ("failed", "error"))
            if not coder_ok:
                return fail_pipeline("coder_failed")

        if self._cancelled():
            return fail_pipeline("cancelled_or_budget_exceeded")

        # Reviewer and tester/verifier run in parallel when both are requested.
        review_res: Dict[str, Any] = {}
        tester_res: Dict[str, Any] = {}
        futures: Dict[str, Any] = {}
        with ThreadPoolExecutor(max_workers=min(2, self.max_workers)) as pool:
            if "reviewer" in active_roles:
                futures["reviewer"] = pool.submit(self._review, goal, handoffs.get("coder", handoffs), kind="implementation")
            if "tester" in active_roles:
                if self.verifier is not None:
                    context = {"goal": goal, "handoffs": handoffs}
                    futures["tester"] = pool.submit(self._tool_verification, context)
                else:
                    test_prompt = (
                        "[Role: Tester] Verify the implementation against the goal. Run/describe concrete checks and "
                        "return ONLY JSON with keys 'passed' (boolean), 'tests' (array), and 'issues' (array):\n"
                        f"Goal: {goal}\nImplementation: {json.dumps(handoffs.get('coder', {}), ensure_ascii=False)[:5000]}"
                    )
                    futures["tester"] = pool.submit(self._call_role, "tester", test_prompt, parent_goal=goal)
            for name, fut in futures.items():
                try:
                    value = fut.result()
                except Exception as exc:
                    value = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
                if name == "reviewer":
                    review_res = value if isinstance(value, dict) and "approved" in value else {
                        "ok": False, "approved": False, "issues": [], "error": "review_failed"
                    }
                    executed.append("reviewer")
                    handoffs["reviewer"] = {
                        "approved": bool(review_res.get("approved")),
                        "issues": review_res.get("issues", []),
                        "final_report": review_res.get("final_report", ""),
                    }
                else:
                    if isinstance(value, dict) and "result" in value and "ok" in value:
                        tester_res = {
                            "ok": bool(value.get("ok")),
                            "passed": bool((value.get("result") or {}).get("passed")),
                            "tests": (value.get("result") or {}).get("tests", []),
                            "issues": (value.get("result") or {}).get("issues", []),
                            "cancelled": bool(value.get("cancelled")),
                            "error": value.get("error", ""),
                        }
                    else:
                        tester_res = dict(value) if isinstance(value, dict) else {"passed": False}
                        tester_res.setdefault("ok", bool(tester_res.get("passed")))
                    executed.append("tester")
                    handoffs["tester"] = tester_res

        reviewer_ok = bool(review_res.get("approved")) if "reviewer" in active_roles else False
        tester_ok = bool(tester_res.get("passed")) if "tester" in active_roles else False
        # A result is accepted only if cross-verified by a reviewer agent or a verification tool.
        verified = bool(coder_ok and (("reviewer" in active_roles and reviewer_ok) and ("tester" in active_roles and tester_ok)))
        if not ("reviewer" in active_roles or "tester" in active_roles):
            verified = False
        cancelled = self._cancelled()
        return {
            "ok": bool(verified and not cancelled),
            "verified": verified,
            "cancelled": cancelled,
            "goal": goal,
            "roles_executed": executed,
            "handoffs": handoffs,
            "review": review_res,
            "verification": tester_res,
            "budget": self.budget.snapshot(),
            "error": "" if verified and not cancelled else (
                "cancelled_or_budget_exceeded" if cancelled else "verification_failed"
            ),
        }

    def run_parallel(
        self,
        tasks: List[str],
        *,
        role: str = "worker",
        verify: Any = True,
        max_workers: Optional[int] = None,
        cancel_on_failure: bool = True,
        parent_goal: str = "",
    ) -> Dict[str, Any]:
        """Runs tasks concurrently with shared budget, collective cancellation and cross-verification.

        ``verify``: False (skip), True / "each" (review each result), or "aggregate" (one reviewer for all).
        """
        clean_tasks = [str(t) for t in (tasks or []) if str(t).strip()]
        if not clean_tasks:
            return {"ok": True, "results": [], "verified": True, "cancelled": False, "budget": self.budget.snapshot()}
        workers = max(1, min(int(max_workers or self.max_workers), len(clean_tasks), 8))
        results: List[Optional[Dict[str, Any]]] = [None] * len(clean_tasks)

        def _worker(idx: int, task: str) -> Dict[str, Any]:
            if self._cancelled():
                return {
                    "task_index": idx, "task": task, "ok": False, "cancelled": True,
                    "error": "cancelled_or_budget_exceeded", "output": "", "result": {},
                }
            call = self._call_role(role, task, parent_goal=parent_goal or task)
            out: Dict[str, Any] = {
                "task_index": idx,
                "task": task,
                "ok": bool(call.get("ok")),
                "cancelled": bool(call.get("cancelled")),
                "error": call.get("error", ""),
                "output": call.get("raw", ""),
                "result": call.get("result", {}),
                "duration_ms": call.get("duration_ms", 0.0),
                "budget": call.get("budget"),
            }
            if not out["ok"] and cancel_on_failure:
                self._cancel_all("worker_failed")
            return out

        with ThreadPoolExecutor(max_workers=workers) as pool:
            future_map = {pool.submit(_worker, idx, task): idx for idx, task in enumerate(clean_tasks)}
            for future in as_completed(future_map):
                idx = future_map[future]
                try:
                    results[idx] = future.result()
                except Exception as exc:
                    results[idx] = {
                        "task_index": idx, "task": clean_tasks[idx], "ok": False, "cancelled": True,
                        "error": f"{type(exc).__name__}: {str(exc)[:200]}", "output": "", "result": {},
                    }
                    if cancel_on_failure:
                        self._cancel_all("worker_exception")
                        for pending in future_map:
                            pending.cancel()

        final_results: List[Dict[str, Any]] = [r for r in results if r is not None]
        cancelled = self._cancelled()
        verified = True
        review_summary: Dict[str, Any] = {}
        if verify and not cancelled:
            mode = "each" if verify is True else str(verify).lower()
            if mode == "aggregate":
                summary = [
                    {"index": r["task_index"], "task": r["task"], "output": r["output"][:1200], "ok": r["ok"]}
                    for r in final_results
                ]
                if self.verifier is not None:
                    rev = self._tool_verification({"goal": parent_goal, "results": summary, "mode": "aggregate"})
                    approved = bool(rev.get("passed"))
                    review_summary = {"mode": "aggregate", "approved": approved, "details": rev}
                else:
                    rev = self._review(parent_goal or f"parallel {role} results", summary, kind="aggregate results")
                    approved = bool(rev.get("approved"))
                    review_summary = {"mode": "aggregate", **rev}
                for r in final_results:
                    r["verified"] = bool(approved and r.get("ok"))
                verified = bool(approved and all(r.get("ok") for r in final_results))
            else:
                # Review each result concurrently (bounded by the same budget/cancel event).
                def _verify_one(item: Dict[str, Any]) -> Dict[str, Any]:
                    if self.verifier is not None:
                        v = self._tool_verification({"goal": parent_goal, "result": item})
                        approved = bool(v.get("passed"))
                        return {"approved": approved, "details": v}
                    return self._review(parent_goal or item["task"], item, kind="task result")
                with ThreadPoolExecutor(max_workers=min(workers, max(1, len(final_results)))) as rpool:
                    vfuts = {rpool.submit(_verify_one, r): r for r in final_results}
                    for vf in as_completed(vfuts):
                        r = vfuts[vf]
                        try:
                            v = vf.result()
                        except Exception as exc:
                            v = {"approved": False, "error": str(exc)[:200]}
                        r["review"] = v
                        r["verified"] = bool(v.get("approved") and r.get("ok"))
                        if not r["verified"]:
                            verified = False
                review_summary = {"mode": "each"}
        elif verify and cancelled:
            for r in final_results:
                r["verified"] = False
            verified = False
        else:
            for r in final_results:
                r["verified"] = bool(r.get("ok"))
        return {
            "ok": bool(final_results) and all(r.get("ok") for r in final_results) and verified and not cancelled,
            "verified": verified,
            "cancelled": cancelled,
            "results": final_results,
            "review": review_summary,
            "budget": self.budget.snapshot(),
        }


__all__ = [
    "BudgetTracker",
    "AgentExecutionContext",
    "MultiAgentOrchestrator",
    "get_agent_context",
    "set_agent_context",
    "reset_agent_context",
]
