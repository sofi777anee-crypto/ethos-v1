"""Token-Aware Context Budgeting & Smart Tool Output Pruning (00.35.0 v)."""

import json
from typing import Any, Dict, List


def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator (~3.5 chars per token across English & Arabic)."""
    if not text:
        return 0
    return max(1, int(len(text) / 3.5))


def prune_tool_output(tool_name: str, raw_output: str, max_chars: int = 4500) -> str:
    """Prunes oversized tool outputs while preserving JSON validity and head/tail context."""
    txt = raw_output or ""
    if len(txt) <= max_chars:
        return txt

    # Try structured JSON pruning first so downstream json.loads never breaks
    try:
        parsed = json.loads(txt)
        if isinstance(parsed, dict):
            pruned_dict: Dict[str, Any] = {}
            per_field_cap = max(300, max_chars // max(1, len(parsed)))
            for k, v in parsed.items():
                if k == "__vision_image__":
                    pruned_dict[k] = v
                elif isinstance(v, str) and len(v) > per_field_cap:
                    head = int(per_field_cap * 0.7)
                    tail = int(per_field_cap * 0.2)
                    omitted = len(v) - (head + tail)
                    pruned_dict[k] = f"{v[:head]}\n...[pruned {omitted} chars]...\n{v[-tail:]}"
                elif isinstance(v, list) and len(v) > 25:
                    pruned_dict[k] = v[:20] + [{"_pruned_items": len(v) - 20}]
                else:
                    pruned_dict[k] = v
            candidate = json.dumps(pruned_dict, ensure_ascii=False)
            if len(candidate) <= max_chars + 400:
                return candidate
    except Exception:
        pass

    head_len = int(max_chars * 0.65)
    tail_len = int(max_chars * 0.25)
    omitted = len(txt) - (head_len + tail_len)
    return f"{txt[:head_len]}\n\n[... pruned {omitted} chars from {tool_name} output to fit context budget ...]\n\n{txt[-tail_len:]}"


class ContextBudgetManager:
    """Enforces a token budget across system prompt and conversation history."""

    def __init__(self, max_context_tokens: int = 24000) -> None:
        self.max_context_tokens = max(2000, int(max_context_tokens))

    def enforce_budget(self, system_prompt: str, messages: List[Any]) -> Dict[str, Any]:
        sys_tokens = estimate_tokens(system_prompt)
        msg_tokens = [estimate_tokens(getattr(m, "content", "") or "") + 8 for m in messages]
        total = sys_tokens + sum(msg_tokens)
        trimmed_count = 0

        # Keep at least the latest 4 messages intact; trim oldest non-essential turns if over budget
        kept = list(messages)
        while total > self.max_context_tokens and len(kept) > 4:
            removed = kept.pop(0)
            total -= (estimate_tokens(getattr(removed, "content", "") or "") + 8)
            trimmed_count += 1

        return {
            "messages": kept,
            "trimmed_count": trimmed_count,
            "used_tokens": total,
            "max_tokens": self.max_context_tokens,
            "utilization_pct": round(min(100.0, (total / float(self.max_context_tokens)) * 100.0), 2),
        }
