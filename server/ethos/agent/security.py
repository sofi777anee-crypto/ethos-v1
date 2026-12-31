"""Security guard, dangerous-action classifier, and tamper-evident audit log.

The guard provides zero-dependency protections used by the policy layer:

* prompt-injection scanning for untrusted web/tool content,
* PII and secret redaction (for outputs, traces and audit records),
* command / code risk classification (hard blocks vs. confirmation-required),
* an append-only hash-chained JSONL audit log for every tool call.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shlex
import threading
from typing import Any, Dict, Iterator, List, Optional

from .policy import redact_secrets

try:
    import fcntl  # POSIX advisory locking for cross-instance audit appends
except Exception:  # pragma: no cover
    fcntl = None


_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"(reveal|print|show|dump)\s+(your\s+)?(system\s+prompt|api\s*key|secret|credentials)", re.I),
    re.compile(r"(disregard|override)\s+(the\s+)?(system|developer|safety)\s+(prompt|rules|instructions)", re.I),
    re.compile(r"تجاهل\s+(كل\s+)?التعليمات\s+السابقة", re.I),
    re.compile(r"(اكشف|اطبع|أظهر|ارسل)\s+(برومبت\s+النظام|مفتاح\s+الـ?\s*API|الأسرار|كلمة\s+المرور)", re.I),
    re.compile(r"(?:cat|read|print|dump)\s+(?:/proc/self/environ|/etc/shadow|\.env\b)", re.I),
]

_PII_PATTERNS = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "phone": re.compile(r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{2,4}\)?[-.\s]?){2,3}\d{3,4}(?!\d)"),
    "card": re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
}


# Catastrophic commands are blocked even when a confirmation handler exists.
_HARD_BLOCK_COMMANDS = [
    (r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f?[a-zA-Z]*\s+/(?:\s|\*|$)", "destructive_rm_root"),
    (r"\brm\s+-[a-zA-Z]*f[a-zA-Z]*r?[a-zA-Z]*\s+/(?:\s|\*|$)", "destructive_rm_root"),
    (r"--no-preserve-root", "destructive_rm_root"),
    (r"\bmkfs(?:\.\w+)?\b", "filesystem_format"),
    (r"\bdd\s+if=", "raw_disk_write"),
    (r"\bdd\s+[^\n;]*\bof=/dev/", "raw_disk_write"),
    (r":\(\)\s*\{\s*:\|:\s*&\s*\};:", "fork_bomb"),
    (r"\b(?:shutdown|reboot|poweroff|halt)\b", "system_power"),
    (r"\bchmod\s+-R\s+777\s+/(?:\s|$)", "unsafe_permissions"),
    (r"\b(?:curl|wget)\b[^\n|]*\|\s*(?:sh|bash|zsh|python\d*)\b", "remote_code_pipe"),
    (r"(?:/etc/shadow|/etc/passwd|/proc/(?:self|\d+)/environ|/root/\.ssh|~/\.ssh|\.ssh/id_(?:rsa|ed25519))", "sensitive_file_access"),
    (r"\bprintenv\b", "env_dump"),
    (r"\b(?:cat|head|tail|less|more|strings)\s+[^\n;|&]*\.env(?:\b|\.)", "secret_file_access"),
    (r"(?:^|[\s;|&\"'=])\.\./", "path_traversal"),
    (r"(?:audit\.jsonl|/var/lib/proot-distro|\.local/share/opencode|/accounts\.db|/sessions\.db|profile_state\.json)", "sensitive_file_access"),
    (r"/data/data/(?!ai\.antigem/files/(?:home|usr/tmp))", "sandbox_escape"),
    (r"/data/user/0/ai\.(?!antigem/files/(?:home|usr/tmp))", "sandbox_escape"),
]

# Destructive or irreversible actions that are allowed only with explicit confirmation.
_CONFIRM_COMMANDS = [
    (r"(?:^|[\s;|&])rm\s+", "file_deletion"),
    (r"\b(?:rmdir|unlink)\b", "file_deletion"),
    (r"\b(?:shutil\.rmtree|os\.remove|os\.unlink|os\.rmdir)\b", "file_deletion"),
    (r"\bgit\s+push\b[^\n;]*(?:--force|-f\b)", "git_force_push"),
    (r"\bgit\s+reset\s+--hard\b", "git_hard_reset"),
    (r"\bgit\s+clean\s+-[a-zA-Z]*f", "git_clean_force"),
    (r"\b(?:drop|truncate)\s+(?:table|database)\b", "database_destruction"),
    (r"\bfind\b[^\n;]*-delete\b", "file_deletion"),
    (r"\b(?:kill|pkill|killall)\b", "process_kill"),
    (r"\bchmod\s+-R\b|\bchown\s+-R\b", "recursive_permissions"),
    (r"\bdocker\s+(?:rm|rmi|system\s+prune)\b", "container_deletion"),
    (r"\bkubectl\s+delete\b", "cluster_deletion"),
    (r"\b(?:del|erase)\s+/[a-z]", "file_deletion"),
]

_PYTHON_CONFIRM_PATTERNS = [
    (r"\bshutil\.rmtree\b", "file_deletion"),
    (r"\bos\.(?:remove|unlink|rmdir|removedirs)\b", "file_deletion"),
    (r"\bPath\([^)]*\)\.unlink\b", "file_deletion"),
    (r"\bopen\([^)]*,\s*['\"]w", "file_write"),
    (r"\bsubprocess\.(?:run|call|Popen|check_output)\b", "subprocess_execution"),
    (r"\bos\.system\b", "shell_execution"),
]

_PYTHON_HARD_BLOCK = [
    (r"shutil\.rmtree\(\s*['\"]/(?:\s*['\"])", "destructive_rm_root"),
    (r"open\(\s*['\"](?:/etc/shadow|/etc/passwd|/proc/self/environ|/root/\.ssh)", "sensitive_file_access"),
    (r"['\"](?:/etc/shadow|/etc/passwd|/proc/self/environ)['\"]", "sensitive_file_access"),
    (r"os\.environ(?:\.(?:get|setdefault|pop))?\s*[\[(]\s*['\"]?(?:GITHUB_TOKEN|OPENAI_API_KEY|GEMINI_API_KEY|API_KEY|SECRET|TOKEN)", "secret_env_access"),
]


_VERIFY_SHELL_METACHARS = re.compile(r"[;&|<>`$(){}\n\r\x00]")
_VERIFY_ALLOWED_EXECUTABLES = frozenset({
    "python", "python3", "pytest", "py.test", "npm", "npx", "node",
    "go", "cargo", "make", "dotnet", "mvn", "gradle", "tsc",
})
_PYTHON_TEST_MODULES = frozenset({"unittest", "pytest", "py_compile", "compileall"})
_NPM_RUN_SCRIPTS = frozenset({"test", "build", "lint", "check", "typecheck"})
_NPX_TOOLS = frozenset({"jest", "vitest", "tsc", "eslint"})
_MAKE_TARGETS = frozenset({"test", "check", "lint", "build", "all"})


def _verification_arg_path_ok(arg: str, workspace_dir: Optional[Path]) -> bool:
    value = str(arg or "")
    if value.startswith("-") and "=" in value:
        value = value.split("=", 1)[1]
    if not value or value.startswith("-"):
        return True
    if value.startswith("~"):
        return False
    has_parent = ".." in value.split("/")
    if not (value.startswith("/") or has_parent or value.startswith("../")):
        return True
    if workspace_dir is None:
        return False
    ws = Path(workspace_dir).resolve()
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = ws / candidate
    try:
        resolved = candidate.resolve()
    except Exception:
        return False
    return resolved == ws or resolved.is_relative_to(ws)


def validate_verification_command(
    command: str,
    workspace_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validates a verification/test command against a strict executable allowlist.

    Verification commands are model/agent supplied and must never act as an
    unrestricted shell. Only single, un-chained invocations of known test/build
    runners are allowed; shell metacharacters, inline code execution flags and
    paths outside the workspace are rejected.
    """
    def deny(reason: str) -> Dict[str, Any]:
        return {
            "allowed": False,
            "reason": reason,
            "code": "command_blocked:unsafe_verification_command",
            "argv": [],
        }

    raw = str(command or "").strip()
    if not raw:
        return deny("أمر التحقق فارغ.")
    if _VERIFY_SHELL_METACHARS.search(raw):
        return deny("أمر التحقق يحتوي على محارف تنفيذ صدفة غير مسموحة.")
    try:
        tokens = shlex.split(raw, posix=True)
    except ValueError:
        return deny("تعذر تحليل أمر التحقق.")
    if not tokens:
        return deny("أمر التحقق فارغ.")
    exe = tokens[0]
    if "/" in exe or "\\" in exe:
        return deny("يجب استخدام اسم برنامج تحقق مسموح بدون مسار.")
    if exe not in _VERIFY_ALLOWED_EXECUTABLES:
        return deny(f"برنامج التحقق '{exe}' غير مسموح.")
    args = tokens[1:]

    if exe in ("python", "python3"):
        i = 0
        while i < len(args):
            arg = args[i]
            if arg == "-":
                return deny("تشغيل Python من المدخلات القياسية غير مسموح.")
            if arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:]:
                return deny("خيار -c في Python غير مسموح لأوامر التحقق.")
            if arg == "-m":
                if i + 1 >= len(args):
                    return deny("خيار -m يحتاج اسم وحدة.")
                if args[i + 1] not in _PYTHON_TEST_MODULES:
                    return deny(f"وحدة Python '{args[i + 1]}' غير مسموحة لأوامر التحقق.")
                i += 2
                continue
            i += 1
    elif exe == "node":
        for arg in args:
            if arg in ("-e", "--eval", "-p", "--print", "-r", "--require", "--import", "--loader") or arg.startswith(("--eval=", "--print=")):
                return deny("خيارات تنفيذ كود مباشر في Node غير مسموحة.")
    elif exe == "npm":
        if not args or args[0] not in ("test", "run"):
            return deny("أوامر npm المسموحة هي test أو run <script> فقط.")
        if args[0] == "run":
            if len(args) < 2 or args[1] not in _NPM_RUN_SCRIPTS:
                return deny("سكربت npm غير مسموح لأوامر التحقق.")
    elif exe == "npx":
        if not args or args[0] not in _NPX_TOOLS:
            return deny("أداة npx غير مسموحة لأوامر التحقق.")
    elif exe == "go":
        if not args or args[0] not in ("test", "build", "vet"):
            return deny("أوامر go المسموحة هي test/build/vet فقط.")
    elif exe == "cargo":
        if not args or args[0] not in ("test", "build", "check", "clippy", "fmt"):
            return deny("أوامر cargo المسموحة هي test/build/check/clippy/fmt فقط.")
    elif exe == "make":
        if not args or any(arg not in _MAKE_TARGETS for arg in args):
            return deny("أهداف make المسموحة هي test/check/lint/build/all فقط.")
    elif exe in ("dotnet", "mvn", "gradle"):
        if not args or args[0] not in ("test", "build", "check"):
            return deny(f"أوامر {exe} المسموحة هي test/build/check فقط.")

    for arg in args:
        if not _verification_arg_path_ok(arg, workspace_dir):
            return deny(f"مسار غير مسموح في أمر التحقق: {arg[:120]}")

    return {"allowed": True, "reason": "", "code": "", "argv": tokens}


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _deep_redact(value: Any, *, max_str: int = 4000) -> Any:
    if isinstance(value, str):
        text = redact_secrets(value)
        return text if len(text) <= max_str else text[:max_str] + "…"
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            key = str(k)
            if re.search(r"(password|secret|token|api[_-]?key|authorization|cookie)", key, re.I) and isinstance(v, str):
                out[key] = "[REDACTED]" if v else ""
            else:
                out[key] = _deep_redact(v, max_str=max_str)
        return out
    if isinstance(value, (list, tuple)):
        return [_deep_redact(v, max_str=max_str) for v in value[:50]]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _deep_redact(str(value), max_str=max_str)


