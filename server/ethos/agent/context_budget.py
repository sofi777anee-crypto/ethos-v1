"""Token-Aware Context Budgeting & Smart Context Compression.

When the conversation exceeds its token budget the manager does not cut turns
blindly: it first prunes verbose tool outputs, then condenses older turns into a
structured digest that preserves file paths, decisions, plans, errors, URLs,
commands and numeric facts while keeping the most recent messages intact.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple


_FILE_PATH_RE = re.compile(
    r"(?<![\w/])(?:[A-Za-z]:\\|\.{0,2}/)?(?:[\w.@+-]+/)+[\w.@+-]+\.[A-Za-z0-9]{1,8}\b|"
    r"\b[\w.-]+\.(?:py|js|mjs|ts|tsx|jsx|html|css|json|md|txt|yml|yaml|toml|sql|sh|java|kt|go|rs|csv|xlsx|pdf|svg|png|jpg)\b"
)
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
_DECISION_RE = re.compile(
    r"(?:قررنا|القرار|سنستخدم|اخترنا|اعتمدنا|الخطة|الهدف|المطلوب|يجب|decided|decision|"
    r"plan|goal|requirement|we will use|chosen|constraint|must\b|should\b)",
    re.IGNORECASE,
)
_ERROR_RE = re.compile(
    r"(?:خطأ|فشل|استثناء|تعذر|Traceback|Error|Exception|FAILED|failed|denied|blocked|timeout|مرفوض)",
    re.IGNORECASE,
)
_COMMAND_RE = re.compile(r"(?:^|\s)(?:python3?|pip|npm|npx|pytest|git|bash|sh|curl|node|gradle|docker)\s+[^\n]+")


def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator (~3.5 chars per token across English & Arabic)."""
    if not text:
        return 0
    return max(1, int(len(text) / 3.5))


def _extract_key_lines(text: str, limit: int = 12) -> List[str]:
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    scored: List[Tuple[int, int, str]] = []
    for idx, line in enumerate(lines):
        score = 0
        if _FILE_PATH_RE.search(line):
            score += 4
        if _DECISION_RE.search(line):
            score += 3
        if _ERROR_RE.search(line):
            score += 3
        if _URL_RE.search(line):
            score += 2
        if _COMMAND_RE.search(line):
            score += 2
        if re.search(r"\d", line):
            score += 1
        if line.startswith(("#", "-", "*", "def ", "class ")):
            score += 1
        if score > 0:
            scored.append((score, idx, line))
    scored.sort(key=lambda item: (-item[0], item[1]))
    picked = sorted(scored[:limit], key=lambda item: item[1])
    return [line[:180] for _, _, line in picked]


extract_key_lines = _extract_key_lines


def is_important_line(line: str) -> bool:
    """True when a line carries durable context: paths, decisions, errors, URLs or commands."""
    text = str(line or "")
    return bool(
        _FILE_PATH_RE.search(text) or _URL_RE.search(text) or _DECISION_RE.search(text)
        or _ERROR_RE.search(text) or _COMMAND_RE.search(text)
    )


