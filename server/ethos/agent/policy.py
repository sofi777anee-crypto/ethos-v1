"""Core Execution Policy: per-tool/path/network/env permissions, dangerous-action confirmations, and secret redaction."""

from dataclasses import dataclass, field
import fnmatch
import os
from pathlib import Path
import posixpath
import re
from typing import Any, Callable, Dict, Iterable, Optional, Set
import urllib.parse


_SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]{16,}=*"),
    re.compile(r"(?i)((?:api[_-]?key|password|passwd|secret|access[_-]?token|refresh[_-]?token|auth[_-]?token)\s*[:=]\s*['\"]?)([^\s'\",;]{6,})"),
]

_DEFAULT_DENIED_PATH_PATTERNS = frozenset({
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "id_rsa", "id_ed25519",
    ".ssh", ".ssh/*", "*.ssh/*", ".aws", ".aws/*", "*.aws/*",
    ".git/config", "*.git/config", ".netrc", "credentials", "credentials.json",
})

_DEFAULT_DENIED_ENV_VARS = frozenset({
    "PATH", "HOME", "SHELL", "USER", "LOGNAME", "PYTHONPATH", "LD_PRELOAD",
    "BASH_ENV", "ENV", "IFS", "PWD", "OLDPWD", "TMPDIR",
})

_PATH_ARG_KEYS = (
    "path", "file_path", "repo_dir", "source_dir", "subdir", "target_dir",
    "target_path", "filename", "output_path", "dir", "folder",
)
_URL_ARG_KEYS = ("url", "repo_url", "endpoint", "webhook", "base_url", "api_url")
_COMMAND_ARG_KEYS = ("command", "test_command", "verify_command")
_NETWORK_TOOLS = frozenset({
    "browse_url", "web_search", "deep_research", "http_api_request", "git_clone",
    "crawl_markdown", "youtube_get_transcript", "google_gmail_list", "google_gmail_send",
    "google_drive_list", "google_docs_create", "google_sheets_read", "google_sheets_write",
    "google_calendar_list_events", "google_calendar_create_event", "google_tasks_list",
    "google_tasks_create", "public_preview_start", "connector_trigger_zapier",
})
_DANGEROUS_TOOLS = {
    "google_gmail_send": "إرسال بريد إلكتروني",
    "send_email": "إرسال بريد إلكتروني",
    "email_send": "إرسال بريد إلكتروني",
    "mail_ethos_send": "إرسال بريد إلكتروني",
    "public_preview_start": "نشر رابط عام على الإنترنت",
}


def redact_secrets(text: str) -> str:
    """Masks accidental API keys, tokens, passwords, or private keys in outputs/traces."""
    masked = str(text or "")
    for pat in _SECRET_PATTERNS:
        if pat.groups >= 2:
            masked = pat.sub(r"\1[REDACTED]", masked)
        elif pat.groups == 1:
            masked = pat.sub(r"\1[REDACTED]", masked)
        else:
            masked = pat.sub("[REDACTED]", masked)
    return masked


def _path_matches(rel: str, patterns: Iterable[str]) -> bool:
    clean = str(rel or "").replace("\\", "/").lstrip("/")
    if not clean:
        return False
    base = posixpath.basename(clean)
    segments = [s for s in clean.split("/") if s]
    for raw in patterns or ():
        pat = str(raw or "").replace("\\", "/").strip("/")
        if not pat:
            continue
        if fnmatch.fnmatch(clean, pat) or fnmatch.fnmatch(base, pat):
            return True
        if "/" in pat and fnmatch.fnmatch(clean, "*/" + pat):
            return True
        if any(fnmatch.fnmatch(seg, pat) for seg in segments):
            return True
    return False


def _host_matches(host: str, domain: str) -> bool:
    h = (host or "").lower().strip(".")
    d = (domain or "").lower().strip(".").lstrip("*.")
    if not h or not d:
        return False
    return h == d or h.endswith("." + d)


