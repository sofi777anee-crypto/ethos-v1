"""Core ReAct / Tool-Calling loop with prompt-cache stability, telemetry, compression, hooks, and subagents."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
import ast
import hashlib
import json
import os
import re
import threading
import uuid
import contextvars
from pathlib import Path
import time
from typing import Any, Callable, Dict, List, Optional

from .backends import ExecutionBackend, LocalLinuxBackend, resolve_execution_backend
from .cancellation import TurnControl, TurnCancelled, cancellation_scope, check_cancelled, current_control
from .checkpoints import CheckpointStore
from .browser import ChromeBrowser
from .cache import CacheHub, LLMCache, UnifiedCache
from .config import AgentConfig
from .automations import EventAutomationEngine
from .design_canvas import DesignCanvasManager
from .design_importer import DesignToCodeImporter
from .browser_extension_bridge import BrowserExtensionBridge
from .connectors_hub import ConnectorsHub
from .billing_portal import BillingPortalManager
from .mobile_builder import MobileAppBuilder
from .project_memory import ProjectMemoryStore
from .public_preview import PublicPreviewManager
from .desktop_daemon import DesktopDaemonBridge
from .game_sandbox import GameSandboxManager
from .video_timeline import VideoTimelineManager
from .webapp_host import WebAppHostManager
from .cron import CronScheduler
from .critic import CriticVerifier
from .events import EventBus
from .context_budget import ContextBudgetManager, extract_key_lines, is_important_line, prune_tool_output
from .fts_memory import FTS5MemoryIndex
from .multi_agent import (
    BudgetTracker,
    MultiAgentOrchestrator,
    get_agent_context,
)
from .google_workspace import GoogleWorkspaceClient
from .knowledge import KnowledgeBase
from .llm import BaseLLMProvider, create_llm_provider
from .memory import ConversationMemory, MarkdownMemoryStore, Message, SessionStore
from .long_term_memory import LongTermMemoryStore, auto_summarize_session, extract_durable_facts
from .planner import TaskPlanner
from .plugins import PluginLoader
from .policy import ToolPolicy, redact_secrets
from .security import AuditLog
from .rl_export import TrajectoryStore
from .router import ModelRouter, MultiProviderRouter
from .scratchpad import SpillManager
from .search import ParallelDeepSearch
from .self_improve import SelfImprover
from .snapshots import SnapshotManager
from .process_manager import ProcessManager
from .skills import SkillManager
from .telemetry import SessionTelemetry
from .persistent_cache import PersistentToolCache, SemanticQueryCache
from .tool_cache import CrossSessionToolCache
from .quality_gate import polish_final_output
from .slash_commands import execute_instant_slash_command, parse_slash_command
from .delivery_gate import verify_path
from .tools import ToolRegistry, create_default_registry

_READ_ONLY_TOOLS = frozenset({
    "calculator", "read_workspace_file", "list_workspace_files", "web_search",
    "browse_url", "deep_research", "youtube_get_transcript", "media_extract_video_info",
    "knowledge_search", "repo_inspect", "git_diff",
})



_WEBSITE_PROJECT_KEYWORDS = (
    "موقع", "مواقع", "صفحة هبوط", "صفحة ويب", "متجر إلكتروني", "متجر الكتروني",
    "مدونة", "معرض أعمال", "بورتفوليو", "لاندنج", "website", "web site",
    "landing page", "webapp", "web app", "web application", "portfolio site",
    "e-commerce", "ecommerce", "storefront", "webpage", "web page",
)
_WEBSITE_SINGLE_FILE_KEYWORDS = (
    "ملف واحد", "ملفاً واحداً", "ملفا واحدا", "صفحة واحدة", "صفحة html واحدة",
    "single file", "single-file", "one file", "one-file", "one page html",
    "single html", "inline html",
)


def _is_website_project_request(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in _WEBSITE_PROJECT_KEYWORDS)


def _requests_single_file_site(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in _WEBSITE_SINGLE_FILE_KEYWORDS)


def classify_user_intent(text: str) -> Dict[str, Any]:
    """Classifies user intent so the agent balances speed, depth, and tool selection."""
    t = (text or "").strip().lower()
    if any(k in t for k in ("youtube.com", "youtu.be", "tiktok.com", "instagram.com", "vimeo.com", "فيديو", "يوتيوب", "video", "audio", "transcribe")):
        return {"intent": "research_and_media", "fast_path": False, "hint": "Extract/transcribe media accurately and summarize key points."}
    if _is_website_project_request(t):
        hint = "Build a real multi-file website project (index.html + separate CSS/JS/assets) in workspace, then publish via webapp_publish source_dir and verify via webapp_verify."
        if _requests_single_file_site(t):
            hint = "The user explicitly requested a single-file page; inline CSS/JS in one HTML file is allowed, then verify via webapp_verify."
        return {"intent": "code_and_files", "fast_path": False, "hint": hint}
    if any(k in t for k in (".py", ".js", ".html", ".json", ".csv", ".pdf", "code", "build", "create", "write", "run", "app", "deploy", "backup", "sandbox", "كود", "ملف", "شغل", "انشئ", "أنشئ", "اصنع", "تطبيق", "موقع", "نسخ", "البيئة", "مساحة العمل", "مساحة التخزين", "المساحة المتاحة", "الموارد المتاحة", "linux", "docker", "systemd", "nginx", "server", "sql", "sqlite", "excel", "xlsx", "pptx", "slides", "email", "skill", "برمج", "خادم", "قاعدة", "أرسل", "ارسل", "ارسم", "صورة", "شعار", "انشر")):
        return {"intent": "code_and_files", "fast_path": False, "hint": "Execute tools, verify modified files, and deliver concrete outputs."}
    if any(k in t for k in ("http://", "https://", "search", "research", "analyze", "compare", "ابحث", "بحث", "حلل", "قارن")):
        return {"intent": "research_and_media", "fast_path": False, "hint": "Synthesize multi-source findings with clear structure and citations."}
    if t in ("ابدا", "ابدأ", "نفذ", "كمل", "استمر", "نعم", "علمي", "start", "go", "proceed", "do it", "continue", "yes"):
        return {"intent": "action_followup", "fast_path": False, "hint": "Continue and execute the pending user task using tools immediately."}
    if len(t) <= 120:
        return {"intent": "casual_or_qa", "fast_path": True, "hint": "Respond directly, clearly, and concisely without unnecessary tool overhead."}
    return {"intent": "general_task", "fast_path": False, "hint": "Understand the user's underlying goal and deliver a thorough, structured response."}


def _is_fast_conversational_query(text: str) -> bool:
    return bool(classify_user_intent(text).get("fast_path", False))


_AUTO_PLAN_EXCLUDED_INTENTS = frozenset({"casual_or_qa"})
_AUTO_PLAN_ELIGIBLE_INTENTS = frozenset({
    "code_and_files", "research_and_media", "general_task", "action_followup",
})
_AUTO_PLAN_VERBS = (
    "ابن", "ابني", "ابْنِ", "انشئ", "أنشئ", "اصنع", "اكتب", "ابحث", "حلل",
    "قارن", "خطط", "طور", "برمج", "أصلح", "اصلح", "حسّن", "انشر", "نفذ",
    "أنشئ", "صمم", "build", "create", "write", "research", "analyze", "compare",
    "plan", "implement", "develop", "design", "fix", "deploy", "make",
)
_AUTO_PLAN_NOUN_HINTS = (
    "موقع", "تطبيق", "متجر", "نظام", "مشروع", "تقرير", "خطة", "واجهة",
    "مصادر", "موضوع", "بحث", "تحليل", "اختبار", "منصة", "خدمة", "أداة",
    "website", "site", "app", "system", "project", "report", "store", "platform",
    "research", "analysis", "feature", "service",
)
_AUTO_PLAN_MIN_WORDS = 4
_AUTO_PLAN_LONG_CHARS = 60
_AUTO_PLAN_LONG_WORDS = 8


def _task_is_nontrivial(text: str) -> bool:
    """Small threshold helper deciding whether a task deserves a plan."""
    t = (text or "").strip().lower()
    if not t:
        return False
    tokens = re.findall(r"[\w\u0600-\u06FF]+", t)
    if len(tokens) < 2:
        return False
    has_verb = any(v in t for v in _AUTO_PLAN_VERBS)
    has_noun = any(n in t for n in _AUTO_PLAN_NOUN_HINTS)
    if has_verb and has_noun:
        return True
    multi_markers = (" ثم ", "،", " كامل", " كاملة", " متعدد", " multiple", " then ", " full ")
    if has_verb and len(tokens) >= _AUTO_PLAN_MIN_WORDS and any(m in t for m in multi_markers):
        return True
    return bool(len(t) >= _AUTO_PLAN_LONG_CHARS and len(tokens) >= _AUTO_PLAN_LONG_WORDS)


def should_auto_plan(user_input: str, intent: Optional[Dict[str, Any]] = None) -> bool:
    """Returns whether a user turn should be bootstrapped into a plan."""
    text = (user_input or "").strip()
    if not text:
        return False
    if text.lower().startswith("/fast"):
        return False
    intent_info = intent if isinstance(intent, dict) and intent.get("intent") else classify_user_intent(text)
    intent_name = str(intent_info.get("intent") or "")
    if intent_name in _AUTO_PLAN_EXCLUDED_INTENTS:
        return False
    if bool(intent_info.get("fast_path", False)):
        return False
    if intent_name and intent_name not in _AUTO_PLAN_ELIGIBLE_INTENTS:
        return False
    return _task_is_nontrivial(text)


def _fallback_plan_steps(intent: Any = None, user_input: str = "") -> List[str]:
    """Deterministic 3-4 step scaffold used when the planning LLM call fails."""
    if isinstance(intent, dict):
        intent_name = str(intent.get("intent") or "")
    else:
        intent_name = str(intent or "")
    if intent_name == "code_and_files" and _is_website_project_request(user_input or ""):
        return [
            "تحليل متطلبات الموقع وتحديد هيكل الصفحات والملفات",
            "إنشاء ملفات الموقع (HTML/CSS/JS) وتنفيذ الوظائف المطلوبة",
            "نشر الموقع والتحقق من الروابط والأصول وإصلاح أي أخطاء",
            "تلخيص المخرجات النهائية وروابط التسليم",
        ]
    if intent_name == "code_and_files":
        return [
            "تحديد المتطلبات والملفات المطلوب إنشاؤها أو تعديلها",
            "تنفيذ التغييرات البرمجية المطلوبة باستخدام الأدوات",
            "تشغيل التحقق أو الاختبارات وإصلاح الأخطاء",
            "تسليم النتائج وتلخيص ما تم إنجازه",
        ]
    if intent_name == "research_and_media":
        return [
            "تحديد نطاق البحث والأسئلة والمصادر المطلوبة",
            "جمع المعلومات من المصادر وتحليلها واستخراج النقاط الرئيسية",
            "تلخيص النتائج مع الاستشهادات والتحقق من اكتمال الإجابة",
        ]
    return [
        "تحديد الهدف والمتطلبات بدقة",
        "تنفيذ الخطوات الأساسية المطلوبة باستخدام الأدوات",
        "مراجعة النتائج والتحقق من الاكتمال",
        "تقديم النتيجة النهائية وتلخيص ما أنجز",
    ]


def _parse_auto_plan_steps(raw: str) -> List[Any]:
    """Parses a compact JSON plan response into planner step inputs."""
    text = (raw or "").strip()
    if not text:
        return []
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    parsed: Any = None
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        candidates = []
        for opener, closer in (("{", "}"), ("[", "]")):
            start = text.find(opener)
            end = text.rfind(closer)
            if start != -1 and end > start:
                candidates.append(text[start:end + 1])
        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
                break
            except (ValueError, TypeError):
                continue
    if isinstance(parsed, dict):
        parsed = parsed.get("steps", parsed.get("plan"))
    if not isinstance(parsed, list):
        return []
    steps: List[Any] = []
    for item in parsed:
        if isinstance(item, str):
            title = item.strip()
            if title:
                steps.append(title[:200])
        elif isinstance(item, dict):
            title = str(item.get("title") or item.get("name") or item.get("step") or "").strip()
            if not title:
                continue
            entry: Dict[str, Any] = {"title": title[:200]}
            deps = item.get("depends_on", item.get("after"))
            if isinstance(deps, (int, float)):
                entry["depends_on"] = [int(deps)]
            elif isinstance(deps, (list, tuple)):
                entry["depends_on"] = [int(d) for d in deps if isinstance(d, (int, float))]
            notes = item.get("notes")
            if isinstance(notes, str) and notes.strip():
                entry["notes"] = notes.strip()[:1000]
            steps.append(entry)
    return steps[:7]


def _dedupe_intro_text(text: str) -> str:
    """Drops repeated or near-identical sentences from a streamed intro."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    sentences = [
        part.strip()
        for part in re.split(r"(?<=[.!?؟。])(?=\S)|\n+", raw)
        if part.strip()
    ]
    if len(sentences) < 2:
        return " ".join(raw.split())

    def _normalize(value: str) -> str:
        value = re.sub(r"[\u064B-\u0652\u0670]", "", value).lower()
        return value.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"}))

    def _tokens(value: str) -> set:
        return set(re.findall(r"[\w\u0600-\u06FF]+", _normalize(value)))

    kept: List[str] = []
    kept_tokens: List[set] = []
    for sentence in sentences:
        tokens = _tokens(sentence)
        duplicate = False
        if tokens:
            for previous in kept_tokens:
                if previous and len(tokens & previous) / len(tokens | previous) >= 0.6:
                    duplicate = True
                    break
        if not duplicate:
            kept.append(sentence)
            kept_tokens.append(tokens)
    return " ".join(kept).strip()


_QUOTA_EXHAUSTED_MARKERS = (
    "daily_limit", "daily limit", "allowance is used up",
    "quota exceeded", "insufficient_quota", "capacity_limit",
)
_QUOTA_COOLDOWN_SECONDS = 3600.0


def _is_quota_exhausted_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(marker in msg for marker in _QUOTA_EXHAUSTED_MARKERS)


def _provider_in_cooldown(provider: BaseLLMProvider) -> bool:
    return time.monotonic() < float(getattr(provider, "_cooldown_until", 0.0) or 0.0)

class LLMCircuitBreaker:
    """Thread-safe circuit breaker for primary LLM provider with automatic half-open recovery."""

    def __init__(self, failure_threshold: int = 4, recovery_timeout: float = 30.0) -> None:
        self.failure_threshold = max(2, int(failure_threshold))
        self.recovery_timeout = max(1.0, float(recovery_timeout))
        self._failures = 0
        self._opened_at: Optional[float] = None
        self._lock = threading.Lock()

    def is_open(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return False
            if (time.monotonic() - self._opened_at) >= self.recovery_timeout:
                return False
            return True

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> bool:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._opened_at = time.monotonic()
                return True
            return False


def _is_transient_llm_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "rate limit", "timeout", "timed out", "502", "503", "504", "temporarily unavailable", "connection reset"))


def _is_service_unavailable_error(exc: Exception) -> bool:
    code = getattr(exc, "status_code", None)
    if code is None:
        code = getattr(exc, "code", None)
    if code in (502, 503, 504):
        return True
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in (
            "502", "503", "504",
            "service unavailable", "service temporarily unavailable",
            "bad gateway", "gateway timeout", "temporarily unavailable",
        )
    )


def _is_request_timeout_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return isinstance(exc, TimeoutError) or any(
        token in msg for token in ("timeout", "timed out", "read timed out")
    )


_JARVIS_FALLBACK_MODELS = ("gpt-6-astra", "gpt-6.3-astra")