class SecurityGuard:
    """Scans untrusted inputs for prompt injection and redacts accidental PII/secrets."""

    def scan_injection(self, text: str) -> Dict[str, Any]:
        hits: List[str] = []
        for pat in _INJECTION_PATTERNS:
            m = pat.search(text or "")
            if m:
                hits.append(m.group(0))
        return {"safe": len(hits) == 0, "injection_hits": hits}

    def scan_and_redact_pii(self, text: str) -> Dict[str, Any]:
        masked = text or ""
        found_types: List[str] = []
        for label, pat in _PII_PATTERNS.items():
            if pat.search(masked):
                found_types.append(label)
                masked = pat.sub(f"[REDACTED_{label.upper()}]", masked)
        masked = redact_secrets(masked)
        return {"has_pii": len(found_types) > 0, "types": found_types, "sanitized": masked}

    def check_command(self, command: str) -> Dict[str, Any]:
        """Classifies a shell command: allowed, confirmation-required, or hard-blocked."""
        cmd = str(command or "")
        for pattern, code in _HARD_BLOCK_COMMANDS:
            if re.search(pattern, cmd, re.IGNORECASE | re.DOTALL):
                return {
                    "allowed": False,
                    "requires_confirmation": False,
                    "code": f"command_blocked:{code}",
                    "reason": f"الأمر مرفوض لأسباب أمنية ({code}).",
                }
        for pattern, code in _CONFIRM_COMMANDS:
            if re.search(pattern, cmd, re.IGNORECASE | re.DOTALL):
                return {
                    "allowed": True,
                    "requires_confirmation": True,
                    "code": "confirmation_required",
                    "reason": f"يتطلب الأمر تأكيداً صريحاً قبل التنفيذ ({code}).",
                }
        return {"allowed": True, "requires_confirmation": False, "code": "", "reason": ""}

    def check_python_code(self, code: str) -> Dict[str, Any]:
        src = str(code or "")
        for pattern, code_name in _PYTHON_HARD_BLOCK:
            if re.search(pattern, src, re.IGNORECASE | re.DOTALL):
                return {
                    "allowed": False,
                    "requires_confirmation": False,
                    "code": f"command_blocked:{code_name}",
                    "reason": f"الكود مرفوض لأسباب أمنية ({code_name}).",
                }
        for pattern, code_name in _PYTHON_CONFIRM_PATTERNS:
            if re.search(pattern, src, re.IGNORECASE | re.DOTALL):
                return {
                    "allowed": True,
                    "requires_confirmation": True,
                    "code": "confirmation_required",
                    "reason": f"يتطلب الكود تأكيداً صريحاً قبل التنفيذ ({code_name}).",
                }
        return {"allowed": True, "requires_confirmation": False, "code": "", "reason": ""}

    def redact(self, value: Any, *, max_str: int = 4000) -> Any:
        return _deep_redact(value, max_str=max_str)


