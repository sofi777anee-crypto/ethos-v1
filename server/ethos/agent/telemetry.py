"""Session telemetry: tracks LLM latency, tokens, estimated USD cost, tool invocations, and errors."""

from dataclasses import dataclass, field
import json
from pathlib import Path
import threading
from typing import Dict, Optional, Tuple


# Approximate USD per 1M tokens: (input_per_1m, output_per_1m)
MODEL_PRICING_PER_1M: Dict[str, Tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "o3-mini": (1.10, 4.40),
    "mock": (0.0, 0.0),
}


def estimate_cost_usd(model: str, in_tokens: int, out_tokens: int) -> float:
    key = (model or "").lower().strip()
    if "mock" in key:
        return 0.0
    in_rate, out_rate = (0.50, 1.50)
    for prefix, rates in MODEL_PRICING_PER_1M.items():
        if prefix in key:
            in_rate, out_rate = rates
            break
    return (in_tokens / 1_000_000.0) * in_rate + (out_tokens / 1_000_000.0) * out_rate


@dataclass
class SessionTelemetry:
    llm_calls: int = 0
    fallback_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    total_llm_ms: float = 0.0
    total_turn_ms: float = 0.0
    estimated_input_chars: int = 0
    estimated_output_chars: int = 0
    actual_input_tokens: int = 0
    actual_output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    model_costs: Dict[str, float] = field(default_factory=dict)
    tools_breakdown: Dict[str, int] = field(default_factory=dict)
    rating: Optional[int] = None
    persistence_path: Optional[Path] = None
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.persistence_path is None:
            return
        self.persistence_path = Path(self.persistence_path)
        try:
            saved = json.loads(self.persistence_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return
        for key in (
            "llm_calls", "fallback_calls", "tool_calls", "tool_errors", "total_llm_ms",
            "total_turn_ms", "estimated_input_chars", "estimated_output_chars",
            "actual_input_tokens", "actual_output_tokens", "estimated_cost_usd",
        ):
            value = saved.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                setattr(self, key, max(0, value))
        costs = saved.get("model_costs")
        if isinstance(costs, dict):
            self.model_costs = {str(k): max(0.0, float(v)) for k, v in costs.items() if isinstance(v, (int, float))}
        breakdown = saved.get("tools_breakdown")
        if isinstance(breakdown, dict):
            self.tools_breakdown = {str(k): max(0, int(v)) for k, v in breakdown.items() if isinstance(v, (int, float))}
        rating = saved.get("rating")
        if isinstance(rating, int) and 1 <= rating <= 5:
            self.rating = rating

    def _persist_locked(self) -> None:
        if self.persistence_path is None:
            return
        data = {
            "llm_calls": self.llm_calls,
            "fallback_calls": self.fallback_calls,
            "tool_calls": self.tool_calls,
            "tool_errors": self.tool_errors,
            "total_llm_ms": self.total_llm_ms,
            "total_turn_ms": self.total_turn_ms,
            "estimated_input_chars": self.estimated_input_chars,
            "estimated_output_chars": self.estimated_output_chars,
            "actual_input_tokens": self.actual_input_tokens,
            "actual_output_tokens": self.actual_output_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "model_costs": self.model_costs,
            "tools_breakdown": self.tools_breakdown,
            "rating": self.rating,
        }
        try:
            self.persistence_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.persistence_path.with_name(self.persistence_path.name + ".tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.persistence_path)
        except OSError:
            pass

    def record_llm(
        self,
        elapsed_ms: float,
        input_chars: int,
        output_chars: int,
        used_fallback: bool = False,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        model: str = "",
    ) -> None:
        in_tok = max(0, int(input_tokens)) if input_tokens is not None else max(0, input_chars // 4)
        out_tok = max(0, int(output_tokens)) if output_tokens is not None else max(0, output_chars // 4)
        cost = estimate_cost_usd(model, in_tok, out_tok)
        with self._lock:
            self.llm_calls += 1
            if used_fallback:
                self.fallback_calls += 1
            self.total_llm_ms += elapsed_ms
            self.estimated_input_chars += input_chars
            self.estimated_output_chars += output_chars
            if input_tokens is not None:
                self.actual_input_tokens += max(0, int(input_tokens))
            if output_tokens is not None:
                self.actual_output_tokens += max(0, int(output_tokens))
            self.estimated_cost_usd += cost
            if model:
                self.model_costs[model] = round(self.model_costs.get(model, 0.0) + cost, 6)
            self._persist_locked()

    def record_turn(self, elapsed_ms: float) -> None:
        with self._lock:
            self.total_turn_ms += max(0.0, float(elapsed_ms))
            self._persist_locked()

    def record_tool(self, name: str, is_error: bool = False) -> None:
        with self._lock:
            self.tool_calls += 1
            if is_error:
                self.tool_errors += 1
            self.tools_breakdown[name] = self.tools_breakdown.get(name, 0) + 1
            self._persist_locked()

    def record_rating(self, stars: int) -> None:
        if stars < 1 or stars > 5:
            raise ValueError("Rating must be between 1 and 5 stars.")
        with self._lock:
            self.rating = stars
            self._persist_locked()

    def summary(self) -> Dict[str, object]:
        with self._lock:
            data = {
                "llm_calls": self.llm_calls,
                "fallback_calls": self.fallback_calls,
                "tool_calls": self.tool_calls,
                "tool_errors": self.tool_errors,
                "total_llm_ms": self.total_llm_ms,
                "total_turn_ms": round(self.total_turn_ms, 2),
                "estimated_input_chars": self.estimated_input_chars,
                "estimated_output_chars": self.estimated_output_chars,
                "actual_input_tokens": self.actual_input_tokens,
                "actual_output_tokens": self.actual_output_tokens,
                "estimated_cost_usd": round(self.estimated_cost_usd, 6),
                "model_costs": dict(self.model_costs),
                "tools_breakdown": dict(self.tools_breakdown),
                "rating": self.rating,
            }
        estimated = (self.estimated_input_chars + self.estimated_output_chars) // 4
        actual_total = self.actual_input_tokens + self.actual_output_tokens
        data["estimated_tokens"] = estimated
        data["actual_total_tokens"] = actual_total
        data["total_tokens"] = actual_total if actual_total > 0 else estimated
        data["avg_llm_ms"] = round(self.total_llm_ms / self.llm_calls, 2) if self.llm_calls else 0.0
        return data