class GeneralAIAgent:
    """Hermes-class general AI agent with closed learning loop, subagents, cron, MCP, Linux, and Chrome."""

    def __init__(
        self,
        config: Optional[AgentConfig] = None,
        llm: Optional[BaseLLMProvider] = None,
        fallback_llm: Optional[BaseLLMProvider] = None,
        tools: Optional[ToolRegistry] = None,
        on_tool_call: Optional[Callable[[str, dict], None]] = None,
        on_tool_result: Optional[Callable[[str, str], None]] = None,
        execution_backend: Optional[ExecutionBackend] = None,
        policy: Optional[ToolPolicy] = None,
        model_router: Optional[ModelRouter] = None,
        multi_router: Optional[MultiProviderRouter] = None,
        _is_subagent: bool = False,
        session_store: Optional[SessionStore] = None,
        initial_session_id: str = "",
        audit_log: Optional[AuditLog] = None,
    ) -> None:
        self.config = config or AgentConfig()
        self.config.ensure_directories()
        self._is_subagent = _is_subagent
        self._controls = {}
        self._controls_lock = threading.Lock()

        self.memory_store = MarkdownMemoryStore(self.config.memories_dir)
        self.checkpoint_store = CheckpointStore(self.config.data_dir)
        self.session_store = session_store or SessionStore(self.config.sessions_db_path)
        self.session_id = initial_session_id or self.session_store.new_session(title="subagent" if _is_subagent else "interactive")
        self.skill_manager = SkillManager(self.config.skills_dir)
        self.cron_scheduler = CronScheduler(self.config.jobs_file)
        self.automation_engine = EventAutomationEngine(self.config.data_dir / "automations.json")
        app_prefix = f"/apps/{self.session_id}/" if self.config.conversation_isolated else "/apps/"
        self.webapp_host = WebAppHostManager(self.config.workspace_dir, self.config.data_dir, route_prefix=app_prefix)
        self.public_previews = PublicPreviewManager(self.config.workspace_dir, self.config.data_dir)
        self.design_canvas = DesignCanvasManager(self.config.workspace_dir, self.config.data_dir)
        self.design_importer = DesignToCodeImporter(self.config.workspace_dir, webapp_host=self.webapp_host, design_canvas=self.design_canvas)
        self.desktop_daemon = DesktopDaemonBridge(self.config.data_dir)
        self.browser_ext_bridge = BrowserExtensionBridge(self.config.data_dir)
        self.connectors_hub = ConnectorsHub(self.config.data_dir)
        self.project_memory = ProjectMemoryStore(self.config.profile_dir)
        self.long_term_memory = LongTermMemoryStore(self.config.profile_dir / "long_term_memory.db")
        self.audit_log = audit_log or AuditLog(self.config.profile_dir / "audit" / "audit.jsonl")
        self.mobile_builder = MobileAppBuilder(self.config.workspace_dir, self.config.data_dir, webapp_host=self.webapp_host)
        self.billing_portal = BillingPortalManager(self.config.data_dir)
        self.video_timeline = VideoTimelineManager(self.config.workspace_dir, self.config.data_dir)
        game_prefix = f"/games/{self.session_id}/" if self.config.conversation_isolated else "/games/"
        self.game_sandbox = GameSandboxManager(self.config.workspace_dir, self.config.data_dir, route_prefix=game_prefix)
        self._in_automation = False
        self.telemetry = SessionTelemetry(persistence_path=self.config.data_dir / f"usage_{self.session_id}.json")
        self.subagent_runs: List[Dict[str, Any]] = []
        self.on_progress_note: Optional[Callable[[str], None]] = None
        self.on_intro_token: Optional[Callable[[str], None]] = None
        self.on_stream_reset: Optional[Callable[[], None]] = None
        self._turn_snapshot_id: Optional[str] = None
        self._last_turn_snapshot_id: Optional[str] = None
        self._turn_modified_files: List[str] = []
        self.last_cascade_report: Dict[str, Any] = {
            "matched_skills": [],
            "recalled_count": 0,
            "knowledge_hits": 0,
            "used_chars": 0,
        }
        if execution_backend is not None:
            self.execution_backend = execution_backend
        else:
            auto_docker = (
                self.config.auto_docker_sandbox
                if self.config.auto_docker_sandbox is not None
                else (self.config.provider != "mock")
            )
            self.execution_backend = resolve_execution_backend(
                backend_type="auto" if auto_docker else "local",
                workspace_dir=self.config.workspace_dir,
                require_sandbox=self.config.require_sandbox,
                auto_docker=auto_docker,
            )
        self.process_manager = ProcessManager(
            self.config.workspace_dir,
            command_builder=(self.execution_backend.build_argv
                             if isinstance(self.execution_backend, LocalLinuxBackend) else None),
        )
        self.plugin_loader = PluginLoader(self.config.data_dir / "plugins")
        self.event_bus = EventBus(self.config.data_dir / "traces", self.session_id)
        if not _is_subagent:
            self.event_bus.subscribe(self._on_event_for_automation)
        self.planner = TaskPlanner(self.config.workspace_dir)
        self.knowledge_base = KnowledgeBase(self.config.data_dir / "knowledge.db", self.config.workspace_dir)
        self.critic = CriticVerifier(self.config.workspace_dir, self.planner)
        self.policy = policy or ToolPolicy()
        self.spill_manager = SpillManager(self.config.data_dir / "spills" / self.session_id)
        self.snapshot_manager = SnapshotManager(self.config.workspace_dir, self.config.data_dir / "snapshots")
        self.browser = ChromeBrowser(self.config.workspace_dir, data_dir=self.config.profile_dir)
        self.deep_search = ParallelDeepSearch(self.browser)
        self.google_client = GoogleWorkspaceClient(self.config.data_dir)
        self.trajectory_store = TrajectoryStore(self.config.data_dir)
        self.llm_cache = LLMCache(self.config.data_dir / "llm_cache.db")
        if _is_subagent:
            self.self_improver = None
        else:
            _project_root = Path(__file__).resolve().parents[3]
            if not (_project_root / "server" / "ethos").is_dir():
                _project_root = Path(__file__).resolve().parents[1]
            self.self_improver = SelfImprover(_project_root, self.config.data_dir)
        self.model_router: Optional[ModelRouter] = model_router
        self.multi_router: Optional[MultiProviderRouter] = multi_router
        self.conversation = ConversationMemory(max_messages=self.config.max_history_messages)
        self._human_gate_event = threading.Event()
        self._human_gate_note: str = ""

        self.llm = llm or create_llm_provider(self.config)
        self.fallback_llm = fallback_llm
        if self.fallback_llm is None and self.config.fallback_provider:
            fb_provider = self.config.fallback_provider
            if fb_provider == self.config.provider:
                fb_cfg = replace(
                    self.config,
                    provider=fb_provider,
                    model=self.config.fallback_model or self.config.model,
                )
            else:
                fb_cfg = AgentConfig(
                    provider=fb_provider,
                    model=self.config.fallback_model or self.config.model,
                    api_key=self.config.api_key,
                    workspace_dir=self.config.workspace_dir,
                    data_dir=self.config.data_dir,
                )
            self.fallback_llm = create_llm_provider(fb_cfg)
        self._prefer_fallback_until: float = 0.0
        self._last_streamed_text: str = ""
        self._fallback_candidates: List[BaseLLMProvider] = []
        self._configure_fallback_candidates()

        subagent_fn = None if _is_subagent else self._run_subagent
        parallel_fn = None if _is_subagent else self._run_parallel_subagents
        self.tools = tools or create_default_registry(
            workspace_dir=self.config.workspace_dir,
            memory_store=self.memory_store,
            session_store=self.session_store,
            skill_manager=self.skill_manager,
            cron_scheduler=self.cron_scheduler,
            automation_engine=self.automation_engine,
            webapp_host=self.webapp_host,
            public_previews=self.public_previews,
            design_canvas=self.design_canvas,
            design_importer=self.design_importer,
            desktop_daemon=self.desktop_daemon,
            browser_ext_bridge=self.browser_ext_bridge,
            connectors_hub=self.connectors_hub,
            project_memory=self.project_memory,
            long_term_memory=self.long_term_memory,
            repo_backup_dir=self.config.data_dir / "repo_backups",
            mobile_builder=self.mobile_builder,
            billing_portal=self.billing_portal,
            video_timeline=self.video_timeline,
            game_sandbox=self.game_sandbox,
            subagent_runner=subagent_fn,
            process_manager=self.process_manager,
            execution_backend=self.execution_backend,
            planner=self.planner,
            parallel_subagent_runner=parallel_fn,
            multi_agent_runner=None if _is_subagent else self.run_multi_agent_pipeline,
            orchestrated_parallel_runner=None if _is_subagent else self._run_orchestrated_parallel,
            knowledge_base=self.knowledge_base,
            critic_verifier=self.critic,
            policy=self.policy,
            spill_manager=self.spill_manager,
            snapshot_manager=self.snapshot_manager,
            browser=self.browser,
            deep_search=self.deep_search,
            google_client=self.google_client,
            self_improver=self.self_improver,
            trajectory_store=self.trajectory_store,
            human_gate_handler=None if _is_subagent else self.wait_for_human_takeover,
            conversation_id=self.session_id,
            audit_log=self.audit_log,
            telemetry=self.telemetry,
        )

        self.on_tool_call = on_tool_call
        self.on_tool_result = on_tool_result
        self.llm_circuit_breaker = LLMCircuitBreaker()
        self.fts_memory = FTS5MemoryIndex(self.config.data_dir / "fts_memory.db")
        self.context_budget = ContextBudgetManager()
        # Cache entries may contain query-specific external responses. Keep them
        # inside this conversation's agent instance instead of sharing globally.
        self.cross_session_tool_cache = CrossSessionToolCache()
        self.persistent_tool_cache = PersistentToolCache(self.config.data_dir / "tool_cache.db")
        self.semantic_cache = SemanticQueryCache(self.config.data_dir / "semantic_cache.db")
        self.unified_cache = UnifiedCache(self.config.profile_dir / "unified_cache.db")
        self.cache_hub = CacheHub(
            self.config.profile_dir,
            llm_cache=self.llm_cache,
            persistent_tool_cache=self.persistent_tool_cache,
            semantic_cache=self.semantic_cache,
            unified_cache=self.unified_cache,
        )
        self._tool_elapsed: Dict[str, float] = {}
        self._base_model = self.config.model
        self._hooks: Dict[str, List[Callable[..., Any]]] = {
            "before_llm": [],
            "after_tool": [],
            "transform_output": [],
        }

        self.plugin_loader.load_all(self.tools, self.register_hook)

        # Prompt-caching invariant: freeze system prompt snapshot at session start
        self._frozen_system_prompt = self._assemble_system_prompt()

    def register_hook(self, event: str, fn: Callable[..., Any]) -> None:
        if event in self._hooks:
            self._hooks[event].append(fn)

    def _load_profile_state(self) -> dict:
        pfile = self.config.profile_dir / "profile_state.json"
        if pfile.is_file():
            try:
                return json.loads(pfile.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _active_project_id(self, pstate: Optional[Dict[str, Any]] = None, hint: str = "") -> str:
        """Resolves the active project: explicit session binding, else inferred from workspace.

        Workspace inference makes project memory load automatically when the user
        works inside a repository/site folder even without manually assigning a
        project first.
        """
        try:
            state = pstate if pstate is not None else self._load_profile_state()
            explicit = str((state.get("session_projects") or {}).get(self.session_id) or "").strip()
            if explicit:
                return explicit
        except Exception:
            pass
        try:
            return self.project_memory.detect_active_project(self.config.workspace_dir, hint=hint or "")
        except Exception:
            return ""

    def _build_user_profile_block(self, pstate: Dict[str, Any]) -> str:
        prefs = pstate.get("preferences")
        if not isinstance(prefs, dict):
            return ""
        name = str(prefs.get("name") or "").strip()
        email = str(prefs.get("email") or "").strip()
        lines: List[str] = []
        if name and name not in ("Local User", "Account"):
            lines.append(f"- Name: {name}")
        if email:
            lines.append(f"- Email: {email}")
        if not lines:
            return ""
        return "<user_profile>\n" + "\n".join(lines) + "\n</user_profile>"

    def _build_knowledge_block(self, query: str, k_cfg: Any) -> str:
        if not isinstance(k_cfg, dict) or not k_cfg.get("enabled", True):
            return ""
        enabled_items = [
            item for item in k_cfg.get("items", [])
            if isinstance(item, dict) and item.get("enabled", True)
            and str(item.get("content") or "").strip()
        ]
        q = (query or "").strip()
        if q:
            query_tokens = set(re.findall(r"[A-Za-z0-9_\u0600-\u06FF]{2,}", q.lower()))
            ranked = []
            for item in enabled_items:
                item_text = f"{item.get('title', 'Note')} {item.get('content', '')}".lower()
                item_tokens = set(re.findall(r"[A-Za-z0-9_\u0600-\u06FF]{2,}", item_text))
                ranked.append((len(query_tokens & item_tokens), item))
            ranked.sort(key=lambda pair: pair[0], reverse=True)
            relevant = [item for score, item in ranked if score > 0][:5]
            if not relevant:
                relevant = enabled_items[-3:]
        else:
            relevant = enabled_items[-3:]
        lines: List[str] = []
        used_chars = 0
        for item in relevant:
            title = str(item.get("title") or "Note")
            content = str(item.get("content") or "")
            remaining = max(0, 3600 - used_chars)
            if remaining <= 0:
                break
            content = content[:remaining]
            lines.append(f"- {title}: {content}")
            used_chars += len(title) + len(content)
        if q and hasattr(self, "knowledge_base"):
            try:
                hits = self.knowledge_base.search(q, limit=3)
                for h in hits:
                    if str(h.get("doc_path", "")).startswith("profile_knowledge/"):
                        continue
                    snippet = (h.get("content") or h.get("text") or h.get("snippet") or "").strip()
                    if snippet:
                        lines.append(f"- [{h.get('doc_path', 'kb')}]: {snippet[:300]}")
            except Exception:
                pass
        if not lines:
            return ""
        return "<knowledge_context>\n" + "\n".join(lines) + "\n</knowledge_context>"

    def _assemble_system_prompt(self) -> str:
        parts = [self.config.system_prompt]
        pstate = self._load_profile_state()
        profile_block = self._build_user_profile_block(pstate)
        if profile_block:
            parts.append(profile_block)
        mem_block = self.memory_store.format_for_prompt()
        if mem_block:
            parts.append(mem_block)

                # Phase 7: Per-project custom instructions
        proj_id = pstate.get("session_projects", {}).get(self.session_id)
        if proj_id:
            for pr in pstate.get("projects", []):
                if pr.get("id") == proj_id and pr.get("instructions"):
                    parts.append(f"<project_instructions name=\"{pr.get('name', 'Project')}\">\n{pr['instructions']}\n</project_instructions>")
                    break

        # Phase 1: Real Knowledge toggle & retrieval injection
        k_cfg = pstate.get("knowledge", {})
        active_q = getattr(self, "_active_user_input", "") or ""
        knowledge_block = self._build_knowledge_block(active_q, k_cfg)
        if knowledge_block:
            parts.append(knowledge_block)

        # Deep Upgrade 1: Auto-Recall past session snippets & trajectory lessons
        active_q = getattr(self, "_active_user_input", "") or ""
        if active_q and not self._is_subagent:
            rec_lines: List[str] = []
            try:
                recalled = self.session_store.recall_within_budget(
                    active_q, max_chars=700, session_id=self.session_id
                )
                for sn in (recalled.get("items") or recalled.get("snippets") or [])[:2]:
                    txt = str(sn.get("content") or "").strip()
                    if txt:
                        rec_lines.append(f"- [past session]: {txt[:240]}")
            except Exception:
                pass
            try:
                lessons = self.trajectory_store.retrieve_similar_lessons(active_q, limit=2)
                for ls in lessons:
                    sol = str(ls.get("solution") or ls.get("final_response") or "").strip()
                    if sol:
                        rec_lines.append(f"- [past lesson]: {sol[:220]}")
            except Exception:
                pass
            if rec_lines:
                parts.append("<auto_recalled_experience>\n" + "\n".join(rec_lines) + "\n</auto_recalled_experience>")

        # Phase 1: Real Skills toggle filtering
        s_states = pstate.get("skill_states", {})
        disabled = {name for name, enabled in s_states.items() if enabled is False}
        skills_block = self.skill_manager.format_compact_catalog(disabled_skills=disabled)
        if skills_block:
            parts.append(skills_block)

        # Phase 3 (v70): Cascade Dynamic Context & Skill Loader
        if active_q:
            cascade_res = self.skill_manager.cascade_match_skills(
                active_q,
                disabled_skills=disabled,
                max_skills=2,
                max_chars=2400,
            )
            if cascade_res.get("context_block"):
                parts.append(cascade_res["context_block"])
            self.last_cascade_report = {
                "query": active_q[:160],
                "matched_skills": cascade_res.get("matched_skills", []),
                "used_chars": cascade_res.get("used_chars", 0),
                "knowledge_enabled": bool(k_cfg.get("enabled", True)),
            }
            if cascade_res.get("matched_skills") and hasattr(self, "event_bus"):
                try:
                    self.event_bus.emit(
                        "cascade_loaded",
                        skills=[m["name"] for m in cascade_res["matched_skills"]],
                        used_chars=cascade_res.get("used_chars", 0),
                    )
                except Exception:
                    pass
        parts.append(
            "Intent & Response Quality Standard: Always infer the user's true underlying intent and match their language/tone. "
            "Lead directly with the answer in sentence 1 without robotic filler; use crisp structure "
            "(bullets or Markdown comparison tables for multi-option trade-offs), concrete specifics, and cite verified URLs or file paths."
        )
        return "\n\n".join(parts)

    def _build_turn_system_prompt(self, user_input: str) -> str:
        base = self._frozen_system_prompt
        q = (user_input or "").strip()
        if not q:
            return base
        pstate = self._load_profile_state()
        s_states = pstate.get("skill_states", {})
        disabled = {name for name, enabled in s_states.items() if enabled is False}
        k_cfg = pstate.get("knowledge", {})
        profile_block = self._build_user_profile_block(pstate)
        knowledge_block = self._build_knowledge_block(q, k_cfg)
        intent_info = classify_user_intent(q)
        intent_block = f"<turn_intent type=\"{intent_info['intent']}\">{intent_info['hint']}</turn_intent>"
        if intent_info["fast_path"]:
            # Fast conversational turns skip tools, but they still need account
            # knowledge and the user's profile (for example their name).
            fast_blocks = [intent_block]
            if profile_block:
                fast_blocks.append(profile_block)
            if knowledge_block:
                fast_blocks.append(knowledge_block)
            try:
                ltm_block = self.long_term_memory.format_for_prompt(
                    q, project_id=self._active_project_id(pstate, hint=q), max_chars=900, limit=4
                )
                if ltm_block:
                    fast_blocks.append(ltm_block)
            except Exception:
                pass
            try:
                plan_block = "" if self._is_subagent else self.planner.prompt_block()
                if plan_block:
                    fast_blocks.append(plan_block)
            except Exception:
                pass
            return base + "\n\n" + "\n\n".join(fast_blocks)

        def _run_cascade() -> Dict[str, Any]:
            return self.skill_manager.cascade_match_skills(
                q, disabled_skills=disabled, max_skills=2, max_chars=2400
            )

        active_project_id = self._active_project_id(pstate, hint=q)

        def _run_proj() -> str:
            if active_project_id:
                return self.project_memory.format_for_prompt(active_project_id, query=q) or ""
            return ""

        def _run_ltm() -> str:
            blocks: List[str] = []
            try:
                ltm_block = self.long_term_memory.format_for_prompt(
                    q, project_id=active_project_id, max_chars=1100, limit=5
                )
                if ltm_block:
                    blocks.append(ltm_block)
            except Exception:
                pass
            try:
                episodes = self.long_term_memory.search_episodes(q, limit=2)
                ep_lines: List[str] = []
                for ep in episodes:
                    summary = " ".join(str(ep.get("summary") or "").split())
                    if not summary:
                        continue
                    when = str(ep.get("ended_at") or ep.get("updated_at") or "")[:10]
                    ep_lines.append(
                        f"- [{when}|ثقة={float(ep.get('confidence', 0.6)):.2f}|{str(ep.get('session_id') or '')[:8]}] "
                        f"{ep.get('title', '')}: {summary[:280]}"
                    )
                if ep_lines:
                    blocks.append("<episodic_memory>\n" + "\n".join(ep_lines) + "\n</episodic_memory>")
            except Exception:
                pass
            return "\n".join(blocks)

        def _run_fts() -> str:
            try:
                fts_hits = self.fts_memory.search(user_input, limit=3)
                if fts_hits:
                    lines = [f"- {h['title']}: {h['content'][:220]}" for h in fts_hits]
                    return "<fts5_memory_recall>\n" + "\n".join(lines) + "\n</fts5_memory_recall>"
            except Exception:
                pass
            return ""

        with ThreadPoolExecutor(max_workers=4) as pool:
            f_cas = pool.submit(_run_cascade)
            f_prj = pool.submit(_run_proj)
            f_ltm = pool.submit(_run_ltm)
            f_fts = pool.submit(_run_fts)
            cascade_res = f_cas.result()
            pm_block = f_prj.result()
            ltm_block = f_ltm.result()
            fts_block = f_fts.result()

        self.last_cascade_report = {
            "query": q[:160],
            "matched_skills": cascade_res.get("matched_skills", []),
            "used_chars": cascade_res.get("used_chars", 0),
            "knowledge_enabled": bool(k_cfg.get("enabled", True)),
        }
        if cascade_res.get("matched_skills") and hasattr(self, "event_bus"):
            try:
                self.event_bus.emit(
                    "cascade_loaded",
                    skills=[m["name"] for m in cascade_res["matched_skills"]],
                    used_chars=cascade_res.get("used_chars", 0),
                )
            except Exception:
                pass

        extra_blocks = [intent_block]
        if intent_info.get("intent") == "code_and_files" and _is_website_project_request(q):
            if _requests_single_file_site(q):
                extra_blocks.append(
                    "<website_project_policy>المستخدم طلب صراحةً صفحة من ملف واحد؛ يجوز تجميع HTML/CSS/JS في index.html واستخدام webapp_publish(html_content=...).</website_project_policy>"
                )
            else:
                extra_blocks.append(
                    "<website_project_policy>هذا طلب إنشاء موقع: ابنِ مشروعاً متعدد الملفات في مجلد واحد داخل مساحة العمل (مثل projects/&lt;slug&gt;/) بملفات منفصلة: index.html للبنية، css/styles.css للتنسيق، js/app.js للتفاعل، ومجلد assets/ للصور والأصول عند الحاجة، مع مسارات نسبية صحيحة بين الملفات. اكتب كل ملف باستخدام write_workspace_file ثم انشر عبر webapp_publish(source_dir='projects/&lt;slug&gt;'). لا تستخدم html_content لنشر موقع كامل من ملف واحد ولا تكتفِ بوصف الخطة. بعد النشر يُشغّل webapp_publish تحققاً فعلياً (HTTP + فحص الروابط والأصول وJS وربط DOM)؛ إن فشل (site_verification_failed) فأصلح الأخطاء في verification.errors وأعد النشر، ولا تسلّم الموقع قبل ok=true، ويمكنك إعادة الفحص عبر webapp_verify(slug).</website_project_policy>"
                )
        if profile_block:
            extra_blocks.append(profile_block)
        if cascade_res.get("context_block"):
            extra_blocks.append(cascade_res["context_block"])
        if pm_block:
            extra_blocks.append(pm_block)
        if ltm_block:
            extra_blocks.append(ltm_block)
        if fts_block:
            extra_blocks.append(fts_block)

        # Re-read profile knowledge for every turn. The base prompt is frozen for
        # cache stability, but knowledge can be added or edited while the session
        # is already open. Inject only relevant enabled entries into this turn.
        if knowledge_block:
            extra_blocks.append(knowledge_block)
        try:
            plan_block = "" if self._is_subagent else self.planner.prompt_block()
            if plan_block:
                extra_blocks.append(plan_block)
        except Exception:
            pass

        return base + "\n\n" + "\n\n".join(extra_blocks)

    def _multi_agent_budget(self) -> BudgetTracker:
        return BudgetTracker(
            max_seconds=getattr(self.config, "multi_agent_max_seconds", None),
            max_tool_calls=getattr(self.config, "multi_agent_max_tool_calls", None),
            max_cost_usd=getattr(self.config, "multi_agent_max_cost_usd", None),
        )

    def _make_multi_agent_orchestrator(
        self,
        *,
        verifier: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        budget: Optional[BudgetTracker] = None,
        max_workers: Optional[int] = None,
    ) -> MultiAgentOrchestrator:
        orch = MultiAgentOrchestrator(
            subagent_runner=lambda role, prompt: self._run_subagent(prompt, role=role),
            verifier=verifier,
            max_workers=max_workers or int(getattr(self.config, "multi_agent_max_workers", 4) or 4),
            budget=budget or self._multi_agent_budget(),
        )
        orch.per_agent_seconds = getattr(self.config, "multi_agent_per_agent_seconds", None)
        orch.per_agent_tool_calls = getattr(self.config, "multi_agent_per_agent_tool_calls", None)
        return orch

    def _verify_multi_agent_result(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Verification tool step for multi-agent pipelines: delivery gate on reported files or findings check."""
        handoffs = context.get("handoffs") or {}
        coder = handoffs.get("coder") if isinstance(handoffs, dict) else None
        if isinstance(coder, dict):
            files = [str(f) for f in (coder.get("files_modified") or []) if str(f).strip()]
            if not files:
                return {
                    "passed": False,
                    "reason": "no_files_reported_for_verification",
                    "issues": ["لم يبلغ المنفذ عن أي ملفات معدلة للتحقق منها."],
                }
            report = self.verify_delivery_files(files)
            return {
                "passed": bool(report.get("ok")),
                "files_checked": files,
                "errors": report.get("errors", [])[:8],
                "warnings": report.get("warnings", [])[:8],
            }
        researcher = handoffs.get("researcher") if isinstance(handoffs, dict) else None
        if isinstance(researcher, dict) and (researcher.get("findings") or researcher.get("summary")):
            return {"passed": True, "mode": "research_findings_present"}
        results = context.get("results") if isinstance(context, dict) else None
        if isinstance(results, list) and results:
            passed = all(bool(item.get("ok")) and bool(str(item.get("output") or "").strip()) for item in results)
            return {"passed": passed, "count": len(results), "mode": "parallel_outputs_present"}
        result = context.get("result") if isinstance(context, dict) else None
        if isinstance(result, dict):
            return {
                "passed": bool(result.get("ok")) and bool(str(result.get("output") or "").strip()),
                "mode": "single_output_present",
            }
        return {"passed": False, "reason": "nothing_to_verify"}

    def _run_subagent(
        self,
        task: str,
        role: str = "",
        budget: Optional[BudgetTracker] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> str:
        ctx = get_agent_context()
        effective_role = (role or (ctx.role if ctx else "") or "").strip().lower()
        effective_budget = budget or (ctx.budget if ctx else None)
        effective_cancel = cancel_event or (ctx.cancel_event if ctx else None)
        if effective_cancel is not None and effective_cancel.is_set():
            raise TurnCancelled("cancelled_or_budget_exceeded")
        if effective_budget is not None and effective_budget.exceeded():
            raise TurnCancelled("cancelled_or_budget_exceeded")
        prompt = task
        if effective_role and not task.lstrip().startswith("[Role:"):
            prompt = f"[Role: {effective_role}] {task}"
        # Subagents inherit the parent's security policy but can never self-confirm dangerous actions.
        child_policy = replace(
            self.policy,
            confirmation_handler=None,
            auto_approve_dangerous=False,
        )
        child = GeneralAIAgent(
            config=self.config,
            llm=self.llm,
            fallback_llm=self.fallback_llm,
            _is_subagent=True,
            policy=child_policy,
            audit_log=self.audit_log,
        )
        run_id = f"sub_{len(self.subagent_runs) + 1}"
        rec = {"id": run_id, "task": task[:160], "role": effective_role, "status": "running", "result_preview": ""}
        self.subagent_runs.append(rec)
        if hasattr(self, "event_bus"):
            self.event_bus.emit("subagent_start", id=run_id, task=task[:160], role=effective_role)
        control = child.create_turn_control()
        done_event = threading.Event()
        watcher: Optional[threading.Thread] = None
        started_wall = time.perf_counter()
        remaining_at_start = effective_budget.remaining_seconds() if effective_budget is not None else None

        def _watch() -> None:
            while not done_event.wait(0.05):
                wall_elapsed = time.perf_counter() - started_wall
                timed_out = bool(remaining_at_start is not None and wall_elapsed >= remaining_at_start)
                if effective_budget is not None and effective_budget.exceeded():
                    timed_out = True
                if (effective_cancel is not None and effective_cancel.is_set()) or timed_out:
                    try:
                        child.cancel_turn(control.request_id)
                    except Exception:
                        pass
                    return

        if effective_cancel is not None or effective_budget is not None:
            watcher = threading.Thread(target=_watch, name=f"subagent-watch-{run_id}", daemon=True)
            watcher.start()
        t0 = started_wall
        try:
            out = child._run_controlled(prompt, cancellation=control)
            rec["status"] = "completed"
            rec["result_preview"] = str(out)[:240]
            if hasattr(self, "event_bus"):
                self.event_bus.emit("subagent_done", id=run_id, status="completed", role=effective_role, preview=rec["result_preview"])
            return out
        except TurnCancelled:
            rec["status"] = "stopped"
            rec["result_preview"] = "cancelled_or_budget_exceeded"
            if hasattr(self, "event_bus"):
                self.event_bus.emit("subagent_done", id=run_id, status="stopped", role=effective_role)
            raise
        except Exception as exc:
            rec["status"] = "failed"
            rec["result_preview"] = str(exc)[:200]
            if hasattr(self, "event_bus"):
                self.event_bus.emit("subagent_done", id=run_id, status="failed", role=effective_role)
            raise
        finally:
            done_event.set()
            if watcher is not None:
                watcher.join(timeout=1.0)
            try:
                child.release_turn_control(control)
            except Exception:
                pass
            if effective_budget is not None:
                try:
                    summary = child.telemetry.summary()
                    effective_budget.consume(
                        seconds=time.perf_counter() - t0,
                        tool_calls=int(summary.get("tool_calls", 0) or 0),
                        cost_usd=float(summary.get("estimated_cost_usd", 0.0) or 0.0),
                        tokens=int(summary.get("total_tokens", 0) or 0),
                    )
                except Exception:
                    pass
            child.shutdown()

    def _run_parallel_subagents(self, tasks: List[str]) -> List[Dict[str, str]]:
        self.event_bus.emit("parallel_swarm_started", count=len(tasks))
        orch = self._make_multi_agent_orchestrator(
            verifier=self._verify_multi_agent_result,
            max_workers=min(4, max(1, len(tasks))),
        )
        outcome = orch.run_parallel(
            tasks,
            role="researcher",
            verify="aggregate",
            max_workers=min(4, max(1, len(tasks))),
            cancel_on_failure=True,
        )
        results: List[Dict[str, str]] = []
        for item in outcome.get("results", []):
            results.append({
                "task_index": item.get("task_index", 0),
                "task": item.get("task", ""),
                "output": item.get("output", ""),
                "status": "completed" if item.get("ok") else ("cancelled" if item.get("cancelled") else "failed"),
                "verified": bool(item.get("verified")),
                "error": item.get("error", ""),
            })
        self.event_bus.emit(
            "parallel_swarm_completed",
            count=len(results),
            verified=bool(outcome.get("verified")),
            cancelled=bool(outcome.get("cancelled")),
        )
        return results

    def _run_orchestrated_parallel(
        self,
        tasks: List[str],
        *,
        role: str = "researcher",
        max_workers: int = 4,
        verify: Any = "aggregate",
    ) -> Dict[str, Any]:
        orch = self._make_multi_agent_orchestrator(
            verifier=self._verify_multi_agent_result,
            max_workers=max_workers,
        )
        outcome = orch.run_parallel(
            tasks, role=role, verify=verify, max_workers=max_workers, cancel_on_failure=True
        )
        compact = []
        for item in outcome.get("results", []):
            compact.append({
                "task_index": item.get("task_index", 0),
                "task": item.get("task", ""),
                "status": "completed" if item.get("ok") else ("cancelled" if item.get("cancelled") else "failed"),
                "output": item.get("output", ""),
                "result": item.get("result", {}),
                "verified": bool(item.get("verified")),
                "error": item.get("error", ""),
            })
        return {
            "ok": bool(outcome.get("ok")),
            "verified": bool(outcome.get("verified")),
            "cancelled": bool(outcome.get("cancelled")),
            "results": compact,
            "budget": outcome.get("budget", {}),
            "review": outcome.get("review", {}),
        }

    def _bind_session(self, session_id: str) -> None:
        """Rebinds session-scoped collaborators when the active session changes."""
        sid = str(session_id or self.session_id)
        self.session_id = sid
        isolated = bool(getattr(self.config, "conversation_isolated", False))
        app_prefix = f"/apps/{sid}/" if isolated else "/apps/"
        game_prefix = f"/games/{sid}/" if isolated else "/games/"
        try:
            if getattr(self, "webapp_host", None) is not None:
                self.webapp_host.route_prefix = app_prefix
        except Exception:
            pass
        try:
            if getattr(self, "game_sandbox", None) is not None:
                self.game_sandbox.route_prefix = game_prefix
        except Exception:
            pass
        try:
            canvas = getattr(self, "design_canvas", None)
            if canvas is not None and hasattr(canvas, "route_prefix"):
                canvas.route_prefix = f"/designs/{sid}/" if isolated else "/designs/"
        except Exception:
            pass
        try:
            if getattr(self, "telemetry", None) is not None:
                self.telemetry.persistence_path = self.config.data_dir / f"usage_{sid}.json"
        except Exception:
            pass

    def _current_turn_id(self) -> str:
        try:
            current = getattr(self.telemetry, "_current_turn", None) or {}
            if isinstance(current, dict):
                return str(current.get("turn_id") or "")
        except Exception:
            pass
        return ""

    def _workspace_key(self) -> str:
        try:
            root = str(Path(self.config.workspace_dir).resolve())
        except Exception:
            root = str(self.config.workspace_dir)
        return hashlib.sha256(root.encode("utf-8")).hexdigest()[:16]

    def _workspace_relative_modified_files(self) -> List[str]:
        try:
            workspace = self.config.workspace_dir.resolve()
        except Exception:
            workspace = self.config.workspace_dir
        result: List[str] = []
        for raw in getattr(self, "_turn_modified_files", []) or []:
            text = str(raw or "").strip()
            if not text:
                continue
            try:
                path = Path(text)
                if path.is_absolute():
                    resolved = path.resolve()
                    if not resolved.is_relative_to(workspace):
                        continue
                    rel = resolved.relative_to(workspace).as_posix()
                else:
                    rel = path.as_posix()
                    while rel.startswith("./"):
                        rel = rel[2:]
                    if not rel or rel == "." or rel == ".." or rel.startswith("../"):
                        continue
            except Exception:
                continue
            if rel not in result:
                result.append(rel)
        return result

    @staticmethod
    def _checkpoint_status_from_plan(plan: Dict[str, Any]) -> str:
        steps = plan.get("steps") if isinstance(plan, dict) else None
        if not isinstance(steps, list) or not steps:
            return "completed"
        statuses = [
            str(step.get("status") or "pending")
            for step in steps
            if isinstance(step, dict)
        ]
        plan_status = str(plan.get("status") or "")
        if plan_status == "completed" or (statuses and all(s == "completed" for s in statuses)):
            return "completed"
        if plan_status in ("failed", "blocked"):
            return "failed"
        if statuses and not any(s in ("pending", "in_progress") for s in statuses):
            return "failed"
        return "active"

    def save_checkpoint(self, name: str = "") -> Path:
        ckpt_dir = self.config.data_dir / "checkpoints"
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        try:
            plan = self.planner.get_plan()
        except Exception:
            plan = {"goal": "", "steps": []}
        if not isinstance(plan, dict):
            plan = {"goal": "", "steps": []}
        try:
            summary = self.planner.get_plan_summary()
        except Exception:
            summary = {}
        if not isinstance(summary, dict):
            summary = {}
        status = self._checkpoint_status_from_plan(plan)
        current_step = summary.get("current_step")
        active_step_id = current_step.get("step_id") if isinstance(current_step, dict) else None
        metrics = plan.get("metrics") if isinstance(plan.get("metrics"), dict) else {}
        budget = plan.get("budget") if isinstance(plan.get("budget"), dict) else {}
        goal = str(
            plan.get("goal")
            or summary.get("goal")
            or getattr(self, "_active_user_input", "")
            or ""
        )
        saved_at = datetime.now(timezone.utc).isoformat()
        payload = {
            "session_id": self.session_id,
            "frozen_system_prompt": getattr(self, "_frozen_system_prompt", ""),
            "messages": [m.to_dict() for m in self.conversation.get_messages()],
            "plan": plan,
            "goal": goal,
            "active_step_id": active_step_id,
            "active_turn_state": status,
            "turn_id": self._current_turn_id(),
            "modified_files": self._workspace_relative_modified_files(),
            "last_turn_snapshot_id": getattr(self, "_last_turn_snapshot_id", None),
            "budget_snapshot": {
                "tool_calls": int(metrics.get("tool_calls") or 0),
                "cost_usd": float(metrics.get("cost_usd") or 0.0),
                "elapsed_seconds": float(metrics.get("elapsed_seconds") or 0.0),
                "limits": {
                    "max_seconds": budget.get("max_seconds"),
                    "max_tool_calls": budget.get("max_tool_calls"),
                    "max_cost_usd": budget.get("max_cost_usd"),
                },
            },
            "saved_at": saved_at,
            "status": status,
            "workspace_key": self._workspace_key(),
        }
        path = self.checkpoint_store.save(self.session_id, payload)
        alias_path: Optional[Path] = None
        if name and name not in ("latest", self.session_id):
            try:
                alias_path = ckpt_dir / f"{Path(str(name)).name}.json"
                alias_path.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except OSError:
                alias_path = None
        self.event_bus.emit("checkpoint_saved", path=str(path), session_id=self.session_id)
        return alias_path or path

    def _snapshot_planner_files(self) -> Dict[str, Any]:
        snapshot: Dict[str, Any] = {}
        for key, path in (("json", self.planner.json_path), ("md", self.planner.md_path)):
            p = Path(path)
            snapshot[key] = p.read_bytes() if p.is_file() else None
            snapshot[f"{key}_path"] = p
        return snapshot

    def _restore_planner_files(self, snapshot: Dict[str, Any]) -> None:
        for key in ("json", "md"):
            path = snapshot.get(f"{key}_path")
            if path is None:
                continue
            content = snapshot.get(key)
            try:
                if content is None:
                    if Path(path).exists():
                        Path(path).unlink()
                else:
                    Path(path).write_bytes(content)
            except OSError:
                pass

    def _apply_checkpoint_payload(
        self, payload: Dict[str, Any], session_id: Optional[str] = None
    ) -> None:
        target_sid = str(session_id or payload.get("session_id") or self.session_id)
        frozen = payload.get("frozen_system_prompt")
        if isinstance(frozen, str) and frozen:
            new_prompt = frozen
        elif not getattr(self, "_frozen_system_prompt", ""):
            new_prompt = self._assemble_system_prompt()
        else:
            new_prompt = self._frozen_system_prompt
        new_messages: List[Message] = []
        for item in payload.get("messages", []) or []:
            if not isinstance(item, dict) or not item.get("role"):
                continue
            new_messages.append(
                Message(
                    role=str(item.get("role")),
                    content=str(item.get("content") or ""),
                    tool_calls=item.get("tool_calls"),
                    tool_call_id=item.get("tool_call_id"),
                    name=item.get("name"),
                    images=item.get("images"),
                )
            )
        plan = payload.get("plan")
        normalized_plan = None
        if isinstance(plan, dict) and plan.get("steps"):
            normalized_plan = self.planner._normalise_plan(plan)
        snapshot = payload.get("budget_snapshot")
        planner_snapshot = self._snapshot_planner_files()
        try:
            if normalized_plan is not None:
                self.planner._save(normalized_plan)
            self.planner.restore_budget(snapshot if isinstance(snapshot, dict) else {})
        except Exception:
            self._restore_planner_files(planner_snapshot)
            raise
        try:
            self.planner.reset_observations()
        except Exception:
            pass
        self._bind_session(target_sid)
        self._frozen_system_prompt = new_prompt
        self.conversation.clear()
        for message in new_messages:
            self.conversation.add(message)
        modified = payload.get("modified_files")
        self._turn_modified_files = (
            [str(p) for p in modified if str(p).strip()]
            if isinstance(modified, list)
            else []
        )
        snap = payload.get("last_turn_snapshot_id")
        self._last_turn_snapshot_id = str(snap) if snap else None
        self.event_bus.emit("checkpoint_loaded", session_id=self.session_id)

    def load_checkpoint(self, checkpoint_path: Path) -> None:
        path = Path(checkpoint_path)
        if not path.is_file():
            raise ValueError(f"Invalid checkpoint: {checkpoint_path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            raise ValueError(f"Invalid checkpoint: {checkpoint_path}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"Invalid checkpoint: {checkpoint_path}")
        self._apply_checkpoint_payload(payload)

    def _session_exists_in_store(self, session_id: str) -> bool:
        if not session_id:
            return False
        try:
            meta = self.session_store.get_session_meta(session_id)
            if isinstance(meta, dict) and meta.get("created_at"):
                return True
        except Exception:
            pass
        try:
            return bool(self.session_store.get_session_messages(session_id))
        except Exception:
            return False

    def _checkpoint_has_newer_messages(
        self, payload: Dict[str, Any], checkpoint_session_id: str
    ) -> bool:
        cp_pairs: List[tuple] = []
        raw_messages = payload.get("messages")
        if isinstance(raw_messages, list):
            for item in raw_messages:
                if isinstance(item, dict):
                    cp_pairs.append(
                        (str(item.get("role") or ""), str(item.get("content") or ""))
                    )
        try:
            stored = self.session_store.get_session_messages(checkpoint_session_id)
        except Exception:
            stored = []
        pos = 0
        for row in stored or []:
            if not isinstance(row, dict):
                continue
            pair = (str(row.get("role") or ""), str(row.get("content") or ""))
            matched = False
            while pos < len(cp_pairs):
                candidate = cp_pairs[pos]
                pos += 1
                if candidate == pair:
                    matched = True
                    break
            if not matched:
                return True
        if self.session_id == checkpoint_session_id:
            pos = 0
            for message in self.conversation.get_messages():
                pair = (str(message.role or ""), str(message.content or ""))
                matched = False
                while pos < len(cp_pairs):
                    candidate = cp_pairs[pos]
                    pos += 1
                    if candidate == pair:
                        matched = True
                        break
                if not matched:
                    return True
        return False

    def _create_resume_fork(
        self, source_session_id: str, payload: Dict[str, Any]
    ) -> str:
        meta: Dict[str, Any] = {}
        try:
            meta = self.session_store.get_session_meta(source_session_id) or {}
        except Exception:
            meta = {}
        goal = str(payload.get("goal") or "").strip()
        base_title = str(meta.get("title") or goal or "Task").strip()
        title = f"{base_title} (Resumed)" if base_title else "Resumed task"
        new_sid = self.session_store.new_session(title=title)
        project = str(meta.get("project_name") or "").strip()
        if project:
            try:
                self.session_store.update_session_meta(new_sid, project_name=project)
            except Exception:
                pass
        for item in payload.get("messages") or []:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip()
            content = str(item.get("content") or "")
            if not role or not content.strip():
                continue
            try:
                self.session_store.log_message(new_sid, Message(role=role, content=content))
            except Exception:
                continue
        return new_sid

    def resumable_tasks(self) -> List[Dict[str, Any]]:
        return self.checkpoint_store.list_resumable()

    def restore_checkpoint_for_resume(
        self, resume_session_id: str = "", fork: bool = False
    ) -> Dict[str, Any]:
        requested = str(resume_session_id or "").strip()
        checkpoint_session_id = ""
        payload: Optional[Dict[str, Any]] = None
        if requested:
            checkpoint_session_id = requested
            candidate = self.checkpoint_store.load_latest(requested)
            if isinstance(candidate, dict):
                payload = candidate
        else:
            current_sid = str(self.session_id or "").strip()
            if current_sid:
                candidate = self.checkpoint_store.load_latest(current_sid)
                if isinstance(candidate, dict):
                    payload = candidate
                    checkpoint_session_id = current_sid
            if payload is None:
                candidate = self.checkpoint_store.load_latest()
                if isinstance(candidate, dict):
                    payload = candidate
                    checkpoint_session_id = str(candidate.get("session_id") or "").strip()

        def _failure(message: str) -> Dict[str, Any]:
            return {
                "ok": False,
                "session_id": self.session_id,
                "forked": False,
                "checkpoint_session_id": checkpoint_session_id,
                "remaining_steps": 0,
                "error": message,
            }

        if not isinstance(payload, dict):
            return _failure("No checkpoint found for this session.")
        stored_sid = str(payload.get("session_id") or checkpoint_session_id or "").strip()
        if not stored_sid:
            return _failure("Checkpoint is missing its session id.")
        if requested and stored_sid != requested:
            return _failure("Checkpoint does not belong to this session.")
        workspace_key = payload.get("workspace_key")
        if workspace_key and str(workspace_key) != self._workspace_key():
            return _failure("Checkpoint belongs to another workspace.")
        if (
            "messages" in payload
            and payload.get("messages") is not None
            and not isinstance(payload.get("messages"), list)
        ):
            return _failure("Checkpoint payload is invalid.")
        if payload.get("plan") is not None and not isinstance(payload.get("plan"), dict):
            return _failure("Checkpoint payload is invalid.")
        if not self._session_exists_in_store(stored_sid):
            return _failure("Session is not available to this agent.")
        checkpoint_session_id = stored_sid
        should_fork = bool(fork) or self._checkpoint_has_newer_messages(payload, stored_sid)
        forked = False
        fork_sid = ""
        try:
            if should_fork:
                fork_sid = self._create_resume_fork(stored_sid, payload)
                self._apply_checkpoint_payload(payload, session_id=fork_sid)
                forked = True
            else:
                self._apply_checkpoint_payload(payload, session_id=stored_sid)
        except Exception as exc:
            if fork_sid:
                try:
                    self.session_store.delete_session(fork_sid)
                except Exception:
                    pass
            return _failure(f"Failed to restore checkpoint: {exc}")
        self._active_turn_t0 = time.perf_counter()
        try:
            summary = self.planner.get_plan_summary()
            remaining = sum(
                1
                for step in (summary.get("steps") or [])
                if isinstance(step, dict)
                and step.get("status") in ("pending", "in_progress")
            )
        except Exception:
            remaining = 0
        self.event_bus.emit(
            "checkpoint_resumed",
            session_id=self.session_id,
            forked=forked,
            checkpoint_session_id=stored_sid,
            remaining_steps=remaining,
        )
        return {
            "ok": True,
            "session_id": self.session_id,
            "forked": forked,
            "checkpoint_session_id": stored_sid,
            "remaining_steps": remaining,
        }

    @staticmethod
    def _checkpoint_plan_signature(plan: Dict[str, Any]) -> str:
        if not isinstance(plan, dict):
            return ""
        steps = []
        raw_steps = plan.get("steps")
        if isinstance(raw_steps, list):
            for step in raw_steps:
                if not isinstance(step, dict):
                    continue
                steps.append({
                    "step_id": step.get("step_id"),
                    "title": step.get("title"),
                    "status": step.get("status"),
                    "notes": step.get("notes"),
                    "depends_on": step.get("depends_on"),
                    "attempts": step.get("attempts"),
                    "last_error": step.get("last_error"),
                })
        metrics = plan.get("metrics") if isinstance(plan.get("metrics"), dict) else {}
        budget = plan.get("budget") if isinstance(plan.get("budget"), dict) else {}
        data = {
            "goal": str(plan.get("goal") or ""),
            "status": str(plan.get("status") or ""),
            "phase": str(plan.get("phase") or ""),
            "revision": int(plan.get("revision") or 1),
            "steps": steps,
            "metrics": {
                "tool_calls": int(metrics.get("tool_calls") or 0),
                "cost_usd": round(float(metrics.get("cost_usd") or 0.0), 6),
                "elapsed_seconds": round(float(metrics.get("elapsed_seconds") or 0.0), 4),
            },
            "budget": {
                "max_seconds": budget.get("max_seconds"),
                "max_tool_calls": budget.get("max_tool_calls"),
                "max_cost_usd": budget.get("max_cost_usd"),
            },
        }
        return json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)

    def _maybe_save_checkpoint_on_finalize(self) -> None:
        if self._is_subagent or not getattr(self.config, "auto_checkpoint", True):
            return
        try:
            plan = self.planner.get_plan()
            if not isinstance(plan, dict):
                plan = {}
            existing = self.checkpoint_store.load_latest(self.session_id)
            if isinstance(existing, dict):
                existing_plan = existing.get("plan")
                if not isinstance(existing_plan, dict):
                    existing_plan = {}
                same_plan = (
                    self._checkpoint_plan_signature(existing_plan)
                    == self._checkpoint_plan_signature(plan)
                )
                current_turn = self._current_turn_id()
                same_turn = bool(
                    current_turn
                    and str(existing.get("turn_id") or "") == current_turn
                )
                if same_plan and not same_turn:
                    return
            self.save_checkpoint(name="latest")
        except Exception:
            pass

    def resume_latest_checkpoint(self) -> bool:
        """Restores the most recent auto-saved checkpoint if available."""
        result = self.restore_checkpoint_for_resume("")
        return bool(result.get("ok"))

    def resume_task(
        self,
        instruction: str = "أكمل المهمة من حيث توقفت.",
        session_id: str = "",
        fork: bool = False,
    ) -> str:
        """Resumes the latest checkpointed task and continues execution."""
        result = self.restore_checkpoint_for_resume(session_id, fork=fork)
        if not result.get("ok"):
            if not session_id:
                return "لا توجد نقطة حفظ سابقة لاستئنافها."
            return f"تعذر استئناف المهمة: {result.get('error', '')}"
        return self.run(instruction)

    def _route_model(
        self,
        prompt: str,
        phase: str = "execute",
        iteration: int = 0,
        context_tokens: int = 0,
    ) -> str:
        """Routes to fast/strong model by task complexity/phase and records the decision in telemetry."""
        if self.model_router is None:
            return self.config.model
        try:
            decision = self.model_router.route(
                prompt, phase=phase, iteration=iteration, context_tokens=context_tokens
            )
        except Exception:
            decision = {
                "model": self.model_router.select_for_phase(prompt, phase=phase, iteration=iteration),
                "tier": "strong" if phase in ("plan", "reflect", "critic") else "fast",
                "reason": "fallback", "intent": "general",
            }
        self.config.model = str(decision.get("model") or self.config.model)
        try:
            self.telemetry.record_route(
                self.config.model,
                tier=str(decision.get("tier", "")),
                reason=str(decision.get("reason", "")),
                intent=str(decision.get("intent", "")),
                prompt_preview=prompt[:120],
            )
            self.event_bus.emit(
                "model_routed",
                model=self.config.model,
                tier=decision.get("tier", ""),
                reason=decision.get("reason", ""),
                intent=decision.get("intent", ""),
                phase=phase,
                iteration=iteration,
            )
        except Exception:
            pass
        return self.config.model

    def _invalidate_workspace_caches(self, tool_name: str = "") -> None:
        """Clears caches that may be stale after a mutating tool call."""
        try:
            cleared = self.cross_session_tool_cache.clear()
        except Exception:
            cleared = 0
        try:
            res = self.cache_hub.invalidate_after_mutation(tool_name=tool_name)
            self.event_bus.emit("cache_invalidated", tool=tool_name, cleared=cleared, invalidated=res)
        except Exception:
            pass

    def _persist_telemetry_lessons(self) -> List[Dict[str, Any]]:
        """Stores new failure lessons from telemetry into long-term memory (deduplicated)."""
        try:
            lessons = self.telemetry.pending_lessons(limit=3)
        except Exception:
            return []
        stored: List[Dict[str, Any]] = []
        keys: List[str] = []
        for lesson in lessons:
            try:
                self.long_term_memory.remember(
                    lesson["content"],
                    scope="user",
                    session_id=self.session_id,
                    category=lesson.get("category", "lesson"),
                    key=lesson.get("key", ""),
                    tags=lesson.get("tags"),
                    source=lesson.get("source", "auto_telemetry"),
                    confidence=float(lesson.get("confidence", 0.6)),
                    importance=float(lesson.get("importance", 0.7)),
                )
                keys.append(lesson["key"])
                stored.append(lesson)
            except Exception:
                continue
        if keys:
            self.telemetry.mark_lessons_emitted(keys)
            self.event_bus.emit("lessons_extracted", count=len(keys), keys=keys)
        return stored

    def compress_context(self, keep_last: int = 4, use_llm: bool = True) -> str:
        """Smart compression: preserves file paths, decisions, errors and plan state instead of blind truncation."""
        msgs = self.conversation.get_messages()
        if len(msgs) <= keep_last:
            return "المحادثة قصيرة بالفعل ولا تحتاج إلى ضغط."
        older = msgs[:-keep_last]
        bullets: List[str] = []
        for m in older:
            content = getattr(m, "content", "") or ""
            if not content:
                continue
            if getattr(m, "role", "") == "tool":
                snippet = prune_tool_output(getattr(m, "name", "") or "tool", content, max_chars=700)
            elif len(content) > 500:
                snippet = content[:260] + " … " + content[-160:]
            else:
                snippet = content
            bullets.append(f"- ({m.role}): {snippet}")
        plan_block = ""
        try:
            plan_summary = self.planner.get_plan_summary()
            if plan_summary:
                steps_txt = " | ".join(
                    f"{s.get('step_id')}. {s.get('title', '')} [{s.get('status', '')}]"
                    for s in (plan_summary.get("steps") or [])[:12]
                )
                plan_block = f"الخطة الحالية: {plan_summary.get('goal', '')} — {steps_txt}"
        except Exception:
            plan_block = ""
        summary = "\n".join(bullets[-14:])
        if plan_block:
            summary = (summary + "\n" + plan_block).strip()
        if use_llm:
            prev_model = self.config.model
            if self.model_router is not None:
                self._route_model("", phase="compress")
            try:
                transcript = "\n".join(bullets[-20:])
                if plan_block:
                    transcript += "\n" + plan_block
                resp = self.llm.generate(
                    messages=[Message(
                        role="user",
                        content=(
                            "لخص الحوار التالي بإيجاز شديد مع الحفاظ الحرفي على مسارات الملفات والقرارات "
                            f"والأخطاء والخطوات والأرقام (لا تحذفها):\n{transcript}"
                        ),
                    )],
                    system_prompt="أنت ملخص محادثات دقيق وموجز يحافظ على المسارات والقرارات والأخطاء.",
                    tools=ToolRegistry(),
                )
                if resp.content and resp.content.strip():
                    llm_summary = resp.content.strip()
                    extras: List[str] = []
                    if plan_block and plan_block not in llm_summary:
                        extras.append(plan_block)
                    # Merge any file paths that the LLM summary dropped.
                    missing_paths = [
                        p for p in dict.fromkeys(
                            re.findall(r"[\w./-]+\.(?:py|js|ts|html|css|json|md|txt|yaml|yml|toml|sql|sh)", transcript)
                        )
                        if p not in llm_summary
                    ][:12]
                    if missing_paths:
                        extras.append("ملفات محفوظة: " + ", ".join(missing_paths))
                    # Preserve decisions/errors/URLs/commands that the LLM summary omitted.
                    preserved_key_lines: List[str] = []
                    seen_key: set[str] = set()
                    for old_msg in older:
                        for line in extract_key_lines(getattr(old_msg, "content", "") or "", limit=4):
                            clean = " ".join(line.split())
                            if not clean or clean in seen_key or clean in llm_summary or len(clean) < 8:
                                continue
                            if not is_important_line(clean):
                                continue
                            seen_key.add(clean)
                            preserved_key_lines.append("- " + clean[:300])
                            if len(preserved_key_lines) >= 6:
                                break
                        if len(preserved_key_lines) >= 6:
                            break
                    if preserved_key_lines:
                        extras.append("نقاط محفوظة:\n" + "\n".join(preserved_key_lines))
                    summary = llm_summary + (("\n" + "\n".join(extras)) if extras else "")
            except Exception:
                pass
            finally:
                self.config.model = prev_model
        self.conversation.replace_with_summary(summary, keep_last=keep_last)
        self.event_bus.emit(
            "context_compressed", compressed=len(older), kept=keep_last,
            preserved_plan=bool(plan_block), preserved_paths=len(re.findall(
                r"[\w./-]+\.(?:py|js|ts|html|css|json|md|txt|yaml|yml|toml|sql|sh)", summary
            )),
        )
        return f"تم ضغط {len(older)} رسالة سابقة مع الإبقاء على آخر {keep_last} رسائل وحفظ المسارات والقرارات."

    def _configure_fallback_candidates(self) -> None:
        """Builds the ordered fallback providers: explicit fallback plus alternate models."""
        candidates: List[BaseLLMProvider] = []
        if self.fallback_llm is not None and self.fallback_llm is not self.llm:
            candidates.append(self.fallback_llm)
        models: List[str] = list(self.config.fallback_models or [])
        base_lower = (self.config.base_url or "").lower()
        if not models and "jarvisai.to" in base_lower:
            models = list(_JARVIS_FALLBACK_MODELS)
        current_model = (self.config.model or "").strip()
        seen = {current_model}
        for model_name in models:
            name = (model_name or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            try:
                alt_cfg = replace(self.config, model=name)
                if "jarvisai.to" in base_lower:
                    alt_cfg.api_mode = "responses"
                provider = create_llm_provider(alt_cfg)
            except Exception:
                continue
            if all(provider is not existing for existing in candidates):
                candidates.append(provider)
        self._fallback_candidates = candidates

    def refresh_fallback_candidates(self) -> None:
        """Rebuilds alternate-model providers after the primary model/provider changes."""
        self._configure_fallback_candidates()

    def _generate_with_fallback(
        self,
        system_prompt: str,
        stream: bool = False,
        on_token: Optional[Callable[[str], None]] = None,
        context_messages: Optional[List[Message]] = None,
        tool_registry: Optional[ToolRegistry] = None,
    ):
        check_cancelled()
        raw_msgs = self.conversation.get_messages() if context_messages is None else context_messages
        budget_res = self.context_budget.enforce_budget(system_prompt, raw_msgs)
        msgs = budget_res["messages"]
        if budget_res["trimmed_count"] > 0 or int(budget_res.get("saved_tokens") or 0) > 0:
            self.event_bus.emit(
                "context_budget_trimmed",
                trimmed=budget_res["trimmed_count"],
                compressed=budget_res.get("compressed_count", 0),
                pruned_tool_outputs=budget_res.get("pruned_tool_outputs", 0),
                saved_tokens=budget_res.get("saved_tokens", 0),
                used_tokens=budget_res["used_tokens"],
                max_tokens=budget_res.get("max_tokens", self.context_budget.max_context_tokens),
            )
        for hook in self._hooks["before_llm"]:
            hook(msgs, system_prompt)
        in_chars = len(system_prompt) + sum(len(m.content or "") for m in msgs)
        t0 = time.perf_counter()
        used_fallback = False
        schema_tools = getattr(self, "_active_tool_schemas", self.tools) if tool_registry is None else tool_registry
        # Omit the default platform catalog when concrete tool schemas are sent.
        # Custom instructions, memory, task context and operating rules stay intact.
        if getattr(self.config, "compact_tool_catalog", True) and schema_tools.list_tools():
            default_prompt = AgentConfig.__dataclass_fields__["system_prompt"].default
            catalog = default_prompt.split("إمكانياتك وأدواتك الكاملة في منصة Ethos:\n", 1)[1].split("قواعد التشغيل الصارمة:\n", 1)[0]
            before = len(system_prompt)
            system_prompt = system_prompt.replace("إمكانياتك وأدواتك الكاملة في منصة Ethos:\n" + catalog,
                                                  "الأدوات المتاحة لهذه المهمة موصوفة في تعريفات الأدوات المرفقة.\n", 1)
            if len(system_prompt) != before:
                self.event_bus.emit("prompt_catalog_compacted", removed_chars=before - len(system_prompt))
        in_chars = len(system_prompt) + sum(len(m.content or "") for m in msgs)
        cache_key = ""
        is_fresh_qa = (
            bool(self.config.enable_cache)
            and context_messages is None
            and len(msgs) == 1
            and msgs[0].role == "user"
            and classify_user_intent(msgs[0].content or "").get("intent") == "casual_or_qa"
        )
        if self.config.enable_cache and not stream and context_messages is None:
            from .llm import LLMResponse, ToolCall
            cache_key = self.llm_cache.make_key(
                self.config.model,
                system_prompt,
                [m.to_dict() for m in msgs],
            )
            cached = self.llm_cache.get(cache_key)
            if cached is not None:
                self.event_bus.emit("llm_cache_hit", model=self.config.model)
                try:
                    self.telemetry.record_cache(True, "llm")
                except Exception:
                    pass
                tcs = [ToolCall(id=tc["id"], name=tc["name"], arguments=tc["arguments"]) for tc in cached.get("tool_calls", [])]
                return LLMResponse(content=cached.get("content", ""), tool_calls=tcs)
            try:
                self.telemetry.record_cache(False, "llm")
            except Exception:
                pass
        if is_fresh_qa:
            from .llm import LLMResponse
            sem_hit = self.semantic_cache.get(msgs[0].content or "", model=self.config.model)
            if sem_hit is not None:
                cached_reply, sim_score = sem_hit
                self.event_bus.emit("semantic_cache_hit", similarity=sim_score, model=self.config.model)
                try:
                    self.telemetry.record_cache(True, "semantic")
                except Exception:
                    pass
                if stream and on_token is not None:
                    on_token(cached_reply)
                    self._last_streamed_text = cached_reply
                return LLMResponse(content=cached_reply, tool_calls=[])
            try:
                self.telemetry.record_cache(False, "semantic")
            except Exception:
                pass
        streamed_parts: List[str] = []
        preparing_seen = False

        def _emit_token(tok: str) -> None:
            check_cancelled()
            if not tok:
                return
            streamed_parts.append(tok)
            if on_token is not None:
                on_token(tok)

        token_cb = _emit_token if (stream and on_token is not None) else on_token
        self._last_streamed_text = ""
        candidates: List[BaseLLMProvider] = [
            p for p in getattr(self, "_fallback_candidates", []) if p is not self.llm
        ]
        if self.fallback_llm is not None and self.fallback_llm is not self.llm:
            if all(self.fallback_llm is not p for p in candidates):
                candidates.insert(0, self.fallback_llm)
        candidates = [p for p in candidates if not _provider_in_cooldown(p)]
        prefer_fallback = time.monotonic() < getattr(self, "_prefer_fallback_until", 0.0) and bool(candidates)
        providers: List[BaseLLMProvider] = []
        if self.llm_circuit_breaker.is_open() and candidates:
            self.event_bus.emit("llm_circuit_open", model=self.config.model)
            providers = list(candidates)
        elif prefer_fallback:
            providers = list(candidates) + [self.llm]
        else:
            providers = [self.llm] + list(candidates)

        resp = None
        last_exc: Optional[Exception] = None
        first_exc: Optional[Exception] = None
        primary_exc: Optional[Exception] = None
        final_exc: Optional[Exception] = None
        max_attempts = 2 if stream else 3
        for provider in providers:
            is_primary = provider is self.llm
            provider_exc: Optional[Exception] = None
            for attempt in range(max_attempts):
                check_cancelled()
                if attempt > 0 and (streamed_parts or preparing_seen):
                    streamed_parts.clear()
                    preparing_seen = False
                    if self.on_stream_reset:
                        self.on_stream_reset()
                try:
                    from .latency import observe_llm
                    phase = "intro" if context_messages is not None and "[execution_intro]" in system_prompt else "execute"
                    attempt_t0 = time.perf_counter()
                    def observe_provider(event_type, payload):
                        nonlocal preparing_seen
                        if event_type == "tool_preparing":
                            preparing_seen = True
                        self.event_bus.emit(event_type, phase=phase, attempt=attempt + 1, **payload)
                    self.event_bus.emit("llm_request_started", phase=phase, attempt=attempt + 1,
                                        input_chars=in_chars, schema_chars=len(json.dumps(schema_tools.to_openai_schemas(), ensure_ascii=False)))
                    with observe_llm(observe_provider):
                        if stream:
                            resp = provider.stream_generate(
                                messages=msgs, system_prompt=system_prompt, tools=schema_tools, on_token=token_cb
                            )
                        else:
                            resp = provider.generate(messages=msgs, system_prompt=system_prompt, tools=schema_tools)
                    check_cancelled()
                    self.event_bus.emit("llm_request_completed", phase=phase, attempt=attempt + 1,
                                        elapsed_ms=round((time.perf_counter() - attempt_t0) * 1000, 2))
                    provider_exc = None
                    break
                except Exception as exc_try:
                    self.event_bus.emit("llm_request_failed", phase=phase, attempt=attempt + 1,
                                        elapsed_ms=round((time.perf_counter() - attempt_t0) * 1000, 2),
                                        error_type=type(exc_try).__name__)
                    last_exc = exc_try
                    provider_exc = exc_try
                    if (
                        attempt < max_attempts - 1
                        and _is_transient_llm_error(exc_try)
                        and not _is_service_unavailable_error(exc_try)
                        and not _is_request_timeout_error(exc_try)
                    ):
                        self.event_bus.emit("llm_retry", attempt=attempt + 1, error=str(exc_try)[:200])
                        time.sleep(min(0.4, 0.05 * (2 ** attempt)))
                        continue
                    break
            if provider_exc is not None:
                if first_exc is None:
                    first_exc = provider_exc
                if is_primary:
                    primary_exc = provider_exc
                if _is_quota_exhausted_error(provider_exc):
                    try:
                        provider._cooldown_until = time.monotonic() + _QUOTA_COOLDOWN_SECONDS
                    except Exception:
                        pass
                    self.event_bus.emit(
                        "llm_provider_cooldown",
                        model=getattr(getattr(provider, "config", None), "model", self.config.model),
                        seconds=int(_QUOTA_COOLDOWN_SECONDS),
                    )
                if (streamed_parts or preparing_seen) and any(p is not provider for p in providers[providers.index(provider) + 1:]):
                    streamed_parts.clear()
                    preparing_seen = False
                    if self.on_stream_reset:
                        self.on_stream_reset()
            if provider_exc is None and resp is not None:
                if is_primary:
                    self.llm_circuit_breaker.record_success()
                    self._prefer_fallback_until = 0.0
                else:
                    used_fallback = True
                    used_model_name = getattr(getattr(provider, "config", None), "model", self.config.model)
                    if any(p is self.llm for p in providers):
                        self._prefer_fallback_until = time.monotonic() + 90.0
                        self.llm_circuit_breaker.record_failure()
                    self.event_bus.emit(
                        "llm_fallback",
                        model=self.config.model,
                        fallback_model=used_model_name,
                        error=str(last_exc)[:200] if last_exc is not None else "",
                    )
                break
            final_exc = provider_exc
            if is_primary:
                self.llm_circuit_breaker.record_failure()
        if resp is None:
            err = primary_exc or first_exc or final_exc or last_exc or RuntimeError("All LLM providers failed.")
            self.event_bus.emit(
                "llm_error", model=self.config.model, error_type=type(err).__name__,
                error=str(err)[:500],
            )
            raise err
        self._last_streamed_text = "".join(streamed_parts)
        if is_fresh_qa and not getattr(resp, "tool_calls", None) and (resp.content or "").strip():
            self.semantic_cache.put(msgs[0].content or "", resp.content, model=self.config.model)
        if not stream and cache_key:
            self.llm_cache.put(
                cache_key,
                self.config.model,
                {
                    "content": resp.content or "",
                    "tool_calls": [{"id": t.id, "name": t.name, "arguments": t.arguments} for t in (resp.tool_calls or [])],
                },
            )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.telemetry.record_llm(
            elapsed_ms=elapsed_ms,
            input_chars=in_chars,
            output_chars=len(resp.content or ""),
            used_fallback=used_fallback,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            model=self.config.model,
        )
        return resp

    def _generate_execution_intro(self, task: str) -> str:
        """Ask the model for a task-specific introduction before enabling execution."""
        prompt = (
            "[execution_intro]\n"
            "اكتب تمهيداً موجزاً من جملة أو جملتين بلغة المستخدم قبل تنفيذ طلبه. "
            "اذكر المطلوب المحدد وما ستنفذه وتتحقق منه، بصيغة المستقبل. "
            "لا تكتب تمهيداً عاماً مثل سأبدأ تنفيذ طلبك، ولا تدّعِ أنك فحصت أو أنجزت شيئاً. "
            "لا تنفذ المهمة الآن ولا تعط إجابة نهائية أو كوداً أو عناوين أو قوائم. "
            "أعد نص التمهيد فقط؛ التنفيذ الفعلي يأتي بعده."
        )
        previous_reset = self.on_stream_reset
        self.on_stream_reset = lambda: self.event_bus.emit("intro_reset")
        try:
            for attempt in range(2):
                response = self._generate_with_fallback(
                    prompt, stream=True, on_token=self.on_intro_token,
                    context_messages=[Message(role="user", content=task)],
                    tool_registry=ToolRegistry(),
                )
                if (response.content or "").strip() and not response.tool_calls:
                    break
                self.event_bus.emit("intro_reset")
                if attempt == 0:
                    prompt += "\nالرد السابق لم يكن تمهيدًا صالحًا. اكتب جملة تمهيدية للمهمة فقط دون استدعاء أدوات."
        finally:
            self.on_stream_reset = previous_reset
        intro = _dedupe_intro_text((response.content or "").strip())
        if not intro or response.tool_calls:
            raise RuntimeError("The model did not provide an execution introduction. Please try again.")
        self._turn_ui["intro"].append(intro)
        self._turn_ui.setdefault("timeline", []).append({"type": "intro", "text": intro})
        self.event_bus.emit("execution_intro", text=intro)
        if self.on_progress_note and not self.on_intro_token:
            self.on_progress_note(intro)
        return intro

    def rollback_last_turn(self) -> Dict[str, Any]:
        """Rolls back workspace files to the automatic snapshot taken before the last edit turn."""
        if not self._last_turn_snapshot_id:
            return {"ok": False, "error": "No snapshot recorded for the last turn."}
        return self.snapshot_manager.rollback(self._last_turn_snapshot_id)

    def _distill_turn_memory(self, final_text: str) -> None:
        if self._is_subagent:
            return
        modified = getattr(self, "_turn_modified_files", None) or []
        u_in = (getattr(self, "_active_user_input", "") or "").strip()
        proj_id = ""
        try:
            pstate = self._load_profile_state()
            proj_id = self._active_project_id(pstate, hint=u_in)
        except Exception:
            proj_id = ""

        # 1) Project-scoped distillation (preferences, updated files, lessons).
        if proj_id:
            try:
                self.project_memory.distill_turn(
                    project_id=proj_id,
                    user_input=u_in,
                    final_text=final_text,
                    modified_files=modified,
                )
            except Exception:
                pass

        # 2) Durable user facts / preferences with conflict-aware storage.
        try:
            for fact in extract_durable_facts(u_in):
                self.long_term_memory.remember(
                    fact["content"],
                    scope=fact.get("scope", "user"),
                    session_id=self.session_id,
                    category=fact.get("category", "fact"),
                    key=fact.get("key", ""),
                    tags=fact.get("tags"),
                    source=fact.get("source", "auto_distill"),
                    confidence=float(fact.get("confidence", 0.65)),
                    importance=float(fact.get("importance", 0.65)),
                )
        except Exception:
            pass

        try:
            unique_files = sorted({Path(p).name for p in modified if p})[:5]
            if unique_files:
                note = f"Workspace files updated ({', '.join(unique_files)})"
                existing = self.memory_store.read_entries("memory")
                if note not in existing:
                    self.memory_store.add("memory", note)
                if proj_id:
                    self.long_term_memory.remember(
                        note,
                        scope="project",
                        project_id=proj_id,
                        session_id=self.session_id,
                        category="files",
                        key="updated_files",
                        source="auto_distill",
                        confidence=0.8,
                        importance=0.6,
                        tags=["files"],
                    )
        except Exception:
            pass

        try:
            if u_in and final_text and len(final_text) > 15:
                self.fts_memory.index_document(
                    doc_id=f"turn_{self.session_id}_{int(time.time()*1000)}",
                    namespace="turns",
                    title=u_in[:120],
                    content=final_text[:1000],
                )
        except Exception:
            pass

        # 3) Automatic episodic summary once the session is long enough.
        try:
            summarized = auto_summarize_session(
                self.session_store,
                self.long_term_memory,
                self.session_id,
                min_messages=6,
                project_id=proj_id,
            )
            if not summarized.get("skipped"):
                ep = summarized.get("episode") or {}
                self.event_bus.emit(
                    "session_summarized",
                    session_id=self.session_id,
                    confidence=ep.get("confidence", 0),
                    message_count=ep.get("message_count", 0),
                )
        except Exception:
            pass

    def verify_turn_modified_files(self) -> List[str]:
        """Runs the mandatory unified delivery gate on every file created/edited this turn."""
        issues: List[str] = []
        ws = self.config.workspace_dir.resolve()
        for rel in list(dict.fromkeys(getattr(self, "_turn_modified_files", []) or [])):
            try:
                p = (ws / rel).resolve()
                if not p.is_relative_to(ws) or not p.is_file():
                    issues.append(f"{rel}: file missing after write")
                    continue
                if p.stat().st_size == 0:
                    issues.append(f"{rel}: file is empty")
                    continue
                gate = verify_path(p.relative_to(ws), ws)
                for err in gate.get("errors", []):
                    msg = str(err.get("message") or err.get("code") or "verification error")
                    if not msg.startswith(str(rel)):
                        msg = f"{rel}: {msg}"
                    issues.append(msg)
            except Exception as exc:
                issues.append(f"{rel}: {str(exc)[:180]}")
        return issues

    def verify_delivery_files(self, paths: Optional[List[str]] = None) -> Dict[str, Any]:
        """Returns the full unified delivery-gate report for modified or given files."""
        targets = list(paths or getattr(self, "_turn_modified_files", []) or [])
        ws = self.config.workspace_dir.resolve()
        reports = []
        for rel in list(dict.fromkeys(targets)):
            try:
                p = (ws / rel).resolve()
                if p.is_relative_to(ws):
                    reports.append(verify_path(p.relative_to(ws), ws))
                else:
                    reports.append({"ok": False, "path": str(rel), "errors": [{"code": "path_outside_workspace", "message": "outside workspace"}]})
            except Exception as exc:
                reports.append({"ok": False, "path": str(rel), "errors": [{"code": "verification_error", "message": str(exc)[:180]}]})
        return {
            "ok": all(r.get("ok") for r in reports),
            "files": reports,
            "errors": [e for r in reports for e in (r.get("errors") or [])],
            "warnings": [w for r in reports for w in (r.get("warnings") or [])],
        }

    def _run_forced_self_review(
        self,
        user_input: str,
        draft_text: str,
        *,
        round_number: int,
        can_continue: bool = True,
    ) -> Dict[str, Any]:
        """Runs deterministic checks plus critic reflection for an autonomous turn."""
        self.event_bus.emit("self_review_started", round=round_number)
        try:
            req_verify = self.critic.verify_requirements(user_input, draft_text)
        except Exception as exc:
            req_verify = {
                "passed": False,
                "missing_files": [],
                "placeholders": [],
                "issues": [f"verify_requirements: {type(exc).__name__}: {str(exc)[:160]}"],
            }
        try:
            file_issues = (
                self.verify_turn_modified_files()
                if getattr(self, "_turn_modified_files", None)
                else []
            )
        except Exception as exc:
            file_issues = [
                f"verify_turn_modified_files: {type(exc).__name__}: {str(exc)[:160]}"
            ]
        verify_result: Dict[str, Any] = {
            "passed": bool(req_verify.get("passed", True)) and not file_issues,
            "requirements": req_verify,
            "issues": list(req_verify.get("issues") or []) + list(file_issues),
            "modified_files": list(dict.fromkeys(getattr(self, "_turn_modified_files", []) or [])),
        }
        try:
            reflection = self.critic.reflect_on_response(
                llm=self.llm,
                user_input=user_input,
                draft_response=draft_text,
                tool_registry_empty=ToolRegistry(),
                recent_messages=self.conversation.get_messages(),
                verify_result=verify_result,
                strict=True,
            )
            if not isinstance(reflection, dict):
                raise ValueError("invalid self-review result")
            action = str(reflection.get("action", "accept") or "accept").strip().lower()
            if action not in ("accept", "revise", "continue_tools"):
                action = "accept"
            if action == "continue_tools" and not can_continue:
                action = "accept"
            result = {
                "passed": bool(reflection.get("passed", False)),
                "action": action,
                "critique": str(reflection.get("critique", "") or ""),
                "improved_response": str(reflection.get("improved_response", "") or ""),
                "next_instruction": str(reflection.get("next_instruction", "") or ""),
            }
        except Exception as exc:
            error = f"{type(exc).__name__}: {str(exc)[:160]}"
            self.event_bus.emit(
                "self_review_completed",
                round=round_number,
                passed=False,
                verified=bool(verify_result.get("passed", True)),
                action="accept",
                critique="",
                error=error,
            )
            return {
                "passed": False,
                "action": "accept",
                "critique": "",
                "improved_response": "",
                "next_instruction": "",
                "error": error,
            }
        self.event_bus.emit(
            "self_review_completed",
            round=round_number,
            passed=result["passed"],
            verified=bool(verify_result.get("passed", True)),
            action=result["action"],
            critique=result["critique"][:200],
        )
        return result

    def _finalize_reply(self, raw_content: str) -> str:
        check_cancelled()
        ui = getattr(self, "_turn_ui", None)
        if ui is not None:
            delivered = {a["file"].get("path") for a in ui["artifacts"] if "file" in a}
            for path in dict.fromkeys(getattr(self, "_turn_modified_files", [])):
                if path in delivered:
                    continue
                try:
                    info = json.loads(self.tools.execute("deliver_file", {"path": path}))
                    if info.get("download_url"):
                        ui["artifacts"].append({"file": info})
                        if self.on_tool_result:
                            self.on_tool_result("deliver_file", json.dumps(info, ensure_ascii=False))
                except (ValueError, AttributeError):
                    pass
        final_text = polish_final_output(raw_content or "تم إكمال المهمة.")
        if self.policy.redact_output_secrets:
            final_text = redact_secrets(final_text)
        for hook in self._hooks["transform_output"]:
            transformed = hook(final_text)
            if isinstance(transformed, str):
                final_text = transformed
        assistant_msg = Message(role="assistant", content=final_text)
        self.conversation.add(assistant_msg)
        self.session_store.log_message(self.session_id, assistant_msg)
        if ui is not None and getattr(self, "_active_turn_t0", 0):
            ui["duration_ms"] = max(0, round((time.perf_counter() - self._active_turn_t0) * 1000))
        self.session_store.save_presentation(self.session_id, assistant_msg.timestamp, getattr(self, "_turn_ui", {}))
        if not self._is_subagent:
            msgs = self.conversation.get_messages()
            first_user = getattr(self, "_active_user_input", "") or next((m.content for m in msgs if m.role == "user"), "")
            cur_turn = getattr(self.telemetry, "_current_turn", None) or {}
            fail_reasons = list(cur_turn.get("failure_reasons") or [])
            meta = {
                "turn_id": cur_turn.get("turn_id", ""),
                "model": self.config.model,
                "llm_calls": int(cur_turn.get("llm_calls", 0)),
                "tool_calls": int(cur_turn.get("tool_calls", 0)),
                "tool_errors": int(cur_turn.get("tool_errors", 0)),
                "cache_hits": int(cur_turn.get("cache_hits", 0)),
                "cost_usd": round(float(cur_turn.get("cost_usd", 0.0) or 0.0), 6),
                "tokens": int(cur_turn.get("tokens", 0) or 0),
            }
            self.trajectory_store.record_run(
                user_input=first_user,
                final_response=final_text,
                messages=msgs,
                reflections=self.critic.reflection_history,
                had_errors=bool(int(cur_turn.get("tool_errors", 0) or 0) > 0 or fail_reasons),
                metadata=meta,
                failure_reason=fail_reasons[-1] if fail_reasons else "",
            )
        if hasattr(self, "_active_turn_t0") and self._active_turn_t0 is not None:
            self.telemetry.record_turn((time.perf_counter() - self._active_turn_t0) * 1000.0)
            self._active_turn_t0 = None
        # The reply, presentation and trajectory are already durable here, so a
        # cancellation during title generation cannot lose a finished answer.
        self._update_session_title(final_text)
        self.event_bus.emit("turn_completed", length=len(final_text), reply=final_text)
        self._distill_turn_memory(final_text)
        self._maybe_save_checkpoint_on_finalize()
        return final_text

    def _update_session_title(self, final_text: str) -> None:
        """Ask the model for a short conversation title after each completed turn."""
        if self._is_subagent:
            return
        try:
            meta = self.session_store.get_session_meta(self.session_id)
            if meta.get("title_source") == "user":
                return
            check_cancelled()
            # Text-only transcript: keeps provider message ordering valid (no
            # orphaned tool calls) and limits the title request cost.
            recent = [
                Message(role=m.role, content=m.content)
                for m in self.conversation.get_messages()
                if m.role in ("user", "assistant") and str(m.content or "").strip()
            ][-12:]
            title_prompt = (
                "[session_title]\n"
                "اقترح عنواناً قصيراً ومعبّراً لهذه المحادثة بعد فهم نية المستخدم من الرسائل والنتيجة. "
                "العنوان من 2 إلى 7 كلمات، بلا علامات اقتباس، بلا نقطة في النهاية، وبلا كلمات عامة مثل "
                "محادثة أو interactive. أخرج العنوان فقط. إذا تغيّر هدف المحادثة لاحقاً، اختر عنواناً أدق."
            )
            # An auxiliary title request must never touch a provider whose
            # circuit is open; otherwise it would add load while bypassing the
            # breaker's protection. It also must not mutate breaker state.
            candidates: List[BaseLLMProvider] = [
                p for p in getattr(self, "_fallback_candidates", [])
                if p is not self.llm and not _provider_in_cooldown(p)
            ]
            if (
                self.fallback_llm is not None
                and self.fallback_llm is not self.llm
                and not _provider_in_cooldown(self.fallback_llm)
                and all(self.fallback_llm is not p for p in candidates)
            ):
                candidates.insert(0, self.fallback_llm)
            if self.llm_circuit_breaker.is_open() and candidates:
                title_providers = list(candidates)
            elif time.monotonic() < getattr(self, "_prefer_fallback_until", 0.0) and candidates:
                title_providers = list(candidates) + [self.llm]
            else:
                title_providers = [self.llm] + list(candidates)
            title_response = None
            title_error: Optional[Exception] = None
            title_t0 = time.perf_counter()
            title_in_chars = len(title_prompt) + sum(len(m.content or "") for m in recent)
            used_fallback_title = False
            for provider in title_providers:
                try:
                    title_response = provider.generate(
                        messages=recent,
                        system_prompt=title_prompt,
                        tools=ToolRegistry(),
                    )
                    title_error = None
                    used_fallback_title = provider is not self.llm
                    break
                except TurnCancelled:
                    raise
                except Exception as exc:
                    title_error = exc
                    if _is_quota_exhausted_error(exc):
                        try:
                            provider._cooldown_until = time.monotonic() + _QUOTA_COOLDOWN_SECONDS
                        except Exception:
                            pass
            if title_error is not None and title_response is None:
                raise title_error
            if title_response is None:
                raise ValueError("title request returned no response")
            self.telemetry.record_llm(
                elapsed_ms=(time.perf_counter() - title_t0) * 1000.0,
                input_chars=title_in_chars,
                output_chars=len(title_response.content or ""),
                used_fallback=used_fallback_title,
                input_tokens=title_response.input_tokens,
                output_tokens=title_response.output_tokens,
                model=self.config.model,
            )
            if title_response.tool_calls:
                raise ValueError("title response attempted a tool call")
            candidate = self._clean_session_title(title_response.content)
            if not candidate:
                raise ValueError("empty title response")
            old_title = str(meta.get("title") or "").strip()
            updated = self.session_store.set_agent_title(self.session_id, candidate)
            if updated.get("title") != old_title:
                self.event_bus.emit("session_title_updated", title=updated.get("title", ""))
        except TurnCancelled:
            raise
        except Exception as exc:
            # A title request must never turn a completed user task into a failure.
            self.event_bus.emit("session_title_failed", error_type=type(exc).__name__)
            self.session_store.title_session_from_first_message(
                self.session_id, getattr(self, "_active_user_input", "")
            )

    @staticmethod
    def _clean_session_title(raw: str) -> str:
        value = " ".join(str(raw or "").replace("\n", " ").split()).strip()
        if value.startswith("```") and value.endswith("```"):
            value = value.strip("`").strip()
        if value.startswith("{") and value.endswith("}"):
            try:
                parsed = json.loads(value)
                value = str(parsed.get("title", ""))
            except (ValueError, TypeError):
                value = ""
        value = re.sub(r"^(?:العنوان|title)\s*[:：-]\s*", "", value, flags=re.I).strip()
        value = value.strip("\"'«»“”")
        value = re.sub(r"[.!؟。]+$", "", value).strip()
        value = value.replace("<", " ").replace(">", " ").strip()
        value = " ".join(value.split())
        if not value or len(value) > 120:
            return ""
        if value.lower() in {"interactive", "conversation", "chat", "محادثة", "محادثة جديدة"}:
            return ""
        return value

    def _website_multifile_guard(self, call) -> Optional[str]:
        """Blocks publishing a whole website as one inline HTML file unless requested."""
        if call.name != "webapp_publish" or not isinstance(call.arguments, dict):
            return None
        args = call.arguments
        html_content = str(args.get("html_content") or "").strip()
        source_dir = str(args.get("source_dir") or "").strip()
        if not html_content or source_dir:
            return None
        user_text = getattr(self, "_active_user_input", "") or ""
        if not _is_website_project_request(user_text) or _requests_single_file_site(user_text):
            return None
        raw_slug = str(args.get("slug") or "my-site").strip().lower()
        slug = re.sub(r"[^a-z0-9_-]+", "-", raw_slug).strip("-_") or "my-site"
        project_dir = f"projects/{slug}"
        return json.dumps({
            "error": "multi_file_website_required",
            "message": (
                "لا تنشر الموقع كملف HTML واحد يحتوي كل شيء. "
                f"أنشئ مشروعاً منظماً داخل {project_dir}/ واكتب كل ملف على حدة بأداة write_workspace_file: "
                "index.html للبنية، css/styles.css للتنسيق، js/app.js للتفاعل، وأي صور في assets/ مع روابط نسبية صحيحة. "
                f"ثم أعد استدعاء webapp_publish مع source_dir='{project_dir}' وليس html_content."
            ),
            "source_dir": project_dir,
            "suggested_files": [
                f"{project_dir}/index.html",
                f"{project_dir}/css/styles.css",
                f"{project_dir}/js/app.js",
                f"{project_dir}/assets/",
            ],
        }, ensure_ascii=False)

    def _execute_tool_calls(
        self,
        response,
        recent_signatures: List[str],
        calls_used: int,
    ) -> int:
        serialized_calls = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.name,
                    "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                },
            }
            for tc in response.tool_calls
        ]
        self.conversation.add(
            Message(role="assistant", content=response.content, tool_calls=serialized_calls)
        )

        # Pre-flight budget & loop checks in deterministic order
        plan_items = []
        if not self._is_subagent and self._turn_snapshot_id is None:
            if any(tc.name in ("write_workspace_file", "write_file", "edit_file", "apply_patch") for tc in response.tool_calls):
                try:
                    snap = self.snapshot_manager.create(label=f"auto_{self.session_id}")
                    sid = snap.get("snapshot_id") or snap.get("id")
                    if sid:
                        self._turn_snapshot_id = str(sid)
                        self._last_turn_snapshot_id = str(sid)
                except Exception:
                    pass
        for tc in response.tool_calls:
            sig = f"{tc.name}:{json.dumps(tc.arguments, sort_keys=True, ensure_ascii=False)}"
            recent_signatures.append(sig)
            if self.policy.max_calls_per_turn is not None and calls_used >= self.policy.max_calls_per_turn:
                self.event_bus.emit("budget_exceeded", tool=tc.name, max_calls=self.policy.max_calls_per_turn)
                plan_items.append((tc, json.dumps(
                    {"error": f"Tool call budget exceeded ({self.policy.max_calls_per_turn} calls per turn). Answer now."},
                    ensure_ascii=False,
                )))
            elif recent_signatures.count(sig) >= 3:
                self.event_bus.emit("loop_detected", signature=sig)
                plan_items.append((tc, json.dumps(
                    {"error": "Loop detected (doom-loop guard): same tool and arguments repeated 3+ times. Switch strategy or answer now."},
                    ensure_ascii=False,
                )))
            else:
                calls_used += 1
                plan_items.append((tc, None))

        memo = getattr(self, "_turn_tool_memo", None)
        if memo is None:
            memo = {}
            self._turn_tool_memo = memo
        definitions = {definition.name: definition for definition in self.tools.list_tools()}

        def _notify_call(tc, runnable):
            if hasattr(self, "_turn_ui"):
                step = {"name": tc.name, "arguments": tc.arguments,
                        "explanation": str(tc.arguments.get("explanation", "")), "call_id": tc.id, "state": "running"}
                self._turn_ui["steps"].append(step)
                self._turn_ui.setdefault("timeline", []).append({"type": "tool_step", "step": step})
            if self.on_tool_call:
                self._ui_call_id = tc.id
                try:
                    self.on_tool_call(tc.name, tc.arguments)
                finally:
                    self._ui_call_id = ""
            if runnable:
                self.event_bus.emit("tool_call", tool=tc.name, arguments=tc.arguments)

        directives: List[str] = []

        def _record_result(tc, preset, result_str):
            check_cancelled()
            state = "completed"
            result_data = None
            try:
                result_data = json.loads(result_str)
                if isinstance(result_data, dict) and (result_data.get("error") or result_data.get("passed") is False or result_data.get("ok") is False or result_data.get("returncode", 0) != 0):
                    state = "failed"
            except (ValueError, TypeError):
                pass
            for step in getattr(self, "_turn_ui", {}).get("steps", []):
                if step.get("call_id") == tc.id:
                    step["state"] = state
            if preset is None:
                self.event_bus.emit("tool_result", tool=tc.name, preview=result_str[:200])
            is_err = state == "failed" or '"error"' in result_str[:80]
            error_text = ""
            if isinstance(result_data, dict):
                raw_err = result_data.get("error") or result_data.get("message") or ""
                if raw_err and is_err:
                    error_text = str(raw_err)[:160]
            if is_err and not error_text:
                error_text = result_str[:120]
            if not is_err and hasattr(self, "_turn_ui"):
                try:
                    artifact = json.loads(result_str)
                    if tc.name == "deliver_file" and artifact.get("download_url"):
                        self._turn_ui["artifacts"].append({"file": artifact})
                    elif tc.name in ("webapp_publish", "public_preview_start") and (artifact.get("entry_url") or artifact.get("public_url")):
                        self._turn_ui["artifacts"].append({"site": artifact})
                except (ValueError, AttributeError):
                    pass
            elapsed_ms = 0.0
            try:
                elapsed_ms = float(self._tool_elapsed.pop(tc.id, 0.0) or 0.0)
            except Exception:
                elapsed_ms = 0.0
            self.telemetry.record_tool(tc.name, is_error=is_err, elapsed_ms=elapsed_ms, error=error_text)
            if not is_err and tc.name in ("plan_create", "plan_update_step", "plan_replan", "plan_set_budget"):
                try:
                    summary = self.planner.get_plan_summary()
                    if summary:
                        steps_payload = summary.get("steps", []) or []
                        remaining = sum(
                            1 for s in steps_payload
                            if s.get("status") in ("pending", "in_progress")
                        )
                        event_type = "plan_replanned" if tc.name == "plan_replan" else "plan_updated"
                        self.event_bus.emit(
                            event_type,
                            goal=summary.get("goal", ""),
                            status=summary.get("status", ""),
                            revision=summary.get("revision", 1),
                            step_count=len(steps_payload),
                            remaining=remaining,
                            steps=steps_payload,
                        )
                except Exception:
                    pass
            if not is_err and tc.name in ("write_workspace_file", "write_file", "edit_file") and isinstance(tc.arguments, dict):
                fpath = tc.arguments.get("path") or tc.arguments.get("filename")
                if fpath and hasattr(self, "_turn_modified_files"):
                    self._turn_modified_files.append(str(fpath))
            if not is_err and tc.name in ("apply_patch", "git_revert_change") and hasattr(self, "_turn_modified_files"):
                try:
                    changed = json.loads(result_str)
                    if isinstance(changed, dict):
                        paths = changed.get("files") if tc.name == "apply_patch" else changed.get("reverted_files")
                        if isinstance(paths, list):
                            for rel in paths:
                                if not rel:
                                    continue
                                if tc.name == "git_revert_change" and not (self.config.workspace_dir / str(rel)).is_file():
                                    continue
                                self._turn_modified_files.append(str(rel))
                except (ValueError, TypeError):
                    pass
            for hook in self._hooks["after_tool"]:
                hook(tc.name, result_str)
            if self.on_tool_result:
                self._ui_call_id = tc.id
                self._ui_tool_state = state
                try:
                    self.on_tool_result(tc.name, result_str)
                finally:
                    self._ui_call_id = ""
                    self._ui_tool_state = ""
            vision_images: List[Dict[str, str]] = []
            try:
                parsed_res = json.loads(result_str)
                if isinstance(parsed_res, dict) and "__vision_image__" in parsed_res:
                    vi = parsed_res.pop("__vision_image__")
                    if isinstance(vi, dict) and vi.get("data"):
                        vision_images.append(
                            {
                                "mime_type": vi.get("mime_type", "image/png"),
                                "data": vi["data"],
                                "path": vi.get("path", ""),
                            }
                        )
                    result_str = json.dumps(parsed_res, ensure_ascii=False)
            except Exception:
                pass
            pruned_tool_str = prune_tool_output(tc.name, result_str)
            self.conversation.add(
                Message(role="tool", content=pruned_tool_str, tool_call_id=tc.id, name=tc.name)
            )
            if preset is None and not self._is_subagent and self.planner is not None:
                try:
                    err_text = ""
                    if isinstance(result_data, dict):
                        err_text = str(result_data.get("error") or result_data.get("message") or "")
                    signature = f"{tc.name}:{json.dumps(tc.arguments, sort_keys=True, ensure_ascii=False)}"
                    try:
                        before_summary = self.planner.get_plan_summary() or {}
                        before_revision = int(before_summary.get("revision") or 1)
                    except Exception:
                        before_revision = None
                    observation = self.planner.observe_action(
                        signature,
                        state == "completed",
                        tool=tc.name,
                        error=err_text,
                    )
                    if observation.get("directive"):
                        directives.append(str(observation["directive"]))
                        self.event_bus.emit(
                            "planner_recovery",
                            tool=tc.name,
                            auto_replanned=bool(observation.get("auto_replanned")),
                            directive=str(observation["directive"])[:300],
                        )
                        try:
                            after_summary = self.planner.get_plan_summary() or {}
                            after_steps = after_summary.get("steps", []) or []
                            after_revision = int(after_summary.get("revision") or 1)
                            recovery_payload = {
                                "goal": after_summary.get("goal", ""),
                                "status": after_summary.get("status", ""),
                                "revision": after_revision,
                                "step_count": len(after_steps),
                                "remaining": sum(
                                    1 for s in after_steps
                                    if s.get("status") in ("pending", "in_progress")
                                ),
                                "steps": after_steps,
                            }
                            if before_revision is not None and after_revision != before_revision:
                                self.event_bus.emit("plan_replanned", **recovery_payload)
                            else:
                                self.event_bus.emit("plan_updated", **recovery_payload)
                        except Exception:
                            pass
                except Exception:
                    pass
            if vision_images:
                img_path = vision_images[0].get("path", "screenshot.png")
                self.event_bus.emit("vision_image_attached", tool=tc.name, path=img_path)
                self.conversation.add(
                    Message(
                        role="user",
                        content=f"[لقطة شاشة بصرية من المتصفح ({img_path}) — حلل ما تراه في الصورة]",
                        images=vision_images,
                    )
                )

        def _is_read_only(tc):
            definition = definitions.get(tc.name)
            return tc.name in _READ_ONLY_TOOLS or bool(definition and definition.read_only)

        def _cached_read(tc):
            signature = f"{tc.name}:{json.dumps(tc.arguments, sort_keys=True, ensure_ascii=False)}"
            cacheable = CrossSessionToolCache.is_cacheable(tc.name)
            if signature in memo:
                self.event_bus.emit("tool_memo_hit", tool=tc.name)
                try:
                    self.telemetry.record_cache(True, "memo")
                except Exception:
                    pass
                return signature, memo[signature]
            value = self.cross_session_tool_cache.get(tc.name, tc.arguments)
            if value is not None:
                self.event_bus.emit("conversation_tool_cache_hit", tool=tc.name)
                try:
                    self.telemetry.record_cache(True, "conversation")
                except Exception:
                    pass
                return signature, value
            if cacheable:
                value = self.cache_hub.get_tool(tc.name, tc.arguments)
                if value is not None:
                    self.event_bus.emit("persistent_tool_cache_hit", tool=tc.name)
                    self.cross_session_tool_cache.put(tc.name, tc.arguments, value)
                    try:
                        self.telemetry.record_cache(True, "tool")
                    except Exception:
                        pass
                    return signature, value
            try:
                self.telemetry.record_cache(False, "tool")
            except Exception:
                pass
            return signature, value

        # Keep response order around mutations. Only contiguous, explicitly
        # read-only calls may run in parallel; subsequent groups wait for them.
        index = 0
        while index < len(plan_items):
            check_cancelled()
            tc, preset = plan_items[index]
            if preset is not None:
                _notify_call(tc, False)
                _record_result(tc, preset, preset)
                index += 1
                continue
            if not _is_read_only(tc):
                memo.clear()
                guard = self._website_multifile_guard(tc)
                if guard is not None:
                    _notify_call(tc, False)
                    _record_result(tc, None, guard)
                    index += 1
                    continue
                _notify_call(tc, True)
                result = self._execute_timed_tool(tc)
                self._invalidate_workspace_caches(tc.name)
                _record_result(tc, None, result)
                index += 1
                continue

            end = index
            while end < len(plan_items):
                candidate, candidate_preset = plan_items[end]
                if candidate_preset is not None or not _is_read_only(candidate):
                    break
                end += 1
            read_group = plan_items[index:end]
            pending = []
            resolved = {}
            shared_by_signature = {}
            for group_tc, _ in read_group:
                _notify_call(group_tc, True)
                signature, cached = _cached_read(group_tc)
                if cached is not None:
                    resolved[group_tc.id] = cached
                elif signature in shared_by_signature:
                    pass
                else:
                    shared_by_signature[signature] = group_tc.id
                    pending.append((group_tc, signature))
            if len(pending) > 1:
                with ThreadPoolExecutor(max_workers=min(6, len(pending))) as pool:
                    futures = {}
                    for group_tc, signature in pending:
                        context = contextvars.copy_context()
                        future = pool.submit(context.run, self._execute_timed_tool, group_tc)
                        futures[future] = (group_tc, signature)
                    for future, (group_tc, signature) in futures.items():
                        check_cancelled()
                        resolved[group_tc.id] = future.result()
                        shared_by_signature[signature] = group_tc.id
            elif pending:
                group_tc, signature = pending[0]
                resolved[group_tc.id] = self._execute_timed_tool(group_tc)
                shared_by_signature[signature] = group_tc.id

            for group_tc, _ in read_group:
                signature = f"{group_tc.name}:{json.dumps(group_tc.arguments, sort_keys=True, ensure_ascii=False)}"
                owner_id = shared_by_signature.get(signature, group_tc.id)
                result = resolved.get(group_tc.id, resolved.get(owner_id, ""))
                if '"error"' not in result[:60]:
                    memo[signature] = result
                    self.cross_session_tool_cache.put(group_tc.name, group_tc.arguments, result)
                    if CrossSessionToolCache.is_cacheable(group_tc.name):
                        self.cache_hub.put_tool(group_tc.name, group_tc.arguments, result)
                _record_result(group_tc, None, result)
            index = end
        for directive in directives:
            self.conversation.add(Message(role="user", content=directive))
        return calls_used

    def _execute_timed_tool(self, call) -> str:
        started = time.perf_counter()
        try:
            return self.tools.execute(call.name, call.arguments)
        finally:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            try:
                if not hasattr(self, "_tool_elapsed") or self._tool_elapsed is None:
                    self._tool_elapsed = {}
                self._tool_elapsed[call.id] = elapsed_ms
            except Exception:
                pass
            self.event_bus.emit("tool_execution_timing", tool=call.name, call_id=call.id,
                                elapsed_ms=elapsed_ms)

    def _synthesize_on_limit(
        self,
        stream: bool = False,
        on_token: Optional[Callable[[str], None]] = None,
        limit_note: str = "",
        self_review: Optional[Callable[[str], Optional[str]]] = None,
    ) -> str:
        """Attempts one tool-free synthesis turn when max_iterations or a task budget is reached."""
        note = f" {limit_note.strip()}." if (limit_note or "").strip() else ""
        self.conversation.add(
            Message(
                role="user",
                content=f"تم الوصول إلى الحد الأقصى لخطوات الأدوات.{note} لخّص ما أنجزته وقدّم أفضل إجابة نهائية ممكنة الآن بدون استدعاء أدوات.",
            )
        )
        try:
            msgs = self.conversation.get_messages()
            empty_tools = ToolRegistry()
            if stream:
                resp = self.llm.stream_generate(
                    messages=msgs, system_prompt=self._frozen_system_prompt, tools=empty_tools, on_token=on_token
                )
            else:
                resp = self.llm.generate(
                    messages=msgs, system_prompt=self._frozen_system_prompt, tools=empty_tools
                )
            if resp.content and resp.content.strip():
                if self_review is not None:
                    reviewed = self_review(resp.content)
                    if isinstance(reviewed, str) and reviewed:
                        return self._finalize_reply(reviewed)
                return self._finalize_reply(resp.content)
        except Exception:
            pass
        fallback = "تم الوصول إلى الحد الأقصى لخطوات التفكير دون إجابة نهائية."
        self.conversation.add(Message(role="assistant", content=fallback))
        return fallback

    def _prefetch_explicit_targets(self, user_input: str) -> None:
        if _is_fast_conversational_query(user_input):
            return
        if self.config.provider == "mock" and not getattr(self.config, "enable_prefetch", False):
            return
        candidates = re.findall(r"[\w./-]+\.(?:py|json|md|txt|html|css|js|yaml|yml)", user_input or "")
        ws = self.config.workspace_dir.resolve()
        valid_paths: List[Path] = []
        for raw in candidates:
            try:
                p = (ws / raw).resolve()
                if p.is_relative_to(ws) and p.is_file() and p.stat().st_size <= 128_000:
                    valid_paths.append(p)
            except Exception:
                continue
            if len(valid_paths) >= 2:
                break
        if not valid_paths or not hasattr(self, "_turn_tool_memo"):
            return

        def _read_one(p: Path) -> tuple[str, str]:
            rel = str(p.relative_to(ws))
            sig = f"read_workspace_file:{json.dumps({'path': rel}, sort_keys=True, ensure_ascii=False)}"
            return sig, json.dumps({"path": rel, "content": p.read_text(encoding="utf-8", errors="replace")}, ensure_ascii=False)

        with ThreadPoolExecutor(max_workers=min(2, len(valid_paths))) as pool:
            for sig, payload in pool.map(_read_one, valid_paths):
                self._turn_tool_memo[sig] = payload
        self.event_bus.emit("predictive_prefetch", count=len(valid_paths))

    def _bootstrap_auto_plan(
        self,
        user_input: str,
        intent_info: Dict[str, Any],
        *,
        allow_llm: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Creates (or reuses) a structured plan for a complex user request."""
        try:
            if self.planner.has_incomplete_plan():
                existing = self.planner.get_plan()
                if existing.get("steps"):
                    return existing
        except Exception:
            pass
        min_steps = max(1, int(getattr(self.config, "auto_plan_min_steps", 3) or 3))
        steps: List[Any] = []
        try:
            if allow_llm:
                prompt = (
                    "[auto_plan]\n"
                    "أنشئ خطة تنفيذ موجزة للمهمة التالية. أعد JSON صالحاً فقط بالصيغة "
                    '{"steps": ["خطوة", ...]} مع 3 إلى 7 خطوات عملية وملموسة بالترتيب، '
                    "ويمكن استخدام كائنات {\"title\": \"...\", \"depends_on\": [..]} عند الحاجة. "
                    "لا تنفذ المهمة ولا تستدعِ أدوات.\n"
                    f"المهمة: {user_input}"
                )
                response = self._generate_with_fallback(
                    prompt,
                    context_messages=[Message(role="user", content=user_input)],
                    tool_registry=ToolRegistry(),
                )
                steps = _parse_auto_plan_steps(getattr(response, "content", "") or "")
        except Exception:
            steps = []
        if len(steps) < min_steps:
            steps = _fallback_plan_steps(intent_info, user_input)
        budget_kwargs = {
            "budget_seconds": getattr(self.config, "task_budget_seconds", None),
            "max_tool_calls": getattr(self.config, "max_task_tool_calls", None),
            "max_cost_usd": getattr(self.config, "max_task_cost_usd", None),
        }
        created: Optional[Dict[str, Any]] = None
        try:
            created = self.planner.create_plan(user_input, steps, **budget_kwargs)
        except Exception:
            created = None
        if not created or created.get("error"):
            try:
                created = self.planner.create_plan(
                    user_input, _fallback_plan_steps(intent_info, user_input), **budget_kwargs
                )
            except Exception:
                created = None
        if not created or created.get("error"):
            return None
        plan_steps = created.get("steps", []) or []
        self.event_bus.emit(
            "plan_created",
            goal=created.get("goal", ""),
            steps=plan_steps,
            step_count=len(plan_steps),
            plan=created,
        )
        return created

    def _run_loop(
        self,
        user_input: str,
        stream: bool = False,
        on_token: Optional[Callable[[str], None]] = None,
    ) -> str:
        slash_mode = ""
        slash = parse_slash_command(user_input)
        if slash is not None:
            cmd = slash["command"]
            arg = slash["arg"]
            if cmd in ("/help", "/stats", "/verify"):
                instant_out = execute_instant_slash_command(self, cmd, arg)
                if instant_out is not None:
                    self._active_user_input = user_input
                    u_msg = Message(role="user", content=user_input)
                    self.conversation.add(u_msg)
                    self.session_store.log_message(self.session_id, u_msg)
                    self.event_bus.emit("slash_command_executed", command=cmd)
                    if stream and on_token is not None:
                        on_token(instant_out)
                    return self._finalize_reply(instant_out)
            elif cmd in ("/fast", "/deep") and arg:
                slash_mode = cmd[1:]
                user_input = arg
                self.event_bus.emit("slash_mode_override", mode=slash_mode)

        intent_info = classify_user_intent(user_input)
        effective_task_for_tools = user_input
        prior_msgs = self.conversation.get_messages()
        if prior_msgs and intent_info.get("intent") == "action_followup":
            recent_users = [m.content for m in prior_msgs if m.role == "user" and (m.content or "").strip()][-3:]
            for prev_u in reversed(recent_users):
                prev_cls = classify_user_intent(prev_u)
                if prev_cls.get("intent") in ("code_and_files", "research_and_media"):
                    intent_info = dict(prev_cls)
                    effective_task_for_tools = f"{prev_u}\n{user_input}"
                    break
        tiered_fast = getattr(self.config, "fast_model", None) or os.getenv("ETHOS_FAST_MODEL", "").strip()
        tiered_strong = getattr(self.config, "strong_model", None) or os.getenv("ETHOS_STRONG_MODEL", "").strip()
        if self.model_router is not None:
            self._route_model(user_input, phase="execute", iteration=0)
        elif tiered_fast or tiered_strong:
            intent_cat = intent_info.get("intent", "general")
            if (slash_mode == "fast" or (slash_mode != "deep" and intent_cat == "casual_or_qa")) and tiered_fast:
                self.config.model = tiered_fast
                self.event_bus.emit("tiered_model_selected", tier="fast", intent=intent_cat, model=self.config.model)
            elif (slash_mode == "deep" or intent_cat in ("code_and_files", "research_and_media")) and tiered_strong:
                self.config.model = tiered_strong
                self.event_bus.emit("tiered_model_selected", tier="strong", intent=intent_cat, model=self.config.model)
            else:
                self.config.model = self._base_model

        auto_plan_created = False
        plan_eligible_turn = (
            not self._is_subagent
            and slash_mode != "fast"
            and not _is_fast_conversational_query(user_input)
        )
        turn_had_active_plan = False
        if plan_eligible_turn:
            try:
                turn_had_active_plan = self.planner.has_incomplete_plan()
            except Exception:
                turn_had_active_plan = False
        if (
            plan_eligible_turn
            and bool(getattr(self.config, "auto_plan_enabled", True))
            and should_auto_plan(user_input, intent_info)
        ):
            allow_plan_llm = getattr(self.config, "provider", "") != "mock"
            bootstrapped = self._bootstrap_auto_plan(
                user_input, intent_info, allow_llm=allow_plan_llm
            )
            if bootstrapped and not bootstrapped.get("error") and not turn_had_active_plan:
                auto_plan_created = True

        user_msg = Message(role="user", content=user_input)
        self._active_user_input = user_input
        turn_system_prompt = self._build_turn_system_prompt(user_input)
        if auto_plan_created:
            turn_system_prompt += (
                "\n[Autonomy] تم إنشاء خطة تنفيذ تلقائية لهذه المهمة. "
                "اتبع خطوات الخطة بالترتيب ونفّذها بالأدوات، وحدّث حالة كل خطوة عبر "
                "plan_update_step فور إنجازها، ولا تعد تنفيذ خطوة مكتملة. "
                "عند الفشل المتكرر استخدم plan_replan ثم تابع من الخطوة الحالية."
            )
        self.conversation.add(user_msg)
        self.session_store.log_message(self.session_id, user_msg)
        if (
            auto_plan_created
            and getattr(self.config, "auto_checkpoint", True)
            and not self._is_subagent
        ):
            try:
                self._turn_modified_files = []
                self.save_checkpoint(name="latest")
            except Exception:
                pass

        msgs = self.conversation.get_messages()
        total_chars = sum(len(m.content or "") for m in msgs)
        if len(msgs) >= self.config.auto_compress_threshold or total_chars >= self.config.max_context_chars:
            self.compress_context(keep_last=6)

        recent_signatures: List[str] = []
        self._turn_modified_files: List[str] = []
        self._turn_ui = {"intro": [], "steps": [], "artifacts": [], "timeline": []}
        self._turn_tool_memo: Dict[str, str] = {}
        calls_used = 0
        reflection_rounds = 0
        self_review_rounds = 0
        standard_reflection_iteration = -1
        verify_retries = 0
        action_nudge_retries = 0
        consecutive_tool_errors = 0
        reflection_enabled = (
            False if slash_mode == "fast"
            else (True if slash_mode == "deep" and self.config.provider != "mock" else (
                self.config.enable_reflection
                if self.config.enable_reflection is not None
                else (self.config.provider != "mock" and not self._is_subagent and not _is_fast_conversational_query(user_input))
            ))
        )
        self._active_turn_t0 = time.perf_counter()
        self._turn_snapshot_id = None
        try:
            self.planner.begin_task_budget(
                max_seconds=getattr(self.config, "task_budget_seconds", None),
                max_tool_calls=getattr(self.config, "max_task_tool_calls", None),
                max_cost_usd=getattr(self.config, "max_task_cost_usd", None),
            )
        except Exception:
            pass
        budget_turn_cost_base = max(0.0, float(getattr(self.telemetry, "estimated_cost_usd", 0.0) or 0.0))
        budget_elapsed_seen = 0.0
        budget_calls_seen = 0
        budget_cost_seen = 0.0
        plan_gate_retries = 0
        plan_gate_candidates: List[str] = []
        self.event_bus.emit("turn_started", user_input=user_input[:200], stream=stream, model=self.config.model)
        if intent_info.get("intent") in ("code_and_files", "research_and_media", "action_followup"):
            intro = self._generate_execution_intro(effective_task_for_tools)
            turn_system_prompt += (
                "\n[التمهيد الذي كتبته وعُرض للمستخدم بالفعل]: " + intro +
                "\nابدأ التنفيذ بالأدوات الآن. لا تكرر التمهيد، واجعل ردك النهائي يشرح النتيجة الفعلية."
            )
        self._prefetch_explicit_targets(user_input)
        self._active_tool_schemas = self.tools.scoped_for_task(effective_task_for_tools)
        self.event_bus.emit(
            "tool_schema_scoped", count=len(self._active_tool_schemas.list_tools()),
            names=[t.name for t in self._active_tool_schemas.list_tools()],
        )

        def _self_review_due() -> bool:
            """Autonomous turns with work (active/auto plan or deep mode) need review."""
            if self._is_subagent or slash_mode == "fast":
                return False
            if _is_fast_conversational_query(user_input):
                return False
            try:
                plan_active = bool(self.planner.has_incomplete_plan())
            except Exception:
                plan_active = False
            autonomous = bool(
                auto_plan_created or turn_had_active_plan or plan_active or slash_mode == "deep"
            )
            if not autonomous:
                return False
            has_work = bool(
                calls_used > 0
                or self._turn_modified_files
                or plan_active
                or turn_had_active_plan
                or auto_plan_created
            )
            return has_work

        def _apply_self_review(draft_text: str, *, allow_continue: bool = True):
            """Returns (final_text_or_None, should_continue_loop)."""
            nonlocal self_review_rounds
            if not _self_review_due():
                return None, False
            if standard_reflection_iteration == iteration:
                return None, False
            try:
                max_rounds = max(0, int(getattr(self.config, "auto_review_rounds", 1) or 0))
            except (TypeError, ValueError):
                max_rounds = 1
            if max_rounds <= 0 or self_review_rounds >= max_rounds:
                return None, False
            has_budget = (self.config.max_iterations is None) or (
                iteration < self.config.max_iterations - 1
            )
            can_continue = bool(allow_continue and has_budget)
            self_review_rounds += 1
            review = self._run_forced_self_review(
                user_input,
                draft_text,
                round_number=self_review_rounds,
                can_continue=can_continue,
            )
            action = review.get("action", "accept")
            if action == "continue_tools" and can_continue:
                self.conversation.add(Message(role="assistant", content=draft_text))
                critique_note = review.get("critique") or "المسودة تحتاج إلى تحقق أو خطوات إضافية."
                next_inst = review.get("next_instruction") or "استخدم الأدوات المتاحة لإكمال النقص والتحقق من النتيجة."
                self.conversation.add(
                    Message(
                        role="user",
                        content=f"[مراجعة ذاتية / Self-Review]: {critique_note}\nالتوجيه: {next_inst}",
                    )
                )
                return None, True
            if action == "revise" and review.get("improved_response"):
                return review["improved_response"], False
            return None, False

        iteration = 0
        while self.config.max_iterations is None or iteration < self.config.max_iterations:
            check_cancelled()
            if self.model_router is not None:
                self._route_model(user_input, phase="execute", iteration=iteration)
            if iteration > 0:
                cur_msgs = self.conversation.get_messages()
                cur_chars = sum(len(m.content or "") for m in cur_msgs)
                if len(cur_msgs) >= self.config.auto_compress_threshold or cur_chars >= self.config.max_context_chars:
                    self.compress_context(keep_last=6, use_llm=False)
                    self.event_bus.emit("context_auto_compacted", kept=6)
            self.event_bus.emit("llm_response_started")
            response = self._generate_with_fallback(
                turn_system_prompt, stream=stream, on_token=on_token
            )
            if not response.tool_calls:
                resp_txt_clean = (response.content or "").strip()
                has_budget_nudge = (self.config.max_iterations is None) or (iteration < self.config.max_iterations - 1)
                if action_nudge_retries < 1 and has_budget_nudge and not resp_txt_clean:
                    action_nudge_retries += 1
                    self.event_bus.emit("action_nudge", reason="empty_response")
                    self.conversation.add(Message(
                        role="user",
                        content="لم تُقدّم إجابة أو تنفّذ أي أداة. نفّذ المهمة المطلوبة الآن باستخدام الأدوات المناسبة أو قدّم رداً واضحاً ومباشراً.",
                    ))
                    iteration += 1
                    continue
                if (
                    action_nudge_retries < 1
                    and has_budget_nudge
                    and calls_used == 0
                    and intent_info.get("intent") == "code_and_files"
                    and any(p in resp_txt_clean for p in ("سأبدأ", "سأقوم", "خطة سريعة", "خطة التنفيذ", "بإنشاء الملفات", "I will create", "I'll build"))
                ):
                    action_nudge_retries += 1
                    self.event_bus.emit("action_nudge", reason="plan_without_tools")
                    self.conversation.add(Message(role="assistant", content=resp_txt_clean))
                    self.conversation.add(Message(
                        role="user",
                        content="لا تكتفِ بكتابة خطة نصية — نفّذ الخطوات فعلياً الآن واستخدم أدوات كتابة الملفات (write_workspace_file / webapp_publish) لإنشاء المشروع وتسليمه.",
                    ))
                    iteration += 1
                    continue
                if reflection_enabled and reflection_rounds < self.config.max_reflection_rounds:
                    reflection_rounds += 1
                    standard_reflection_iteration = iteration
                    self.event_bus.emit("reflection_started", round=reflection_rounds)
                    if self.model_router is not None:
                        self._route_model(user_input, phase="reflect", iteration=iteration)
                    auto_verify = None
                    if self._turn_modified_files:
                        auto_verify = self.critic.verify(
                            expected_files=list(dict.fromkeys(self._turn_modified_files)),
                            run_tests=True,
                            backend=self.execution_backend,
                        )
                    req_verify = self.critic.verify_requirements(user_input, response.content or "")
                    if not req_verify.get("passed", True):
                        if auto_verify is None:
                            auto_verify = {"passed": False, "issues": list(req_verify["issues"])}
                        else:
                            auto_verify["passed"] = False
                            auto_verify.setdefault("issues", []).extend(req_verify["issues"])
                    reflection = self.critic.reflect_on_response(
                        llm=self.llm,
                        user_input=user_input,
                        draft_response=response.content or "",
                        tool_registry_empty=ToolRegistry(),
                        recent_messages=self.conversation.get_messages(),
                        verify_result=auto_verify,
                    )
                    self.event_bus.emit(
                        "reflection_completed",
                        round=reflection_rounds,
                        passed=reflection["passed"],
                        action=reflection["action"],
                        critique=reflection["critique"][:200],
                    )
                    has_budget = (self.config.max_iterations is None) or (iteration < self.config.max_iterations - 1)
                    if reflection["action"] == "continue_tools" and has_budget:
                        self.conversation.add(Message(role="assistant", content=response.content or ""))
                        critique_note = reflection["critique"] or "المسودة تحتاج إلى تحقق أو خطوات إضافية."
                        next_inst = reflection["next_instruction"] or "استخدم الأدوات المتاحة لإكمال النقص والتحقق من النتيجة."
                        self.conversation.add(
                            Message(
                                role="user",
                                content=f"[تأمل ومراجعة ذاتية / Self-Reflection]: {critique_note}\nالتوجيه: {next_inst}",
                            )
                        )
                        iteration += 1
                        continue
                    if reflection["action"] == "revise" and reflection["improved_response"]:
                        return self._finalize_reply(reflection["improved_response"])
                if self._turn_modified_files:
                    v_issues = self.verify_turn_modified_files()
                    if v_issues and verify_retries < 1:
                        verify_retries += 1
                        self.event_bus.emit("output_verification_failed", issues=v_issues)
                        self.conversation.add(Message(role="assistant", content=response.content or ""))
                        self.conversation.add(Message(
                            role="user",
                            content="[Output Verifier Gate] Fix these file issues before replying:\n- " + "\n- ".join(v_issues),
                        ))
                        iteration += 1
                        continue
                    if not v_issues:
                        self.event_bus.emit("output_verification_passed", files=list(self._turn_modified_files))
                    else:
                        self.event_bus.emit("delivery_gate_blocked", issues=v_issues)
                try:
                    plan_summary = self.planner.get_plan_summary()
                except Exception:
                    plan_summary = {}
                if (
                    not self._is_subagent
                    and plan_summary
                    and plan_summary.get("status") == "active"
                    and (self.config.max_iterations is None or iteration < self.config.max_iterations - 1)
                ):
                    incomplete = [
                        s for s in plan_summary.get("steps", [])
                        if s.get("status") in ("pending", "in_progress")
                    ]
                    if incomplete:
                        if (response.content or "").strip():
                            plan_gate_candidates.append((response.content or "").strip())
                        raw_gate_retries = getattr(self.config, "plan_gate_max_retries", 3)
                        try:
                            max_gate_retries = max(
                                0, int(3 if raw_gate_retries is None else raw_gate_retries)
                            )
                        except (TypeError, ValueError):
                            max_gate_retries = 3
                        if plan_gate_retries < max_gate_retries:
                            plan_gate_retries += 1
                            current = plan_summary.get("current_step") or incomplete[0]
                            self.event_bus.emit("plan_gate_nudge", remaining=len(incomplete))
                            self.conversation.add(Message(role="assistant", content=response.content or ""))
                            self.conversation.add(Message(
                                role="user",
                                content=(
                                    "[Plan Gate] ما زالت خطة المهمة نشطة وفيها خطوات غير مكتملة. "
                                    f"أكمل الخطوة الحالية #{current.get('step_id')} ({current.get('title')}) باستخدام الأدوات، "
                                    "وحدّث حالة كل خطوة عبر plan_update_step. إن تعذّر الإكمال فسجّل السبب عبر "
                                    "plan_update_step(status='failed') أو أعد التخطيط عبر plan_replan ثم قدّم النتيجة بصدق."
                                ),
                            ))
                            iteration += 1
                            continue
                        steps_payload = [
                            {
                                "step_id": s.get("step_id"),
                                "title": s.get("title", ""),
                                "status": s.get("status", "pending"),
                            }
                            for s in incomplete
                        ]
                        self.event_bus.emit(
                            "plan_incomplete",
                            remaining=len(incomplete),
                            steps=steps_payload,
                        )
                        partial_candidates = [c for c in plan_gate_candidates if c.strip()]
                        partial_text = max(partial_candidates, key=len) if partial_candidates else ""
                        remaining_titles = "، ".join(
                            f"#{s.get('step_id')} {s.get('title')}" for s in incomplete[:5]
                        )
                        note = (
                            f"\n\n[الخطة غير مكتملة] ما زالت {len(incomplete)} خطوة غير مكتملة: "
                            f"{remaining_titles}. حُفظت الخطة ويمكن استئناف المهمة لاحقاً."
                        )
                        if not partial_text:
                            partial_text = "لم تكتمل المهمة بالكامل بعد."
                        final_partial = partial_text + note
                        review_text, keep_going = _apply_self_review(final_partial)
                        if keep_going:
                            iteration += 1
                            continue
                        if review_text is not None:
                            return self._finalize_reply(review_text)
                        return self._finalize_reply(final_partial)
                review_text, keep_going = _apply_self_review(response.content or "")
                if keep_going:
                    iteration += 1
                    continue
                if review_text is not None:
                    return self._finalize_reply(review_text)
                return self._finalize_reply(response.content)
            if not self._turn_ui["intro"] and not (response.content or "").strip():
                # Even a short question can require execution (for example,
                # querying the current time). Do not start tools without an intro.
                self._generate_execution_intro(effective_task_for_tools)
            if (response.content or "").strip():
                note_txt = response.content.strip()
                if note_txt not in self._turn_ui["intro"]:
                    self._turn_ui["intro"].append(note_txt)
                self._turn_ui["timeline"].append({"type": "progress_note", "text": note_txt})
                self.event_bus.emit("progress_note", text=note_txt)
                if self.on_progress_note:
                    self.on_progress_note(note_txt)
            prev_errs = int(self.telemetry.tool_errors)
            calls_used = self._execute_tool_calls(response, recent_signatures, calls_used)
            if int(self.telemetry.tool_errors) > prev_errs:
                consecutive_tool_errors += 1
                if consecutive_tool_errors >= 2:
                    self.event_bus.emit("dynamic_replan_triggered", consecutive_errors=consecutive_tool_errors)
                    self.conversation.add(Message(
                        role="user",
                        content="[Dynamic Re-Planner] Multiple consecutive tool errors occurred. Stop repeating the failing step, formulate an alternative plan, and proceed with a different approach.",
                    ))
                    consecutive_tool_errors = 0
            else:
                consecutive_tool_errors = 0
            now_elapsed = max(0.0, time.perf_counter() - self._active_turn_t0)
            turn_cost = max(0.0, float(getattr(self.telemetry, "estimated_cost_usd", 0.0) or 0.0) - budget_turn_cost_base)
            try:
                self.planner.tick_budget(
                    elapsed_seconds=max(0.0, now_elapsed - budget_elapsed_seen),
                    tool_calls=max(0, calls_used - budget_calls_seen),
                    cost_usd=max(0.0, turn_cost - budget_cost_seen),
                )
                budget_state = self.planner.check_budget(elapsed_seconds=now_elapsed)
            except Exception:
                budget_state = {"exceeded": False}
            budget_elapsed_seen = now_elapsed
            budget_calls_seen = calls_used
            budget_cost_seen = turn_cost
            if self.config.auto_checkpoint and not self._is_subagent:
                try:
                    self.save_checkpoint(name="latest")
                except Exception:
                    pass
            if budget_state.get("exceeded"):
                reasons = list(budget_state.get("reasons") or [])
                self.event_bus.emit(
                    "task_budget_exceeded",
                    reasons=reasons,
                    used=budget_state.get("used", {}),
                    budget=budget_state.get("budget", {}),
                )
                try:
                    self.telemetry.record_failure_reason("task_budget_exceeded:" + ",".join(str(r) for r in reasons[:2]))
                except Exception:
                    pass
                return self._synthesize_on_limit(
                    stream=stream,
                    on_token=on_token,
                    limit_note="تم استنفاد ميزانية المهمة (" + "؛ ".join(reasons) + ")",
                    self_review=lambda text: _apply_self_review(text, allow_continue=False)[0],
                )
            iteration += 1

        return self._synthesize_on_limit(
            stream=stream,
            on_token=on_token,
            self_review=lambda text: _apply_self_review(text, allow_continue=False)[0],
        )

    def create_turn_control(self, request_id: str = "") -> TurnControl:
        control = TurnControl(request_id or uuid.uuid4().hex)
        with self._controls_lock:
            if control.request_id in self._controls:
                raise ValueError("Request ID is already active")
            self._controls[control.request_id] = control
        return control

    def release_turn_control(self, control):
        with self._controls_lock:
            if self._controls.get(control.request_id) is control:
                self._controls.pop(control.request_id)

    def cancel_turn(self, request_id):
        with self._controls_lock:
            control = self._controls.get(request_id)
        if control is None:
            return False
        control.cancel()
        return True

    def _run_controlled(self, user_input, stream=False, on_token=None, cancellation=None):
        control = cancellation or self.create_turn_control()
        started = False
        turn_started = False
        try:
            with cancellation_scope(control):
                started = True
                self._turn_ui = {"intro": [], "steps": [], "artifacts": [], "timeline": []}
                try:
                    self.telemetry.begin_turn(user_input)
                    turn_started = True
                except Exception:
                    turn_started = False
                result = self._run_loop(user_input, stream=stream, on_token=on_token)
                if turn_started:
                    try:
                        self.telemetry.end_turn(True, "", result if isinstance(result, str) else "")
                        self._persist_telemetry_lessons()
                    except Exception:
                        pass
                return result
        except TurnCancelled:
            if turn_started:
                try:
                    self.telemetry.end_turn(False, "cancelled")
                except Exception:
                    pass
            if not started:
                raise
            # Preserve completed work and close outstanding tool protocol records.
            messages = self.conversation.get_messages()
            answered = {m.tool_call_id for m in messages if m.role == "tool"}
            for message in messages:
                for call in message.tool_calls or []:
                    if call.get("id") not in answered:
                        self.conversation.add(Message(role="tool", tool_call_id=call["id"],
                                                      name=call.get("function", {}).get("name", ""),
                                                      content='{"cancelled": true}'))
            self._turn_ui["outcome"] = "stopped"
            if getattr(self, "_active_turn_t0", 0):
                self._turn_ui["duration_ms"] = max(0, round((time.perf_counter() - self._active_turn_t0) * 1000))
            for step in self._turn_ui["steps"]:
                if step.get("state") == "running":
                    step["state"] = "stopped"
            stopped = Message(role="assistant", content="تم إيقاف المهمة.")
            self.conversation.add(stopped)
            self.session_store.log_message(self.session_id, stopped)
            self.session_store.save_presentation(self.session_id, stopped.timestamp, self._turn_ui)
            self.event_bus.emit("turn_cancelled", request_id=control.request_id)
            raise
        except Exception as exc:
            if turn_started:
                try:
                    self.telemetry.end_turn(False, f"{type(exc).__name__}: {str(exc)[:120]}")
                    self.telemetry.record_failure_reason(f"{type(exc).__name__}: {str(exc)[:120]}")
                except Exception:
                    pass
            raise
        finally:
            self.release_turn_control(control)

    def run(self, user_input: str) -> str:
        """Processes a user request through the ReAct tool-calling loop."""
        return self._run_controlled(user_input, stream=False)

    def run_stream(
        self,
        user_input: str,
        on_token: Optional[Callable[[str], None]] = None,
        cancellation: Optional[TurnControl] = None,
    ) -> str:
        """Runs the agent loop and streams final response tokens via on_token."""
        return self._run_controlled(user_input, stream=True, on_token=on_token, cancellation=cancellation)


    def run_multi_agent_pipeline(self, goal: str, roles: Optional[List[str]] = None) -> Dict[str, Any]:
        """Executes a goal through typed, budgeted and cross-verified role handoffs."""
        orch = self._make_multi_agent_orchestrator(verifier=self._verify_multi_agent_result)
        res = orch.run_pipeline(goal=goal, roles=roles)
        self.event_bus.emit(
            "multi_agent_handoff_completed",
            roles=res.get("roles_executed", []),
            ok=bool(res.get("ok")),
            verified=bool(res.get("verified")),
        )
        return res

    def run_structured(self, prompt: str, required_keys: Optional[List[str]] = None) -> Dict[str, Any]:
        """Runs the agent and parses/validates a structured JSON object with 1-retry repair."""
        keys_hint = f" (المفاتيح المطلوبة: {required_keys})" if required_keys else ""
        raw = self.run(f"{prompt}\nأجب بصيغة JSON صالحة فقط{keys_hint}.")
        for attempt in range(2):
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.strip("`").strip()
                if cleaned.lower().startswith("json"):
                    cleaned = cleaned[4:].strip()
            try:
                parsed = json.loads(cleaned)
                if isinstance(parsed, dict) and all(k in parsed for k in (required_keys or [])):
                    return parsed
            except json.JSONDecodeError:
                pass
            if attempt == 0:
                raw = self.run(f"المخرج السابق لم يكن JSON صالحاً بالمفاتيح المطلوبة {required_keys}. أعد الإخراج بصيغة JSON فقط.")
        return {"raw": raw, "error": "Failed to produce valid structured JSON"}

    def _cron_agent_config(self, job: Dict[str, Any]) -> AgentConfig:
        """Builds a per-run config so scheduled options never mutate the shared agent config."""
        overrides: Dict[str, Any] = {}
        agent_name = str(job.get("agent") or "Ethos").strip().lower()
        if agent_name == "fast":
            overrides["enable_reflection"] = False
            overrides["enable_cache"] = True
        elif agent_name == "pro":
            overrides["enable_reflection"] = True
            overrides["enable_cache"] = False
        sandbox = str(job.get("sandbox") or "auto").strip().lower()
        if sandbox == "local":
            overrides["auto_docker_sandbox"] = False
        elif sandbox in ("", "auto"):
            auto_docker = self.config.auto_docker_sandbox
            if auto_docker is None:
                auto_docker = self.config.provider != "mock"
            overrides["auto_docker_sandbox"] = auto_docker
        if not overrides:
            return self.config
        return replace(self.config, **overrides)

    def _cron_agent_policy(self, job: Dict[str, Any]) -> ToolPolicy:
        """Inherits the parent security policy and applies the per-job confirmation option."""
        return replace(
            self.policy,
            confirmation_handler=None,
            auto_approve_dangerous=False,
            require_confirmation=not bool(job.get("skip_confirmations")),
        )

    def _save_profile_state_file(self, state: Dict[str, Any]) -> None:
        pfile = self.config.profile_dir / "profile_state.json"
        pfile.parent.mkdir(parents=True, exist_ok=True)
        temporary = pfile.with_name(f".{pfile.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, pfile)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    def _bind_cron_project(self, session_id: str, project: str) -> None:
        wanted = str(project or "").strip()
        if not wanted:
            return
        pfile = self.config.profile_dir / "profile_state.json"
        try:
            state = json.loads(pfile.read_text(encoding="utf-8")) if pfile.is_file() else {}
        except Exception:
            state = {}
        if not isinstance(state, dict):
            state = {}
        projects = state.get("projects")
        if not isinstance(projects, list):
            projects = []
            state["projects"] = projects
        entry = None
        for item in projects:
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id") or "").strip()
            item_name = str(item.get("name") or "").strip()
            if item_id == wanted or (item_name and item_name.lower() == wanted.lower()):
                entry = item
                break
        if entry is None:
            return
        name = str(entry.get("name") or "").strip()
        pid = str(entry.get("id") or "").strip()
        if not name:
            return
        if pid:
            mapping = state.get("session_projects")
            if not isinstance(mapping, dict):
                mapping = {}
                state["session_projects"] = mapping
            mapping[session_id] = pid
            self._save_profile_state_file(state)
        try:
            self.session_store.update_session_meta(session_id, project_name=name)
        except Exception:
            pass

    def run_due_cron_jobs(self) -> List[Dict[str, Any]]:
        """Executes any scheduled cron jobs that are due."""
        def run_scheduled_task(prompt: str, job: Dict[str, Any]) -> Dict[str, str]:
            title = str(job.get("name") or "Scheduled task").strip() or "Scheduled task"
            run_option = str(job.get("run_option") or "same").strip().lower()
            session_id = ""
            reused = False
            if run_option != "new":
                candidate = str(job.get("last_session_id") or "").strip()
                if candidate:
                    meta = self.session_store.get_session_meta(candidate)
                    if meta.get("created_at"):
                        session_id = candidate
                        reused = True
            if not session_id:
                session_id = self.session_store.new_session(title=title)
            self._bind_cron_project(session_id, str(job.get("project") or ""))
            scheduled_agent = GeneralAIAgent(
                config=self._cron_agent_config(job),
                llm=self.llm,
                fallback_llm=self.fallback_llm,
                _is_subagent=True,
                policy=self._cron_agent_policy(job),
                session_store=self.session_store,
                initial_session_id=session_id,
            )
            if reused:
                try:
                    for row in self.session_store.get_session_messages(session_id):
                        scheduled_agent.conversation.add(Message(
                            role=str(row.get("role") or "user"),
                            content=str(row.get("content") or ""),
                            timestamp=str(row.get("timestamp") or ""),
                        ))
                except Exception:
                    pass
            try:
                output = scheduled_agent.run(prompt)
                return {"output": output, "session_id": session_id}
            except Exception as exc:
                error_message = f"Scheduled task failed: {exc}"
                self.session_store.log_message(
                    session_id,
                    Message(role="assistant", content=error_message),
                )
                return {"output": error_message, "session_id": session_id, "error": str(exc)}
            finally:
                scheduled_agent.shutdown()

        return self.cron_scheduler.run_due_jobs(run_scheduled_task)

    def reset_conversation(self) -> None:
        self.conversation.clear()
        new_sid = self.session_store.new_session(title="interactive")
        self._bind_session(new_sid)
        self._frozen_system_prompt = self._assemble_system_prompt()


    def wait_for_human_takeover(self, reason: str, url: str = "", timeout: float = 300.0) -> Dict[str, Any]:
        """Pauses execution until the user resolves a login/CAPTCHA/confirmation via /api/sessions/continue."""
        self._human_gate_event.clear()
        self._human_gate_note = ""
        self.event_bus.emit("human_takeover_requested", reason=reason, url=url)
        deadline = time.monotonic() + max(0.1, float(timeout))
        resumed = False
        while time.monotonic() < deadline:
            check_cancelled()
            if self._human_gate_event.wait(timeout=min(0.1, max(0, deadline - time.monotonic()))):
                resumed = True
                break
        self.event_bus.emit("human_takeover_resolved", resumed=resumed, note=self._human_gate_note)
        return {"resumed": resumed, "note": self._human_gate_note, "reason": reason}

    def resolve_human_takeover(self, note: str = "") -> None:
        """Signals a waiting agent turn to continue after human intervention."""
        self._human_gate_note = (note or "").strip()
        self._human_gate_event.set()

    def shutdown(self) -> None:
        self.public_previews.shutdown()
        self.process_manager.shutdown_all()
        self.browser.close()

    def list_tool_names(self) -> List[str]:
        return [t.name for t in self.tools.list_tools()]

    def _on_event_for_automation(self, evt: Any) -> None:
        ev_type = getattr(evt, "event_type", "")
        if not ev_type or ev_type.startswith("automation_") or self._in_automation:
            return
        self._in_automation = True
        try:
            self.automation_engine.trigger_event(
                ev_type,
                getattr(evt, "payload", {}),
                self._run_subagent,
            )
        finally:
            self._in_automation = False

    def fire_automation_event(self, event_type: str, payload: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Triggers matching Event-Driven Automation rules in isolated subagents."""
        self.event_bus.emit("automation_event_fired", target_event=event_type, payload=payload or {})
        self._in_automation = True
        try:
            executed = self.automation_engine.trigger_event(
                event_type,
                payload or {},
                self._run_subagent,
            )
        finally:
            self._in_automation = False
        self.event_bus.emit("automation_event_completed", target_event=event_type, count=len(executed))
        return executed
