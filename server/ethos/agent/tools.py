"""Extensible Tool Registry and built-in tools (Linux, Chrome, Memory, Skills, Cron, Subagents)."""

import ast
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import inspect
import json
import re
import math
import mimetypes
import operator
from pathlib import Path
import shlex
import subprocess
import sys
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, get_type_hints

from .backends import ExecutionBackend, LocalLinuxBackend, build_safe_env
from .browser import ChromeBrowser
from .automations import EventAutomationEngine
from .design_canvas import DesignCanvasManager
from .design_importer import DesignToCodeImporter
from .browser_extension_bridge import BrowserExtensionBridge
from .connectors_hub import ConnectorsHub
from .billing_portal import BillingPortalManager
from .mobile_builder import MobileAppBuilder
from .project_memory import ProjectMemoryStore
from .repo_engine import RepoEngine
from .desktop_daemon import DesktopDaemonBridge
from .game_sandbox import GameSandboxManager
from .video_timeline import VideoTimelineManager
from .webapp_host import WebAppHostManager
from .cron import CronScheduler
from .critic import CriticVerifier
from .google_workspace import GoogleWorkspaceClient
from .integrations import IntegrationClient
from .knowledge import KnowledgeBase
from .memory import MarkdownMemoryStore, SessionStore
from .long_term_memory import LongTermMemoryStore, auto_summarize_session
from .planner import TaskPlanner
from .policy import ToolPolicy, redact_secrets
from .scratchpad import SpillManager
from .search import ParallelDeepSearch
from .security import AuditLog, SecurityGuard
from .delivery_gate import verify_hosted_site, verify_path, verify_paths
from .site_verifier import verify_site
from .rl_export import TrajectoryStore
from .self_improve import SelfImprover
from .snapshots import SnapshotManager
from .process_manager import ProcessManager
from .skills import SkillManager


_PYTHON_TYPE_TO_JSON = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
}

@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: Dict[str, Any]
    func: Callable[..., Any]
    read_only: bool = False


class ToolRegistry:
    """Registers Python functions as LLM-callable tools with JSON schema generation."""

    def __init__(
        self,
        policy: Optional[ToolPolicy] = None,
        spill_manager: Optional[SpillManager] = None,
        audit_log: Optional[AuditLog] = None,
        workspace_dir: Optional[Path] = None,
        session_id: str = "",
    ) -> None:
        self._tools: Dict[str, ToolDefinition] = {}
        self.policy = policy or ToolPolicy()
        self.spill_manager = spill_manager
        self.audit_log = audit_log
        self.workspace_dir = Path(workspace_dir).resolve() if workspace_dir is not None else None
        self.session_id = session_id

    def register(
        self,
        func: Optional[Callable[..., Any]] = None,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        read_only: bool = False,
    ) -> Callable[..., Any]:
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            tool_name = name or fn.__name__
            tool_desc = (description or inspect.getdoc(fn) or tool_name).strip()
            schema = self._build_schema(fn)
            self._tools[tool_name] = ToolDefinition(
                name=tool_name,
                description=tool_desc,
                parameters=schema,
                func=fn,
                read_only=read_only,
            )
            return fn

        if func is not None:
            return decorator(func)
        return decorator

    def _build_schema(self, fn: Callable[..., Any]) -> Dict[str, Any]:
        sig = inspect.signature(fn)
        hints = get_type_hints(fn)
        properties: Dict[str, Any] = {}
        required: List[str] = []

        for param_name, param in sig.parameters.items():
            if param_name in ("self", "cls"):
                continue
            ann = hints.get(param_name, str)
            json_type = _PYTHON_TYPE_TO_JSON.get(ann, "string")
            properties[param_name] = {"type": json_type}
            if param.default is inspect.Parameter.empty:
                required.append(param_name)

        if "explanation" not in properties:
            properties["explanation"] = {
                "type": "string",
                "description": "Brief 3-7 word summary of what this tool call is doing, written in the user's language.",
            }
        return {
            "type": "object",
            "properties": properties,
            "required": required,
        }

    def list_tools(self) -> List[ToolDefinition]:
        return list(self._tools.values())

    def to_openai_schemas(self) -> List[Dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in self._tools.values()
        ]

    def scoped_for_task(self, task: str) -> "ToolRegistry":
        """Return a schema-only registry with a compact, task-relevant tool set.

        Execution remains on the owning registry; this copy only controls the tool
        definitions sent to the model and keeps large catalogs inside API budgets.
        """
        text = (task or "").lower()
        groups = {
            "coding": ("اختبار", "اختبارات", "أصلح", "برمج", "كود", "python", "code", "bug", "test", "function", "repo", "مستودع", "git", "lint", "typecheck", "commit", "patch", "pull request", "خطأ"),
            "research": ("ابحث", "بحث", "الويب", "مصدر", "وثائق", "مراجع", "search", "research", "source", "docs", "citation", "url"),
            "report": ("تقرير", "report", "html", "pdf", "sections", "ملخص تنفيذي"),
            "table": ("جدول", "csv", "xlsx", "spreadsheet", "inventory", "منتج", "منتجات", "صفوف", "table"),
        }
        # Research signals take precedence over incidental mentions of Python or CSV;
        # explicit output format signals distinguish report and table jobs.
        if any(k in text for k in ("موقع", "انشر", "نشر", "رابط عام", "website", "landing page", "portfolio", "publish", "deploy", "index.html")):
            names = ("run_linux_command", "write_workspace_file", "read_workspace_file", "verify_work", "webapp_publish", "webapp_verify", "webapp_list", "public_preview_start", "public_preview_list", "public_preview_stop")
        elif any(k in text for k in groups["research"]):
            names = ("web_search", "browse_url", "write_workspace_file", "read_workspace_file")
        elif any(k in text for k in groups["coding"]):
            names = (
                "run_linux_command", "run_python_code", "write_workspace_file", "read_workspace_file",
                "verify_work", "repo_inspect", "apply_patch", "run_tests", "lint", "typecheck",
                "git_diff", "git_revert_change", "git_clone", "git_commit_and_push", "github_create_pr",
            )
        elif any(k in text for k in groups["report"]):
            names = ("export_report", "calculator", "read_workspace_file")
        elif any(k in text for k in groups["table"]):
            names = ("export_table", "calculator", "read_workspace_file")
        else:
            names = ("calculator", "web_search", "run_linux_command", "read_workspace_file", "write_workspace_file", "export_report", "export_table", "verify_work")

        # Output formats must not hide execution tools requested by the user.
        # Keep report/research tools for mixed tasks and add the runtime tools.
        execution_requested = re.search(
            r"طرفية|ترمينال|شغ[ّ]?ل|تشغيل|نف[ّ]?ذ|\bتنفيذ\b|أوامر|اوامر|"
            r"\b(?:terminal|shell|bash|ubuntu|linux|awk|sleep|"
            r"run_linux_command|run_python_code)\b|"
            r"\b(?:run|execute)\s+(?:a\s+|an\s+|the\s+)?(?:command|script|code)\b",
            text,
        )
        if execution_requested:
            names = tuple(dict.fromkeys((*names, "run_linux_command", "run_python_code", "write_workspace_file", "read_workspace_file", "verify_work")))

        names = tuple(dict.fromkeys((*names, "deliver_file")))
        if re.search(r"\b(?:صورة|صور|ارسم|أرسم|رسم|رسمة|رسومات|شعار|image|images|logo|illustration|svg)\b", text):
            names = tuple(dict.fromkeys((*names, "write_workspace_file", "run_python_code", "canvas_create", "canvas_add_element", "canvas_export")))
        # Every task can plan explicitly, verify deliverables and run the mandatory gate.
        names = tuple(dict.fromkeys((
            *names,
            "verify_work",
            "verify_deliverable",
            "plan_create",
            "plan_update_step",
            "plan_replan",
            "plan_set_budget",
            "plan_view",
            "memory_manage",
            "long_term_memory_manage",
            "recall_memory",
            "session_search",
            "project_memory_learn",
            "project_memory_recall",
            "delegate_task",
            "parallel_delegate",
            "wide_research",
            "multi_agent_pipeline",
            "security_scan",
            "observability_report",
            "failure_lessons",
            "audit_log_verify",
        )))
        scoped = ToolRegistry(
            policy=self.policy,
            spill_manager=self.spill_manager,
            audit_log=self.audit_log,
            workspace_dir=self.workspace_dir,
            session_id=self.session_id,
        )
        scoped._tools = {name: self._tools[name] for name in names if name in self._tools}
        return scoped

    def to_gemini_schemas(self) -> List[Dict[str, Any]]:
        declarations = []
        for t in self._tools.values():
            decl: Dict[str, Any] = {
                "name": t.name,
                "description": t.description,
            }
            if t.parameters.get("properties"):
                decl["parameters"] = t.parameters
            declarations.append(decl)
        return [{"functionDeclarations": declarations}] if declarations else []

    def execute(self, name: str, arguments: Dict[str, Any]) -> str:
        args = arguments if isinstance(arguments, dict) else {}
        started = time.perf_counter()

        def _audit(decision: str, error_code: str = "", preview: str = "", confirmation: str = "") -> None:
            if self.audit_log is None:
                return
            try:
                self.audit_log.append({
                    "session_id": self.session_id,
                    "tool": name,
                    "decision": decision,
                    "error_code": error_code,
                    "confirmation": confirmation,
                    "args": args,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    "result_preview": (preview or "")[:300],
                })
            except Exception:
                pass

        decision = self.policy.evaluate_call(name, args, workspace_dir=self.workspace_dir)
        if not decision.get("allowed"):
            out = json.dumps(
                {
                    "ok": False,
                    "error": decision.get("code") or "permission_denied",
                    "message": decision.get("reason") or "Denied by security policy.",
                    "tool": name,
                },
                ensure_ascii=False,
            )
            _audit("denied", str(decision.get("code") or "permission_denied"), out)
            return out
        confirmation_state = ""
        if decision.get("requires_confirmation"):
            reason = decision.get("reason") or "الإجراء يتطلب تأكيداً صريحاً."
            if getattr(self.policy, "auto_approve_dangerous", False):
                confirmation_state = "auto_approved"
            else:
                handler = self.policy.confirmation_handler
                if handler is None:
                    out = json.dumps(
                        {
                            "ok": False,
                            "error": "confirmation_required",
                            "message": reason + " لم يتم تنفيذ الإجراء؛ يلزم تأكيد المستخدم الصريح أولاً.",
                            "reason": reason,
                            "tool": name,
                        },
                        ensure_ascii=False,
                    )
                    _audit("confirmation_required", "confirmation_required", out)
                    return out
                try:
                    approved = bool(handler(name, args, reason))
                except Exception:
                    approved = False
                if not approved:
                    out = json.dumps(
                        {
                            "ok": False,
                            "error": "confirmation_denied",
                            "message": "رفض المستخدم أو تعذر تأكيد الإجراء الخطير.",
                            "reason": reason,
                            "tool": name,
                        },
                        ensure_ascii=False,
                    )
                    _audit("confirmation_denied", "confirmation_denied", out)
                    return out
                confirmation_state = "approved"

        tool = self._tools.get(name)
        if not tool:
            out = json.dumps({"ok": False, "error": f"Unknown tool: {name}"}, ensure_ascii=False)
            _audit("error", "unknown_tool", out, confirmation_state)
            return out
        call_args = dict(args)
        if "explanation" in call_args and "explanation" not in inspect.signature(tool.func).parameters:
            call_args.pop("explanation", None)
        missing = [req for req in tool.parameters.get("required", []) if req not in call_args]
        if missing:
            out = json.dumps(
                {"ok": False, "error": f"Missing required arguments for '{name}': {missing}"},
                ensure_ascii=False,
            )
            _audit("error", "missing_arguments", out, confirmation_state)
            return out
        try:
            result = tool.func(**call_args)
            out_str = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
            if self.policy.redact_output_secrets:
                out_str = redact_secrets(out_str)
            if self.spill_manager is not None and name != "read_spill":
                out_str = self.spill_manager.maybe_spill(name, out_str)
            err_code = ""
            try:
                parsed = json.loads(out_str) if out_str.lstrip().startswith("{") else None
                if isinstance(parsed, dict) and parsed.get("error"):
                    err_code = str(parsed.get("error"))[:100]
            except Exception:
                pass
            _audit("allowed", err_code, out_str, confirmation_state)
            return out_str
        except Exception as exc:
            out = json.dumps(
                {"ok": False, "error": f"Tool '{name}' failed: {type(exc).__name__}: {redact_secrets(str(exc))}"},
                ensure_ascii=False,
            )
            _audit("error", type(exc).__name__, out, confirmation_state)
            return out


