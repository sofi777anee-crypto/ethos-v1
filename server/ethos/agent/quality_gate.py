"""Code & Deliverable Quality Gate + Zero-Latency Output Polisher (00.41.0 v)."""

import ast
from pathlib import Path
import re
from typing import List


def inspect_python_quality(path: Path) -> List[str]:
    """Detects syntax errors, duplicate definitions, and unimplemented stub functions."""
    issues: List[str] = []
    src = path.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(src, filename=str(path))

    seen_top: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in seen_top:
                issues.append(f"Duplicate top-level function '{node.name}' at line {node.lineno}")
            seen_top.add(node.name)
            _check_stub_func(node, issues)
        elif isinstance(node, ast.ClassDef):
            base_names = {getattr(b, "id", "") for b in node.bases}
            if "Protocol" in base_names or "ABC" in base_names:
                continue
            seen_methods: set[str] = set()
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if item.name in seen_methods:
                        issues.append(f"Duplicate method '{node.name}.{item.name}' at line {item.lineno}")
                    seen_methods.add(item.name)
                    _check_stub_func(item, issues)
    return issues


def _check_stub_func(node: ast.AST, issues: List[str]) -> None:
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return
    decs = {getattr(d, "id", getattr(d, "attr", "")) for d in node.decorator_list}
    if "abstractmethod" in decs:
        return
    body = [
        st for st in node.body
        if not (isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str))
    ]
    if len(body) != 1:
        return
    only = body[0]
    if isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant) and only.value.value is Ellipsis:
        issues.append(f"Stub ellipsis '...' in '{node.name}' at line {node.lineno}")
    elif isinstance(only, ast.Raise) and isinstance(only.exc, ast.Call):
        if getattr(only.exc.func, "id", "") == "NotImplementedError":
            issues.append(f"Unimplemented NotImplementedError stub in '{node.name}' at line {node.lineno}")


def inspect_markdown_quality(path: Path) -> List[str]:
    """Checks Markdown deliverables for unclosed code fences and leftover placeholders."""
    issues: List[str] = []
    text = path.read_text(encoding="utf-8", errors="replace")
    if text.count("```") % 2 != 0:
        issues.append("Unclosed Markdown code fence (```)")
    for marker in ("[TBD]", "[Insert ", "TODO:"):
        if marker in text:
            issues.append(f"Unresolved placeholder '{marker.strip()}' found")
    return issues


_INTERNAL_TAG_RE = re.compile(
    r"<(?:turn_intent|reflection|scratchpad|internal_note)\b[^>]*>.*?</(?:turn_intent|reflection|scratchpad|internal_note)>",
    flags=re.IGNORECASE | re.DOTALL,
)


def polish_final_output(text: str) -> str:
    """Zero-latency deterministic cleanup of leaked tags and unclosed Markdown fences."""
    if not text:
        return text
    cleaned = _INTERNAL_TAG_RE.sub("", text).strip()
    if cleaned.count("```") % 2 == 1:
        cleaned = cleaned.rstrip() + "\n```"
    return cleaned
