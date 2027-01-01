"""Structured Task Planner + Plan -> Act -> Observe -> Recover state machine.

The planner persists a dependency-aware execution plan to ``plan.json`` and a
human readable ``todo.md``. It also owns task budgets, loop/failure
observation, automatic re-planning and checkpoint-friendly metrics so long
tasks survive tool failures and server restarts without repeating completed
steps.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any, Dict, List, Optional


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class PlanStep:
    step_id: int
    title: str
    status: str = "pending"  # pending | in_progress | completed | failed | blocked
    notes: str = ""
    depends_on: List[int] = field(default_factory=list)
    attempts: int = 0
    last_error: str = ""
    started_at: str = ""
    completed_at: str = ""


class TaskPlanner:
    """Manages structured multi-step execution plans persisted to plan.json & todo.md."""

    VALID_STATUSES = {"pending", "in_progress", "completed", "failed", "blocked"}
    PHASES = {"plan", "act", "observe", "recover", "done"}

    def __init__(self, workspace_dir: Path, max_attempts: int = 3) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.json_path = self.workspace_dir / "plan.json"
        self.md_path = self.workspace_dir / "todo.md"
        self.max_attempts = max(1, int(max_attempts))
        self._action_history: List[Dict[str, Any]] = []
        self._recovery_cooldown = 0
        self._turn_budget: Optional[Dict[str, Any]] = None
        self._budget_started_mono: float = 0.0
        self._turn_baseline_elapsed = 0.0
        self._turn_baseline_tools = 0
        self._turn_baseline_cost = 0.0

    # ------------------------------------------------------------------
    # Normalisation / persistence
    # ------------------------------------------------------------------
    @staticmethod
    def _default_plan(goal: str = "") -> Dict[str, Any]:
        now = _now_iso()
        return {
            "goal": goal,
            "status": "active",
            "phase": "plan",
            "revision": 1,
            "created_at": now,
            "updated_at": now,
            "budget": {"max_seconds": None, "max_tool_calls": None, "max_cost_usd": None},
            "metrics": {"elapsed_seconds": 0.0, "tool_calls": 0, "cost_usd": 0.0},
            "steps": [],
            "replans": [],
            "recovery_rounds": 0,
            "budget_exceeded": False,
        }

    def _normalise_plan(self, data: Dict[str, Any]) -> Dict[str, Any]:
        base = self._default_plan(str(data.get("goal") or ""))
        base.update({k: v for k, v in data.items() if k != "steps"})
        if not isinstance(base.get("budget"), dict):
            base["budget"] = {"max_seconds": None, "max_tool_calls": None, "max_cost_usd": None}
        else:
            budget = {"max_seconds": None, "max_tool_calls": None, "max_cost_usd": None}
            budget.update(base["budget"])
            base["budget"] = budget
        if not isinstance(base.get("metrics"), dict):
            base["metrics"] = {"elapsed_seconds": 0.0, "tool_calls": 0, "cost_usd": 0.0}
        else:
            metrics = {"elapsed_seconds": 0.0, "tool_calls": 0, "cost_usd": 0.0}
            metrics.update(base["metrics"])
            base["metrics"] = metrics
        steps: List[Dict[str, Any]] = []
        for raw in data.get("steps", []) or []:
            if not isinstance(raw, dict):
                continue
            dep_raw = raw.get("depends_on") or []
            deps = []
            if isinstance(dep_raw, (list, tuple)):
                for d in dep_raw:
                    try:
                        deps.append(int(d))
                    except (TypeError, ValueError):
                        continue
            status = str(raw.get("status") or "pending")
            if status not in self.VALID_STATUSES:
                status = "pending"
            steps.append({
                "step_id": int(raw.get("step_id", len(steps) + 1)),
                "title": str(raw.get("title") or f"Step {len(steps) + 1}"),
                "status": status,
                "notes": str(raw.get("notes") or ""),
                "depends_on": deps,
                "attempts": int(raw.get("attempts") or 0),
                "last_error": str(raw.get("last_error") or ""),
                "started_at": str(raw.get("started_at") or ""),
                "completed_at": str(raw.get("completed_at") or ""),
            })
        base["steps"] = steps
        if not isinstance(base.get("replans"), list):
            base["replans"] = []
        # Derive plan status when legacy plans lack it.
        if steps:
            if "status" not in data:
                if all(s["status"] == "completed" for s in steps):
                    base["status"] = "completed"
                else:
                    base["status"] = "active"
            if "phase" not in data:
                if base["status"] == "completed":
                    base["phase"] = "done"
                elif any(s["status"] == "in_progress" for s in steps):
                    base["phase"] = "act"
                elif any(s["status"] in ("failed", "blocked") for s in steps):
                    base["phase"] = "recover"
                else:
                    base["phase"] = "plan"
        return base

    def _parse_steps(self, steps: Any, start_id: int = 1) -> List[Dict[str, Any]]:
        if isinstance(steps, str):
            steps = json.loads(steps)
        if not isinstance(steps, list):
            raise ValueError("steps must be a JSON array of strings or {title, depends_on} objects")
        parsed: List[Dict[str, Any]] = []
        next_id = start_id
        last_existing_id = start_id - 1
        pending_deps: List[Any] = []
        for item in steps:
            if isinstance(item, str):
                title = item.strip()
                deps_raw: Any = []
            elif isinstance(item, dict):
                title = str(item.get("title") or item.get("name") or "").strip()
                deps_raw = item.get("depends_on", item.get("after", []))
            else:
                raise ValueError("each step must be a string or an object with title")
            if not title:
                raise ValueError("step title cannot be empty")
            if isinstance(deps_raw, (int, float)):
                deps_list = [int(deps_raw)]
            elif isinstance(deps_raw, (list, tuple)):
                deps_list = [int(d) for d in deps_raw]
            else:
                deps_list = []
            parsed.append({
                "step_id": next_id,
                "title": title[:200],
                "status": "pending",
                "notes": str(item.get("notes") or "") if isinstance(item, dict) else "",
                "depends_on": deps_list,
                "attempts": 0,
                "last_error": "",
                "started_at": "",
                "completed_at": "",
            })
            pending_deps.append(deps_list)
            last_existing_id = next_id
            next_id += 1
        valid_ids = {s["step_id"] for s in parsed}
        if start_id > 1:
            valid_ids |= set(range(1, start_id))
        for idx, deps in enumerate(pending_deps):
            step_id = parsed[idx]["step_id"]
            for dep in deps:
                if dep == step_id:
                    raise ValueError(f"step {step_id} cannot depend on itself")
                if dep not in valid_ids:
                    raise ValueError(f"step {step_id} depends on unknown step {dep}")
        # Reject cycles in newly supplied steps (including dependencies on each other).
        new_graph = {s["step_id"]: [d for d in s["depends_on"] if d >= start_id] for s in parsed}
        visiting: set[int] = set()
        visited: set[int] = set()

        def _visit(node: int) -> None:
            if node in visiting:
                raise ValueError("dependency cycle detected in plan steps")
            if node in visited:
                return
            visiting.add(node)
            for nxt in new_graph.get(node, []):
                if nxt in new_graph:
                    _visit(nxt)
            visiting.remove(node)
            visited.add(node)

        for node in new_graph:
            _visit(node)
        return parsed

    def _save(self, data: Dict[str, Any]) -> None:
        data["updated_at"] = _now_iso()
        self.json_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.json_path.with_name(self.json_path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.json_path)
        marks = {
            "pending": "[ ]", "in_progress": "[/]", "completed": "[x]",
            "failed": "[!]", "blocked": "[#]",
        }
        lines = [
            f"# خطة العمل: {data.get('goal', '')}",
            "",
            f"- الحالة: {data.get('status', 'active')} | المرحلة: {data.get('phase', 'act')} | المراجعة: {data.get('revision', 1)}",
        ]
        budget = data.get("budget", {})
        if any(budget.get(k) is not None for k in ("max_seconds", "max_tool_calls", "max_cost_usd")):
            lines.append(
                "- الميزانية: "
                + "، ".join(
                    part for part in (
                        f"الوقت {budget.get('max_seconds')}ث" if budget.get("max_seconds") is not None else "",
                        f"الأدوات {budget.get('max_tool_calls')}" if budget.get("max_tool_calls") is not None else "",
                        f"التكلفة ${budget.get('max_cost_usd')}" if budget.get("max_cost_usd") is not None else "",
                    ) if part
                )
            )
        lines.append("")
        for s in data.get("steps", []):
            m = marks.get(s.get("status", "pending"), "[ ]")
            deps = f" (بعد: {','.join(str(d) for d in s.get('depends_on', []))})" if s.get("depends_on") else ""
            note = f" — {s['notes']}" if s.get("notes") else ""
            err = f" [خطأ: {s['last_error'][:160]}]" if s.get("last_error") else ""
            lines.append(f"- {m} {s['step_id']}. {s['title']}{deps}{note}{err}")
        if data.get("replans"):
            lines.append("")
            lines.append("## إعادة التخطيط")
            for rp in data["replans"][-5:]:
                lines.append(f"- مراجعة {rp.get('revision')}: {rp.get('reason', '')}")
        self.md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def get_plan(self) -> Dict[str, Any]:
        if not self.json_path.exists():
            return {"goal": "", "steps": []}
        try:
            raw = json.loads(self.json_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {"goal": "", "steps": []}
        if not isinstance(raw, dict):
            return {"goal": "", "steps": []}
        return self._normalise_plan(raw)

    def _load(self) -> Dict[str, Any]:
        return self.get_plan()

    # ------------------------------------------------------------------
    # Plan lifecycle
    # ------------------------------------------------------------------
    def _deps_completed(self, step: Dict[str, Any], steps_by_id: Dict[int, Dict[str, Any]]) -> bool:
        for dep in step.get("depends_on", []):
            dep_step = steps_by_id.get(int(dep))
            if not dep_step or dep_step.get("status") != "completed":
                return False
        return True

    def _advance(self, data: Dict[str, Any]) -> None:
        steps = data.get("steps", [])
        if not steps:
            return
        by_id = {int(s["step_id"]): s for s in steps}
        if data.get("status") == "completed":
            data["phase"] = "done"
            return
        if any(s["status"] == "in_progress" for s in steps):
            data["status"] = "active"
            data["phase"] = "act"
            return
        if all(s["status"] == "completed" for s in steps):
            data["status"] = "completed"
            data["phase"] = "done"
            data["updated_at"] = _now_iso()
            return
        for step in steps:
            if step["status"] == "pending" and self._deps_completed(step, by_id):
                step["status"] = "in_progress"
                step["attempts"] = int(step.get("attempts") or 0) + 1
                step["started_at"] = _now_iso()
                step["last_error"] = ""
                data["status"] = "active"
                data["phase"] = "act"
                return
        # Nothing runnable: blocked by failed/blocked dependencies.
        if any(s["status"] == "pending" for s in steps):
            data["status"] = "blocked"
            data["phase"] = "recover"
        elif any(s["status"] in ("failed", "blocked") for s in steps):
            data["status"] = "blocked"
            data["phase"] = "recover"
        else:
            data["status"] = "active"
            data["phase"] = "observe"

    def create_plan(
        self,
        goal: str,
        steps: Any,
        *,
        budget_seconds: Optional[float] = None,
        max_tool_calls: Optional[int] = None,
        max_cost_usd: Optional[float] = None,
    ) -> Dict[str, Any]:
        try:
            clean_steps = self._parse_steps(steps, start_id=1)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return {"error": f"Invalid plan steps: {exc}"}
        if not clean_steps:
            return {"error": "Plan must contain at least one step."}
        data = self._default_plan(str(goal or "").strip())
        data["steps"] = clean_steps
        data["phase"] = "plan"
        data["budget"] = {
            "max_seconds": float(budget_seconds) if budget_seconds not in (None, "", 0, 0.0) else None,
            "max_tool_calls": int(max_tool_calls) if max_tool_calls not in (None, "", 0) else None,
            "max_cost_usd": float(max_cost_usd) if max_cost_usd not in (None, "", 0, 0.0) else None,
        }
        self._action_history.clear()
        self._recovery_cooldown = 0
        self._advance(data)
        self._save(data)
        return data

    def _find_step(self, data: Dict[str, Any], step_id: int) -> Optional[Dict[str, Any]]:
        for step in data.get("steps", []):
            if int(step["step_id"]) == int(step_id):
                return step
        return None

    def update_step(self, step_id: int, status: str, notes: str = "") -> Dict[str, Any]:
        st = (status or "").lower().strip()
        if st not in self.VALID_STATUSES:
            return {"error": f"Invalid status '{status}'. Use: {sorted(self.VALID_STATUSES)}"}
        data = self._load()
        if not data.get("steps"):
            return {"error": "No active plan found. Create one first with plan_create."}
        step = self._find_step(data, int(step_id))
        if step is None:
            return {"error": f"Step {step_id} not found."}
        by_id = {int(s["step_id"]): s for s in data["steps"]}
        if st in ("in_progress", "completed") and not self._deps_completed(step, by_id):
            unmet = [
                int(d) for d in step.get("depends_on", [])
                if by_id.get(int(d), {}).get("status") != "completed"
            ]
            return {"error": f"Cannot mark step {step_id} as {st}; unmet dependencies: {unmet}"}
        now = _now_iso()
        prev = step["status"]
        step["status"] = st
        if notes:
            step["notes"] = str(notes).strip()[:1000]
        if st == "in_progress":
            if prev != "in_progress":
                step["attempts"] = int(step.get("attempts") or 0) + 1
                step["started_at"] = now
                step["last_error"] = ""
                step["completed_at"] = ""
        elif st == "completed":
            step["completed_at"] = now
            step["last_error"] = ""
        elif st == "failed":
            step["last_error"] = (str(notes or step.get("last_error") or "failed")).strip()[:500]
            if int(step.get("attempts") or 0) == 0:
                step["attempts"] = 1
            data["phase"] = "recover"
        elif st == "blocked":
            step["last_error"] = (str(notes or step.get("last_error") or "blocked")).strip()[:500]
            data["phase"] = "recover"
        elif st == "pending":
            step["completed_at"] = ""
            step["last_error"] = ""
        if st == "failed" and step["status"] == "failed":
            # Keep failed step visible until the agent updates or replans.
            data["status"] = "active"
            data["phase"] = "recover"
        else:
            self._advance(data)
        self._save(data)
        return data

    def next_step(self) -> Optional[Dict[str, Any]]:
        data = self._load()
        steps = data.get("steps", [])
        if not steps:
            return None
        for s in steps:
            if s["status"] == "in_progress":
                return dict(s)
        by_id = {int(s["step_id"]): s for s in steps}
        for s in steps:
            if s["status"] == "pending" and self._deps_completed(s, by_id):
                return dict(s)
        return None

    def plan_progress(self) -> Dict[str, int]:
        steps = self._load().get("steps", [])
        return {
            "total": len(steps),
            "completed": sum(1 for s in steps if s["status"] == "completed"),
            "in_progress": sum(1 for s in steps if s["status"] == "in_progress"),
            "pending": sum(1 for s in steps if s["status"] == "pending"),
            "failed": sum(1 for s in steps if s["status"] == "failed"),
            "blocked": sum(1 for s in steps if s["status"] == "blocked"),
        }

    def has_incomplete_plan(self) -> bool:
        """True when an active plan still has pending or in-progress steps."""
        data = self._load()
        steps = data.get("steps", [])
        if not steps or data.get("status") != "active":
            return False
        return any(s.get("status") in ("pending", "in_progress") for s in steps)

    # ------------------------------------------------------------------
    # Recover / re-plan
    # ------------------------------------------------------------------
    def replan(self, reason: str = "", remaining_steps: Any = None) -> Dict[str, Any]:
        data = self._load()
        if not data.get("steps"):
            return {"error": "No active plan found. Create one first with plan_create."}
        old_steps = data.get("steps", [])
        completed = [dict(s) for s in old_steps if s["status"] == "completed"]
        reason_txt = str(reason or "إعادة تخطيط بعد فشل أو تكرار").strip()[:500]
        max_id = max(int(s["step_id"]) for s in old_steps) if old_steps else 0
        reverted: List[int] = []
        added_steps: List[Dict[str, Any]] = []
        if remaining_steps not in (None, "", "[]", []):
            try:
                added_steps = self._parse_steps(remaining_steps, start_id=max_id + 1)
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                return {"error": f"Invalid replan steps: {exc}"}
            new_steps = completed + added_steps
        else:
            new_steps = []
            for step in old_steps:
                if step["status"] == "completed":
                    new_steps.append(step)
                    continue
                if step["status"] == "in_progress":
                    step["status"] = "pending"
                if step["status"] == "failed":
                    if int(step.get("attempts") or 0) >= self.max_attempts:
                        step["status"] = "blocked"
                        step["last_error"] = (
                            f"تجاوز حد المحاولات ({self.max_attempts}): "
                            + (step.get("last_error") or reason_txt)
                        )[:500]
                    else:
                        step["status"] = "pending"
                        step["notes"] = (f"إعادة محاولة {step.get('attempts', 1) + 1}: {reason_txt}")[:900]
                        reverted.append(int(step["step_id"]))
                new_steps.append(step)
        data["steps"] = new_steps
        data["revision"] = int(data.get("revision") or 1) + 1
        data["recovery_rounds"] = int(data.get("recovery_rounds") or 0) + 1
        data["replans"] = list(data.get("replans") or [])
        data["replans"].append({
            "revision": data["revision"],
            "at": _now_iso(),
            "reason": reason_txt,
            "completed_preserved": [int(s["step_id"]) for s in completed],
            "reset_steps": reverted,
            "new_steps": [int(s["step_id"]) for s in added_steps],
            "generated_steps": bool(added_steps),
        })
        data["replans"] = data["replans"][-50:]
        data["status"] = "active"
        data["phase"] = "recover"
        self._recovery_cooldown = 2
        self._advance(data)
        self._save(data)
        return data

    def fail_step(self, step_id: int, error: str = "", auto_recover: bool = True) -> Dict[str, Any]:
        data = self._load()
        if not data.get("steps"):
            return {"error": "No active plan found."}
        step = self._find_step(data, int(step_id))
        if step is None:
            return {"error": f"Step {step_id} not found."}
        step["status"] = "failed"
        step["last_error"] = str(error or "step failed")[:500]
        if int(step.get("attempts") or 0) == 0:
            step["attempts"] = 1
        data["status"] = "active"
        data["phase"] = "recover"
        self._save(data)
        if not auto_recover:
            return data
        # Immediate bounded retry only while attempts remain; otherwise block.
        if int(step.get("attempts") or 0) >= self.max_attempts:
            step["status"] = "blocked"
            step["last_error"] = f"تجاوز حد المحاولات ({self.max_attempts}): {step['last_error']}"[:500]
            data["replans"] = list(data.get("replans") or [])
            data["revision"] = int(data.get("revision") or 1) + 1
            data["replans"].append({
                "revision": data["revision"], "at": _now_iso(),
                "reason": "تجاوز حد المحاولات", "blocked_step": int(step_id),
            })
            self._advance(data)
            self._save(data)
            return data
        return self.replan(reason=f"فشل الخطوة {step_id}: {step['last_error']}")

    # ------------------------------------------------------------------
    # Observe / recover (automatic loop & failure detection)
    # ------------------------------------------------------------------
    def reset_observations(self) -> None:
        self._action_history.clear()
        self._recovery_cooldown = 0

    def observe_action(self, signature: str, ok: bool, tool: str = "", error: str = "") -> Dict[str, Any]:
        """Records one action result and decides whether recovery/replanning is needed."""
        entry = {
            "signature": str(signature or "")[:500],
            "ok": bool(ok),
            "tool": str(tool or ""),
            "error": str(error or "")[:300],
            "at": _now_iso(),
        }
        self._action_history.append(entry)
        self._action_history = self._action_history[-40:]
        if self._recovery_cooldown > 0:
            self._recovery_cooldown -= 1
        recent = self._action_history[-10:]
        same_sig_total = sum(1 for e in recent if e["signature"] == entry["signature"])
        same_sig_failures = sum(
            1 for e in recent if e["signature"] == entry["signature"] and not e["ok"]
        )
        consecutive_failures = 0
        for e in reversed(self._action_history):
            if e["ok"]:
                break
            consecutive_failures += 1
        loop_detected = same_sig_total >= 3 or same_sig_failures >= 2
        needs_recovery = loop_detected or consecutive_failures >= 2
        directive: Optional[str] = None
        auto_replanned = False
        result: Dict[str, Any] = {
            "ok": bool(ok),
            "loop_detected": bool(loop_detected),
            "same_signature_total": same_sig_total,
            "same_signature_failures": same_sig_failures,
            "consecutive_failures": consecutive_failures,
            "needs_recovery": bool(needs_recovery),
            "directive": None,
            "auto_replanned": False,
            "plan": None,
        }
        if not needs_recovery:
            if ok:
                self._recovery_cooldown = 0
            return result
        if self._recovery_cooldown > 0 and not loop_detected:
            return result
        data = self._load()
        if data.get("steps"):
            in_progress = next((s for s in data["steps"] if s["status"] == "in_progress"), None)
            if in_progress is not None and (loop_detected or consecutive_failures >= 2):
                step_id = int(in_progress["step_id"])
                err = entry["error"] or (
                    "تكرار نفس الاستدعاء دون نجاح" if loop_detected else "فشل متكرر في الأدوات"
                )
                if int(in_progress.get("attempts") or 0) >= self.max_attempts:
                    data = self.fail_step(step_id, err, auto_recover=True)
                else:
                    data = self.fail_step(step_id, err, auto_recover=True)
                self._recovery_cooldown = 2
                auto_replanned = True
                result["auto_replanned"] = True
                result["plan"] = data
                current = self.next_step()
                if data.get("status") == "blocked":
                    directive = (
                        f"[Dynamic Re-Planner] تعذر إكمال الخطوة {step_id} بعد {self.max_attempts} محاولات "
                        "وتوقفت الخطة. راجع الخطأ، استخدم plan_replan لاقتراح خطوات بديلة، "
                        "أو أبلغ المستخدم بصدق بما لم يكتمل."
                    )
                elif current:
                    directive = (
                        f"[Dynamic Re-Planner] فشل/تكرر تنفيذ الخطوة {step_id} ({err}). "
                        f"أعيدت الخطة إلى المراجعة {data.get('revision')} والخطوة الحالية الآن "
                        f"#{current['step_id']}: {current['title']} (المحاولة {current.get('attempts', 1)}). "
                        "غيّر الأسلوب أو الأداة ولا تكرر نفس الاستدعاء الفاشل."
                    )
            elif data.get("status") == "active":
                # Generic recovery: record failure on the plan without changing steps.
                pass
        if directive is None:
            if loop_detected or consecutive_failures >= 2:
                directive = (
                    "[Dynamic Re-Planner] تكرر الفشل أو نفس الاستدعاء. توقف عن التكرار، "
                    "استخدم plan_replan لإنشاء خطوات بديلة، ثم نفّذ أسلوباً مختلفاً."
                )
            self._recovery_cooldown = 2
        result["directive"] = directive
        return result

    # ------------------------------------------------------------------
    # Prompt / status helpers
    # ------------------------------------------------------------------
    def get_plan_summary(self) -> Dict[str, Any]:
        data = self._load()
        steps = data.get("steps", [])
        if not steps:
            return {}
        by_id = {int(s["step_id"]): s for s in steps}
        current = next((s for s in steps if s["status"] == "in_progress"), None)
        if current is None:
            current = next(
                (s for s in steps if s["status"] == "pending" and self._deps_completed(s, by_id)),
                None,
            )
        return {
            "goal": data.get("goal", ""),
            "status": data.get("status", "active"),
            "phase": data.get("phase", "act"),
            "revision": int(data.get("revision") or 1),
            "progress": self.plan_progress(),
            "current_step": dict(current) if current else None,
            "steps": [dict(s) for s in steps],
        }

    def prompt_block(self) -> str:
        summary = self.get_plan_summary()
        if not summary:
            return ""
        if summary.get("status") == "completed":
            return ""
        progress = summary.get("progress", {})
        current = summary.get("current_step") or {}
        lines = [
            "<active_plan>",
            f"الهدف: {summary.get('goal', '')}",
            f"الحالة: {summary.get('status')} | المرحلة: {summary.get('phase')} | المراجعة: {summary.get('revision')}",
            f"التقدم: {progress.get('completed', 0)}/{progress.get('total', 0)} مكتملة",
        ]
        if current:
            lines.append(
                f"الخطوة الحالية: #{current.get('step_id')} {current.get('title')} "
                f"(المحاولة {current.get('attempts', 1)})"
            )
        marks = {"pending": "[ ]", "in_progress": "[/]", "completed": "[x]", "failed": "[!]", "blocked": "[#]"}
        for s in summary.get("steps", []):
            suffix = ""
            if s.get("last_error"):
                suffix = f" — خطأ: {str(s['last_error'])[:140]}"
            lines.append(f"{marks.get(s.get('status'), '[ ]')} {s.get('step_id')}. {s.get('title')}{suffix}")
        lines += [
            "ثبّت حالة كل خطوة عبر plan_update_step فوراً، ولا تعد تنفيذ خطوة مكتملة.",
            "عند الفشل المتكرر أو الحاجة لمسار بديل استخدم plan_replan ثم تابع من الخطوة الحالية.",
            "</active_plan>",
        ]
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Budgets
    # ------------------------------------------------------------------
    def configure_budget(
        self,
        max_seconds: Optional[float] = None,
        max_tool_calls: Optional[int] = None,
        max_cost_usd: Optional[float] = None,
    ) -> Dict[str, Any]:
        data = self._load()
        if data.get("steps"):
            budget = dict(data.get("budget") or {})
            if max_seconds not in (None, "", 0, 0.0):
                budget["max_seconds"] = float(max_seconds)
            if max_tool_calls not in (None, "", 0):
                budget["max_tool_calls"] = int(max_tool_calls)
            if max_cost_usd not in (None, "", 0, 0.0):
                budget["max_cost_usd"] = float(max_cost_usd)
            data["budget"] = budget
            self._save(data)
        self._turn_budget = {
            "max_seconds": float(max_seconds) if max_seconds not in (None, "", 0, 0.0) else None,
            "max_tool_calls": int(max_tool_calls) if max_tool_calls not in (None, "", 0) else None,
            "max_cost_usd": float(max_cost_usd) if max_cost_usd not in (None, "", 0, 0.0) else None,
            "elapsed_seconds": 0.0,
            "tool_calls": 0,
            "cost_usd": 0.0,
        }
        return data.get("budget", {})

    def begin_task_budget(
        self,
        max_seconds: Optional[float] = None,
        max_tool_calls: Optional[int] = None,
        max_cost_usd: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Starts budget tracking for a turn. Existing active plans keep their own metrics."""
        data = self._load()
        if data.get("steps") and data.get("status") == "active":
            budget = dict(data.get("budget") or {})
            changed = False
            if max_seconds not in (None, "", 0, 0.0) and budget.get("max_seconds") is None:
                budget["max_seconds"] = float(max_seconds)
                changed = True
            if max_tool_calls not in (None, "", 0) and budget.get("max_tool_calls") is None:
                budget["max_tool_calls"] = int(max_tool_calls)
                changed = True
            if max_cost_usd not in (None, "", 0, 0.0) and budget.get("max_cost_usd") is None:
                budget["max_cost_usd"] = float(max_cost_usd)
                changed = True
            if changed:
                data["budget"] = budget
                self._save(data)
            self._turn_budget = {
                "max_seconds": budget.get("max_seconds"),
                "max_tool_calls": budget.get("max_tool_calls"),
                "max_cost_usd": budget.get("max_cost_usd"),
                "elapsed_seconds": 0.0,
                "tool_calls": 0,
                "cost_usd": 0.0,
            }
            self._budget_started_mono = time.monotonic()
            return {"budget": budget, "metrics": data.get("metrics", {})}
        self._turn_budget = {
            "max_seconds": float(max_seconds) if max_seconds not in (None, "", 0, 0.0) else None,
            "max_tool_calls": int(max_tool_calls) if max_tool_calls not in (None, "", 0) else None,
            "max_cost_usd": float(max_cost_usd) if max_cost_usd not in (None, "", 0, 0.0) else None,
            "elapsed_seconds": 0.0,
            "tool_calls": 0,
            "cost_usd": 0.0,
        }
        self._budget_started_mono = time.monotonic()
        return {"budget": self._turn_budget, "metrics": {}}

    def tick_budget(
        self,
        elapsed_seconds: float = 0.0,
        tool_calls: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        data = self._load()
        if data.get("steps") and data.get("status") == "active":
            metrics = dict(data.get("metrics") or {})
            metrics["elapsed_seconds"] = round(float(metrics.get("elapsed_seconds") or 0.0) + max(0.0, float(elapsed_seconds)), 4)
            metrics["tool_calls"] = int(metrics.get("tool_calls") or 0) + max(0, int(tool_calls))
            metrics["cost_usd"] = round(float(metrics.get("cost_usd") or 0.0) + max(0.0, float(cost_usd)), 6)
            data["metrics"] = metrics
            self._save(data)
            return
        if self._turn_budget is not None:
            self._turn_budget["elapsed_seconds"] += max(0.0, float(elapsed_seconds))
            self._turn_budget["tool_calls"] += max(0, int(tool_calls))
            self._turn_budget["cost_usd"] += max(0.0, float(cost_usd))

    def restore_budget(self, snapshot: Dict[str, Any]) -> None:
        """Restores persisted tool/cost usage and limits, resetting elapsed time."""
        data = self._load()
        if not data.get("steps") or data.get("status") != "active":
            return None
        snapshot = snapshot if isinstance(snapshot, dict) else {}
        metrics = dict(data.get("metrics") or {})
        try:
            if snapshot.get("tool_calls") is not None:
                metrics["tool_calls"] = max(0, int(snapshot.get("tool_calls") or 0))
        except (TypeError, ValueError):
            pass
        try:
            if snapshot.get("cost_usd") is not None:
                metrics["cost_usd"] = round(max(0.0, float(snapshot.get("cost_usd") or 0.0)), 6)
        except (TypeError, ValueError):
            pass
        metrics["elapsed_seconds"] = 0.0
        data["metrics"] = metrics
        limits = snapshot.get("limits")
        if isinstance(limits, dict):
            budget = dict(data.get("budget") or {})
            for key in ("max_seconds", "max_tool_calls", "max_cost_usd"):
                value = limits.get(key)
                if value is None:
                    continue
                try:
                    budget[key] = int(value) if key == "max_tool_calls" else float(value)
                except (TypeError, ValueError):
                    continue
            data["budget"] = budget
        self._save(data)
        return None

    def check_budget(self, elapsed_seconds: Optional[float] = None) -> Dict[str, Any]:
        data = self._load()
        has_plan = bool(data.get("steps")) and data.get("status") == "active"
        if has_plan:
            budget = dict(data.get("budget") or {})
            metrics = dict(data.get("metrics") or {})
            used = {
                "elapsed_seconds": float(metrics.get("elapsed_seconds") or 0.0),
                "tool_calls": int(metrics.get("tool_calls") or 0),
                "cost_usd": float(metrics.get("cost_usd") or 0.0),
            }
        else:
            budget = self._turn_budget or {}
            used = {
                "elapsed_seconds": float((self._turn_budget or {}).get("elapsed_seconds") or 0.0),
                "tool_calls": int((self._turn_budget or {}).get("tool_calls") or 0),
                "cost_usd": float((self._turn_budget or {}).get("cost_usd") or 0.0),
            }
        if elapsed_seconds is not None:
            used["elapsed_seconds"] = max(used["elapsed_seconds"], float(elapsed_seconds))
        reasons: List[str] = []
        if budget.get("max_seconds") is not None and used["elapsed_seconds"] > float(budget["max_seconds"]):
            reasons.append(f"الوقت {round(used['elapsed_seconds'], 2)}ث تجاوز الحد {budget['max_seconds']}ث")
        if budget.get("max_tool_calls") is not None and used["tool_calls"] > int(budget["max_tool_calls"]):
            reasons.append(f"استدعاءات الأدوات {used['tool_calls']} تجاوزت الحد {budget['max_tool_calls']}")
        if budget.get("max_cost_usd") is not None and used["cost_usd"] > float(budget["max_cost_usd"]):
            reasons.append(f"التكلفة ${used['cost_usd']} تجاوزت الحد ${budget['max_cost_usd']}")
        exceeded = bool(reasons)
        if exceeded and has_plan and not data.get("budget_exceeded"):
            data["budget_exceeded"] = True
            self._save(data)
        return {
            "exceeded": exceeded,
            "reasons": reasons,
            "budget": budget,
            "used": used,
        }
