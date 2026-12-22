"""Manus-style structured Task Planner & todo.md state machine."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List


@dataclass
class PlanStep:
    step_id: int
    title: str
    status: str = "pending"  # pending | in_progress | completed | failed
    notes: str = ""


class TaskPlanner:
    """Manages structured multi-step execution plans persisted to plan.md & plan.json."""

    VALID_STATUSES = {"pending", "in_progress", "completed", "failed"}

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.json_path = self.workspace_dir / "plan.json"
        self.md_path = self.workspace_dir / "todo.md"

    def create_plan(self, goal: str, steps: List[str]) -> Dict[str, Any]:
        clean_steps = [PlanStep(step_id=i + 1, title=s.strip()) for i, s in enumerate(steps) if s.strip()]
        if clean_steps:
            clean_steps[0].status = "in_progress"
        data = {
            "goal": goal.strip(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "steps": [asdict(s) for s in clean_steps],
        }
        self._save(data)
        return data

    def update_step(self, step_id: int, status: str, notes: str = "") -> Dict[str, Any]:
        st = status.lower().strip()
        if st not in self.VALID_STATUSES:
            return {"error": f"Invalid status '{status}'. Use: {sorted(self.VALID_STATUSES)}"}
        data = self.get_plan()
        if not data.get("steps"):
            return {"error": "No active plan found. Create one first with plan_create."}
        found = False
        for step in data["steps"]:
            if step["step_id"] == step_id:
                step["status"] = st
                if notes:
                    step["notes"] = notes.strip()
                found = True
                break
        if not found:
            return {"error": f"Step {step_id} not found."}
        # Auto-advance next pending step if current completed and none in_progress
        if st == "completed" and not any(s["status"] == "in_progress" for s in data["steps"]):
            for step in data["steps"]:
                if step["status"] == "pending":
                    step["status"] = "in_progress"
                    break
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._save(data)
        return data

    def get_plan(self) -> Dict[str, Any]:
        if not self.json_path.exists():
            return {"goal": "", "steps": []}
        return json.loads(self.json_path.read_text(encoding="utf-8"))

    def _save(self, data: Dict[str, Any]) -> None:
        self.json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        marks = {"pending": "[ ]", "in_progress": "[/]", "completed": "[x]", "failed": "[!]"}
        lines = [f"# خطة العمل: {data['goal']}", ""]
        for s in data["steps"]:
            m = marks.get(s["status"], "[ ]")
            note = f" — {s['notes']}" if s.get("notes") else ""
            lines.append(f"- {m} {s['step_id']}. {s['title']}{note}")
        self.md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
