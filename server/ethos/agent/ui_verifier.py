"""Static HTML/CSS/JS Auto-Lint & Self-Healing Verifier (00.41.1 v)."""

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List


_PAIRED_TAGS = ("script", "style", "div", "table", "section", "main", "form")
_REGEX_PREV_CHARS = frozenset("=(,[!&|?:;{}\n")
_SCRIPT_TAG_RE = re.compile(r"<script(?P<attrs>\s[^>]*)?>(?P<body>.*?)</script\s*>", flags=re.IGNORECASE | re.DOTALL)
_SCRIPT_TYPE_RE = re.compile(r"""\btype\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""", flags=re.IGNORECASE)
_JS_MIME_TYPES = frozenset({
    "",
    "text/javascript",
    "application/javascript",
    "application/ecmascript",
    "text/ecmascript",
})


def _script_type(attrs: str) -> str:
    match = _SCRIPT_TYPE_RE.search(attrs or "")
    if not match:
        return ""
    return next((group.strip().lower() for group in match.groups() if group is not None), "")


def _check_js_delimiters(code: str, module: bool = False) -> List[str]:
    node_bin = shutil.which("node")
    if node_bin:
        suffix = ".mjs" if module else ".js"
        try:
            with tempfile.NamedTemporaryFile(mode="w", suffix=suffix, encoding="utf-8", delete=True) as tf:
                tf.write(code)
                tf.flush()
                cmd = [node_bin, "--check", tf.name]
                if not module:
                    # Modern Node auto-detects ESM syntax inside .js files, which
                    # hides browser errors for classic <script> tags using import/export.
                    cmd = [node_bin, "--no-experimental-detect-module", "--check", tf.name]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                if not module and proc.returncode != 0 and re.search(
                    r"bad option|unknown option", (proc.stderr or "") + (proc.stdout or ""), flags=re.IGNORECASE
                ):
                    proc = subprocess.run([node_bin, "--check", tf.name], capture_output=True, text=True, timeout=5)
            if proc.returncode == 0:
                return []
            lines = [line.strip() for line in (proc.stderr or proc.stdout or "").splitlines() if line.strip()]
            err_line = next((line for line in lines if "Error" in line), lines[0] if lines else "JS syntax error")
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


def verify_ui_content(text: str, ext: str, module: bool = False) -> List[str]:
    """Validates in-memory HTML, CSS, or JS content for structural syntax errors."""
    ext = (ext or "").lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    text = text or ""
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
        for match in _SCRIPT_TAG_RE.finditer(text):
            attrs = match.group("attrs") or ""
            if re.search(r"\bsrc\s*=", attrs, flags=re.IGNORECASE):
                continue
            script_type = _script_type(attrs)
            if script_type == "module":
                errors.extend(_check_js_delimiters(match.group("body"), module=True))
            elif script_type in _JS_MIME_TYPES:
                errors.extend(_check_js_delimiters(match.group("body")))
        for match in re.finditer(r"<style[^>]*>(.*?)</style>", text, flags=re.IGNORECASE | re.DOTALL):
            errors.extend(_check_css_braces(match.group(1)))
    elif ext in (".js", ".mjs"):
        errors.extend(_check_js_delimiters(text, module=module or ext == ".mjs"))
    elif ext == ".css":
        errors.extend(_check_css_braces(text))
    return errors


def verify_ui_file(path: Path) -> Dict[str, Any]:
    """Validates HTML, CSS, or JS files for structural syntax errors before delivery."""
    p = Path(path)
    if not p.is_file():
        return {"ok": True, "errors": []}
    ext = p.suffix.lower()
    text = p.read_text(encoding="utf-8", errors="replace")
    errors = verify_ui_content(text, ext)
    return {"ok": len(errors) == 0, "errors": errors, "path": str(p)}