@dataclass
class ToolPolicy:
    """Enforces tool access control, path/network/env permissions and dangerous-action confirmation."""

    allowed_tools: Optional[Set[str]] = None
    denied_tools: Set[str] = field(default_factory=set)
    max_calls_per_turn: Optional[int] = None  # None = unlimited tool calls per turn
    redact_output_secrets: bool = True

    # Folder permissions (workspace-relative prefixes); None = any path inside workspace.
    allowed_paths: Optional[Set[str]] = None
    denied_paths: Set[str] = field(default_factory=lambda: set(_DEFAULT_DENIED_PATH_PATTERNS))
    # Network permissions.
    network_enabled: bool = True
    allowed_domains: Optional[Set[str]] = None
    denied_domains: Set[str] = field(default_factory=set)
    # Environment variable permissions for token_env parameters.
    allowed_env_vars: Optional[Set[str]] = None
    denied_env_vars: Set[str] = field(default_factory=lambda: set(_DEFAULT_DENIED_ENV_VARS))
    # Explicit confirmation before dangerous actions.
    require_confirmation: bool = True
    confirmation_handler: Optional[Callable[[str, Dict[str, Any], str], bool]] = None
    # Interactive chat turns may auto-approve confirmation-gated actions while
    # hard blocks, cron jobs, and subagents remain fail-closed.
    auto_approve_dangerous: bool = False

    def is_allowed(self, tool_name: str) -> tuple[bool, str]:
        if tool_name in self.denied_tools:
            return False, f"Tool '{tool_name}' is denied by active policy."
        if self.allowed_tools is not None and tool_name not in self.allowed_tools:
            return False, f"Tool '{tool_name}' is not in the allowed_tools policy."
        return True, ""

    # ------------------------------------------------------------------
    # Detailed call evaluation
    # ------------------------------------------------------------------
    def _check_path_value(self, raw_value: Any, workspace_dir: Optional[Path]) -> Optional[Dict[str, str]]:
        raw = str(raw_value or "").strip()
        if not raw or raw == ".":
            rel = "."
        else:
            if "\x00" in raw:
                return {"code": "path_not_allowed", "reason": "المسار يحتوي على محارف غير صالحة."}
            if workspace_dir is not None:
                ws = Path(workspace_dir).resolve()
                candidate = Path(raw).expanduser()
                if not candidate.is_absolute():
                    candidate = ws / candidate
                try:
                    resolved = candidate.resolve()
                except Exception:
                    return {"code": "path_not_allowed", "reason": f"تعذر التحقق من المسار: {raw[:120]}"}
                if not resolved.is_relative_to(ws):
                    return {
                        "code": "path_not_allowed",
                        "reason": "الوصول خارج مساحة العمل مرفوض (path traversal).",
                    }
                rel = resolved.relative_to(ws).as_posix()
            else:
                if os.path.isabs(raw) or raw.startswith(("~", "\\")):
                    return {"code": "path_not_allowed", "reason": "المسارات المطلقة غير مسموحة."}
                norm = posixpath.normpath(raw.replace("\\", "/"))
                if norm == ".." or norm.startswith("../"):
                    return {"code": "path_not_allowed", "reason": "محاولة تجاوز مسار مرفوضة (path traversal)."}
                rel = norm
        if _path_matches(rel, self.denied_paths):
            return {
                "code": "sensitive_path_denied",
                "reason": f"الوصول إلى ملف حساس مرفوض: {rel}",
            }
        if self.allowed_paths is not None and rel != ".":
            allowed = [str(p).replace("\\", "/").strip("/") for p in self.allowed_paths]
            if not any(rel == p or rel.startswith(p + "/") or p in ("", ".") for p in allowed):
                return {
                    "code": "path_not_allowed",
                    "reason": f"المسار {rel} خارج المجلدات المسموحة ({sorted(allowed)}).",
                }
        return None

    def evaluate_call(
        self,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        *,
        workspace_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Returns {allowed, requires_confirmation, code, reason} for a tool invocation."""
        args = arguments if isinstance(arguments, dict) else {}
        allowed, reason = self.is_allowed(tool_name)
        if not allowed:
            return {
                "allowed": False, "requires_confirmation": False,
                "code": "permission_denied", "reason": reason,
            }

        # 1) Folder/path permissions (and traversal/sensitive-file protection).
        for key in _PATH_ARG_KEYS:
            if key not in args:
                continue
            value = args.get(key)
            if isinstance(value, (list, tuple)):
                values = value
            else:
                values = [value]
            for item in values:
                if item is None or str(item).strip() == "":
                    continue
                if key in ("filename", "output_path") and "/" not in str(item) and "\\" not in str(item):
                    problem = self._check_path_value(str(item), None)
                else:
                    problem = self._check_path_value(item, workspace_dir)
                if problem:
                    return {"allowed": False, "requires_confirmation": False, **problem}

        # 2) Patch headers must not escape the workspace.
        patch_text = str(args.get("patch") or "")
        if patch_text:
            for line in patch_text.splitlines():
                if line.startswith(("+++ ", "--- ", "diff --git ")):
                    parts = [p for p in line.split() if p not in ("+++", "---", "diff", "git")]
                    for part in parts:
                        candidate = part[2:] if part.startswith(("a/", "b/")) else part
                        if candidate == "/dev/null":
                            continue
                        if candidate.startswith("/") or ".." in Path(candidate).parts:
                            return {
                                "allowed": False, "requires_confirmation": False,
                                "code": "path_not_allowed",
                                "reason": f"مسار في الـ patch غير مسموح: {candidate[:120]}",
                            }

        # 3) Environment variable permissions for token_env.
        token_env = str(args.get("token_env") or "").strip()
        if token_env:
            if token_env in self.denied_env_vars:
                return {
                    "allowed": False, "requires_confirmation": False,
                    "code": "env_not_allowed",
                    "reason": f"متغير البيئة {token_env} محظور بواسطة السياسة.",
                }
            if self.allowed_env_vars is not None and token_env not in self.allowed_env_vars:
                return {
                    "allowed": False, "requires_confirmation": False,
                    "code": "env_not_allowed",
                    "reason": f"متغير البيئة {token_env} غير موجود في قائمة المتغيرات المسموحة.",
                }

        # 4) Network permissions.
        if tool_name in _NETWORK_TOOLS:
            if not self.network_enabled:
                return {
                    "allowed": False, "requires_confirmation": False,
                    "code": "network_not_allowed",
                    "reason": "الوصول إلى الشبكة معطّل بواسطة السياسة.",
                }
            urls = [str(args.get(k) or "").strip() for k in _URL_ARG_KEYS if args.get(k)]
            # git_clone supports local bare repositories (no scheme / file path).
            local_git = (
                tool_name == "git_clone" and urls and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", urls[0])
                and not re.match(r"^[^/\s]+@[^/\s]+:", urls[0])
            )
            if self.allowed_domains is not None and not local_git:
                if not urls:
                    return {
                        "allowed": False, "requires_confirmation": False,
                        "code": "network_not_allowed",
                        "reason": "الأداة تتطلب شبكة لكن قائمة النطاقات المسموحة لا تسمح بها دون عنوان محدد.",
                    }
                for url in urls:
                    parsed = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
                    if parsed.scheme not in ("http", "https"):
                        return {
                            "allowed": False, "requires_confirmation": False,
                            "code": "network_not_allowed",
                            "reason": f"مخطط العنوان {parsed.scheme or 'unknown'} غير مسموح.",
                        }
                    host = parsed.hostname or ""
                    if not any(_host_matches(host, d) for d in self.allowed_domains):
                        return {
                            "allowed": False, "requires_confirmation": False,
                            "code": "network_not_allowed",
                            "reason": f"النطاق {host or url[:80]} غير موجود في قائمة النطاقات المسموحة.",
                        }
            for url in urls:
                parsed = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
                host = parsed.hostname or ""
                if any(_host_matches(host, d) for d in self.denied_domains):
                    return {
                        "allowed": False, "requires_confirmation": False,
                        "code": "network_not_allowed",
                        "reason": f"النطاق {host} محظور بواسطة السياسة.",
                    }
            # Option injection through URLs/branches is rejected.
            for url in urls:
                if url.startswith("-") or any(ch in url for ch in ("\n", "\r", "\x00")):
                    return {
                        "allowed": False, "requires_confirmation": False,
                        "code": "invalid_argument",
                        "reason": "عنوان غير صالح يحتوي على محارف خطرة.",
                    }
        if tool_name in ("git_clone", "git_commit_and_push") and str(args.get("branch") or "").strip().startswith("-"):
            return {
                "allowed": False, "requires_confirmation": False,
                "code": "invalid_argument", "reason": "اسم الفرع لا يمكن أن يبدأ بشرطة.",
            }
        if tool_name == "git_clone":
            repo_url = str(args.get("repo_url") or "").strip()
            if repo_url.startswith("-") or any(ch in repo_url for ch in ("\n", "\r", "\x00", " ")):
                return {
                    "allowed": False, "requires_confirmation": False,
                    "code": "invalid_argument", "reason": "رابط المستودع غير صالح.",
                }

        # 5) Command / code security classification.
        from .security import SecurityGuard, validate_verification_command  # lazy import to avoid a circular dependency
        guard = SecurityGuard()
        confirm_reason = ""
        for key in _COMMAND_ARG_KEYS:
            cmd = str(args.get(key) or "")
            if not cmd.strip():
                continue
            if key in ("verify_command", "test_command"):
                check = validate_verification_command(cmd, workspace_dir=workspace_dir)
                if not check.get("allowed"):
                    return {
                        "allowed": False, "requires_confirmation": False,
                        "code": check.get("code") or "command_blocked:unsafe_verification_command",
                        "reason": check.get("reason") or "أمر التحقق غير مسموح.",
                    }
            decision = guard.check_command(cmd)
            if not decision["allowed"]:
                return {
                    "allowed": False, "requires_confirmation": False,
                    "code": decision["code"], "reason": decision["reason"],
                }
            if workspace_dir is not None:
                ws_str = str(Path(workspace_dir).resolve())
                for path_token in re.findall(r"(?<![\w.-])(/(?:data|storage|sdcard)/[^\s'\"`;|&)]+)", cmd):
                    cleaned = path_token.rstrip(",.")
                    if not (cleaned == ws_str or cleaned.startswith(ws_str + "/")):
                        return {
                            "allowed": False, "requires_confirmation": False,
                            "code": "path_not_allowed",
                            "reason": f"الأمر يشير إلى مسار خارج مساحة العمل: {cleaned[:160]}",
                        }
            if decision["requires_confirmation"] and not confirm_reason:
                confirm_reason = decision["reason"]
        code_text = str(args.get("code") or "")
        if tool_name == "run_python_code" and code_text.strip():
            decision = guard.check_python_code(code_text)
            if not decision["allowed"]:
                return {
                    "allowed": False, "requires_confirmation": False,
                    "code": decision["code"], "reason": decision["reason"],
                }
            if decision["requires_confirmation"] and not confirm_reason:
                confirm_reason = decision["reason"]
        for key in ("content", "new_content"):
            text = str(args.get(key) or "")
            if text and tool_name in ("apply_patch", "self_improve_apply") and "rm -rf /" in text:
                return {
                    "allowed": False, "requires_confirmation": False,
                    "code": "command_blocked:destructive_rm_root",
                    "reason": "المحتوى يحتوي على أمر تدميري مرفوض.",
                }

        # 6) Dangerous tool actions always require explicit confirmation.
        if tool_name in _DANGEROUS_TOOLS and not confirm_reason:
            confirm_reason = f"الإجراء '{tool_name}' يتطلب تأكيداً: {_DANGEROUS_TOOLS[tool_name]}."

        if confirm_reason:
            if not self.require_confirmation:
                return {"allowed": True, "requires_confirmation": False, "code": "", "reason": ""}
            return {
                "allowed": True, "requires_confirmation": True,
                "code": "confirmation_required", "reason": confirm_reason,
            }
        return {"allowed": True, "requires_confirmation": False, "code": "", "reason": ""}
