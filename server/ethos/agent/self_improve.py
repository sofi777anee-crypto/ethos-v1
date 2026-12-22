"""Safe, sandboxed self-improvement engine: tests patches in an isolated copy before applying."""

from datetime import datetime, timezone
import json
from pathlib import Path
import py_compile
import shutil
import subprocess
import tempfile
from typing import Any, Dict


class SelfImprover:
    """Allows the agent to propose, test in isolation, apply, and roll back code improvements safely."""

    def __init__(self, project_root: Path, data_dir: Path) -> None:
        self.project_root = project_root.resolve()
        self.data_dir = data_dir.resolve()
        self.backup_dir = self.data_dir / "self_improve_backups"
        self.log_file = self.data_dir / "self_improve_log.jsonl"
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def _safe_target(self, rel_path: str) -> Path:
        clean = rel_path.strip().lstrip("/")
        if not clean or clean.startswith((".env", "data/", "workspace/")):
            raise ValueError(f"Refusing to modify protected path: {rel_path}")
        target = (self.project_root / clean).resolve()
        if not target.is_relative_to(self.project_root):
            raise ValueError(f"Path traversal blocked: {rel_path}")
        return target

    def propose_and_test_patch(
        self,
        target_rel_path: str,
        new_content: str,
        reason: str = "",
        test_command: str = "python3 -m unittest discover -s tests",
    ) -> Dict[str, Any]:
        try:
            real_target = self._safe_target(target_rel_path)
        except ValueError as exc:
            return {"status": "rejected", "tests_passed": False, "error": str(exc)}

        rel = real_target.relative_to(self.project_root)

        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "project"
            shutil.copytree(
                self.project_root,
                staging,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git", "data", "workspace"),
            )
            staged_target = staging / rel
            staged_target.parent.mkdir(parents=True, exist_ok=True)
            staged_target.write_text(new_content, encoding="utf-8")

            if staged_target.suffix == ".py":
                try:
                    py_compile.compile(str(staged_target), doraise=True)
                except py_compile.PyCompileError as exc:
                    return {
                        "status": "rejected",
                        "file": str(rel),
                        "tests_passed": False,
                        "error": f"Syntax error: {exc}",
                    }

            proc = subprocess.run(
                test_command,
                shell=True,
                cwd=str(staging),
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc.returncode != 0:
                return {
                    "status": "rejected",
                    "file": str(rel),
                    "tests_passed": False,
                    "returncode": proc.returncode,
                    "stdout": proc.stdout[-1500:],
                    "stderr": proc.stderr[-1500:],
                }

        # All tests passed in isolated staging -> create backup & apply
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        existed = real_target.exists()
        backup_name = f"{ts}__{str(rel).replace('/', '__')}.bak"
        backup_path = self.backup_dir / backup_name
        if existed:
            backup_path.write_text(real_target.read_text(encoding="utf-8"), encoding="utf-8")

        real_target.parent.mkdir(parents=True, exist_ok=True)
        real_target.write_text(new_content, encoding="utf-8")

        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "file": str(rel),
            "reason": reason.strip(),
            "existed": existed,
            "backup": backup_name if existed else "",
        }
        with self.log_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        return {
            "status": "applied",
            "file": str(rel),
            "reason": reason.strip(),
            "tests_passed": True,
            "backup": entry["backup"],
        }

    def rollback_last(self) -> Dict[str, Any]:
        if not self.log_file.is_file():
            return {"status": "empty", "error": "لا توجد تعديلات سابقة للتراجع عنها."}
        lines = [l.strip() for l in self.log_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        if not lines:
            return {"status": "empty", "error": "لا توجد تعديلات سابقة للتراجع عنها."}
        last = json.loads(lines[-1])
        target = self._safe_target(last["file"])
        if last.get("existed") and last.get("backup"):
            bak = self.backup_dir / last["backup"]
            if not bak.is_file():
                return {"status": "error", "error": f"ملف النسخة الاحتياطية غير موجود: {last['backup']}"}
            target.write_text(bak.read_text(encoding="utf-8"), encoding="utf-8")
        elif not last.get("existed") and target.exists():
            target.unlink()

        self.log_file.write_text("\n".join(lines[:-1]) + ("\n" if lines[:-1] else ""), encoding="utf-8")
        return {"status": "rolled_back", "file": last["file"]}
