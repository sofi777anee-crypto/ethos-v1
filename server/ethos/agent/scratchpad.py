"""Hermes/Manus-style Output Spill Manager: prevents context overflow on huge tool outputs."""

import json
from pathlib import Path
from typing import Dict


class SpillManager:
    """Spills oversized tool outputs to disk and returns compact previews + read_spill access."""

    def __init__(self, spills_dir: Path, max_inline_chars: int = 12000) -> None:
        self.spills_dir = spills_dir.resolve()
        self.spills_dir.mkdir(parents=True, exist_ok=True)
        self.max_inline_chars = max_inline_chars
        self._counter = 0

    def maybe_spill(self, tool_name: str, output: str) -> str:
        if len(output) <= self.max_inline_chars:
            return output
        self._counter += 1
        spill_id = f"{tool_name}_{self._counter}.txt"
        spill_path = self.spills_dir / spill_id
        spill_path.write_text(output, encoding="utf-8")
        preview = output[:1200]
        return json.dumps(
            {
                "spilled": True,
                "spill_id": spill_id,
                "total_chars": len(output),
                "preview": preview,
                "hint": f"Output exceeded {self.max_inline_chars} chars. Use read_spill('{spill_id}', offset=1200, limit=3000) for more.",
            },
            ensure_ascii=False,
        )

    def read_spill(self, spill_id: str, offset: int = 0, limit: int = 3000) -> Dict[str, object]:
        safe_name = Path(spill_id).name
        target = (self.spills_dir / safe_name).resolve()
        if not target.is_relative_to(self.spills_dir) or not target.is_file():
            return {"error": f"Spill file not found: {spill_id}"}
        content = target.read_text(encoding="utf-8")
        start = max(0, offset)
        end = start + max(1, min(limit, 8000))
        return {
            "spill_id": safe_name,
            "offset": start,
            "total_chars": len(content),
            "chunk": content[start:end],
        }


def compress_text_extractive(text: str, max_chars: int = 3500) -> str:
    """Fast deterministic extractive compressor: keeps headings, errors, URLs, numbers, and code lines."""
    if len(text) <= max_chars:
        return text
    lines = text.splitlines()
    priority: list[tuple[int, int, str]] = []
    for idx, line in enumerate(lines):
        s = line.strip()
        if not s:
            continue
        score = 1
        if s.startswith(("#", "-", "*", "def ", "class ", "Error", "Traceback")):
            score += 4
        if any(k in s.lower() for k in ("error", "exception", "fail", "http://", "https://", "passed", "failed")):
            score += 3
        if any(ch.isdigit() for ch in s):
            score += 1
        priority.append((score, idx, line))
    priority.sort(key=lambda x: (-x[0], x[1]))
    chosen_indices = set()
    total = 0
    for _, idx, line in priority:
        if total + len(line) + 1 > max_chars and chosen_indices:
            continue
        chosen_indices.add(idx)
        total += len(line) + 1
    result_lines = [lines[i] for i in sorted(chosen_indices)]
    return "\n".join(result_lines)[:max_chars]
