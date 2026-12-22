"""Core Execution Policy: tool allow/deny lists, call budgets, and secret redaction."""

from dataclasses import dataclass, field
import re
from typing import Optional, Set


_SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._-]{16,}"),
]


def redact_secrets(text: str) -> str:
    """Masks accidental API keys or bearer tokens in outputs and traces."""
    masked = text
    for pat in _SECRET_PATTERNS:
        if pat.groups >= 1:
            masked = pat.sub(r"\1[REDACTED]", masked)
        else:
            masked = pat.sub("[REDACTED]", masked)
    return masked


@dataclass
class ToolPolicy:
    """Enforces tool access control and per-turn execution budgets."""

    allowed_tools: Optional[Set[str]] = None
    denied_tools: Set[str] = field(default_factory=set)
    max_calls_per_turn: Optional[int] = None  # None = unlimited tool calls per turn
    redact_output_secrets: bool = True

    def is_allowed(self, tool_name: str) -> tuple[bool, str]:
        if tool_name in self.denied_tools:
            return False, f"Tool '{tool_name}' is denied by active policy."
        if self.allowed_tools is not None and tool_name not in self.allowed_tools:
            return False, f"Tool '{tool_name}' is not in the allowed_tools policy."
        return True, ""
