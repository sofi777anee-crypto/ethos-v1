"""Task-aware & Phase-aware Model Router: selects fast vs. strong models by complexity, task type, phase and budget."""

from dataclasses import dataclass
import re
import time
from typing import Any, Dict, List, Optional


_COMPLEX_PATTERNS = re.compile(
    r"(برمج|كود|خطة|معمارية|تحليل|تصحيح|اختبار|refactor|architecture|debug|script|sql|docker|api|test|"
    r"implement|fix|bug|reason|prove|optimize|design|review)",
    flags=re.I,
)
_CODE_PATTERNS = re.compile(
    r"(```|def\s+\w+\(|class\s+\w+|function\s+\w+\(|import\s+\w+|SELECT\s+.*FROM|"
    r"برمج|كود|أصلح|خطأ|اختبار|refactor|debug|bug|implement|compile|stack trace|exception)",
    flags=re.I,
)
_SIMPLE_PATTERNS = re.compile(
    r"^(?:hi|hello|مرحبا|مرحباً|سلام|شكرا|شكراً|ok|نعم|لا|yes|no|what time|كم الساعة)\b|"
    r"(?:لخص|تلخيص|summarize|summary|classify|صنف|ترجم|translate|عنوان|title)",
    flags=re.I,
)
_RESEARCH_PATTERNS = re.compile(
    r"(ابحث|بحث|مصدر|مصادر|مرجع|مراجع|قارن|مقارنة|search|research|compare|source|sources|evidence|cite|investigate)",
    flags=re.I,
)


@dataclass
class ModelRouter:
    """Routes prompts between a fast/cheap model and a strong reasoning model."""

    fast_model: str
    strong_model: str

    def classify_task(self, prompt: str) -> Dict[str, Any]:
        text = (prompt or "").strip()
        lower = text.lower()
        length = len(text)
        code_hits = len(_CODE_PATTERNS.findall(text))
        complex_hits = len(_COMPLEX_PATTERNS.findall(text))
        research_hits = len(_RESEARCH_PATTERNS.findall(text))
        simple = bool(_SIMPLE_PATTERNS.search(text)) and length < 160 and not code_hits
        if code_hits or complex_hits >= 1:
            intent = "code" if code_hits else "reasoning"
        elif research_hits:
            intent = "research"
        elif simple:
            intent = "simple"
        elif length > 600:
            intent = "long_context"
        else:
            intent = "general"
        complexity = 0.0
        if length > 220:
            complexity += 0.25
        if length > 800:
            complexity += 0.2
        complexity += min(0.45, 0.15 * complex_hits)
        complexity += min(0.35, 0.12 * code_hits)
        if research_hits:
            complexity += min(0.25, 0.08 * research_hits)
        if simple:
            complexity = min(complexity, 0.1)
        complexity = round(max(0.0, min(1.0, complexity)), 3)
        needs_strong = bool(
            code_hits
            or complex_hits
            or complexity >= 0.35
            or (research_hits >= 2 and length > 30)
            or intent in ("code", "reasoning", "long_context")
        )
        return {
            "intent": intent,
            "complexity": complexity,
            "needs_strong": needs_strong,
            "simple": simple,
            "code_hits": code_hits,
            "complex_hits": complex_hits,
            "research_hits": research_hits,
            "length": length,
        }

    def route(
        self,
        prompt: str,
        phase: str = "execute",
        iteration: int = 0,
        context_tokens: int = 0,
        budget_remaining_usd: Optional[float] = None,
    ) -> Dict[str, Any]:
        info = self.classify_task(prompt)
        ph = (phase or "execute").lower().strip()
        reason = ""
        tier = "fast"
        if budget_remaining_usd is not None and float(budget_remaining_usd) <= 0.0:
            tier, reason = "fast", "budget_exhausted"
        elif ph in ("compress", "classify", "summarize", "translate", "title"):
            tier, reason = "fast", f"phase_{ph}"
        elif ph in ("plan", "reflect", "critic", "review"):
            tier, reason = "strong", f"phase_{ph}"
        elif ph in ("execute", "execute_tool", ""):
            if iteration >= 3:
                tier, reason = "strong", "iteration_escalation"
            elif info["needs_strong"]:
                tier, reason = "strong", f"intent_{info['intent']}"
            else:
                tier, reason = "fast", f"intent_{info['intent']}"
        else:
            tier = "strong" if info["needs_strong"] else "fast"
            reason = f"phase_{ph}_{info['intent']}"
        if tier == "strong" and int(context_tokens or 0) > 60000:
            reason += "+high_context"
        return {
            "model": self.strong_model if tier == "strong" else self.fast_model,
            "tier": tier,
            "reason": reason,
            "phase": ph,
            "iteration": int(iteration or 0),
            "intent": info["intent"],
            "complexity": info["complexity"],
            "context_tokens": int(context_tokens or 0),
        }

    def select_model(self, prompt: str) -> str:
        return str(self.route(prompt, phase="execute")["model"])

    def select_for_phase(self, prompt: str, phase: str = "execute", iteration: int = 0) -> str:
        """Selects model by execution phase: strong for planning/reflection, fast for compression."""
        return str(self.route(prompt, phase=phase, iteration=iteration)["model"])


@dataclass
class ProviderEndpoint:
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""
    cooldown_until: float = 0.0
    failures: int = 0
    successes: int = 0


class MultiProviderRouter:
    """Health-aware multi-provider fallback router with circuit-breaker cooldowns."""

    def __init__(self, endpoints: List[ProviderEndpoint], cooldown_seconds: float = 60.0) -> None:
        self.endpoints = list(endpoints)
        self.cooldown_seconds = cooldown_seconds

    def next_healthy(self) -> ProviderEndpoint | None:
        now = time.time()
        for ep in self.endpoints:
            if ep.cooldown_until <= now:
                return ep
        # If all in cooldown, return the one expiring soonest
        return min(self.endpoints, key=lambda e: e.cooldown_until) if self.endpoints else None

    def report_failure(self, provider: str, model: str) -> None:
        now = time.time()
        for ep in self.endpoints:
            if ep.provider == provider and ep.model == model:
                ep.failures += 1
                ep.cooldown_until = now + self.cooldown_seconds

    def report_success(self, provider: str, model: str) -> None:
        for ep in self.endpoints:
            if ep.provider == provider and ep.model == model:
                ep.failures = 0
                ep.successes += 1
                ep.cooldown_until = 0.0

    def stats(self) -> List[Dict[str, Any]]:
        now = time.time()
        return [
            {
                "provider": ep.provider,
                "model": ep.model,
                "failures": ep.failures,
                "successes": ep.successes,
                "healthy": ep.cooldown_until <= now,
                "cooldown_remaining_s": round(max(0.0, ep.cooldown_until - now), 2),
            }
            for ep in self.endpoints
        ]
