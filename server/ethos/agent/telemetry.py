"""Session telemetry: per-step LLM/tool latency, tokens, cost, cache hits, routing, failures, turns, and lessons."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from .policy import redact_secrets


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

_MAX_STEPS = 250
_MAX_TURNS = 60
_MAX_ROUTES = 100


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


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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
    tool_errors_breakdown: Dict[str, int] = field(default_factory=dict)
    failure_reasons: Dict[str, int] = field(default_factory=dict)
    route_counts: Dict[str, int] = field(default_factory=dict)
    model_calls: Dict[str, int] = field(default_factory=dict)
    cache_hits: int = 0
    cache_misses: int = 0
    cache_by_namespace: Dict[str, int] = field(default_factory=dict)
    steps: List[Dict[str, Any]] = field(default_factory=list)
    turn_history: List[Dict[str, Any]] = field(default_factory=list)
    route_history: List[Dict[str, Any]] = field(default_factory=list)
    lessons_emitted: List[str] = field(default_factory=list)
    rating: Optional[int] = None
    persistence_path: Optional[Path] = None
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False, compare=False)
    _current_turn: Optional[Dict[str, Any]] = field(default=None, init=False, repr=False, compare=False)
    _turn_counter: int = field(default=0, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.persistence_path is None:
            return
        self.persistence_path = Path(self.persistence_path)
        try:
            saved = json.loads(self.persistence_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(saved, dict):
            return
        for key in (
            "llm_calls", "fallback_calls", "tool_calls", "tool_errors", "total_llm_ms",
            "total_turn_ms", "estimated_input_chars", "estimated_output_chars",
            "actual_input_tokens", "actual_output_tokens", "estimated_cost_usd",
            "cache_hits", "cache_misses",
        ):
            value = saved.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                setattr(self, key, max(0, value))
        for field_name in ("model_costs", "tools_breakdown", "tool_errors_breakdown", "failure_reasons", "model_calls", "cache_by_namespace"):
            value = saved.get(field_name)
            if isinstance(value, dict):
                if field_name == "model_costs":
                    setattr(self, field_name, {str(k): max(0.0, float(v)) for k, v in value.items() if isinstance(v, (int, float))})
                else:
                    setattr(self, field_name, {str(k): max(0, int(v)) for k, v in value.items() if isinstance(v, (int, float))})
        for field_name in ("route_counts",):
            value = saved.get(field_name)
            if isinstance(value, dict):
                setattr(self, field_name, {str(k): max(0, int(v)) for k, v in value.items() if isinstance(v, (int, float))})
        for field_name, cap in (("steps", _MAX_STEPS), ("turn_history", _MAX_TURNS), ("route_history", _MAX_ROUTES)):
            value = saved.get(field_name)
            if isinstance(value, list):
                setattr(self, field_name, [x for x in value if isinstance(x, dict)][-cap:])
        emitted = saved.get("lessons_emitted")
        if isinstance(emitted, list):
            self.lessons_emitted = [str(x) for x in emitted if x][-100:]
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
            "tool_errors_breakdown": self.tool_errors_breakdown,
            "failure_reasons": self.failure_reasons,
            "route_counts": self.route_counts,
            "model_calls": self.model_calls,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "cache_by_namespace": self.cache_by_namespace,
            "steps": self.steps[-_MAX_STEPS:],
            "turn_history": self.turn_history[-_MAX_TURNS:],
            "route_history": self.route_history[-_MAX_ROUTES:],
            "lessons_emitted": self.lessons_emitted[-100:],
            "rating": self.rating,
        }
        try:
            self.persistence_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.persistence_path.with_name(self.persistence_path.name + ".tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.persistence_path)
        except OSError:
            pass

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------
    def begin_turn(self, user_input: str = "") -> str:
        with self._lock:
            self._turn_counter += 1
            turn_id = f"turn_{self._turn_counter}_{uuid4().hex[:6]}"
            self._current_turn = {
                "turn_id": turn_id,
                "started_at": _iso_now(),
                "t0": time.perf_counter(),
                "user_preview": redact_secrets(str(user_input or ""))[:160],
                "llm_calls": 0,
                "tool_calls": 0,
                "tool_errors": 0,
                "cost_usd": 0.0,
                "tokens": 0,
                "cache_hits": 0,
                "steps": 0,
                "failure_reasons": [],
            }
            return turn_id

    def end_turn(self, success: bool = True, failure_reason: str = "", summary: str = "") -> Dict[str, Any]:
        with self._lock:
            cur = self._current_turn
            if cur is None:
                return {}
            duration_ms = round((time.perf_counter() - float(cur.get("t0") or time.perf_counter())) * 1000, 2)
            entry = {
                "turn_id": cur["turn_id"],
                "started_at": cur["started_at"],
                "completed_at": _iso_now(),
                "duration_ms": duration_ms,
                "user_preview": cur.get("user_preview", ""),
                "success": bool(success),
                "failure_reason": redact_secrets(str(failure_reason or ""))[:300],
                "llm_calls": int(cur.get("llm_calls", 0)),
                "tool_calls": int(cur.get("tool_calls", 0)),
                "tool_errors": int(cur.get("tool_errors", 0)),
                "cache_hits": int(cur.get("cache_hits", 0)),
                "steps": int(cur.get("steps", 0)),
                "cost_usd": round(float(cur.get("cost_usd", 0.0)), 6),
                "tokens": int(cur.get("tokens", 0)),
                "failure_reasons": [redact_secrets(str(x))[:160] for x in cur.get("failure_reasons", [])],
                "summary": redact_secrets(str(summary or ""))[:300],
            }
            self.turn_history.append(entry)
            self.turn_history = self.turn_history[-_MAX_TURNS:]
            self._current_turn = None
            self._persist_locked()
            return entry

    def record_step(
        self,
        kind: str,
        name: str = "",
        elapsed_ms: float = 0.0,
        *,
        ok: bool = True,
        error: str = "",
        cost_usd: float = 0.0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        model: str = "",
        tier: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        entry: Dict[str, Any] = {
            "timestamp": _iso_now(),
            "kind": str(kind or "step"),
            "name": str(name or ""),
            "elapsed_ms": round(max(0.0, float(elapsed_ms or 0.0)), 2),
            "ok": bool(ok),
            "error": redact_secrets(str(error or ""))[:200],
            "cost_usd": round(max(0.0, float(cost_usd or 0.0)), 6),
            "input_tokens": max(0, int(input_tokens or 0)),
            "output_tokens": max(0, int(output_tokens or 0)),
            "model": str(model or ""),
            "tier": str(tier or ""),
        }
        if metadata:
            entry["meta"] = metadata
        with self._lock:
            self.steps.append(entry)
            self.steps = self.steps[-_MAX_STEPS:]
            if self._current_turn is not None:
                self._current_turn["steps"] += 1
                self._current_turn["cost_usd"] = float(self._current_turn.get("cost_usd", 0.0)) + entry["cost_usd"]
                self._current_turn["tokens"] = int(self._current_turn.get("tokens", 0)) + entry["input_tokens"] + entry["output_tokens"]
                if kind == "llm":
                    self._current_turn["llm_calls"] += 1
                elif kind == "tool":
                    self._current_turn["tool_calls"] += 1
                    if not ok:
                        self._current_turn["tool_errors"] += 1
                if error:
                    self._current_turn.setdefault("failure_reasons", []).append(error[:160])
        return entry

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
                self.model_calls[model] = int(self.model_calls.get(model, 0)) + 1
                if self._current_turn is not None:
                    self._current_turn.setdefault("models", {})
            self._persist_locked()
        self.record_step(
            "llm", model or "llm", elapsed_ms, ok=True,
            cost_usd=cost, input_tokens=in_tok, output_tokens=out_tok, model=model,
        )

    def record_turn(self, elapsed_ms: float) -> None:
        with self._lock:
            self.total_turn_ms += max(0.0, float(elapsed_ms))
            self._persist_locked()

    def record_tool(self, name: str, is_error: bool = False, *, elapsed_ms: float = 0.0, error: str = "") -> None:
        with self._lock:
            self.tool_calls += 1
            if is_error:
                self.tool_errors += 1
                self.tool_errors_breakdown[name] = int(self.tool_errors_breakdown.get(name, 0)) + 1
                if error:
                    self.record_failure_reason_locked(error)
            self.tools_breakdown[name] = self.tools_breakdown.get(name, 0) + 1
            self._persist_locked()
        self.record_step("tool", name, elapsed_ms, ok=not is_error, error=error)

    def record_failure_reason_locked(self, reason: str) -> None:
        clean = redact_secrets(re.sub(r"\s+", " ", str(reason or "")).strip())[:160]
        if clean:
            self.failure_reasons[clean] = int(self.failure_reasons.get(clean, 0)) + 1

    def record_failure_reason(self, reason: str) -> None:
        with self._lock:
            self.record_failure_reason_locked(reason)
            if self._current_turn is not None:
                self._current_turn.setdefault("failure_reasons", []).append(str(reason or "")[:160])
            self._persist_locked()

    def record_route(self, model: str, tier: str = "", reason: str = "", intent: str = "", prompt_preview: str = "") -> None:
        entry = {
            "timestamp": _iso_now(),
            "model": str(model or ""),
            "tier": str(tier or ""),
            "reason": str(reason or ""),
            "intent": str(intent or ""),
            "prompt_preview": redact_secrets(str(prompt_preview or ""))[:120],
        }
        with self._lock:
            key = str(tier or "unknown")
            self.route_counts[key] = int(self.route_counts.get(key, 0)) + 1
            self.route_history.append(entry)
            self.route_history = self.route_history[-_MAX_ROUTES:]
            self._persist_locked()

    def record_cache(self, hit: bool, namespace: str = "tool") -> None:
        with self._lock:
            ns = str(namespace or "tool")
            if hit:
                self.cache_hits += 1
                self.cache_by_namespace[ns] = int(self.cache_by_namespace.get(ns, 0)) + 1
                if self._current_turn is not None:
                    self._current_turn["cache_hits"] = int(self._current_turn.get("cache_hits", 0)) + 1
            else:
                self.cache_misses += 1
            self._persist_locked()
        self.record_step("cache", ns, 0.0, ok=hit, error="")

    def record_rating(self, stars: int) -> None:
        if stars < 1 or stars > 5:
            raise ValueError("Rating must be between 1 and 5 stars.")
        with self._lock:
            self.rating = stars
            self._persist_locked()

    # ------------------------------------------------------------------
    # Observability reports & lessons
    # ------------------------------------------------------------------
    def failure_dashboard(self, limit: int = 10) -> Dict[str, Any]:
        lim = max(1, min(50, int(limit or 10)))
        with self._lock:
            reasons = sorted(self.failure_reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:lim]
            failing_tools = sorted(self.tool_errors_breakdown.items(), key=lambda kv: (-kv[1], kv[0]))[:lim]
            tool_steps_bad: Dict[str, Dict[str, int]] = {}
            for step in self.steps:
                if step.get("kind") == "tool" and not step.get("ok"):
                    name = str(step.get("name") or "tool")
                    err = str(step.get("error") or "unknown_error")[:120]
                    bucket = tool_steps_bad.setdefault(name, {})
                    bucket[err] = bucket.get(err, 0) + 1
            turns = list(self.turn_history)
            failed_turns = [t for t in turns if not t.get("success")]
            recent_failures = [
                {
                    "turn_id": t.get("turn_id"),
                    "failure_reason": t.get("failure_reason", ""),
                    "failure_reasons": t.get("failure_reasons", []),
                    "user_preview": t.get("user_preview", ""),
                    "cost_usd": t.get("cost_usd", 0),
                }
                for t in failed_turns[-lim:]
            ]
        total_turns = len(self.turn_history)
        succeeded = sum(1 for t in self.turn_history if t.get("success"))
        return {
            "total_failures": self.tool_errors + sum(1 for t in self.turn_history if not t.get("success")),
            "tool_errors": self.tool_errors,
            "failed_turns": len(failed_turns),
            "turn_success_rate_pct": round((succeeded / total_turns) * 100.0, 2) if total_turns else 100.0,
            "top_failure_reasons": [{"reason": r, "count": c} for r, c in reasons],
            "failing_tools": [{"tool": t, "errors": c, "total": self.tools_breakdown.get(t, c)} for t, c in failing_tools],
            "tool_failure_patterns": tool_steps_bad,
            "recent_failures": recent_failures,
        }

    def extract_lessons(self, limit: int = 5) -> List[Dict[str, Any]]:
        """Extracts deterministic memory/skill lessons from recurring failures and turn failures."""
        lessons: List[Dict[str, Any]] = []
        with self._lock:
            reasons = sorted(self.failure_reasons.items(), key=lambda kv: (-kv[1], kv[0]))
            failing_tools = sorted(self.tool_errors_breakdown.items(), key=lambda kv: (-kv[1], kv[0]))
            tool_errors: Dict[str, Dict[str, int]] = {}
            for step in self.steps:
                if step.get("kind") == "tool" and not step.get("ok"):
                    name = str(step.get("name") or "tool")
                    err = str(step.get("error") or "unknown_error")[:100]
                    tool_errors.setdefault(name, {})
                    tool_errors[name][err] = tool_errors[name].get(err, 0) + 1
        for reason, count in reasons[:limit]:
            slug = re.sub(r"[^a-zA-Z0-9\u0600-\u06FF]+", "_", reason.lower()).strip("_")[:60] or "failure"
            lessons.append({
                "key": f"lesson:reason:{slug}",
                "category": "lesson",
                "content": f"درس تشغيلي: تكرر الفشل بسبب '{reason}' ({count} مرة). تحقق من المدخلات والصلاحيات وشغّل التحقق قبل التسليم.",
                "confidence": round(min(0.9, 0.55 + 0.05 * count), 3),
                "importance": 0.75,
                "source": "auto_telemetry",
                "tags": ["lesson", "observability"],
                "count": count,
            })
        for tool_name, count in failing_tools[: max(1, limit - len(lessons))]:
            patterns = sorted((tool_errors.get(tool_name) or {}).items(), key=lambda kv: (-kv[1], kv[0]))
            top_err = patterns[0][0] if patterns else "error"
            slug_tool = re.sub(r"[^a-zA-Z0-9_]+", "_", tool_name.lower())[:40] or "tool"
            lessons.append({
                "key": f"lesson:tool:{slug_tool}",
                "category": "lesson",
                "content": (
                    f"درس أدوات: الأداة '{tool_name}' فشلت {count} مرات (أبرز خطأ: '{top_err}'). "
                    "تحقق من صحة الوسائط والمسار واختر أداة تحقق بديلة عند التكرار."
                ),
                "confidence": round(min(0.9, 0.55 + 0.05 * count), 3),
                "importance": 0.7,
                "source": "auto_telemetry",
                "tags": ["lesson", "tooling"],
                "count": count,
            })
        if not lessons:
            with self._lock:
                failed_turns = [t for t in self.turn_history if not t.get("success")]
            for t in failed_turns[-limit:]:
                reason = str(t.get("failure_reason") or "turn_failed")[:80]
                slug = re.sub(r"[^a-zA-Z0-9\u0600-\u06FF]+", "_", reason.lower()).strip("_")[:50] or "turn"
                lessons.append({
                    "key": f"lesson:turn:{slug}",
                    "category": "lesson",
                    "content": f"درس جلسة: فشلت مهمة بسبب '{reason}'. راجع الخطة والتحقق وأعد المحاولة بخطوات أصغر.",
                    "confidence": 0.6,
                    "importance": 0.65,
                    "source": "auto_telemetry",
                    "tags": ["lesson", "turn"],
                    "count": 1,
                })
        return lessons[:limit]

    def pending_lessons(self, limit: int = 5) -> List[Dict[str, Any]]:
        """Lessons not yet stored in long-term memory."""
        with self._lock:
            emitted = set(self.lessons_emitted)
        return [l for l in self.extract_lessons(limit=limit * 2) if l["key"] not in emitted][:limit]

    def mark_lessons_emitted(self, keys: List[str]) -> None:
        with self._lock:
            for key in keys:
                if key and key not in self.lessons_emitted:
                    self.lessons_emitted.append(key)
            self.lessons_emitted = self.lessons_emitted[-100:]
            self._persist_locked()

    def report(self, *, limit: int = 10) -> Dict[str, Any]:
        summary = self.summary()
        summary["failure_dashboard"] = self.failure_dashboard(limit=limit)
        summary["lessons"] = self.extract_lessons(limit=limit)
        summary["recent_steps"] = list(self.steps[-limit * 2:])
        summary["recent_turns"] = list(self.turn_history[-limit:])
        return summary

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
                "model_calls": dict(self.model_calls),
                "tools_breakdown": dict(self.tools_breakdown),
                "tool_errors_breakdown": dict(self.tool_errors_breakdown),
                "failure_reasons": dict(self.failure_reasons),
                "route_counts": dict(self.route_counts),
                "route_history": list(self.route_history[-10:]),
                "cache_hits": self.cache_hits,
                "cache_misses": self.cache_misses,
                "cache_by_namespace": dict(self.cache_by_namespace),
                "steps_recorded": len(self.steps),
                "turns_recorded": len(self.turn_history),
                "recent_steps": list(self.steps[-20:]),
                "recent_turns": list(self.turn_history[-10:]),
                "rating": self.rating,
            }
        estimated = (self.estimated_input_chars + self.estimated_output_chars) // 4
        actual_total = self.actual_input_tokens + self.actual_output_tokens
        total_tokens = actual_total if actual_total > 0 else estimated
        data["estimated_tokens"] = estimated
        data["actual_total_tokens"] = actual_total
        data["total_tokens"] = total_tokens
        data["avg_llm_ms"] = round(self.total_llm_ms / self.llm_calls, 2) if self.llm_calls else 0.0
        data["avg_cost_per_llm_call_usd"] = round(self.estimated_cost_usd / self.llm_calls, 6) if self.llm_calls else 0.0
        data["cache_hit_rate_pct"] = round(
            (self.cache_hits / float(self.cache_hits + self.cache_misses)) * 100.0, 2
        ) if (self.cache_hits + self.cache_misses) else 0.0
        return data