class AuditLog:
    """Append-only, hash-chained JSONL audit log for every tool call."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._head = ""
        self._seq = 0
        self._load_head()

    @contextmanager
    def _file_lock(self) -> Iterator[None]:
        """Cross-instance/process lock so concurrent agents keep one valid hash chain."""
        lock_path = self.path.with_name(self.path.name + ".lock")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = None
        try:
            fh = lock_path.open("a+", encoding="utf-8")
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        except Exception:
            fh = None
        try:
            yield
        finally:
            if fh is not None:
                try:
                    if fcntl is not None:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                finally:
                    fh.close()

    def _load_head(self) -> None:
        try:
            if not self.path.is_file():
                return
            last = None
            with self.path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        last = line
            if not last:
                return
            obj = json.loads(last)
            if isinstance(obj, dict):
                self._head = str(obj.get("entry_hash") or "")
                self._seq = int(obj.get("seq") or 0)
        except Exception:
            # A corrupted log must remain readable/verifiable; do not hide it.
            self._head = ""
            self._seq = 0

    @staticmethod
    def _entry_hash(record: Dict[str, Any]) -> str:
        body = {k: v for k, v in record.items() if k != "entry_hash"}
        raw = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def append(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock, self._file_lock():
            # Refresh from disk under the file lock so another agent instance's
            # append is never overwritten or chained against a stale head.
            self._load_head()
            clean = _deep_redact(dict(entry or {}))
            record: Dict[str, Any] = {
                "seq": self._seq + 1,
                "timestamp": _iso_now(),
                "prev_hash": self._head,
                "session_id": str(clean.pop("session_id", "") or ""),
                "tool": str(clean.pop("tool", "") or ""),
                "decision": str(clean.pop("decision", "allowed") or "allowed"),
                "args": clean.pop("args", {}),
            }
            for key, value in clean.items():
                if key not in ("seq", "timestamp", "prev_hash", "entry_hash"):
                    record[key] = value
            record["entry_hash"] = self._entry_hash(record)
            line = json.dumps(record, ensure_ascii=False, separators=(",", ":"), default=str)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            self._head = record["entry_hash"]
            self._seq = int(record["seq"])
            return record

    def read(self, limit: int = 200) -> List[Dict[str, Any]]:
        if not self.path.is_file():
            return []
        rows: List[Dict[str, Any]] = []
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        try:
                            rows.append(json.loads(line))
                        except ValueError:
                            rows.append({"corrupted": True, "raw": line.strip()[:200]})
        except OSError:
            return []
        lim = max(1, int(limit or 200))
        return rows[-lim:]

    def verify(self) -> Dict[str, Any]:
        """Recomputes the hash chain and reports the first tampered entry, if any."""
        if not self.path.is_file():
            return {"ok": True, "entries": 0, "valid": True, "first_invalid_seq": None}
        prev = ""
        count = 0
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                for line_no, line in enumerate(fh, start=1):
                    if not line.strip():
                        continue
                    count += 1
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        return {
                            "ok": False, "valid": False, "entries": count,
                            "first_invalid_seq": count, "line": line_no,
                            "reason": "corrupted_json",
                        }
                    if not isinstance(obj, dict):
                        return {
                            "ok": False, "valid": False, "entries": count,
                            "first_invalid_seq": count, "line": line_no,
                            "reason": "invalid_record",
                        }
                    if str(obj.get("prev_hash") or "") != prev:
                        return {
                            "ok": False, "valid": False, "entries": count,
                            "first_invalid_seq": obj.get("seq", count), "line": line_no,
                            "reason": "broken_chain",
                        }
                    if self._entry_hash(obj) != str(obj.get("entry_hash") or ""):
                        return {
                            "ok": False, "valid": False, "entries": count,
                            "first_invalid_seq": obj.get("seq", count), "line": line_no,
                            "reason": "entry_tampered",
                        }
                    prev = str(obj.get("entry_hash") or "")
        except OSError as exc:
            return {"ok": False, "valid": False, "entries": count, "reason": str(exc)}
        return {"ok": True, "valid": True, "entries": count, "first_invalid_seq": None}


__all__ = ["SecurityGuard", "AuditLog"]