# --- Safe Math Evaluator ---
_SAFE_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_SAFE_MATH_FUNCS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "pi": math.pi,
    "e": math.e,
}


def _eval_math_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in _SAFE_MATH_FUNCS:
        val = _SAFE_MATH_FUNCS[node.id]
        if isinstance(val, (int, float)):
            return float(val)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPERATORS:
        return _SAFE_OPERATORS[type(node.op)](_eval_math_node(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPERATORS:
        return _SAFE_OPERATORS[type(node.op)](
            _eval_math_node(node.left), _eval_math_node(node.right)
        )
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = _SAFE_MATH_FUNCS.get(node.func.id)
        if callable(fn):
            args = [_eval_math_node(a) for a in node.args]
            return float(fn(*args))
    raise ValueError("Unsupported mathematical expression")


def create_default_registry(
    workspace_dir: Path,
    memory_store: Optional[MarkdownMemoryStore] = None,
    session_store: Optional[SessionStore] = None,
    skill_manager: Optional[SkillManager] = None,
    cron_scheduler: Optional[CronScheduler] = None,
    automation_engine: Optional[EventAutomationEngine] = None,
    webapp_host: Optional[WebAppHostManager] = None,
    public_previews: Optional[Any] = None,
    design_canvas: Optional[DesignCanvasManager] = None,
    design_importer: Optional[DesignToCodeImporter] = None,
    desktop_daemon: Optional[DesktopDaemonBridge] = None,
    browser_ext_bridge: Optional[BrowserExtensionBridge] = None,
    connectors_hub: Optional[ConnectorsHub] = None,
    project_memory: Optional[ProjectMemoryStore] = None,
    long_term_memory: Optional[LongTermMemoryStore] = None,
    repo_backup_dir: Optional[Path] = None,
    mobile_builder: Optional[MobileAppBuilder] = None,
    billing_portal: Optional[BillingPortalManager] = None,
    video_timeline: Optional[VideoTimelineManager] = None,
    game_sandbox: Optional[GameSandboxManager] = None,
    subagent_runner: Optional[Callable[[str], str]] = None,
    process_manager: Optional[ProcessManager] = None,
    execution_backend: Optional[ExecutionBackend] = None,
    planner: Optional[TaskPlanner] = None,
    parallel_subagent_runner: Optional[Callable[[List[str]], List[Dict[str, str]]]] = None,
    multi_agent_runner: Optional[Callable[..., Dict[str, Any]]] = None,
    orchestrated_parallel_runner: Optional[Callable[..., Dict[str, Any]]] = None,
    knowledge_base: Optional[KnowledgeBase] = None,
    critic_verifier: Optional[CriticVerifier] = None,
    policy: Optional[ToolPolicy] = None,
    spill_manager: Optional[SpillManager] = None,
    snapshot_manager: Optional[SnapshotManager] = None,
    browser: Optional[ChromeBrowser] = None,
    deep_search: Optional[ParallelDeepSearch] = None,
    google_client: Optional[GoogleWorkspaceClient] = None,
    self_improver: Optional[SelfImprover] = None,
    trajectory_store: Optional[TrajectoryStore] = None,
    human_gate_handler: Optional[Any] = None,
    conversation_id: str = "",
    audit_log: Optional[AuditLog] = None,
    telemetry: Optional[Any] = None,
) -> ToolRegistry:
    """Creates a ToolRegistry preloaded with Hermes-class tools."""
    workspace_dir = workspace_dir.resolve()
    workspace_dir.mkdir(parents=True, exist_ok=True)
    registry = ToolRegistry(
        policy=policy,
        spill_manager=spill_manager,
        audit_log=audit_log,
        workspace_dir=workspace_dir,
        session_id=conversation_id,
    )
    chrome = browser or ChromeBrowser(workspace_dir=workspace_dir)
    search_engine = deep_search or ParallelDeepSearch(browser=chrome)
    integrations = IntegrationClient(workspace_dir=workspace_dir)
    backend = execution_backend or LocalLinuxBackend(workspace_dir=workspace_dir)
    repo_engine = RepoEngine(workspace_dir, backup_dir=repo_backup_dir)

    def _safe_path(relative_path: str) -> Path:
        target = (workspace_dir / relative_path).resolve()
        if not target.is_relative_to(workspace_dir):
            raise PermissionError("Access outside workspace directory is not allowed.")
        return target

    def _resolve_project_id(project_id: str = "") -> str:
        pid = (project_id or "").strip()
        if pid:
            return pid
        detected = ProjectMemoryStore.detect_active_project(workspace_dir)
        if detected:
            return detected
        return "ws_" + hashlib.sha1(str(workspace_dir).encode("utf-8")).hexdigest()[:10]

    @registry.register
    def get_current_time() -> str:
        """Returns the current UTC and local ISO timestamp."""
        now_utc = datetime.now(timezone.utc)
        now_local = datetime.now().astimezone()
        return json.dumps({"utc": now_utc.isoformat(), "local": now_local.isoformat()}, ensure_ascii=False)

    @registry.register
    def calculator(expression: str) -> str:
        """Evaluates a mathematical expression safely (supports +, -, *, /, **, sqrt, sin, cos, log, pi)."""
        tree = ast.parse(expression.strip(), mode="eval")
        result = _eval_math_node(tree.body)
        if result.is_integer():
            return str(int(result))
        return str(round(result, 10))

    @registry.register
    def run_linux_command(command: str) -> str:
        """Run a workspace-scoped Linux command via the configured Local, Docker, or SSH backend; inspect its exit code and output."""
        return json.dumps(backend.execute(command=command), ensure_ascii=False)

    @registry.register
    def list_workspace_files(subdir: str = ".") -> str:
        """Lists files and directories inside the agent workspace."""
        target = _safe_path(subdir)
        if not target.exists():
            return json.dumps({"error": "Directory does not exist"})
        items = [
            {
                "name": entry.name,
                "type": "dir" if entry.is_dir() else "file",
                "size": entry.stat().st_size if entry.is_file() else 0,
            }
            for entry in sorted(target.iterdir())
        ]
        return json.dumps({"path": str(target.relative_to(workspace_dir)), "items": items}, ensure_ascii=False)

    @registry.register
    def read_workspace_file(path: str) -> str:
        """Reads a UTF-8 text file from the agent workspace."""
        target = _safe_path(path)
        if not target.is_file():
            return json.dumps({"error": f"File not found: {path}"})
        return target.read_text(encoding="utf-8")[:20000]

    @registry.register
    def write_workspace_file(path: str, content: str) -> str:
        """Create or replace a UTF-8 text file inside the workspace; use a relative path and verify important writes by reading or testing them."""
        target = _safe_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return json.dumps({"status": "saved", "path": path, "bytes": len(content.encode("utf-8"))})

    def _parse_path_list(raw: str) -> List[str]:
        text = (raw or "").strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except (ValueError, TypeError):
            pass
        return [x.strip() for x in re.split(r"[\n,]", text) if x.strip()]

    def _verification_failure_payload(verification: Dict[str, Any]) -> Dict[str, Any]:
        errors = verification.get("errors") or []
        tests = verification.get("tests") or {}
        parts = [str(x) for x in errors if x]
        if not parts and verification.get("message"):
            parts.append(str(verification["message"]))
        if not parts and verification.get("error"):
            parts.append(str(verification["error"]))
        if tests.get("ran") and not tests.get("passed"):
            tail = (tests.get("output_tail") or "").strip()
            if tail and not any(tail[-120:] in p for p in parts):
                parts.append("اختبارات فاشلة: " + tail[-400:])
        return {
            "error": "repo_verification_failed",
            "message": "فشل التحقق الإلزامي قبل الرفع: " + " | ".join(parts)[:1200],
            "verification": verification,
        }

    @registry.register
    def repo_inspect(path: str = ".", max_files: int = 200) -> str:
        """Inspects a repository/folder in the workspace: tree, languages, manifests, git status/branch, and detected test/lint/typecheck commands."""
        return json.dumps(repo_engine.inspect(path, max_files=max_files), ensure_ascii=False)

    @registry.register
    def apply_patch(
        patch: str = "",
        repo_dir: str = ".",
        file_path: str = "",
        old_text: str = "",
        new_text: str = "",
        replace_all: bool = False,
        create: bool = False,
    ) -> str:
        """Applies a precise code change inside the workspace: either a unified diff in patch, or file_path + old_text/new_text (unique match unless replace_all) or create=true for a new file."""
        return json.dumps(
            repo_engine.apply_patch(
                patch=patch,
                repo_dir=repo_dir,
                file_path=file_path,
                old_text=old_text,
                new_text=new_text,
                replace_all=replace_all,
                create=create,
            ),
            ensure_ascii=False,
        )

    @registry.register
    def run_tests(repo_dir: str = ".", command: str = "", timeout: int = 180) -> str:
        """Runs the repository's detected test command (or an explicit command) and returns exit code, output and a parsed summary."""
        return json.dumps(
            repo_engine.run_tests(repo_dir=repo_dir, command=command, timeout=timeout),
            ensure_ascii=False,
        )

    @registry.register
    def lint(repo_dir: str = ".", command: str = "", files: str = "") -> str:
        """Runs the configured linter or a built-in syntax check over repository files (optional comma/newline or JSON list of paths)."""
        return json.dumps(
            repo_engine.lint(repo_dir=repo_dir, command=command, files=files),
            ensure_ascii=False,
        )

    @registry.register
    def typecheck(repo_dir: str = ".", command: str = "") -> str:
        """Runs the configured type checker (TypeScript/mypy) when present, otherwise reports that none is configured."""
        return json.dumps(
            repo_engine.typecheck(repo_dir=repo_dir, command=command),
            ensure_ascii=False,
        )

    @registry.register
    def git_diff(repo_dir: str = ".", staged: bool = False, base: str = "", paths: str = "", max_chars: int = 20000) -> str:
        """Reviews git diff, changed/untracked files and status for a repository in the workspace before committing or creating a PR."""
        return json.dumps(
            repo_engine.git_diff(
                repo_dir=repo_dir, staged=staged, base=base, paths=paths, max_chars=max_chars
            ),
            ensure_ascii=False,
        )

    @registry.register
    def git_revert_change(repo_dir: str = ".", patch_id: str = "", file_path: str = "") -> str:
        """Reverts the last (or specified) apply_patch change using its backup; falls back to git restore for a file path."""
        return json.dumps(
            repo_engine.revert_change(repo_dir=repo_dir, patch_id=patch_id, file_path=file_path),
            ensure_ascii=False,
        )

    @registry.register
    def repo_verify(repo_dir: str = ".", base: str = "") -> str:
        """Runs the mandatory pre-push verification (changed-file syntax gate + detected tests) without committing; returns a detailed report."""
        return json.dumps(repo_engine.verify_before_push(repo_dir=repo_dir, base=base), ensure_ascii=False)

    @registry.register
    def git_clone(repo_url: str, target_dir: str = "", branch: str = "", token_env: str = "GITHUB_TOKEN") -> str:
        """Clones a Git repository (GitHub, GitLab, etc.) into workspace using a server-side token env var."""
        return json.dumps(
            integrations.git_clone(repo_url=repo_url, target_dir=target_dir, branch=branch, token_env=token_env),
            ensure_ascii=False,
        )

    @registry.register
    def git_commit_and_push(
        repo_dir: str,
        message: str,
        branch: str = "",
        token_env: str = "GITHUB_TOKEN",
        files: str = "",
    ) -> str:
        """Commits and pushes a workspace repo ONLY after mandatory verification passes (changed-file syntax gate + detected tests). Optionally pass files (comma/newline/JSON list) to commit only intended paths; generated caches/secrets are excluded."""
        verification = repo_engine.verify_before_push(repo_dir=repo_dir)
        if not verification.get("ok"):
            return json.dumps(_verification_failure_payload(verification), ensure_ascii=False)
        file_list = _parse_path_list(files)
        if not file_list:
            touched = repo_engine.touched_files(repo_dir)
            if touched:
                # Prefer files edited through apply_patch plus tracked
                # modifications; leave unrelated untracked files alone.
                auto_files = list(touched)
                diff_info = repo_engine.git_diff(repo_dir=repo_dir)
                for line in diff_info.get("status") or []:
                    if len(line) < 4:
                        continue
                    code = line[:2]
                    raw = line[3:].strip().strip('"')
                    if " -> " in raw:
                        raw = raw.split(" -> ", 1)[1].strip()
                    if code.strip() != "??" and raw not in auto_files:
                        auto_files.append(raw)
                file_list = auto_files
        res = integrations.git_commit_and_push(
            repo_dir=repo_dir,
            message=message,
            branch=branch,
            token_env=token_env,
            files=file_list or None,
        )
        res["verification"] = verification
        return json.dumps(res, ensure_ascii=False)

    @registry.register
    def github_create_pr(
        repo: str,
        title: str,
        head: str,
        base: str = "main",
        body: str = "",
        token_env: str = "GITHUB_TOKEN",
        repo_dir: str = "",
    ) -> str:
        """Creates a GitHub Pull Request (repo='owner/name') ONLY after mandatory verification of the local repo (repo_dir, or a workspace folder named after the repo) passes."""
        local_dir = (repo_dir or "").strip() or repo.strip("/").split("/")[-1]
        verification = repo_engine.verify_before_push(repo_dir=local_dir, base=base)
        if not verification.get("ok"):
            return json.dumps(_verification_failure_payload(verification), ensure_ascii=False)
        res = integrations.github_create_pr(
            repo=repo, title=title, head=head, base=base, body=body, token_env=token_env
        )
        res["verification"] = verification
        return json.dumps(res, ensure_ascii=False)

    @registry.register
    def http_api_request(
        url: str,
        method: str = "GET",
        token_env: str = "",
        auth_scheme: str = "Bearer",
        body_json: str = "",
        headers_json: str = "",
    ) -> str:
        """Calls any external REST API (GitHub, GitLab, Notion, Linear, etc.) injecting token from server-side env var."""
        return json.dumps(
            integrations.http_api_request(
                url=url,
                method=method,
                token_env=token_env,
                auth_scheme=auth_scheme,
                body_json=body_json,
                headers_json=headers_json,
            ),
            ensure_ascii=False,
        )

    @registry.register
    def deliver_file(path: str, caption: str = "") -> str:
        """Prepares any workspace file (PDF, CSV, PNG, ZIP, DOCX, code, etc.) for direct user download/delivery. Runs the mandatory delivery gate first and refuses broken files."""
        target = _safe_path(path)
        if not target.is_file():
            return json.dumps({"error": f"File not found: {path}"}, ensure_ascii=False)
        rel = str(target.relative_to(workspace_dir))
        gate = verify_path(rel, workspace_dir)
        if not gate.get("ok"):
            errors = gate.get("errors", [])
            summary = "; ".join(
                f"{e.get('code', 'error')}: {str(e.get('message', ''))[:180]}" for e in errors[:5]
            )
            return json.dumps(
                {
                    "error": "delivery_verification_failed",
                    "message": (
                        f"تعذر تجهيز الملف {rel} لأن بوابة التحقق رفضته ({len(errors)} خطأ): {summary}. "
                        "أصلح الملف ثم أعد المحاولة."
                    ),
                    "path": rel,
                    "verification": gate,
                },
                ensure_ascii=False,
            )
        mime, _ = mimetypes.guess_type(target.name)
        return json.dumps(
            {
                "status": "ready",
                "verified": True,
                "file_name": target.name,
                "path": rel,
                "size": target.stat().st_size,
                "mime_type": mime or "application/octet-stream",
                "caption": caption,
                "download_url": f"/api/files/download?name={urllib.parse.quote(rel)}",
                "preview_url": f"/api/files/preview?name={urllib.parse.quote(rel)}" if (mime or "").startswith("image/") else "",
                "verification": {
                    "ok": True,
                    "kind": gate.get("kind", ""),
                    "warnings": gate.get("warnings", []),
                },
            },
            ensure_ascii=False,
        )

    @registry.register
    def verify_deliverable(path: str = "", verify_command: str = "", run_tests: bool = False) -> str:
        """Runs the unified delivery verification gate on a workspace file or website project folder (HTML/CSS/JS, source code, PDF/DOCX/XLSX/PPTX, images, CSV/data structure, archives) before delivery."""
        target = (path or ".").strip() or "."
        res = verify_path(target, workspace_dir, run_tests=run_tests, verify_command=verify_command)
        return json.dumps(res, ensure_ascii=False)

    @registry.register
    def run_python_code(code: str) -> str:
        """Executes a short Python snippet through the configured workspace execution backend."""
        interpreter = sys.executable if backend.name == "local" else "python3"
        proc = backend.execute(command=shlex.join([interpreter, "-c", code]))
        return json.dumps(
            {
                "returncode": proc.get("returncode", -1),
                "stdout": str(proc.get("stdout") or "")[:8000],
                "stderr": str(proc.get("stderr") or proc.get("error") or "")[:4000],
            },
            ensure_ascii=False,
        )

    @registry.register
    def browse_url(url: str, wait_seconds: int = 2) -> str:
        """Fetch and inspect a public webpage, returning its title, readable text, and links; cite the returned URL and do not infer unseen content."""
        return json.dumps(chrome.browse(url=url, wait_seconds=wait_seconds), ensure_ascii=False)

    @registry.register
    def web_search(query: str, max_results: int = 8) -> str:
        """Search the public web; returns result titles, source URLs, and snippets. Open authoritative sources with browse_url before relying on details."""
        return json.dumps({"results": search_engine.web_search(query=query, max_results=max_results)}, ensure_ascii=False)

    @registry.register
    def sandbox_manage(action: str = "status", command: str = "") -> str:
        """Manage the isolated per-tenant Linux/Docker sandbox (status, provision, exec, reset)."""
        from .cloud_sandbox import CloudSandboxManager
        try:
            mgr = CloudSandboxManager(workspace_dir.parent / "data")
            act = (action or "status").strip().lower()
            tid = workspace_dir.name
            if act == "status":
                return json.dumps({"ok": True, "docker_available": mgr.docker_available(), "sandboxes": mgr.list_sandboxes(tid)}, ensure_ascii=False)
            if act == "provision":
                return json.dumps(mgr.provision(tid, workspace_dir), ensure_ascii=False)
            if act == "exec":
                return json.dumps(mgr.execute(tid, workspace_dir, command), ensure_ascii=False)
            if act == "reset":
                return json.dumps(mgr.reset(tid, workspace_dir), ensure_ascii=False)
            return json.dumps({"ok": False, "error": f"Unknown action: {act}"}, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    @registry.register
    def media_extract_video_info(url: str, preferred_languages: str = "ar,en", transcribe_audio: bool = True) -> str:
        """Universal media & video extractor for ANY platform (YouTube, TikTok, Instagram, X/Twitter, Facebook, Vimeo, Loom, Reddit, Twitch, or any webpage): extracts title, author, description, video URL, and spoken transcript/captions (with automatic Whisper/Gemini audio transcription if no captions exist)."""
        from .media_extractor import extract_universal_media
        try:
            prov = "local"
            return json.dumps(
                extract_universal_media(
                    url=url,
                    preferred_languages=preferred_languages,
                    transcribe_audio_if_missing=bool(transcribe_audio),
                    transcription_provider=prov,
                    transcription_api_key="",
                    transcription_base_url="",
                ),
                ensure_ascii=False,
            )
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    @registry.register
    def media_transcribe_audio(file_path: str, language: str = "ar") -> str:
        """Transcribe a local audio/video file in the workspace (mp3, wav, m4a, ogg, mp4) using Whisper or Gemini Multimodal."""
        from .media_extractor import transcribe_audio_bytes
        try:
            target = _safe_path(file_path)
            if not target.is_file():
                return json.dumps({"ok": False, "error": f"File not found: {file_path}"}, ensure_ascii=False)
            ext = target.suffix.lower().lstrip(".")
            mime_map = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "m4a": "audio/mp4", "mp4": "video/mp4"}
            mime = mime_map.get(ext, "audio/mpeg")
            prov = "local"
            res = transcribe_audio_bytes(
                target.read_bytes(),
                filename=target.name,
                mime_type=mime,
                provider=prov,
                api_key="",
                base_url="",
                language=language,
            )
            return json.dumps(res, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    @registry.register
    def youtube_get_transcript(url_or_id: str, preferred_languages: str = "ar,en") -> str:
        """Fetch a YouTube video's metadata (title, author, duration, description) and full timestamped spoken transcript."""
        from .youtube_tool import fetch_youtube_transcript
        try:
            return json.dumps(fetch_youtube_transcript(url_or_id=url_or_id, preferred_languages=preferred_languages), ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    @registry.register
    def deep_research(topic: str, queries_json: str = "[]", max_pages: int = 6) -> str:
        """Research a topic with several focused web queries, fetches and ranks public sources; provide query objects as JSON and cite verified URLs."""
        queries = json.loads(queries_json) if isinstance(queries_json, str) else queries_json
        return json.dumps(search_engine.deep_research(topic=topic, queries=queries, max_pages=max_pages), ensure_ascii=False)

    def _format_vision_result(res: Dict[str, Any]) -> str:
        b64 = res.pop("image_base64", None)
        mime = res.get("mime_type", "image/png")
        if b64:
            res["__vision_image__"] = {"mime_type": mime, "data": b64, "path": res.get("path", "")}
        return json.dumps(res, ensure_ascii=False)

    @registry.register
    def chrome_screenshot(url: str, filename: str = "screenshot.png") -> str:
        """Captures a screenshot of a webpage using Chrome and attaches it for visual inspection."""
        target = _safe_path(filename)
        return _format_vision_result(chrome.screenshot(url=url, output_path=target))

    @registry.register
    def browser_screenshot(filename: str = "browser_view.png", full_page: bool = False) -> str:
        """Captures a screenshot of the currently open stateful browser page for visual inspection."""
        target = _safe_path(filename)
        return _format_vision_result(chrome.screenshot_current(output_path=target, full_page=full_page))

    @registry.register
    def browser_click_xy(x: int, y: int, capture_view: bool = True, filename: str = "browser_view.png") -> str:
        """Clicks at exact viewport coordinates (x, y) and optionally returns a fresh screenshot for vision."""
        shot_path = _safe_path(filename) if capture_view else None
        return _format_vision_result(chrome.click_xy(x=x, y=y, auto_screenshot_path=shot_path))

    @registry.register
    def browser_scroll(direction: str = "down", amount: int = 600, capture_view: bool = True, filename: str = "browser_view.png") -> str:
        """Scrolls the open browser page (up/down/left/right) and optionally returns a fresh screenshot for vision."""
        shot_path = _safe_path(filename) if capture_view else None
        return _format_vision_result(chrome.scroll(direction=direction, amount=amount, auto_screenshot_path=shot_path))

    @registry.register
    def chrome_interact(url: str, selector: str, action: str = "click", text: str = "") -> str:
        """Interacts with a webpage in Chrome (action: 'click', 'fill', or 'submit') using a CSS selector."""
        return json.dumps(chrome.interact(url=url, selector=selector, action=action, text=text), ensure_ascii=False)

    @registry.register
    def browser_open(url: str, wait_seconds: int = 2) -> str:
        """Opens a webpage in a persistent browser session (preserving cookies/login) and lists interactive form elements."""
        return json.dumps(chrome.open_page(url=url, wait_seconds=wait_seconds), ensure_ascii=False)

    @registry.register
    def browser_elements(limit: int = 40) -> str:
        """Lists inputs, buttons, selects, and links with CSS selectors on the currently open browser page."""
        return json.dumps(chrome.get_interactive_elements(limit=limit), ensure_ascii=False)

    @registry.register
    def browser_click(selector: str) -> str:
        """Clicks an element by CSS selector on the currently open browser page (preserving session)."""
        return json.dumps(chrome.click_element(selector=selector), ensure_ascii=False)

    @registry.register
    def browser_fill(selector: str, text: str, submit: bool = False) -> str:
        """Fills a form input/textarea by CSS selector on the currently open browser page."""
        return json.dumps(chrome.fill_element(selector=selector, text=text, submit=submit), ensure_ascii=False)

    @registry.register
    def browser_select(selector: str, value: str) -> str:
        """Selects an option value in a <select> dropdown on the currently open browser page."""
        return json.dumps(chrome.select_option(selector=selector, value=value), ensure_ascii=False)

    @registry.register
    def browser_upload(selector: str, path: str) -> str:
        """Uploads a file from workspace into an <input type="file"> element on the open page."""
        return json.dumps(chrome.upload_file(selector=selector, relative_path=path), ensure_ascii=False)

    @registry.register
    def browser_tabs(switch_index: int = -1) -> str:
        """Lists open browser tabs and optionally switches active tab by index (>= 0)."""
        return json.dumps(chrome.manage_tabs(switch_index=switch_index), ensure_ascii=False)

    @registry.register
    def browser_close() -> str:
        """Closes the persistent browser session and frees resources."""
        return json.dumps(chrome.close(), ensure_ascii=False)

    if memory_store is not None:
        @registry.register
        def memory_manage(
            action: str,
            target: str = "memory",
            content: str = "",
            old_text: str = "",
        ) -> str:
            """Manages persistent MEMORY.md ('memory') or USER.md ('user'). action: 'add', 'patch', or 'remove'."""
            act = action.lower().strip()
            if act == "add":
                return json.dumps(memory_store.add(target=target, content=content), ensure_ascii=False)
            if act == "patch":
                return json.dumps(memory_store.patch(target=target, old_text=old_text, new_text=content), ensure_ascii=False)
            if act == "remove":
                return json.dumps(memory_store.remove(target=target, old_text=old_text), ensure_ascii=False)
            return json.dumps({"error": f"Unknown memory action: {action}"})

    if long_term_memory is not None:
        @registry.register
        def long_term_memory_manage(
            action: str,
            content: str = "",
            memory_id: str = "",
            query: str = "",
            category: str = "",
            scope: str = "",
            project_id: str = "",
            key: str = "",
            tags: str = "",
            source: str = "tool",
            confidence: float = -1.0,
            importance: float = -1.0,
            since: str = "",
            until: str = "",
            session_id: str = "",
            limit: int = 8,
            force: bool = False,
        ) -> str:
            """Durable long-term memory with conflict resolution, time/topic search and session summaries. action: remember, search, patch, forget, history, stats, episodes, summarize."""
            act = (action or "").strip().lower()
            scope_norm = (scope or "").strip().lower()
            try:
                if act == "remember":
                    sc = scope_norm or "user"
                    pid = (project_id or "").strip()
                    if sc == "project":
                        pid = _resolve_project_id(pid)
                    return json.dumps(
                        long_term_memory.remember(
                            content,
                            scope=sc,
                            project_id=pid,
                            session_id=session_id or conversation_id,
                            category=category or "fact",
                            key=key,
                            tags=tags,
                            source=source or "tool",
                            confidence=0.85 if confidence < 0 else confidence,
                            importance=0.7 if importance < 0 else importance,
                        ),
                        ensure_ascii=False,
                    )
                if act == "search":
                    items = long_term_memory.search(
                        query,
                        scope="" if scope_norm in ("", "any", "all") else scope_norm,
                        project_id=project_id if project_id else None,
                        category=category,
                        tags=tags,
                        since=since,
                        until=until,
                        limit=limit,
                        touch=True,
                    )
                    return json.dumps({"query": query, "count": len(items), "items": items}, ensure_ascii=False)
                if act == "patch":
                    patch_kwargs: Dict[str, Any] = {"memory_id": memory_id}
                    if content:
                        patch_kwargs["content"] = content
                    if category:
                        patch_kwargs["category"] = category
                    if tags:
                        patch_kwargs["tags"] = tags
                    if confidence >= 0:
                        patch_kwargs["confidence"] = confidence
                    if importance >= 0:
                        patch_kwargs["importance"] = importance
                    return json.dumps(long_term_memory.patch(**patch_kwargs), ensure_ascii=False)
                if act == "forget":
                    return json.dumps(
                        long_term_memory.forget(
                            memory_id=memory_id,
                            key=key,
                            content=content,
                            scope="" if scope_norm in ("", "any", "all") else scope_norm,
                            project_id=project_id if project_id else None,
                        ),
                        ensure_ascii=False,
                    )
                if act == "history":
                    return json.dumps(long_term_memory.history(memory_id), ensure_ascii=False)
                if act == "stats":
                    return json.dumps(long_term_memory.stats(), ensure_ascii=False)
                if act == "episodes":
                    eps = long_term_memory.search_episodes(
                        query,
                        since=since,
                        until=until,
                        project_id=project_id if project_id else None,
                        session_id=session_id,
                        limit=limit,
                    )
                    return json.dumps({"query": query, "count": len(eps), "episodes": eps}, ensure_ascii=False)
                if act == "summarize":
                    if session_store is None:
                        return json.dumps({"error": "Session store is unavailable."}, ensure_ascii=False)
                    sid = (session_id or conversation_id or "").strip()
                    res = auto_summarize_session(
                        session_store,
                        long_term_memory,
                        sid,
                        min_messages=1,
                        project_id=project_id,
                        force=force,
                    )
                    return json.dumps(res, ensure_ascii=False)
            except Exception as exc:
                return json.dumps({"error": str(exc)[:240]}, ensure_ascii=False)
            return json.dumps({"error": f"Unknown long-term memory action: {action}"}, ensure_ascii=False)

    if session_store is not None:
        @registry.register
        def session_search(query: str, since: str = "", until: str = "", limit: int = 8) -> str:
            """Searches conversation messages plus summarized sessions and durable facts by topic and optional ISO time range."""
            payload: Dict[str, Any] = {
                "results": session_store.search_sessions(query=query, limit=limit, session_id=conversation_id)
            }
            if long_term_memory is not None:
                payload["episodes"] = long_term_memory.search_episodes(
                    query, since=since, until=until, limit=limit
                )
                payload["facts"] = long_term_memory.search(
                    query, since=since, until=until, limit=limit, touch=False
                )
            return json.dumps(payload, ensure_ascii=False)

    if skill_manager is not None:
        @registry.register
        def skill_view(name: str) -> str:
            """Loads the full SKILL.md instructions for a named skill."""
            content = skill_manager.view_skill(name)
            if content is None:
                return json.dumps({"error": f"Skill '{name}' not found."})
            return content

        @registry.register
        def skill_create(name: str, description: str, instructions: str, triggers: str = "") -> str:
            """Creates or updates a reusable SKILL.md skill learned from experience with optional comma-separated triggers."""
            trig_list = [t.strip() for t in triggers.split(",") if t.strip()] if triggers else None
            return json.dumps(
                skill_manager.create_or_update_skill(
                    name=name, description=description, instructions=instructions, triggers=trig_list
                ),
                ensure_ascii=False,
            )

        @registry.register
        def cascade_load(query: str, max_skills: int = 3) -> str:
            """Dynamically matches and loads relevant SKILL.md instructions for a query using Cascade."""
            res = skill_manager.cascade_match_skills(query=query, max_skills=max_skills, max_chars=3000)
            return json.dumps(res, ensure_ascii=False)

    if cron_scheduler is not None:
        @registry.register
        def schedule_task(name: str, prompt: str, interval_minutes: int = 60, run_immediately: bool = False) -> str:
            """Schedules an autonomous recurring agent task."""
            return json.dumps(
                cron_scheduler.add_job(
                    name=name,
                    prompt=prompt,
                    interval_minutes=interval_minutes,
                    run_immediately=run_immediately,
                ),
                ensure_ascii=False,
            )

        @registry.register
        def list_scheduled_tasks() -> str:
            """Lists all scheduled recurring tasks."""
            return json.dumps({"jobs": cron_scheduler.list_jobs()}, ensure_ascii=False)

    if automation_engine is not None:
        @registry.register
        def automation_create(name: str, event_type: str, prompt_template: str, filter_contains: str = "") -> str:
            """Creates an event-driven automation rule triggered by events (e.g. 'webhook', 'file_written', 'turn_started')."""
            return json.dumps(
                automation_engine.add_rule(
                    name=name,
                    event_type=event_type,
                    prompt_template=prompt_template,
                    filter_contains=filter_contains,
                ),
                ensure_ascii=False,
            )

        @registry.register
        def automation_list() -> str:
            """Lists all event-driven automation rules."""
            return json.dumps({"rules": automation_engine.list_rules()}, ensure_ascii=False)

        @registry.register
        def automation_toggle(rule_id: str, enabled: bool = True) -> str:
            """Enables or disables an event-driven automation rule."""
            res = automation_engine.toggle_rule(rule_id=rule_id, enabled=enabled)
            if res is None:
                return json.dumps({"error": f"Rule '{rule_id}' not found."})
            return json.dumps(res, ensure_ascii=False)

        @registry.register
        def automation_trigger(event_type: str, payload_json: str = "{}") -> str:
            """Manually fires an event to execute matching automation rules."""
            try:
                payload = json.loads(payload_json) if payload_json else {}
            except Exception:
                payload = {"raw": str(payload_json)}
            runner = subagent_runner or (lambda p: p)
            executed = automation_engine.trigger_event(event_type=event_type, payload=payload, runner_fn=runner)
            return json.dumps({"event_type": event_type, "triggered_count": len(executed), "executed": executed}, ensure_ascii=False)

    if public_previews is not None:
        @registry.register
        def public_preview_start(source_dir: str, duration_minutes: int = 60) -> str:
            """Creates a verified temporary public HTTPS URL for a site subdirectory containing index.html. Expires automatically; use this when asked for a public test link."""
            return json.dumps(public_previews.start(source_dir, duration_minutes), ensure_ascii=False)

        @registry.register
        def public_preview_list() -> str:
            """Lists active public preview URLs and expiration times."""
            return json.dumps({"previews": public_previews.list()}, ensure_ascii=False)

        @registry.register
        def public_preview_stop(preview_id: str) -> str:
            """Stops a temporary public preview immediately."""
            return json.dumps(public_previews.stop(preview_id), ensure_ascii=False)

    if webapp_host is not None:
        def _verification_failure_message(verification: Dict[str, Any]) -> str:
            errors = verification.get("errors", [])
            samples = "; ".join(
                f"{e.get('code', 'error')} [{e.get('path', '')}]: {str(e.get('message', ''))[:140]}"
                for e in errors[:6]
            )
            more = "" if len(errors) <= 6 else f" (+{len(errors) - 6} أخطاء أخرى)"
            return (
                f"فشل التحقق الفعلي من الموقع ({len(errors)} خطأ): {samples}{more}. "
                "أصلح الملفات في مساحة العمل ثم أعد النشر عبر webapp_publish، ولا تعرض الموقع للمستخدم كمكتمل قبل نجاح webapp_verify."
            )

        def _compact_verification_failure(verification: Dict[str, Any]) -> Dict[str, Any]:
            """Keeps the publish-failure payload actionable and below the tool spill threshold."""
            browser = verification.get("browser") or {}
            details = verification.get("details") or {}
            return {
                "ok": False,
                "slug": verification.get("slug", ""),
                "entry_url": verification.get("entry_url", ""),
                "engine": verification.get("engine", ""),
                "summary": verification.get("summary", {}),
                "errors": [
                    {
                        "code": e.get("code", "error"),
                        "path": e.get("path", ""),
                        "message": str(e.get("message", ""))[:260],
                        **({k: e[k] for k in ("viewport", "phase", "overflow_px") if e.get(k)}),
                    }
                    for e in (verification.get("errors") or [])[:12]
                ],
                "warnings": [
                    {"code": w.get("code", "warning"), "path": w.get("path", ""), "message": str(w.get("message", ""))[:200]}
                    for w in (verification.get("warnings") or [])[:8]
                ],
                "browser": {
                    k: browser.get(k)
                    for k in ("available", "checked", "engine", "visual", "reason", "fallback_reason", "interactions", "screenshots")
                    if k in browser
                },
                "details": {
                    "screenshots": list(details.get("screenshots") or []),
                    "evidence_report": details.get("evidence_report", ""),
                },
                "errors_total": len(verification.get("errors") or []),
                "hint": "Run webapp_verify(slug) for the full verification report after fixing.",
            }

        @registry.register
        def webapp_publish(slug: str, title: str = "", html_content: str = "", source_dir: str = "") -> str:
            """Publishes a live web project to /apps/<slug>/ with an isolated local SQLite database. Runs real HTTP verification (pages, links, assets, CSS, JS, DOM wiring) and returns site_verification_failed with concrete errors when broken. Preferred for websites: build a multi-file project in workspace (index.html, css/, js/, assets/) and pass source_dir='projects/<slug>'. html_content is only for an explicitly requested single-file page."""
            files = {"index.html": html_content} if (html_content and html_content.strip()) else None
            res = webapp_host.publish_app(slug=slug, title=title or slug, files=files, source_dir=source_dir)
            verification = verify_hosted_site(webapp_host, res.get("slug") or slug, webapp_host.data_dir / "verification")
            if not verification.get("ok"):
                return json.dumps({
                    "error": "site_verification_failed",
                    "slug": res.get("slug", slug),
                    "message": _verification_failure_message(verification),
                    "verification": _compact_verification_failure(verification),
                }, ensure_ascii=False)
            res["verification"] = verification
            res["verified"] = True
            return json.dumps(res, ensure_ascii=False)

        @registry.register
        def webapp_verify(slug: str) -> str:
            """Runs real HTTP and behaviour verification on a hosted site: crawls all pages, checks CSS/JS/image/font references, JS syntax, DOM id wiring, forms/buttons/events, and renders with Playwright when available. Use it after fixes and before telling the user the site is ready."""
            res = verify_hosted_site(webapp_host, slug, webapp_host.data_dir / "verification")
            if res.get("error"):
                return json.dumps({
                    "error": res["error"],
                    "message": (res.get("errors") or [{}])[0].get("message", res["error"]),
                    "verification": res,
                }, ensure_ascii=False)
            return json.dumps(res, ensure_ascii=False)

        @registry.register
        def webapp_list() -> str:
            """Lists all hosted web apps and their entry URLs."""
            return json.dumps({"apps": webapp_host.list_apps()}, ensure_ascii=False)

        @registry.register
        def webapp_db_exec(slug: str, sql: str, params_json: str = "[]") -> str:
            """Executes parameterized SQL on a hosted web app's isolated local SQLite DB."""
            params = json.loads(params_json) if params_json else []
            return json.dumps(webapp_host.db_exec(slug=slug, sql=sql, params=params), ensure_ascii=False)

        @registry.register
        def webapp_db_insert(slug: str, table: str, record_json: str) -> str:
            """Inserts a JSON record into a hosted web app's local SQLite table (auto-creates table)."""
            rec = json.loads(record_json) if isinstance(record_json, str) else record_json
            return json.dumps(webapp_host.db_insert(slug=slug, table=table, record=rec), ensure_ascii=False)

        @registry.register
        def webapp_db_query(slug: str, table: str, limit: int = 100) -> str:
            """Queries recent rows from a hosted web app's local SQLite table."""
            return json.dumps(webapp_host.db_query(slug=slug, table=table, limit=limit), ensure_ascii=False)

        @registry.register
        def webapp_analytics(slug: str) -> str:
            """Returns traffic, pageviews, conversion rate, and recent leads for a hosted web app."""
            return json.dumps(webapp_host.get_analytics(slug=slug), ensure_ascii=False)

        @registry.register
        def webapp_leads(slug: str, limit: int = 50) -> str:
            """Lists collected form/lead submissions for a hosted web app."""
            return json.dumps({"slug": slug, "leads": webapp_host.list_leads(slug=slug, limit=limit)}, ensure_ascii=False)

    if design_canvas is not None:
        @registry.register
        def canvas_create(name: str, width: int = 1200, height: int = 800, background: str = "#0f172a") -> str:
            """Creates a new Design Canvas Studio board."""
            return json.dumps(
                design_canvas.create_canvas(name=name, width=width, height=height, background=background),
                ensure_ascii=False,
            )

        @registry.register
        def canvas_add_element(canvas_id: str, element_json: str) -> str:
            """Adds or updates a visual element (rect, circle, text, card, button) on a Design Canvas."""
            el = json.loads(element_json) if isinstance(element_json, str) else element_json
            res = design_canvas.upsert_element(canvas_id=canvas_id, element=el)
            if res is None:
                return json.dumps({"error": f"Canvas '{canvas_id}' not found."})
            return json.dumps(res, ensure_ascii=False)

        @registry.register
        def canvas_list() -> str:
            """Lists all Design Canvas Studio boards."""
            return json.dumps({"canvases": design_canvas.list_canvases()}, ensure_ascii=False)

        @registry.register
        def canvas_export(canvas_id: str, filename: str = "", fmt: str = "svg") -> str:
            """Exports a Design Canvas board to SVG or HTML inside workspace/designs."""
            return json.dumps(design_canvas.export_canvas(canvas_id=canvas_id, filename=filename, fmt=fmt), ensure_ascii=False)

    if design_importer is not None:
        @registry.register
        def design_to_code(source: str, output_slug: str = "imported-ui", title: str = "", publish_webapp: bool = False) -> str:
            """Converts Figma JSON, a Design Canvas ID, or SVG into clean HTML/CSS and optionally publishes it to /apps/<slug>/."""
            return json.dumps(
                design_importer.import_to_workspace(
                    source=source,
                    output_slug=output_slug,
                    title=title,
                    publish_webapp=publish_webapp,
                ),
                ensure_ascii=False,
            )

    if desktop_daemon is not None:
        @registry.register
        def desktop_pair_create(label: str = "My Computer") -> str:
            """Generates a pairing token and Rust daemon startup command for My Computer."""
            return json.dumps(desktop_daemon.create_pairing_token(label=label), ensure_ascii=False)

        @registry.register
        def desktop_nodes_list() -> str:
            """Lists all paired My Computer desktop daemon nodes and local telemetry."""
            return json.dumps({
                "nodes": desktop_daemon.list_nodes(),
                "local_telemetry": desktop_daemon.get_local_telemetry(),
            }, ensure_ascii=False)

        @registry.register
        def desktop_send_command(node_id: str, action: str = "sysinfo", payload_json: str = "{}") -> str:
            """Queues a remote command (sysinfo, shell, files) for a paired My Computer desktop daemon."""
            payload = json.loads(payload_json) if payload_json else {}
            return json.dumps(desktop_daemon.enqueue_command(node_id=node_id, action=action, payload=payload), ensure_ascii=False)

    if browser_ext_bridge is not None:
        @registry.register
        def browser_ext_tabs() -> str:
            """Lists live connected browser extension sessions and synced open tabs."""
            return json.dumps({"sessions": browser_ext_bridge.list_sessions()}, ensure_ascii=False)

        @registry.register
        def browser_ext_send_action(ext_id: str, action: str = "open_tab", payload_json: str = "{}") -> str:
            """Sends an action (open_tab, extract_dom, click, fill) to the user's connected Chrome MV3 extension."""
            payload = json.loads(payload_json) if payload_json else {}
            return json.dumps(browser_ext_bridge.enqueue_action(ext_id=ext_id, action=action, payload=payload), ensure_ascii=False)

    if connectors_hub is not None:
        @registry.register
        def connector_list() -> str:
            """Lists built-in and configured connectors (Zapier, Notion, GitHub, Slack, etc.) and MCP servers."""
            return json.dumps({
                **connectors_hub.list_connectors(),
                "mcp_servers": connectors_hub.list_mcp_servers(),
            }, ensure_ascii=False)

        @registry.register
        def connector_register(provider: str, name: str = "", endpoint_url: str = "", api_key: str = "") -> str:
            """Registers a Zapier webhook or external connector in the Connectors Hub."""
            return json.dumps(
                connectors_hub.register_connector(provider=provider, name=name, endpoint_url=endpoint_url, api_key=api_key),
                ensure_ascii=False,
            )

        @registry.register
        def connector_trigger_zapier(connector_id: str, payload_json: str = "{}") -> str:
            """Triggers a configured Zapier or webhook connector with a JSON payload."""
            payload = json.loads(payload_json) if payload_json else {}
            return json.dumps(connectors_hub.trigger_zapier(connector_id=connector_id, payload=payload), ensure_ascii=False)

        @registry.register
        def mcp_server_register(name: str, transport: str = "stdio", command_json: str = "[]", url: str = "") -> str:
            """Registers an external MCP server (stdio or HTTP) in the MCP Hub."""
            cmd = json.loads(command_json) if command_json else []
            return json.dumps(
                connectors_hub.register_mcp_server(name=name, transport=transport, command=cmd, url=url),
                ensure_ascii=False,
            )

    if project_memory is not None:
        @registry.register
        def project_memory_learn(
            project_id: str = "",
            category: str = "fact",
            content: str = "",
            key: str = "",
            confidence: float = -1.0,
        ) -> str:
            """Saves a learned fact, preference, or decision into project memory (auto-detects the active workspace project if project_id is empty)."""
            pid = _resolve_project_id(project_id)
            return json.dumps(
                project_memory.learn(
                    project_id=pid,
                    category=category,
                    content=content,
                    source="tool",
                    key=key,
                    confidence=0.78 if confidence < 0 else confidence,
                ),
                ensure_ascii=False,
            )

        @registry.register
        def project_memory_recall(
            project_id: str = "",
            query: str = "",
            limit: int = 8,
            since: str = "",
            until: str = "",
        ) -> str:
            """Recalls learned project memories with conflict-aware active facts (auto-detects project when project_id is empty)."""
            pid = _resolve_project_id(project_id)
            return json.dumps(
                {
                    "project_id": pid,
                    "items": project_memory.recall(
                        project_id=pid, query=query, limit=limit, since=since, until=until
                    ),
                },
                ensure_ascii=False,
            )

    if mobile_builder is not None:
        @registry.register
        def mobile_app_create(slug: str, title: str = "", framework: str = "pwa", screens_json: str = '["Home","Tasks","Profile"]', publish_pwa: bool = True) -> str:
            """Scaffolds an installable Mobile PWA or Expo React Native app with screens and navigation."""
            screens = json.loads(screens_json) if screens_json else ["Home"]
            return json.dumps(
                mobile_builder.create_app(slug=slug, title=title, framework=framework, screens=screens, publish_pwa=publish_pwa),
                ensure_ascii=False,
            )

        @registry.register
        def mobile_app_list() -> str:
            """Lists all Mobile App Builder projects."""
            return json.dumps({"mobile_apps": mobile_builder.list_apps()}, ensure_ascii=False)

    if billing_portal is not None:
        @registry.register
        def billing_status(account_id: str = "default") -> str:
            """Returns subscription plan, token quota, usage, and invoices for an account."""
            return json.dumps(billing_portal.get_account_billing(account_id=account_id), ensure_ascii=False)

        @registry.register
        def billing_set_plan(account_id: str = "default", plan: str = "pro") -> str:
            """Upgrades or changes an account's billing plan (free, pro, enterprise)."""
            return json.dumps(billing_portal.set_plan(account_id=account_id, plan=plan), ensure_ascii=False)

    if video_timeline is not None:
        @registry.register
        def video_timeline_create(name: str, width: int = 1280, height: int = 720, fps: int = 30) -> str:
            """Creates a new multi-clip Video Timeline project."""
            return json.dumps(video_timeline.create_timeline(name=name, width=width, height=height, fps=fps), ensure_ascii=False)

        @registry.register
        def video_timeline_add_clip(timeline_id: str, clip_type: str = "color", source: str = "", duration: float = 3.0, color: str = "#0f172a", caption: str = "") -> str:
            """Adds a color, image, or video clip to a Video Timeline."""
            res = video_timeline.add_clip(timeline_id=timeline_id, clip_type=clip_type, source=source, duration=duration, color=color, caption=caption)
            if res is None:
                return json.dumps({"error": f"Timeline '{timeline_id}' not found."})
            return json.dumps(res, ensure_ascii=False)

        @registry.register
        def video_timeline_add_audio(timeline_id: str, source: str = "", tts_text: str = "", start_sec: float = 0.0, volume: float = 1.0) -> str:
            """Adds an audio file or TTS narration track to a Video Timeline."""
            res = video_timeline.add_audio_track(timeline_id=timeline_id, source=source, tts_text=tts_text, start_sec=start_sec, volume=volume)
            if res is None:
                return json.dumps({"error": f"Timeline '{timeline_id}' not found."})
            return json.dumps(res, ensure_ascii=False)

        @registry.register
        def video_timeline_render(timeline_id: str, output_filename: str = "") -> str:
            """Renders a Video Timeline into an MP4 file using ffmpeg."""
            return json.dumps(video_timeline.render_timeline(timeline_id=timeline_id, output_filename=output_filename), ensure_ascii=False)

        @registry.register
        def video_timeline_list() -> str:
            """Lists all Video Timeline projects."""
            return json.dumps({"timelines": video_timeline.list_timelines()}, ensure_ascii=False)

    if game_sandbox is not None:
        @registry.register
        def game_create(slug: str, title: str = "", genre: str = "arcade_dodger", custom_html: str = "") -> str:
            """Creates a playable HTML5 Canvas browser game at /games/<slug>/ with leaderboard support."""
            return json.dumps(
                game_sandbox.create_game(slug=slug, title=title, genre=genre, custom_html=custom_html),
                ensure_ascii=False,
            )

        @registry.register
        def game_update_code(slug: str, files_json: str) -> str:
            """Updates HTML/JS/CSS files for an existing Game Dev Sandbox project."""
            files = json.loads(files_json) if isinstance(files_json, str) else files_json
            return json.dumps(game_sandbox.update_game_files(slug=slug, files=files), ensure_ascii=False)

        @registry.register
        def game_list() -> str:
            """Lists all Game Dev Sandbox projects."""
            return json.dumps({"games": game_sandbox.list_games()}, ensure_ascii=False)

        @registry.register
        def game_leaderboard(slug: str, limit: int = 10) -> str:
            """Returns top player scores for a hosted game."""
            return json.dumps({"slug": slug, "scores": game_sandbox.get_leaderboard(slug=slug, limit=limit)}, ensure_ascii=False)

    if subagent_runner is not None:
        @registry.register
        def delegate_task(task: str, role: str = "", budget_seconds: float = 0) -> str:
            """Delegates a focused subtask to an isolated child subagent with its own context window; optional role (researcher/coder/reviewer/tester) and time budget."""
            clean_role = (role or "").strip().lower()
            budget = budget_seconds if float(budget_seconds or 0) > 0 else None
            if clean_role or budget is not None:
                from .multi_agent import BudgetTracker
                try:
                    out = subagent_runner(
                        task,
                        role=clean_role,
                        budget=BudgetTracker(max_seconds=budget) if budget is not None else None,
                    )
                except TypeError:
                    prefix = f"[Role: {clean_role}] " if clean_role else ""
                    out = subagent_runner(prefix + task)
                return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
            return subagent_runner(task)

        @registry.register
        def wide_research(
            items_json: str,
            task_template: str = "Research {item} and provide key facts, pricing, and summary.",
            output_filename: str = "",
            max_workers: int = 4,
        ) -> str:
            """Runs parallel isolated subagents across a list of items (Wide Research) with budget, collective cancellation, and cross-verification; aggregates a unified report/table."""
            from concurrent.futures import ThreadPoolExecutor
            import csv as _csv
            import re as _re
            raw = (items_json or "").strip()
            items: List[str] = []
            if raw.startswith("["):
                try:
                    parsed = json.loads(raw)
                    items = [str(x).strip() for x in parsed if str(x).strip()]
                except Exception:
                    pass
            if not items:
                items = [line.strip("-• ").strip() for line in _re.split(r"[\n,;]+", raw) if line.strip()]
            if not items:
                return json.dumps({"error": "No items provided for wide_research."}, ensure_ascii=False)

            cap_workers = max(1, min(int(max_workers or 4), 8))
            tpl = task_template or "Research {item}"
            prompts = [tpl.replace("{item}", it) if "{item}" in tpl else f"{tpl}: {it}" for it in items]
            verification: Dict[str, Any] = {}
            if orchestrated_parallel_runner is not None:
                outcome = orchestrated_parallel_runner(
                    prompts, role="researcher", max_workers=cap_workers, verify="aggregate"
                )
                results = []
                for idx, item in enumerate(items):
                    row = next((r for r in outcome.get("results", []) if r.get("task_index") == idx), None)
                    if row is None:
                        results.append({
                            "index": idx, "item": item, "status": "cancelled",
                            "result": "", "verified": False, "error": "missing_result",
                        })
                        continue
                    results.append({
                        "index": idx,
                        "item": item,
                        "status": row.get("status", "failed"),
                        "result": str(row.get("output") or row.get("error") or ""),
                        "verified": bool(row.get("verified")),
                        "error": row.get("error", ""),
                    })
                verification = {
                    "ok": bool(outcome.get("ok")),
                    "verified": bool(outcome.get("verified")),
                    "cancelled": bool(outcome.get("cancelled")),
                    "budget": outcome.get("budget", {}),
                    "review": outcome.get("review", {}),
                }
            else:
                def _run_item(idx_item):
                    idx, it = idx_item
                    prompt = prompts[idx]
                    try:
                        out = subagent_runner(prompt)
                        return {"index": idx, "item": it, "status": "completed", "result": str(out), "verified": False}
                    except Exception as exc:
                        return {"index": idx, "item": it, "status": "failed", "result": str(exc), "verified": False}

                with ThreadPoolExecutor(max_workers=min(cap_workers, len(items))) as pool:
                    results = list(pool.map(_run_item, list(enumerate(items))))
                verification = {"ok": all(r["status"] == "completed" for r in results), "verified": False}

            saved_path = ""
            if output_filename and output_filename.strip():
                safe_out = _safe_path(output_filename.strip())
                safe_out.parent.mkdir(parents=True, exist_ok=True)
                if safe_out.suffix.lower() == ".csv":
                    with open(safe_out, "w", encoding="utf-8", newline="") as cf:
                        w = _csv.writer(cf)
                        w.writerow(["item", "status", "verified", "result"])
                        for r in results:
                            w.writerow([r["item"], r["status"], r.get("verified", False), r["result"]])
                else:
                    md_lines = [f"# Wide Research Report ({len(results)} items)\n"]
                    for r in results:
                        md_lines.append(f"## {r['item']} ({r['status']}, verified={r.get('verified', False)})\n{r['result']}\n")
                    safe_out.write_text("\n".join(md_lines), encoding="utf-8")
                saved_path = str(safe_out.relative_to(workspace_dir.resolve()))

            payload = {
                "ok": bool(verification.get("ok")) if verification else True,
                "total_items": len(results),
                "completed": sum(1 for r in results if r["status"] == "completed"),
                "verified": bool(verification.get("verified", False)),
                "verification": verification,
                "output_file": saved_path,
                "results": results,
            }
            if not payload["ok"]:
                payload["error"] = "parallel_verification_failed"
            return json.dumps(payload, ensure_ascii=False)

    if multi_agent_runner is not None:
        @registry.register
        def multi_agent_pipeline(goal: str, roles_json: str = "") -> str:
            """Runs a typed multi-agent pipeline (researcher -> coder -> reviewer + tester) with shared budget, collective cancellation, and mandatory cross-verification."""
            roles = None
            if (roles_json or "").strip():
                try:
                    parsed = json.loads(roles_json)
                    if isinstance(parsed, list):
                        roles = [str(r).strip() for r in parsed if str(r).strip()]
                except Exception:
                    roles = [r.strip() for r in roles_json.split(",") if r.strip()]
            try:
                res = multi_agent_runner(goal, roles=roles)
            except TypeError:
                res = multi_agent_runner(goal)
            return json.dumps(res, ensure_ascii=False)


    if process_manager is not None:
        @registry.register
        def process_start(command: str, use_pty: bool = False) -> str:
            """Starts a long-running background Linux process or interactive PTY session."""
            return json.dumps(process_manager.start(command=command, use_pty=use_pty), ensure_ascii=False)

        @registry.register
        def process_input(proc_id: str, text: str) -> str:
            """Sends stdin text to a running background/PTY process."""
            return json.dumps(process_manager.write_input(proc_id=proc_id, text=text), ensure_ascii=False)

        @registry.register
        def process_output(proc_id: str, tail: int = 50) -> str:
            """Reads recent stdout/stderr output and status of a managed process."""
            return json.dumps(process_manager.read_output(proc_id=proc_id, tail=tail), ensure_ascii=False)

        @registry.register
        def process_list() -> str:
            """Lists all managed background/PTY processes."""
            return json.dumps({"processes": process_manager.list_processes()}, ensure_ascii=False)

        @registry.register
        def process_kill(proc_id: str) -> str:
            """Terminates a managed background/PTY process."""
            return json.dumps(process_manager.kill(proc_id=proc_id), ensure_ascii=False)


    if planner is not None:
        @registry.register
        def plan_create(
            goal: str,
            steps_json: str,
            budget_seconds: float = 0,
            max_tool_calls: int = 0,
            max_cost_usd: float = 0.0,
        ) -> str:
            """Creates a structured multi-step execution plan persisted to plan.json and todo.md. steps_json must be a JSON array of step strings or {"title", "depends_on"} objects. Optional budget_seconds/max_tool_calls/max_cost_usd cap the whole task."""
            steps = json.loads(steps_json) if isinstance(steps_json, str) else steps_json
            return json.dumps(
                planner.create_plan(
                    goal=goal,
                    steps=steps,
                    budget_seconds=budget_seconds or None,
                    max_tool_calls=max_tool_calls or None,
                    max_cost_usd=max_cost_usd or None,
                ),
                ensure_ascii=False,
            )

        @registry.register
        def plan_update_step(step_id: int, status: str, notes: str = "") -> str:
            """Updates a plan step status ('pending', 'in_progress', 'completed', 'failed', 'blocked') with dependency enforcement and advances todo.md."""
            return json.dumps(planner.update_step(step_id=step_id, status=status, notes=notes), ensure_ascii=False)

        @registry.register
        def plan_replan(reason: str = "", remaining_steps_json: str = "") -> str:
            """Re-plans after a failed step or repeated tool error, preserving completed steps. remaining_steps_json optionally supplies replacement steps (JSON array)."""
            remaining = None
            if isinstance(remaining_steps_json, str) and remaining_steps_json.strip():
                remaining = json.loads(remaining_steps_json)
            return json.dumps(planner.replan(reason=reason, remaining_steps=remaining), ensure_ascii=False)

        @registry.register
        def plan_set_budget(
            max_seconds: float = 0,
            max_tool_calls: int = 0,
            max_cost_usd: float = 0.0,
        ) -> str:
            """Sets time/tool-call/cost budgets for the active plan."""
            budget = planner.configure_budget(
                max_seconds=max_seconds or None,
                max_tool_calls=max_tool_calls or None,
                max_cost_usd=max_cost_usd or None,
            )
            return json.dumps({"budget": budget, "plan": planner.get_plan_summary()}, ensure_ascii=False)

        @registry.register
        def plan_view() -> str:
            """Returns the current structured execution plan, phase, revision, progress and step statuses."""
            summary = planner.get_plan_summary()
            if not summary:
                return json.dumps({"goal": "", "steps": []}, ensure_ascii=False)
            return json.dumps(summary, ensure_ascii=False)

    if parallel_subagent_runner is not None:
        @registry.register
        def parallel_delegate(tasks_json: str, role: str = "worker", verify: bool = True) -> str:
            """Spawns multiple isolated subagents in parallel with shared budget, collective cancellation, and cross-verification. tasks_json must be a JSON array of task strings."""
            tasks = json.loads(tasks_json) if isinstance(tasks_json, str) else tasks_json
            if orchestrated_parallel_runner is not None:
                outcome = orchestrated_parallel_runner(
                    list(tasks or []),
                    role=(role or "worker"),
                    max_workers=min(4, max(1, len(tasks or []))),
                    verify=("aggregate" if verify else False),
                )
                return json.dumps(outcome, ensure_ascii=False)
            results = parallel_subagent_runner(tasks)
            return json.dumps({"results": results, "verified": False}, ensure_ascii=False)


    if knowledge_base is not None:
        @registry.register
        def knowledge_index(subdir: str = ".") -> str:
            """Indexes text/code/markdown files inside workspace into SQLite FTS5 for RAG search."""
            return json.dumps(knowledge_base.index_workspace(subdir=subdir), ensure_ascii=False)

        @registry.register
        def knowledge_search(query: str, limit: int = 5) -> str:
            """Searches indexed workspace documents using BM25 ranking."""
            return json.dumps({"results": knowledge_base.search(query=query, limit=limit)}, ensure_ascii=False)

    if critic_verifier is not None:
        @registry.register
        def check_grounding(draft_text: str) -> str:
            """Checks if files and URLs mentioned in a draft response actually exist in workspace."""
            return json.dumps(critic_verifier.verify_grounding(draft_text), ensure_ascii=False)

        @registry.register
        def verify_work(expected_files_json: str = "[]", verify_command: str = "", run_tests: bool = False) -> str:
            """Verifies plan completion, file existence, Python syntax, and optional tests or verification command."""
            files = json.loads(expected_files_json) if isinstance(expected_files_json, str) else expected_files_json
            return json.dumps(
                critic_verifier.verify(
                    expected_files=files,
                    verify_command=verify_command,
                    run_tests=run_tests,
                    backend=backend,
                ),
                ensure_ascii=False,
            )

        @registry.register
        def reflect(thought: str, assessment: str = "", next_step: str = "") -> str:
            """Pauses to record a self-reflection critique on current progress, errors, or next steps."""
            entry = critic_verifier.record_reflection(
                thought=thought,
                assessment=assessment,
                next_step=next_step,
                source="tool",
            )
            return json.dumps({"status": "recorded", "reflection": entry}, ensure_ascii=False)


    if spill_manager is not None:
        @registry.register
        def read_spill(spill_id: str, offset: int = 0, limit: int = 3000) -> str:
            """Reads a slice of an oversized tool output that was spilled to disk."""
            return json.dumps(spill_manager.read_spill(spill_id=spill_id, offset=offset, limit=limit), ensure_ascii=False)


    if snapshot_manager is not None:
        @registry.register
        def snapshot_create(label: str = "snap") -> str:
            """Creates a restore-point snapshot of the workspace before risky edits."""
            return json.dumps(snapshot_manager.create(label=label), ensure_ascii=False)

        @registry.register
        def snapshot_list() -> str:
            """Lists available workspace snapshots."""
            return json.dumps({"snapshots": snapshot_manager.list_snapshots()}, ensure_ascii=False)

        @registry.register
        def snapshot_rollback(snapshot_id: str) -> str:
            """Restores the workspace back to a previously saved snapshot."""
            return json.dumps(snapshot_manager.rollback(snapshot_id=snapshot_id), ensure_ascii=False)


    if google_client is not None:
        @registry.register
        def google_gmail_list(query: str = "", max_results: int = 10) -> str:
            """Lists or searches Gmail messages in the user's connected Google account."""
            return json.dumps(google_client.gmail_list(query=query, max_results=max_results), ensure_ascii=False)

        @registry.register
        def google_gmail_send(to: str, subject: str, body: str) -> str:
            """Sends an email via Gmail from the user's connected Google account."""
            return json.dumps(google_client.gmail_send(to=to, subject=subject, body=body), ensure_ascii=False)

        @registry.register
        def google_drive_list(query: str = "", page_size: int = 15) -> str:
            """Lists or searches files in the user's Google Drive."""
            return json.dumps(google_client.drive_list(query=query, page_size=page_size), ensure_ascii=False)

        @registry.register
        def google_docs_create(title: str, content: str = "") -> str:
            """Creates a new Google Doc and optionally inserts initial text."""
            return json.dumps(google_client.docs_create(title=title, content=content), ensure_ascii=False)

        @registry.register
        def google_docs_read(document_id: str) -> str:
            """Reads a Google Doc by document_id."""
            return json.dumps(google_client.docs_read(document_id=document_id), ensure_ascii=False)

        @registry.register
        def google_sheets_read(spreadsheet_id: str, range_name: str = "A1:Z50") -> str:
            """Reads cell values from a Google Sheet range."""
            return json.dumps(google_client.sheets_read(spreadsheet_id=spreadsheet_id, range_name=range_name), ensure_ascii=False)

        @registry.register
        def google_sheets_append(spreadsheet_id: str, range_name: str, values_json: str) -> str:
            """Appends rows (JSON 2D array) to a Google Sheet."""
            vals = json.loads(values_json) if isinstance(values_json, str) else values_json
            return json.dumps(google_client.sheets_append(spreadsheet_id=spreadsheet_id, range_name=range_name, values=vals), ensure_ascii=False)

        @registry.register
        def google_calendar_list_events(time_min: str = "", max_results: int = 10) -> str:
            """Lists upcoming events from the user's primary Google Calendar."""
            return json.dumps(google_client.calendar_list_events(time_min=time_min, max_results=max_results), ensure_ascii=False)

        @registry.register
        def google_calendar_create_event(summary: str, start_iso: str, end_iso: str, description: str = "") -> str:
            """Creates an event in the user's primary Google Calendar (ISO 8601 timestamps)."""
            return json.dumps(
                google_client.calendar_create_event(summary=summary, start_iso=start_iso, end_iso=end_iso, description=description),
                ensure_ascii=False,
            )

        @registry.register
        def google_tasks_list(max_results: int = 20) -> str:
            """Lists tasks in the user's default Google Tasks list."""
            return json.dumps(google_client.tasks_list(max_results=max_results), ensure_ascii=False)

        @registry.register
        def google_tasks_create(title: str, notes: str = "", due_iso: str = "") -> str:
            """Creates a new task in the user's default Google Tasks list."""
            return json.dumps(google_client.tasks_create(title=title, notes=notes, due_iso=due_iso), ensure_ascii=False)


    @registry.register
    def export_report(filename: str, title: str, sections_json: str, format: str = "html") -> str:
        """Export a workspace report as HTML, Markdown (md), or PDF. sections_json must be a JSON list of {heading, body}; verify the returned path and format."""
        target = _safe_path(filename)
        target.parent.mkdir(parents=True, exist_ok=True)
        fmt = (format or "html").lower().strip()
        sections = json.loads(sections_json) if isinstance(sections_json, str) else sections_json
        if not isinstance(sections, list):
            return json.dumps({"error": "sections_json must be a JSON list of {heading, body}"}, ensure_ascii=False)
        if fmt == "md":
            lines = [f"# {title}", ""]
            for sec in sections:
                if isinstance(sec, dict):
                    lines.append(f"## {sec.get('heading', '')}")
                    lines.append(str(sec.get("body", "")))
                    lines.append("")
            target.write_text("\n".join(lines), encoding="utf-8")
        elif fmt == "pdf":
            import html as _html
            sec_html = []
            for sec in sections:
                if isinstance(sec, dict):
                    h = _html.escape(str(sec.get("heading", "")))
                    b = _html.escape(str(sec.get("body", ""))).replace("\n", "<br>")
                    sec_html.append(f"<section><h2>{h}</h2><p>{b}</p></section>")
            doc = (
                "<!DOCTYPE html><html lang=\"ar\" dir=\"rtl\"><head><meta charset=\"utf-8\">"
                f"<title>{_html.escape(title)}</title>"
                "<style>body{font-family:'DejaVu Sans',system-ui,sans-serif;max-width:860px;margin:32px auto;padding:0 20px;line-height:1.7;color:#1e293b}"
                "h1{color:#0f172a;border-bottom:2px solid #cbd5e1;padding-bottom:8px}section{padding:12px 0;border-bottom:1px solid #e2e8f0}h2{color:#1d4ed8;margin:0 0 6px 0}</style>"
                f"</head><body><h1>{_html.escape(title)}</h1>{''.join(sec_html)}</body></html>"
            )
            from .browser import find_chrome_binary
            chrome_bin = find_chrome_binary()
            if chrome_bin:
                tmp_html = target.with_suffix(".tmp.html")
                tmp_html.write_text(doc, encoding="utf-8")
                try:
                    subprocess.run(
                        [chrome_bin, "--headless=new", "--no-sandbox", "--disable-gpu", f"--print-to-pdf={target}", tmp_html.as_uri()],
                        capture_output=True, text=True, timeout=25,
                    )
                finally:
                    if tmp_html.exists():
                        tmp_html.unlink()
            if not target.exists():
                try:
                    from reportlab.lib.pagesizes import A4
                    from reportlab.pdfgen import canvas as _rl_canvas
                    c = _rl_canvas.Canvas(str(target), pagesize=A4)
                    y = 800
                    c.setFont("Helvetica-Bold", 15)
                    c.drawString(40, y, title[:90])
                    y -= 28
                    c.setFont("Helvetica", 11)
                    for sec in sections:
                        if isinstance(sec, dict):
                            if y < 90:
                                c.showPage()
                                y = 800
                            c.setFont("Helvetica-Bold", 12)
                            c.drawString(40, y, str(sec.get("heading", ""))[:95])
                            y -= 18
                            c.setFont("Helvetica", 10)
                            for line in str(sec.get("body", "")).splitlines():
                                if y < 60:
                                    c.showPage()
                                    y = 800
                                c.drawString(48, y, line[:100])
                                y -= 14
                            y -= 8
                    c.save()
                except ImportError:
                    return json.dumps({"error": "PDF export requires Chrome/Chromium or reportlab (pip install reportlab)."}, ensure_ascii=False)
        else:
            import html as _html
            sec_html = []
            for sec in sections:
                if isinstance(sec, dict):
                    h = _html.escape(str(sec.get("heading", "")))
                    b = _html.escape(str(sec.get("body", ""))).replace("\n", "<br>")
                    sec_html.append(f"<section><h2>{h}</h2><p>{b}</p></section>")
            doc = (
                "<!DOCTYPE html><html lang=\"ar\" dir=\"rtl\"><head><meta charset=\"utf-8\">"
                f"<title>{_html.escape(title)}</title>"
                "<style>body{font-family:system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;line-height:1.7;color:#1e293b;background:#f8fafc}"
                "h1{color:#0f172a;border-bottom:2px solid #cbd5e1;padding-bottom:8px}section{background:#fff;padding:18px 22px;margin:16px 0;border-radius:10px;box-shadow:0 1px 3px rgba(0,0,0,.06)}h2{color:#1d4ed8;margin-top:0}</style>"
                f"</head><body><h1>{_html.escape(title)}</h1>{''.join(sec_html)}</body></html>"
            )
            target.write_text(doc, encoding="utf-8")
        return json.dumps({"status": "exported", "path": str(target.relative_to(workspace_dir)), "format": fmt, "size_bytes": target.stat().st_size}, ensure_ascii=False)

    @registry.register
    def export_table(filename: str, rows_json: str, format: str = "csv") -> str:
        """Export non-empty JSON row objects to Excel-ready CSV (default), XLSX, or Markdown (md); provide consistent keys and verify the saved rows."""
        import csv as _csv
        import io as _io
        target = _safe_path(filename)
        target.parent.mkdir(parents=True, exist_ok=True)
        rows = json.loads(rows_json) if isinstance(rows_json, str) else rows_json
        if not isinstance(rows, list) or not rows:
            return json.dumps({"error": "rows_json must be a non-empty JSON list of objects"}, ensure_ascii=False)
        headers = list(dict.fromkeys(k for r in rows if isinstance(r, dict) for k in r.keys()))
        fmt = (format or "csv").lower().strip()
        if fmt == "md":
            lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
            for r in rows:
                if isinstance(r, dict):
                    lines.append("| " + " | ".join(str(r.get(h, "")) for h in headers) + " |")
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        elif fmt == "xlsx":
            try:
                import openpyxl
            except ImportError:
                return json.dumps({"error": "XLSX export requires openpyxl (pip install openpyxl)."}, ensure_ascii=False)
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Data"
            ws.append(headers)
            for r in rows:
                if isinstance(r, dict):
                    ws.append([r.get(h, "") for h in headers])
            ws.freeze_panes = "A2"
            wb.save(target)
        else:
            buf = _io.StringIO()
            writer = _csv.DictWriter(buf, fieldnames=headers)
            writer.writeheader()
            for r in rows:
                if isinstance(r, dict):
                    writer.writerow({h: r.get(h, "") for h in headers})
            target.write_bytes(b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8"))
        return json.dumps({"status": "exported", "path": str(target.relative_to(workspace_dir)), "format": fmt, "rows": len(rows)}, ensure_ascii=False)

    @registry.register
    def export_presentation(filename: str, title: str, slides_json: str, subtitle: str = "") -> str:
        """Exports a PowerPoint (.pptx) presentation with title slide and bulleted content slides."""
        try:
            from pptx import Presentation
        except ImportError:
            return json.dumps({"error": "PPTX export requires python-pptx (pip install python-pptx)."}, ensure_ascii=False)
        target = _safe_path(filename)
        target.parent.mkdir(parents=True, exist_ok=True)
        slides = json.loads(slides_json) if isinstance(slides_json, str) else slides_json
        if not isinstance(slides, list):
            return json.dumps({"error": "slides_json must be a JSON list of {title, bullets}"}, ensure_ascii=False)
        prs = Presentation()
        cover = prs.slides.add_slide(prs.slide_layouts[0])
        cover.shapes.title.text = title
        if len(cover.placeholders) > 1:
            cover.placeholders[1].text = subtitle
        for s in slides:
            if not isinstance(s, dict):
                continue
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = str(s.get("title", ""))
            tf = slide.placeholders[1].text_frame
            bullets = s.get("bullets") or []
            if bullets:
                tf.text = str(bullets[0])
                for b in bullets[1:]:
                    p = tf.add_paragraph()
                    p.text = str(b)
        prs.save(target)
        return json.dumps({"status": "exported", "path": str(target.relative_to(workspace_dir)), "slides": len(slides) + 1, "size_bytes": target.stat().st_size}, ensure_ascii=False)

    @registry.register
    def inspect_document_visual(path: str, page: int = 1) -> str:
        """Renders a PDF/PPTX/XLSX page to PNG and attaches it for visual inspection by the LLM."""
        import base64 as _b64
        import shutil as _shutil
        target = _safe_path(path)
        if not target.is_file():
            return json.dumps({"error": f"File not found: {path}"}, ensure_ascii=False)
        png_out = target.with_name(f"{target.stem}_page_{page}.png")
        pdf_source = target
        if target.suffix.lower() in (".pptx", ".xlsx", ".docx"):
            lo = _shutil.which("libreoffice") or _shutil.which("soffice")
            if not lo:
                return json.dumps({"error": "Visual inspection of Office files requires LibreOffice."}, ensure_ascii=False)
            subprocess.run([lo, "--headless", "--convert-to", "pdf", "--outdir", str(target.parent), str(target)], capture_output=True, text=True, timeout=30)
            pdf_source = target.with_suffix(".pdf")
        if pdf_source.suffix.lower() == ".pdf" and pdf_source.is_file():
            pdftoppm = _shutil.which("pdftoppm")
            if pdftoppm:
                prefix = str(target.with_name(f"{target.stem}_render"))
                subprocess.run([pdftoppm, "-png", "-f", str(page), "-l", str(page), "-singlefile", str(pdf_source), prefix], capture_output=True, text=True, timeout=20)
                rendered = Path(f"{prefix}.png")
                if rendered.is_file():
                    rendered.replace(png_out)
        if not png_out.is_file():
            return json.dumps({"error": "Could not render document page to PNG (requires pdftoppm/LibreOffice)."}, ensure_ascii=False)
        b64 = _b64.b64encode(png_out.read_bytes()).decode("ascii")
        return json.dumps(
            {
                "status": "rendered",
                "path": str(png_out.relative_to(workspace_dir)),
                "page": page,
                "__vision_image__": {"mime_type": "image/png", "data": b64, "path": str(png_out.relative_to(workspace_dir))},
            },
            ensure_ascii=False,
        )


    if self_improver is not None:
        @registry.register
        def self_improve_apply(
            target_path: str,
            new_content: str,
            reason: str = "",
            test_command: str = "",
            run_eval: bool = True,
        ) -> str:
            """Tests a proposed code patch in an isolated copy (tests + mandatory eval suite) and applies it only if verified; rolls back automatically on regression."""
            return json.dumps(
                self_improver.propose_and_test_patch(
                    target_rel_path=target_path,
                    new_content=new_content,
                    reason=reason,
                    test_command=test_command,
                    run_eval=None,  # eval gate is mandatory whenever a suite exists
                ),
                ensure_ascii=False,
            )

        @registry.register
        def self_improve_rollback() -> str:
            """Rolls back the most recent self-improvement patch using its saved backup."""
            return json.dumps(self_improver.rollback_last(), ensure_ascii=False)

        @registry.register
        def self_improve_status() -> str:
            """Returns the safe self-improvement engine status: eval availability, applied patches and recent history."""
            return json.dumps(self_improver.status(), ensure_ascii=False)


    if human_gate_handler is not None:
        @registry.register
        def request_human_takeover(reason: str, url: str = "", timeout_seconds: int = 300) -> str:
            """Pauses execution to let the human handle login, CAPTCHA, or manual confirmation."""
            return json.dumps(
                human_gate_handler(reason=reason, url=url, timeout=timeout_seconds),
                ensure_ascii=False,
            )


    if trajectory_store is not None:
        @registry.register
        def export_training_data(filename: str = "training_sft.jsonl", format: str = "sft") -> str:
            """Exports recorded agent trajectories as curated SFT, DPO, eval, failures, or curated JSONL datasets for fine-tuning/evaluation."""
            target = _safe_path(filename)
            return json.dumps(trajectory_store.export_dataset(target, format=format), ensure_ascii=False)

        @registry.register
        def replay_experience(query: str, limit: int = 3) -> str:
            """Retrieves similar past solved/failed task trajectories for few-shot guidance."""
            return json.dumps({"lessons": trajectory_store.retrieve_similar_lessons(query, limit=limit)}, ensure_ascii=False)

        @registry.register
        def dataset_stats() -> str:
            """Returns counts and quality metrics for recorded SFT, DPO and failure trajectories."""
            return json.dumps(trajectory_store.dataset_stats(), ensure_ascii=False)

    if telemetry is not None:
        @registry.register
        def observability_report(limit: int = 10) -> str:
            """Returns a full observability report: per-step/turn cost & time, failure dashboard, recurring errors, and extracted lessons."""
            return json.dumps(telemetry.report(limit=limit), ensure_ascii=False)

        @registry.register
        def failure_lessons(limit: int = 5) -> str:
            """Extracts deterministic operational lessons from recurring failures and failed tools to add to memory/skills."""
            return json.dumps({"lessons": telemetry.extract_lessons(limit=limit)}, ensure_ascii=False)

    if audit_log is not None:
        @registry.register
        def audit_log_verify(limit: int = 50) -> str:
            """Verifies the tamper-evident hash chain of the tool-call audit log and returns recent entries."""
            report = audit_log.verify()
            report["entries_sample"] = audit_log.read(limit=limit)
            return json.dumps(report, ensure_ascii=False)


    @registry.register
    def crawl_markdown(url: str) -> str:
        """Extracts clean LLM-ready Markdown from a webpage (Crawl4AI-powered with built-in fallback)."""
        guard = SecurityGuard()
        res = chrome.crawl_markdown(url=url)
        if isinstance(res, dict) and res.get("markdown"):
            inj = guard.scan_injection(res["markdown"])
            if not inj["safe"]:
                res["security_warning"] = f"Potential prompt injection detected in page: {inj['injection_hits']}"
        return json.dumps(res, ensure_ascii=False)

    @registry.register
    def security_scan(text: str, redact_pii: bool = True) -> str:
        """Scans text for prompt-injection patterns and optionally redacts PII (emails, phones, cards)."""
        guard = SecurityGuard()
        inj = guard.scan_injection(text)
        pii = guard.scan_and_redact_pii(text) if redact_pii else {"has_pii": False, "types": [], "sanitized": text}
        return json.dumps(
            {
                "safe": inj["safe"] and not pii["has_pii"],
                "injection_hits": inj["injection_hits"],
                "pii_types": pii["types"],
                "sanitized_text": pii["sanitized"],
            },
            ensure_ascii=False,
        )


    @registry.register
    def parse_document(path: str, max_chars: int = 12000) -> str:
        """Extracts clean text/Markdown from PDF, DOCX, XLSX, HTML, CSV, or text files in workspace."""
        import html as _html
        import re as _re
        import xml.etree.ElementTree as _ET
        import zipfile as _zf

        target = _safe_path(path)
        if not target.is_file():
            return json.dumps({"error": f"File not found: {path}"}, ensure_ascii=False)
        ext = target.suffix.lower()
        text = ""
        engine = "builtin"

        if ext == ".pdf":
            try:
                import pymupdf4llm
                text = pymupdf4llm.to_markdown(str(target))
                engine = "pymupdf4llm"
            except Exception:
                try:
                    from docling.document_converter import DocumentConverter
                    conv = DocumentConverter()
                    text = conv.convert(str(target)).document.export_to_markdown()
                    engine = "docling"
                except Exception:
                    try:
                        import pypdfium2 as pdfium
                        pdf = pdfium.PdfDocument(str(target))
                        pages = [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))]
                        text = "\n\n".join(pages)
                        engine = "pypdfium2"
                    except Exception:
                        return json.dumps({"error": "PDF parsing requires pymupdf4llm, docling, or pypdfium2."}, ensure_ascii=False)
        elif ext == ".docx":
            try:
                with _zf.ZipFile(target) as z:
                    xml_data = z.read("word/document.xml")
                root = _ET.fromstring(xml_data)
                paras = ["".join(p.itertext()) for p in root.iter() if p.tag.endswith("}p")]
                text = "\n".join(p for p in paras if p.strip())
                engine = "zip-xml"
            except Exception as exc:
                return json.dumps({"error": f"DOCX parse error: {exc}"}, ensure_ascii=False)
        elif ext in (".html", ".htm"):
            raw = target.read_text(encoding="utf-8", errors="replace")
            cleaned = _re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=_re.S | _re.I)
            text = _html.unescape(_re.sub(r"<[^>]+>", " ", cleaned))
            text = _re.sub(r"\s+", " ", text).strip()
            engine = "html-strip"
        else:
            text = target.read_text(encoding="utf-8", errors="replace")
            engine = "text"

        return json.dumps(
            {
                "status": "parsed",
                "path": str(target.relative_to(workspace_dir)),
                "engine": engine,
                "total_chars": len(text),
                "content": text[:max(500, int(max_chars))],
            },
            ensure_ascii=False,
        )


    if session_store is not None:
        @registry.register
        def recall_memory(query: str, max_chars: int = 3000, include_long_term: bool = True) -> str:
            """Recalls conversation messages plus durable facts and episodic summaries relevant to a query within a character budget."""
            res = session_store.recall_within_budget(query=query, max_chars=max_chars, session_id=conversation_id)
            if long_term_memory is not None and include_long_term:
                remaining = max(0, int(max_chars) - int(res.get("used_chars", 0)))
                facts_sel: List[Dict[str, Any]] = []
                episodes_sel: List[Dict[str, Any]] = []
                added_chars = 0
                for fact in long_term_memory.search(query, limit=8, touch=True):
                    cost = len(str(fact.get("content") or "")) + 40
                    if added_chars + cost > remaining:
                        break
                    facts_sel.append(fact)
                    added_chars += cost
                for ep in long_term_memory.search_episodes(query, limit=4):
                    cost = len(str(ep.get("summary") or "")) + 60
                    if added_chars + cost > remaining:
                        break
                    episodes_sel.append(ep)
                    added_chars += cost
                res["facts"] = facts_sel
                res["episodes"] = episodes_sel
                res["used_chars"] = int(res.get("used_chars", 0)) + added_chars
            return json.dumps(res, ensure_ascii=False)

    @registry.register
    def validate_json_schema(raw_json: str, required_keys_json: str = "[]") -> str:
        """Validates and repairs a JSON payload against required keys (Instructor-style structured output check)."""
        import re as _re
        cleaned = (raw_json or "").strip()
        fence = _re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=_re.I)
        if fence:
            cleaned = fence.group(1).strip()
        elif not cleaned.startswith(("{", "[")):
            obj_m = _re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", cleaned)
            if obj_m:
                cleaned = obj_m.group(1).strip()
        try:
            parsed = json.loads(cleaned)
        except Exception as exc:
            return json.dumps({"valid": False, "error": f"Invalid JSON: {exc}"}, ensure_ascii=False)
        req = json.loads(required_keys_json) if isinstance(required_keys_json, str) else required_keys_json
        if isinstance(parsed, dict) and isinstance(req, list):
            missing = [k for k in req if k not in parsed]
            if missing:
                return json.dumps({"valid": False, "missing_keys": missing, "data": parsed}, ensure_ascii=False)
        return json.dumps({"valid": True, "data": parsed}, ensure_ascii=False)


    @registry.register
    def query_data_file(path: str, sql: str = "SELECT * FROM data LIMIT 20") -> str:
        """Runs a read-only SQL SELECT query on a CSV or SQLite file in the workspace (table name: data for CSV)."""
        import csv as _csv
        import sqlite3 as _sql

        target = _safe_path(path)
        if not target.is_file():
            return json.dumps({"error": f"File not found: {path}"}, ensure_ascii=False)
        q = (sql or "SELECT * FROM data LIMIT 20").strip()
        if not q.lower().startswith("select"):
            return json.dumps({"error": "Only read-only SELECT queries are allowed."}, ensure_ascii=False)

        if target.suffix.lower() == ".csv":
            with target.open("r", encoding="utf-8-sig", newline="") as f:
                reader = list(_csv.DictReader(f))
            if not reader:
                return json.dumps({"columns": [], "rows": [], "count": 0}, ensure_ascii=False)
            cols = list(reader[0].keys())
            conn = _sql.connect(":memory:")
            try:
                col_defs = ", ".join(f'"{c}" TEXT' for c in cols)
                conn.execute(f"CREATE TABLE data ({col_defs})")
                placeholders = ", ".join("?" for _ in cols)
                for r in reader:
                    conn.execute(f"INSERT INTO data VALUES ({placeholders})", [r.get(c, "") for c in cols])
                conn.row_factory = _sql.Row
                rows = [dict(row) for row in conn.execute(q).fetchall()]
                return json.dumps({"columns": list(rows[0].keys()) if rows else cols, "rows": rows[:100], "count": len(rows)}, ensure_ascii=False)
            except Exception as exc:
                return json.dumps({"error": f"SQL error: {exc}"}, ensure_ascii=False)
            finally:
                conn.close()
        elif target.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
            conn = _sql.connect(f"file:{target}?mode=ro", uri=True)
            try:
                conn.row_factory = _sql.Row
                rows = [dict(row) for row in conn.execute(q).fetchall()]
                return json.dumps({"columns": list(rows[0].keys()) if rows else [], "rows": rows[:100], "count": len(rows)}, ensure_ascii=False)
            except Exception as exc:
                return json.dumps({"error": f"SQL error: {exc}"}, ensure_ascii=False)
            finally:
                conn.close()
        return json.dumps({"error": "Unsupported file type. Use .csv or .db/.sqlite."}, ensure_ascii=False)

    return registry
