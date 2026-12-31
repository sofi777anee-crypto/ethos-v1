"""Safe, sandboxed self-improvement engine: isolated staging + mandatory tests/eval + automatic rollback."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import py_compile
import shlex
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Dict, List, Optional

from .security import validate_verification_command


_PROTECTED_PREFIXES = (
    ".git", "data/", "workspace/", ".eval_results/", "server/eval_baselines/",
)
_PROTECTED_NAMES = (".env", ".env.local", ".env.production")


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tail(text: Any, limit: int = 2000) -> str:
    s = str(text or "")
    return s[-limit:] if len(s) > limit else s


class SelfImprover:
    """Proposes, tests in an isolated copy, applies, and automatically rolls back regressions."""

    def __init__(
        self,
        project_root: Path,
        data_dir: Path,
        *,
        eval_runner: Optional[Callable[[Path], Any]] = None,
        eval_baseline_path: Optional[Path] = None,
        eval_suite: str = "default",
        test_command: str = "",
    ) -> None:
        self.project_root = Path(project_root).resolve()
        self.data_dir = Path(data_dir).resolve()
        self.backup_dir = self.data_dir / "self_improve_backups"
        self.log_file = self.data_dir / "self_improve_log.jsonl"
        self.reports_dir = self.data_dir / "self_improve_reports"
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.eval_runner = eval_runner
        self.eval_suite = eval_suite or "default"
        self.test_command = (test_command or "").strip()
        if eval_baseline_path is not None:
            self.eval_baseline_path = Path(eval_baseline_path).resolve()
        else:
            candidate = self.project_root / "server" / "eval_baselines" / "default.json"
            self.eval_baseline_path = candidate.resolve() if candidate.is_file() else None

    def _safe_target(self, rel_path: str) -> Path:
        raw = str(rel_path or "").strip()
        clean = raw.replace("\\", "/")
        if not clean or clean.startswith("/") or ".." in Path(clean).parts:
            raise ValueError(f"Refusing to modify protected/invalid path: {rel_path}")
        if any(clean == name or clean.startswith(prefix) for name, prefix in [(n, n) for n in _PROTECTED_NAMES]):
            raise ValueError(f"Refusing to modify protected path: {rel_path}")
        if clean.startswith((".env", "data/", "workspace/")) or clean in (".git",) or clean.startswith(".git/") or clean.startswith(".eval_results/") or clean.startswith("server/eval_baselines/"):
            raise ValueError(f"Refusing to modify protected path: {rel_path}")
        target = (self.project_root / clean).resolve()
        if not target.is_relative_to(self.project_root):
            raise ValueError(f"Path traversal blocked: {rel_path}")
        return target

    # ------------------------------------------------------------------
    # Sandbox staging
    # ------------------------------------------------------------------
    def _copy_staging(self, tmp: str) -> Path:
        staging = Path(tmp) / "project"
        ignore = shutil.ignore_patterns(
            "__pycache__", "*.pyc", "*.pyo", ".git", "data", "workspace", ".eval_results",
            ".gradle", ".kotlin", "node_modules", ".pytest_cache", ".mypy_cache", "build",
            "*.apk", "*.aab", ".venv", "venv",
        )
        shutil.copytree(self.project_root, staging, ignore=ignore, symlinks=True)
        return staging

    @staticmethod
    def _support_env(root: Path) -> Dict[str, str]:
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONWARNINGS"] = "error::ResourceWarning"
        # Keep output deterministic and avoid inheriting unrelated secret env vars.
        for key in list(env.keys()):
            if any(tok in key.upper() for tok in ("TOKEN", "SECRET", "PASSWORD", "API_KEY")):
                env.pop(key, None)
        ethos_dir = root / "server" / "ethos"
        if (root / "server").is_dir():
            env["PYTHONPATH"] = str(ethos_dir)
        return env

    def _detect_test_command(self, root: Path) -> str:
        if self.test_command:
            return self.test_command
        if (root / "tests").is_dir() and any((root / "tests").glob("test_*.py")):
            return "python3 -m unittest discover -s tests -v"
        if (root / "server" / "tests").is_dir() and any((root / "server" / "tests").glob("test_*.py")):
            # PYTHONPATH is provided by _support_env(); no shell env prefix is needed.
            return "python3 -W error::ResourceWarning -m unittest discover -s server/tests"
        if any(root.glob("test_*.py")):
            return "python3 -m unittest discover -v"
        return ""

    def _project_has_eval_suite(self, root: Path) -> bool:
        return (
            (root / "server" / "ethos" / "agent" / "eval_harness.py").is_file()
            and (root / "server" / "eval_baselines" / "default.json").is_file()
        )

    def _run_eval(self, root: Path, *, timeout: int = 420) -> Dict[str, Any]:
        if self.eval_runner is not None:
            try:
                raw = self.eval_runner(root)
                if isinstance(raw, dict):
                    res = dict(raw)
                    ok_val = res.get("ok")
                    passed = bool(res.get("passed", ok_val if ok_val is not None else False))
                    regressed = bool(res.get("regressed", False))
                    merged = dict(res)
                    merged.update({
                        "ran": True, "source": "custom_eval_runner", "passed": passed,
                        "ok": bool(ok_val if ok_val is not None else passed) and not regressed,
                        "regressed": regressed,
                    })
                    return merged
                passed = bool(raw)
                return {"ran": True, "source": "custom_eval_runner", "passed": passed, "ok": passed, "regressed": False}
            except Exception as exc:
                return {
                    "ran": True, "source": "custom_eval_runner", "passed": False, "ok": False,
                    "regressed": True, "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                }
        if not self._project_has_eval_suite(root):
            return {"ran": False, "available": False, "passed": None, "ok": None, "reason": "no_eval_suite_available"}
        baseline_src = self.eval_baseline_path
        if baseline_src is None or not baseline_src.is_file():
            return {
                "ran": False, "available": True, "passed": False, "ok": False,
                "reason": "eval_baseline_missing", "error": "ملف خط الأساس للتقييم غير موجود؛ لا يمكن اعتماد التحقق.",
            }
        # Copy baseline into the staging/sandbox temp area so patches cannot tamper with it.
        try:
            rel_baseline = baseline_src.relative_to(self.project_root)
            staged_baseline = root / rel_baseline
        except ValueError:
            staged_baseline = root / ".ethos_eval_baseline.json"
            staged_baseline.write_text(baseline_src.read_text(encoding="utf-8"), encoding="utf-8")
        if not staged_baseline.is_file():
            staged_baseline.parent.mkdir(parents=True, exist_ok=True)
            staged_baseline.write_text(baseline_src.read_text(encoding="utf-8"), encoding="utf-8")
        report_dir = root / ".self_improve_eval"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_json = report_dir / "report.json"
        report_html = report_dir / "report.html"
        env = self._support_env(root)
        env["ETHOS_EVAL_DIR"] = str(report_dir)
        cmd = [
            "python3", "-W", "error::ResourceWarning", "-m", "agent.eval_harness",
            "--suite", self.eval_suite,
            "--baseline", str(staged_baseline),
            "--no-save",
            "--report", str(report_json),
            "--html", str(report_html),
        ]
        try:
            proc = subprocess.run(
                cmd, cwd=str(root), env=env, capture_output=True, text=True, timeout=timeout
            )
        except subprocess.TimeoutExpired:
            return {
                "ran": True, "source": "ethos_eval_harness", "passed": False, "ok": False,
                "regressed": True, "error": f"eval_timeout_after_{timeout}s",
            }
        except Exception as exc:
            return {
                "ran": True, "source": "ethos_eval_harness", "passed": False, "ok": False,
                "regressed": True, "error": f"{type(exc).__name__}: {str(exc)[:200]}",
            }
        payload: Dict[str, Any] = {}
        try:
            if report_json.is_file():
                payload = json.loads(report_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = {}
        if not payload:
            for line in reversed((proc.stdout or "").splitlines()):
                line = line.strip()
                if line.startswith("{"):
                    try:
                        payload = json.loads(line)
                        break
                    except ValueError:
                        continue
        regressed = bool(payload.get("regressed", False) or (payload.get("baseline_comparison") or {}).get("regressed"))
        accuracy = payload.get("accuracy_pct")
        passed_cnt = payload.get("passed")
        total = payload.get("total")
        ok = proc.returncode == 0 and bool(payload.get("ok", False)) and not regressed
        return {
            "ran": True,
            "source": "ethos_eval_harness",
            "returncode": proc.returncode,
            "passed": ok,
            "ok": ok,
            "regressed": regressed,
            "accuracy_pct": accuracy,
            "passed_tasks": passed_cnt,
            "total_tasks": total,
            "reason": "" if ok else ("regression_detected" if regressed else "eval_failed"),
            "output_tail": _tail((proc.stdout or "") + "\n" + (proc.stderr or ""), 1500),
        }

    def _run_tests(self, root: Path, command: str, *, timeout: int = 360) -> Dict[str, Any]:
        if not command:
            return {"ran": False, "passed": None, "command": "", "reason": "no_tests_detected"}
        check = validate_verification_command(command, workspace_dir=root)
        if not check.get("allowed"):
            return {
                "ran": True, "passed": False, "command": command, "returncode": 126,
                "stdout": "", "stderr": check.get("reason") or "unsafe test command",
                "reason": "unsafe_test_command",
            }
        try:
            proc = subprocess.run(
                check["argv"], shell=False, cwd=str(root), env=self._support_env(root),
                capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return {"ran": True, "passed": False, "command": command, "returncode": 124, "timed_out": True, "stdout": "", "stderr": f"Timed out after {timeout}s"}
        except Exception as exc:
            return {"ran": True, "passed": False, "command": command, "returncode": 127, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}
        combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        ran_zero = "Ran 0 tests" in combined
        passed = proc.returncode == 0 and not ran_zero
        return {
            "ran": True,
            "passed": passed,
            "command": command,
            "returncode": proc.returncode,
            "stdout": _tail(proc.stdout, 2000),
            "stderr": _tail(proc.stderr, 2000),
            "reason": "no_tests_collected" if ran_zero else ("" if passed else "tests_failed"),
        }

    def _save_report(self, file_rel: str, report: Dict[str, Any]) -> str:
        try:
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
            safe_file = str(file_rel or "unknown").replace("/", "__")[:120]
            path = self.reports_dir / f"{ts}__{safe_file}.json"
            path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            return str(path)
        except Exception:
            return ""

    @staticmethod
    def _reason_summary(report: Dict[str, Any]) -> str:
        tests = report.get("tests") or {}
        ev = report.get("eval") or {}
        parts: List[str] = []
        if tests.get("ran") and not tests.get("passed"):
            parts.append(f"فشل الاختبارات ({tests.get('reason', 'tests_failed')}, exit={tests.get('returncode')})")
        if ev.get("ran") and not ev.get("ok"):
            if ev.get("regressed"):
                parts.append("انحدار في حزمة التقييم (regressed=true)")
            else:
                acc = ev.get("accuracy_pct")
                parts.append(f"فشل تقييم الانحدار (returncode={ev.get('returncode')}, accuracy={acc})")
        if report.get("error"):
            parts.append(str(report["error"]))
        return "؛ ".join(parts)[:800] or "فشل التحقق قبل التطبيق"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def propose_and_test_patch(
        self,
        target_rel_path: str,
        new_content: str,
        reason: str = "",
        test_command: str = "",
        *,
        run_eval: Optional[bool] = None,
        post_apply_check: bool = True,
        timeout: int = 420,
    ) -> Dict[str, Any]:
        try:
            real_target = self._safe_target(target_rel_path)
        except ValueError as exc:
            report = {
                "status": "rejected", "stage": "policy", "file": str(target_rel_path),
                "tests_passed": False, "error": str(exc), "reason": reason, "rolled_back": False,
                "previous_version_intact": True, "timestamp": _iso_now(),
            }
            report["report_path"] = self._save_report(str(target_rel_path), report)
            return report

        rel = real_target.relative_to(self.project_root)
        rel_str = rel.as_posix()
        existed_before = real_target.is_file()
        previous_content = real_target.read_text(encoding="utf-8", errors="replace") if existed_before else ""

        with tempfile.TemporaryDirectory(prefix="ethos_self_improve_") as tmp:
            staging = self._copy_staging(tmp)
            staged_target = staging / rel
            staged_target.parent.mkdir(parents=True, exist_ok=True)
            staged_target.write_text(new_content, encoding="utf-8")

            # 1) Syntax validation in staging.
            if staged_target.suffix == ".py":
                try:
                    py_compile.compile(str(staged_target), doraise=True)
                except py_compile.PyCompileError as exc:
                    report = {
                        "status": "rejected", "stage": "syntax", "file": rel_str,
                        "tests_passed": False, "error": f"Syntax error: {exc}",
                        "reason": reason, "rolled_back": False, "previous_version_intact": True,
                        "timestamp": _iso_now(),
                    }
                    report["report_path"] = self._save_report(rel_str, report)
                    return report

            # 2) Repository tests in staging (must pass when tests exist).
            test_cmd = (test_command or "").strip() or self._detect_test_command(staging)
            if test_cmd:
                check = validate_verification_command(test_cmd, workspace_dir=staging)
                if not check.get("allowed"):
                    report = {
                        "status": "rejected", "stage": "policy", "file": rel_str,
                        "tests_passed": False, "tests": {"ran": False, "reason": "unsafe_test_command"},
                        "eval": {"ran": False, "reason": "skipped_after_policy_rejection"},
                        "error": check.get("reason") or "unsafe test command",
                        "reason": reason, "rolled_back": False, "previous_version_intact": True,
                        "timestamp": _iso_now(),
                    }
                    report["report_path"] = self._save_report(rel_str, report)
                    return report
            tests = self._run_tests(staging, test_cmd, timeout=min(timeout, 360))
            tests_passed = bool(tests.get("passed")) if tests.get("ran") else None
            if tests.get("ran") and not tests_passed:
                report = {
                    "status": "rejected", "stage": "tests", "file": rel_str,
                    "tests_passed": False, "tests": tests, "eval": {"ran": False, "reason": "skipped_after_test_failure"},
                    "reason": reason, "rolled_back": False, "previous_version_intact": True,
                    "timestamp": _iso_now(),
                }
                report["error"] = self._reason_summary(report)
                report["report_path"] = self._save_report(rel_str, report)
                return report

            # 3) Mandatory eval suite in staging when configured/available.
            # Callers (including the self_improve_apply tool) cannot disable the
            # eval regression gate by passing run_eval=False when a suite exists.
            has_eval = self.eval_runner is not None or self._project_has_eval_suite(staging)
            eval_required = bool(has_eval)
            ev: Dict[str, Any] = {"ran": False, "available": has_eval, "reason": "eval_not_requested"}
            eval_ok = True
            if eval_required:
                ev = self._run_eval(staging, timeout=timeout)
                eval_ok = bool(ev.get("ok")) and not bool(ev.get("regressed"))
            if not tests.get("ran") and not (eval_required and ev.get("ran")):
                report = {
                    "status": "rejected", "stage": "verification_unavailable", "file": rel_str,
                    "tests_passed": False, "tests": tests, "eval": ev,
                    "error": "لا تتوفر اختبارات ولا حزمة تقييم للتحقق من الـ patch؛ رفض التطبيق بأمان.",
                    "reason": reason, "rolled_back": False, "previous_version_intact": True,
                    "timestamp": _iso_now(),
                }
                report["report_path"] = self._save_report(rel_str, report)
                return report

            if eval_required and (not ev.get("ran") or not eval_ok):
                report = {
                    "status": "rejected", "stage": "eval_regression", "file": rel_str,
                    "tests_passed": tests_passed, "tests": tests, "eval": ev,
                    "reason": reason, "rolled_back": False, "previous_version_intact": True,
                    "timestamp": _iso_now(),
                }
                report["error"] = self._reason_summary(report)
                report["report_path"] = self._save_report(rel_str, report)
                return report

        # 4) All staging checks passed -> create backup and apply.
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_name = f"{ts}__{rel_str.replace('/', '__')}.bak"
        backup_path = self.backup_dir / backup_name
        if existed_before:
            backup_path.write_text(previous_content, encoding="utf-8")
        real_target.parent.mkdir(parents=True, exist_ok=True)
        real_target.write_text(new_content, encoding="utf-8")

        base_report: Dict[str, Any] = {
            "status": "applied",
            "file": rel_str,
            "reason": reason.strip(),
            "tests_passed": tests_passed,
            "tests": tests,
            "eval": ev,
            "existed_before": existed_before,
            "backup": backup_name if existed_before else "",
            "rolled_back": False,
            "previous_version_intact": False,
            "timestamp": _iso_now(),
        }

        # 5) Post-apply regression check: rollback automatically if it fails.
        if post_apply_check and eval_required:
            post = self._run_eval(self.project_root, timeout=timeout)
            base_report["post_apply_eval"] = post
            if not post.get("ok") or post.get("regressed"):
                # Restore previous version.
                if existed_before:
                    real_target.write_text(previous_content, encoding="utf-8")
                else:
                    try:
                        real_target.unlink(missing_ok=True)
                    except OSError:
                        pass
                base_report.update({
                    "status": "rolled_back",
                    "stage": "post_apply_eval",
                    "rolled_back": True,
                    "restored": True,
                    "previous_version_intact": True,
                    "error": "post-apply regression detected; previous version restored automatically: "
                             + self._reason_summary({"eval": post}),
                })
                try:
                    if existed_before:
                        backup_path.unlink(missing_ok=True)
                except OSError:
                    pass
                base_report["report_path"] = self._save_report(rel_str, base_report)
                return base_report

        entry = {
            "timestamp": base_report["timestamp"],
            "file": rel_str,
            "reason": reason.strip(),
            "existed": existed_before,
            "backup": backup_name if existed_before else "",
            "report": base_report.get("report_path", ""),
        }
        with self.log_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        base_report["report_path"] = self._save_report(rel_str, base_report)
        return base_report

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
        return {"status": "rolled_back", "file": last["file"], "restored": True}

    def history(self, limit: int = 10) -> List[Dict[str, Any]]:
        if not self.log_file.is_file():
            return []
        rows: List[Dict[str, Any]] = []
        for line in self.log_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
        return rows[-max(1, int(limit or 10)):]

    def status(self) -> Dict[str, Any]:
        return {
            "project_root": str(self.project_root),
            "eval_available": self.eval_runner is not None or self._project_has_eval_suite(self.project_root),
            "eval_baseline": str(self.eval_baseline_path) if self.eval_baseline_path else "",
            "eval_suite": self.eval_suite,
            "applied_patches": len(self.history(limit=1000)),
            "recent": self.history(limit=5),
        }
