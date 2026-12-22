"""Task-aware & Phase-aware Model Router: selects fast vs. strong models by complexity & phase."""

from dataclasses import dataclass
import re


_COMPLEX_PATTERNS = re.compile(
    r"(برمج|كود|خطة|معمارية|تحليل|تصحيح|اختبار|refactor|architecture|debug|script|sql|docker|api|test)",
    flags=re.I,
)


@dataclass
class ModelRouter:
    """Routes prompts between a fast/cheap model and a strong reasoning model."""

    fast_model: str
    strong_model: str

    def select_model(self, prompt: str) -> str:
        text = prompt.strip()
        if len(text) > 220 or _COMPLEX_PATTERNS.search(text):
            return self.strong_model
        return self.fast_model

    def select_for_phase(self, prompt: str, phase: str = "execute", iteration: int = 0) -> str:
        """Selects model by execution phase: strong for planning/reflection, fast for compression."""
        ph = (phase or "execute").lower().strip()
        if ph in ("reflect", "plan", "critic"):
            return self.strong_model
        if ph == "compress":
            return self.fast_model
        if iteration >= 3:
            return self.strong_model
        return self.select_model(prompt)


from dataclasses import field
import time
from typing import Dict, List


@dataclass
class ProviderEndpoint:
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""
    cooldown_until: float = 0.0
    failures: int = 0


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
                ep.cooldown_until = 0.0