def prune_tool_output(tool_name: str, raw_output: str, max_chars: int = 4500) -> str:
    """Prunes oversized tool outputs while preserving JSON validity and high-value lines."""
    txt = raw_output or ""
    if len(txt) <= max_chars:
        return txt

    # Try structured JSON pruning first so downstream json.loads never breaks.
    try:
        parsed = json.loads(txt)
        if isinstance(parsed, dict):
            pruned_dict: Dict[str, Any] = {}
            per_field_cap = max(260, max_chars // max(1, len(parsed)))
            priority_keys = ("error", "message", "errors", "ok", "passed", "returncode", "summary", "files", "path")
            for k, v in parsed.items():
                if k == "__vision_image__":
                    pruned_dict[k] = v
                elif k in priority_keys:
                    pruned_dict[k] = v if len(json.dumps(v, ensure_ascii=False)) <= per_field_cap * 2 else v[:20] if isinstance(v, list) else str(v)[: per_field_cap * 2]
                elif isinstance(v, str) and len(v) > per_field_cap:
                    head = int(per_field_cap * 0.65)
                    tail = int(per_field_cap * 0.2)
                    omitted = len(v) - (head + tail)
                    key_lines = _extract_key_lines(v, limit=4)
                    extra = ("\n[key lines]\n" + "\n".join(key_lines)) if key_lines else ""
                    pruned_dict[k] = f"{v[:head]}\n...[pruned {omitted} chars]...{extra}\n{v[-tail:]}"
                elif isinstance(v, list) and len(v) > 25:
                    pruned_dict[k] = v[:20] + [{"_pruned_items": len(v) - 20}]
                else:
                    pruned_dict[k] = v
            candidate = json.dumps(pruned_dict, ensure_ascii=False)
            if len(candidate) <= max_chars + 500:
                return candidate
    except Exception:
        pass

    key_lines = _extract_key_lines(txt, limit=10)
    key_block = ("\n[key lines]\n" + "\n".join(key_lines)) if key_lines else ""
    head_len = int(max_chars * 0.5)
    tail_len = int(max_chars * 0.22)
    omitted = max(0, len(txt) - (head_len + tail_len))
    candidate = (
        f"{txt[:head_len]}{key_block}\n\n"
        f"[... pruned {omitted} chars from {tool_name} output to fit context budget ...]\n\n"
        f"{txt[-tail_len:]}"
    )
    if len(candidate) > max_chars + 900:
        return candidate[: max_chars + 900]
    return candidate


def _importance(text: str, role: str) -> int:
    score = 0
    if role == "user":
        score += 1
    if role == "tool":
        score += 1
    if _FILE_PATH_RE.search(text):
        score += 3
    if _DECISION_RE.search(text):
        score += 3
    if _ERROR_RE.search(text):
        score += 2
    if _URL_RE.search(text):
        score += 2
    if _COMMAND_RE.search(text):
        score += 2
    if "tool_calls" in text or "apply_patch" in text or "write_workspace_file" in text:
        score += 2
    return score


class ContextBudgetManager:
    """Enforces a token budget across system prompt and conversation history with smart preservation."""

    def __init__(self, max_context_tokens: int = 24000) -> None:
        self.max_context_tokens = max(2000, int(max_context_tokens))

    @staticmethod
    def _message_tokens(message: Any) -> int:
        return estimate_tokens(getattr(message, "content", "") or "") + 8

    def enforce_budget(
        self,
        system_prompt: str,
        messages: List[Any],
        *,
        keep_recent: int = 4,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        from .memory import Message  # lazy import avoids import cycles

        budget = max(500, int(max_tokens or self.max_context_tokens))
        sys_tokens = estimate_tokens(system_prompt)
        kept: List[Any] = list(messages)
        msg_tokens = [self._message_tokens(m) for m in kept]
        total = sys_tokens + sum(msg_tokens)
        original_total = total
        trimmed_count = 0
        compressed_count = 0
        pruned_tool_outputs = 0
        preserved_items: List[str] = []

        def _replace(idx: int, content: str) -> None:
            nonlocal total
            old = kept[idx]
            if isinstance(old, Message):
                new_msg = Message(
                    role=old.role,
                    content=content,
                    tool_calls=old.tool_calls,
                    tool_call_id=old.tool_call_id,
                    name=old.name,
                )
            else:
                try:
                    new_msg = type(old)(
                        role=getattr(old, "role", "user"),
                        content=content,
                        tool_calls=getattr(old, "tool_calls", None),
                        tool_call_id=getattr(old, "tool_call_id", None),
                        name=getattr(old, "name", None),
                    )
                except Exception:
                    new_msg = Message(role=getattr(old, "role", "user"), content=content)
            kept[idx] = new_msg
            new_tok = self._message_tokens(new_msg)
            total += new_tok - msg_tokens[idx]
            msg_tokens[idx] = new_tok

        # 1) Prune verbose tool outputs before dropping any message.
        if total > budget:
            tool_cap = max(700, min(1800, int((budget - sys_tokens) * 0.22 * 3.5)))
            for idx, msg in enumerate(kept):
                if total <= budget:
                    break
                if getattr(msg, "role", "") != "tool":
                    continue
                content = getattr(msg, "content", "") or ""
                if len(content) > tool_cap:
                    pruned = prune_tool_output(getattr(msg, "name", "tool") or "tool", content, max_chars=tool_cap)
                    if pruned != content:
                        _replace(idx, pruned)
                        pruned_tool_outputs += 1

        # 2) Condense older turns into a structured digest, keeping the newest messages intact.
        recent_n = max(1, min(int(keep_recent or 4), len(kept)))
        digest_text = ""
        digest_idx: Optional[int] = None
        preserved_items: List[str] = []
        if total > budget and len(kept) > recent_n:
            older_indices = list(range(0, len(kept) - recent_n))
            ranked = sorted(
                older_indices,
                key=lambda i: (_importance(getattr(kept[i], "content", "") or "", getattr(kept[i], "role", "")), i),
            )
            removed_indices: List[int] = []
            preserved_lines: List[str] = []
            seen_lines: set[str] = set()

            def _capture(idx: int) -> None:
                msg = kept[idx]
                content = getattr(msg, "content", "") or ""
                role = getattr(msg, "role", "") or "msg"
                for line in _extract_key_lines(content, limit=6):
                    clean = " ".join(line.split())
                    if not clean or clean in seen_lines or not is_important_line(clean):
                        continue
                    seen_lines.add(clean)
                    preserved_lines.append(f"- ({role}) {clean[:150]}")

            for idx in ranked:
                if total <= budget:
                    break
                _capture(idx)
                total -= msg_tokens[idx]
                removed_indices.append(idx)
                trimmed_count += 1
                compressed_count += 1
            if removed_indices:
                for idx in sorted(removed_indices, reverse=True):
                    kept.pop(idx)
                    msg_tokens.pop(idx)

                digest_budget_chars = max(200, min(1800, int(budget * 0.12 * 3.5)))

                def _build_digest() -> Tuple[str, int, List[str]]:
                    selected: List[str] = []
                    used = 0
                    for line in preserved_lines:
                        if used + len(line) + 1 > digest_budget_chars:
                            continue
                        selected.append(line)
                        used += len(line) + 1
                    if not selected:
                        return "", 0, []
                    text = "<context_digest>\n" + "\n".join(selected) + "\n</context_digest>"
                    return text, estimate_tokens(text) + 8, [ln[2:] for ln in selected]

                digest_text, digest_tokens, preserved_items = _build_digest()
                # Reserve space for the digest by condensing more low-importance older messages.
                while digest_text and total + digest_tokens > budget and len(kept) > recent_n:
                    older_now = list(range(0, len(kept) - recent_n))
                    drop_idx = min(
                        older_now,
                        key=lambda i: (_importance(getattr(kept[i], "content", "") or "", getattr(kept[i], "role", "") or ""), i),
                    )
                    _capture(drop_idx)
                    total -= msg_tokens[drop_idx]
                    kept.pop(drop_idx)
                    msg_tokens.pop(drop_idx)
                    trimmed_count += 1
                    compressed_count += 1
                    digest_text, digest_tokens, preserved_items = _build_digest()
                while digest_text and total + digest_tokens > budget and preserved_items:
                    preserved_items.pop()
                    digest_text = (
                        "<context_digest>\n" + "\n".join("- " + x for x in preserved_items) + "\n</context_digest>"
                        if preserved_items else ""
                    )
                    digest_tokens = estimate_tokens(digest_text) + 8 if digest_text else 0
                if digest_text:
                    digest_msg = Message(role="user", content=digest_text)
                    insert_at = max(0, len(kept) - recent_n)
                    kept.insert(insert_at, digest_msg)
                    msg_tokens.insert(insert_at, digest_tokens)
                    total += digest_tokens
                    digest_idx = insert_at
                else:
                    preserved_items = []

        # 3) Final safety pass: trim oldest remaining messages (never dropping the very last one).
        while total > budget and len(kept) > 1:
            # Keep recent_n tail if possible; otherwise drop oldest.
            removed = kept.pop(0)
            total -= msg_tokens.pop(0)
            trimmed_count += 1
            compressed_count += 1

        # If the final message alone is still too large, preserve head/tail/key lines.
        if total > budget and kept:
            last = kept[-1]
            content = getattr(last, "content", "") or ""
            overflow_chars = int((total - budget) * 3.5) + 200
            target_len = max(200, len(content) - overflow_chars)
            if len(content) > target_len:
                key_lines = _extract_key_lines(content, limit=6)
                head = content[: max(100, int(target_len * 0.6))]
                tail = content[-max(50, int(target_len * 0.25)):]
                new_content = head + ("\n[key lines]\n" + "\n".join(key_lines) if key_lines else "") + "\n...\n" + tail
                _replace(len(kept) - 1, new_content)

        saved = max(0, original_total - total)
        return {
            "messages": kept,
            "trimmed_count": trimmed_count,
            "compressed_count": compressed_count,
            "pruned_tool_outputs": pruned_tool_outputs,
            "saved_tokens": saved,
            "used_tokens": total,
            "max_tokens": budget,
            "utilization_pct": round(min(100.0, (total / float(budget)) * 100.0), 2),
            "digest": digest_text,
            "preserved_items": preserved_items,
        }
