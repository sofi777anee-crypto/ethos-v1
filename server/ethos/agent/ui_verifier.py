"""Static HTML/CSS/JS Auto-Lint & Self-Healing Verifier (00.41.1 v)."""

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List


_PAIRED_TAGS = ("script", "style", "div", "table", "section", "main", "form")
_REGEX_PREV_CHARS = frozenset("=(,[!&|?:;{}\n")


def _check_js_delimiters(code: str) -> List[str]:
    node_bin = shutil.which("node")
    if node_bin:
        try:
            with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=True) as tf:
                tf.write(code)
                tf.flush()
                proc = subprocess.run([node_bin, "--check", tf.name], capture_output=True, text=True, timeout=5)
            if proc.returncode == 0:
                return []
            err_line = (proc.stderr or proc.stdout or "JS syntax error").strip().splitlines()[0]
            return [f"JS SyntaxError: {err_line[:180]}"]
        except Exception:
            pass

    errors: List[str] = []
    stack: List[str] = []
    pairs = {"(": ")", "{": "}", "[": "]"}
    closing = {v: k for k, v in pairs.items()}
    i = 0
    n = len(code)
    in_str: str = ""
    in_line_comment = False
    in_block_comment = False
    in_regex = False
    in_regex_class = False
    last_sig = "\n"
    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                last_sig = "\n"
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if in_regex:
            if ch == "\\":
                i += 2
                continue
            if ch == "[" and not in_regex_class:
                in_regex_class = True
            elif ch == "]" and in_regex_class:
                in_regex_class = False
            elif ch == "/" and not in_regex_class:
                in_regex = False
                last_sig = ")"
            elif ch == "\n":
                in_regex = False
                in_regex_class = False
            i += 1
            continue
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = ""
                last_sig = "'"
            i += 1
            continue
        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch == "/" and last_sig in _REGEX_PREV_CHARS:
            in_regex = True
            in_regex_class = False
            i += 1
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
            i += 1
            continue
        if ch in pairs:
            stack.append(ch)
        elif ch in closing:
            if not stack or stack[-1] != closing[ch]:
                errors.append(f"Unmatched JS delimiter '{ch}'")
                return errors
            stack.pop()
        if not ch.isspace():
            last_sig = ch
        elif ch == "\n":
            last_sig = "\n"
        i += 1
    if in_str:
        errors.append(f"Unterminated JS string literal ({in_str})")
    if stack:
        errors.append(f"Unclosed JS delimiter(s): {''.join(stack[-3:])}")
    return errors


def _check_css_braces(css: str) -> List[str]:
    cleaned = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    depth = 0
    for ch in cleaned:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return ["Unmatched '}' in CSS"]
    if depth != 0:
        return [f"Unclosed CSS '{{' ({depth} unclosed)"]
    return []


def verify_ui_file(path: Path) -> Dict[str, Any]:
    """Validates HTML, CSS, or JS files for structural syntax errors before delivery."""
    p = Path(path)
    if not p.is_file():
        return {"ok": True, "errors": []}
    ext = p.suffix.lower()
    text = p.read_text(encoding="utf-8", errors="replace")
    errors: List[str] = []

    if ext in (".html", ".htm"):
        low = text.lower()
        if "<html" in low and "<!doctype" not in low:
            errors.append("Missing <!doctype html> declaration")
        if "<html" in low and "charset" not in low:
            errors.append("Missing <meta charset> in HTML document")
        for tag in _PAIRED_TAGS:
            opens = len(re.findall(rf"<{tag}(?:\s|>)", low))
            closes = len(re.findall(rf"</{tag}\s*>", low))
            if opens != closes:
                errors.append(f"Mismatched <{tag}> tags (open={opens}, close={closes})")
        for m in re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", text, flags=re.IGNORECASE | re.DOTALL):
            errors.extend(_check_js_delimiters(m.group(1)))
        for m in re.finditer(r"<style[^>]*>(.*?)</style>", text, flags=re.IGNORECASE | re.DOTALL):
            errors.extend(_check_css_braces(m.group(1)))
    elif ext == ".js":
        errors.extend(_check_js_delimiters(text))
    elif ext == ".css":
        errors.extend(_check_css_braces(text))

    return {"ok": len(errors) == 0, "errors": errors, "path": str(p)}
