"""Unified delivery verification gate for all agent outputs.

This module is the single mandatory quality gate for anything the agent creates
or delivers: websites, source code, structured data, office/PDF documents,
images, archives and plain text. It composes the existing static analysers
(``ui_verifier``, ``quality_gate`` and ``site_verifier``) behind one result
contract:

    {"ok": bool, "passed": bool, "kind": str, "path": str,
     "checks": [...], "errors": [...], "warnings": [...]}

Critical errors (``severity == "error"``) must block delivery; warnings never
block but are surfaced to the agent and the user.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from html.parser import HTMLParser
import io
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import subprocess
import tempfile
import wave
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .quality_gate import inspect_markdown_quality, inspect_python_quality
from .security import validate_verification_command
from .ui_verifier import verify_ui_content


_MAX_DIR_FILES = 250
_MAX_DATA_ROWS = 50_000
_MAX_CSV_BYTES = 8_000_000


class GateResult:
    """Small builder around the unified verification result contract."""

    def __init__(self, path: str, kind: str = "unknown") -> None:
        self.path = path
        self.kind = kind
        self.checks: List[Dict[str, Any]] = []
        self._keys: set[Tuple[str, str, str]] = set()

    def add(
        self,
        name: str,
        ok: bool,
        code: str,
        message: str,
        *,
        severity: Optional[str] = None,
        details: Any = None,
        path: Optional[str] = None,
    ) -> None:
        if severity is None:
            severity = "info" if ok else "error"
        key = (name, code, message, path or self.path)
        if key in self._keys:
            return
        self._keys.add(key)
        item: Dict[str, Any] = {
            "name": name,
            "ok": bool(ok),
            "code": code,
            "severity": severity,
            "message": message,
            "path": self.path if path is None else path,
        }
        if details is not None:
            item["details"] = details
        self.checks.append(item)

    def error(self, name: str, code: str, message: str, details: Any = None, path: Optional[str] = None) -> None:
        self.add(name, False, code, message, severity="error", details=details, path=path)

    def warning(self, name: str, code: str, message: str, details: Any = None, path: Optional[str] = None) -> None:
        self.add(name, False, code, message, severity="warning", details=details, path=path)

    def info(self, name: str, code: str, message: str, details: Any = None, path: Optional[str] = None) -> None:
        self.add(name, True, code, message, severity="info", details=details, path=path)

    def merge(self, other: Dict[str, Any], prefix: str = "") -> None:
        side_path = str(other.get("path") or self.path)
        for check in other.get("checks", []):
            name = f"{prefix}{check.get('name', 'check')}"
            self.add(
                name,
                bool(check.get("ok")),
                str(check.get("code") or "check"),
                str(check.get("message") or ""),
                severity=str(check.get("severity") or ("info" if check.get("ok") else "error")),
                details=check.get("details"),
                path=str(check.get("path") or side_path),
            )

    def build(self) -> Dict[str, Any]:
        errors = [
            {
                "code": c["code"],
                "path": c.get("path") or self.path,
                "message": c["message"],
                "name": c["name"],
                **({"details": c["details"]} if "details" in c else {}),
            }
            for c in self.checks
            if c["severity"] == "error"
        ]
        warnings = [
            {
                "code": c["code"],
                "path": c.get("path") or self.path,
                "message": c["message"],
                "name": c["name"],
                **({"details": c["details"]} if "details" in c else {}),
            }
            for c in self.checks
            if c["severity"] == "warning"
        ]
        ok = len(errors) == 0
        return {
            "ok": ok,
            "passed": ok,
            "kind": self.kind,
            "path": self.path,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "checks": list(self.checks),
            "errors": errors,
            "warnings": warnings,
            "summary": {
                "checks": len(self.checks),
                "errors": len(errors),
                "warnings": len(warnings),
            },
        }


def _inside(base: Path, candidate: Path) -> bool:
    try:
        return candidate.resolve().is_relative_to(base.resolve())
    except (OSError, ValueError):
        return False


def _decode_text(path: Path, max_bytes: int = 2_000_000) -> str:
    with path.open("rb") as fh:
        raw = fh.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raw = raw[:max_bytes]
    return raw.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# HTML / website / CSS / JS static checks
# ---------------------------------------------------------------------------

class _StaticRefCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.refs: List[Tuple[str, str]] = []
        self.ids: set[str] = set()
        self.title_parts: List[str] = []
        self.text_parts: List[str] = []
        self.inline_styles: List[str] = []
        self.style_blocks: List[str] = []
        self.scripts_inline: List[Tuple[bool, str]] = []
        self.scripts_src: List[Tuple[str, bool]] = []
        self.images_missing_alt = 0
        self.has_viewport = False
        self.lang = ""
        self._in_title = False
        self._script_buf: Optional[List[str]] = None
        self._script_module = False
        self._script_is_js = True
        self._style_buf: Optional[List[str]] = None

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = (tag or "").lower()
        amap: Dict[str, str] = {}
        for key, value in attrs:
            if key:
                amap.setdefault(key.lower(), value if value is not None else "")
        if amap.get("id", "").strip():
            self.ids.add(amap["id"].strip())
        if amap.get("style", "").strip():
            self.inline_styles.append(amap["style"])
        if tag == "html":
            self.lang = amap.get("lang", "").strip()
        elif tag == "meta":
            if amap.get("name", "").strip().lower() == "viewport" and amap.get("content", "").strip():
                self.has_viewport = True
        elif tag == "title":
            self._in_title = True
        elif tag in ("a", "area"):
            if amap.get("href"):
                self.refs.append(("page", amap["href"]))
        elif tag == "link":
            href = amap.get("href", "")
            if href:
                rel = amap.get("rel", "").lower().split()
                self.refs.append(("style" if "stylesheet" in rel else "asset", href))
        elif tag == "script":
            src = amap.get("src", "").strip()
            stype = amap.get("type", "").strip().lower()
            is_module = stype == "module"
            is_js = is_module or stype in ("", "text/javascript", "application/javascript", "application/ecmascript", "text/ecmascript")
            if src:
                if is_js:
                    self.refs.append(("script", src))
                    self.scripts_src.append((src, is_module))
            else:
                self._script_buf = []
                self._script_module = is_module
                self._script_is_js = is_js
        elif tag == "style":
            self._style_buf = []
        elif tag == "img":
            if amap.get("src"):
                self.refs.append(("asset", amap["src"]))
            for part in (amap.get("srcset") or "").split(","):
                candidate = part.strip().split()
                if candidate and candidate[0]:
                    self.refs.append(("asset", candidate[0]))
            if "alt" not in amap:
                self.images_missing_alt += 1
        elif tag == "source":
            if amap.get("src"):
                self.refs.append(("asset", amap["src"]))
            for part in (amap.get("srcset") or "").split(","):
                candidate = part.strip().split()
                if candidate and candidate[0]:
                    self.refs.append(("asset", candidate[0]))
        elif tag in ("video", "audio", "track", "embed"):
            for name in ("src", "poster"):
                if amap.get(name):
                    self.refs.append(("asset", amap[name]))
        elif tag == "object":
            if amap.get("data"):
                self.refs.append(("asset", amap["data"]))
        elif tag == "input":
            if amap.get("type", "").lower() == "image" and amap.get("src"):
                self.refs.append(("asset", amap["src"]))
        elif tag == "form":
            action = amap.get("action", "").strip()
            if action:
                self.refs.append(("form", action))

    def handle_endtag(self, tag: str) -> None:
        tag = (tag or "").lower()
        if tag == "title":
            self._in_title = False
        elif tag == "script":
            if self._script_buf is not None:
                if self._script_is_js:
                    self.scripts_inline.append((self._script_module, "".join(self._script_buf)))
                self._script_buf = None
        elif tag == "style":
            if self._style_buf is not None:
                self.style_blocks.append("".join(self._style_buf))
                self._style_buf = None

    def handle_data(self, data: str) -> None:
        if self._script_buf is not None:
            self._script_buf.append(data)
        elif self._style_buf is not None:
            self._style_buf.append(data)
        elif self._in_title:
            self.title_parts.append(data)
        else:
            self.text_parts.append(data)


_IGNORED_PREFIXES = (
    "data:", "blob:", "mailto:", "tel:", "javascript:", "sms:", "ftp:", "file:", "about:",
)
_CSS_URL_RE = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)'"\s]+))\s*\)""", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(r"""@import\s+(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)


def _extract_css_refs(css: str) -> List[str]:
    cleaned = re.sub(r"/\*.*?\*/", " ", css or "", flags=re.DOTALL)
    refs: List[str] = []
    for pattern in (_CSS_URL_RE, _CSS_IMPORT_RE):
        for match in pattern.finditer(cleaned):
            value = next((g for g in match.groups() if g is not None), "").strip()
            if value:
                refs.append(value)
    return refs


def _resolve_local_ref(raw_ref: str, source_file: Path, root: Path) -> Tuple[str, str]:
    """Classifies/resolves a reference relative to source_file inside root."""
    raw = (raw_ref or "").strip()
    if not raw or raw.startswith("#"):
        return "ignore", ""
    low = raw.lower()
    if low.startswith(("http://", "https://", "//")):
        return "external", raw
    if low.startswith(_IGNORED_PREFIXES):
        return "ignore", ""
    if "{{" in raw or "${" in raw or "<%" in raw:
        return "ignore", ""
    try:
        import urllib.parse

        split = urllib.parse.urlsplit(raw)
    except ValueError:
        return "ignore", ""
    if split.scheme or split.netloc:
        return "external", raw
    if not split.path:
        return "ignore", ""
    decoded = urllib.parse.unquote(split.path).replace("\\", "/")
    if decoded.startswith("/"):
        if decoded == "/api" or decoded.startswith("/api/"):
            return "ignore", ""
        return "absolute", raw
    source_dir = source_file.parent
    candidate = (source_dir / decoded).resolve()
    if not _inside(root, candidate):
        return "escape", raw
    if decoded.endswith("/") or candidate.is_dir():
        candidate = candidate / "index.html"
    return "local", str(candidate)


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve())).replace("\\", "/")
    except ValueError:
        return path.name


def _check_css_content(
    result: GateResult,
    css_path: Path,
    root: Path,
    *,
    source_label: str,
) -> None:
    text = _decode_text(css_path)
    errs = verify_ui_content(text, ".css")
    if errs:
        for err in errs:
            result.error("css_syntax", "css_syntax_error", f"{source_label}: {err}")
    else:
        result.info("css_syntax", "css_syntax_ok", f"{source_label}: صياغة CSS سليمة")
    for raw in _extract_css_refs(text):
        cls, resolved = _resolve_local_ref(raw, css_path, root)
        if cls == "absolute":
            result.error(
                "css_refs", "root_absolute_path",
                f"{source_label}: مرجع CSS بمسار جذري مطلق {raw!r} غير مدعوم في المواقع المستضافة.",
                details={"ref": raw},
            )
        elif cls == "escape":
            result.error(
                "css_refs", "path_escape",
                f"{source_label}: مرجع CSS يخرج خارج مجلد الموقع {raw!r}.",
                details={"ref": raw},
            )
        elif cls == "local" and not Path(resolved).is_file():
            result.error(
                "css_refs", "missing_asset",
                f"{source_label}: المورد المشار إليه في CSS غير موجود: {raw!r}",
                details={"ref": raw, "expected": _rel(Path(resolved), root)},
            )


def _check_js_file(result: GateResult, js_path: Path, *, module: bool = False, label: str = "") -> None:
    text = _decode_text(js_path)
    label = label or _rel(js_path, js_path.parent)
    if not text.strip():
        result.warning("js_syntax", "empty_file", f"{label}: ملف JavaScript فارغ")
        return
    errs = verify_ui_content(text, ".js", module=module or js_path.suffix.lower() == ".mjs")
    if not errs:
        result.info("js_syntax", "js_syntax_ok", f"{label}: صياغة JavaScript سليمة")
        return
    if not module:
        esm_errs = verify_ui_content(text, ".js", module=True)
        if not esm_errs:
            result.warning(
                "js_module_hint", "es_module_requires_module_type",
                f"{label}: الملف يستخدم import/export ويجب تحميله بوسم type=\"module\".",
            )
            result.info("js_syntax", "js_syntax_ok", f"{label}: صياغة ES Module سليمة")
            return
    for err in errs:
        result.error("js_syntax", "js_syntax_error", f"{label}: {err}")


_JS_FETCH_RE = re.compile(r"""\bfetch\(\s*(["'])([^"'\\\n]{1,300})\1\s*(?=[),])""")
_JS_OPEN_RE = re.compile(r"""\.open\(\s*(["'])(?:GET|HEAD)\1\s*,\s*(["'])([^"'\\\n]{1,300})\2""", re.IGNORECASE)
_JS_AUDIO_RE = re.compile(r"""\bnew\s+Audio\(\s*(["'])([^"'\\\n]{1,300})\1\s*\)""")
_JS_IMPORT_FROM_RE = re.compile(r"""\b(?:import|export)\s+[^;'"\n]*?\bfrom\s*(["'])([^"'\\\n]{1,300})\1""")
_JS_IMPORT_SIDE_RE = re.compile(r"""\bimport\s*(["'])([^"'\\\n]{1,300})\1""")
_JS_IMPORT_DYNAMIC_RE = re.compile(r"""\bimport\(\s*(["'])([^"'\\\n]{1,300})\1\s*\)""")
_JS_GET_BY_ID_RE = re.compile(r"""\bgetElementById\(\s*(["'])([A-Za-z][\w:.-]{0,80})\1\s*\)""")
_JS_QS_ID_RE = re.compile(r"""\bquerySelector(?:All)?\(\s*(["'])#([A-Za-z][\w-]{0,80})\1\s*\)""")
_JS_DYNAMIC_ID_MARKUP_RE = re.compile(r"""\bid\s*=\s*\\?["'`]([A-Za-z][\w:-]{0,80})\\?["'`]""")
_JS_DYNAMIC_ID_PROP_RE = re.compile(r"""\.id\s*=\s*(["'])([A-Za-z][\w:.-]{0,80})\1""")
_JS_DYNAMIC_ID_ATTR_RE = re.compile(r"""setAttribute\(\s*(["'])id\1\s*,\s*(["'])([A-Za-z][\w:.-]{0,80})\2""")


def _check_html_file(result: GateResult, html_path: Path, root: Path) -> Dict[str, Any]:
    label = _rel(html_path, root)
    text = _decode_text(html_path)
    if not text.strip():
        result.error("html_structure", "empty_file", f"{label}: ملف HTML فارغ")
        return {"ids": set(), "scripts": []}
    for err in verify_ui_content(text, ".html"):
        result.error("html_syntax", "html_syntax_error", f"{label}: {err}")
    parser = _StaticRefCollector()
    try:
        parser.feed(text)
        parser.close()
    except Exception as exc:  # pragma: no cover - HTMLParser is very permissive
        result.error("html_structure", "html_parse_error", f"{label}: تعذر تحليل HTML: {exc}")
        return {"ids": set(), "scripts": []}

    from .site_verifier import _extract_dynamic_ids, _extract_js_dom_ids, _extract_js_resource_refs, _strip_js_comments

    title = " ".join("".join(parser.title_parts).split()).strip()
    visible = " ".join("".join(parser.text_parts).split()).strip()
    if not title:
        result.warning("html_metadata", "missing_title", f"{label}: لا يحتوي على <title> غير فارغ")
    if not visible:
        result.warning("html_metadata", "no_visible_text", f"{label}: لا يوجد نص مرئي في HTML")
    if not parser.has_viewport:
        result.warning("html_metadata", "missing_viewport", f"{label}: أضف <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">")
    if not parser.lang:
        result.warning("html_metadata", "missing_lang", f"{label}: أضف سمة lang على <html>")
    if parser.images_missing_alt:
        result.warning(
            "html_accessibility", "images_missing_alt",
            f"{label}: {parser.images_missing_alt} صورة بدون alt",
        )

    referenced_js_code: List[Tuple[str, str, bool]] = []
    for kind, raw in parser.refs:
        cls, resolved = _resolve_local_ref(raw, html_path, root)
        if cls == "absolute":
            result.error(
                "html_refs", "root_absolute_path",
                f"{label}: رابط/أصل بمسار جذري مطلق {raw!r} غير مدعوم؛ استخدم مساراً نسبياً.",
                details={"ref": raw, "kind": kind},
            )
        elif cls == "escape":
            result.error(
                "html_refs", "path_escape",
                f"{label}: رابط/أصل يخرج خارج مجلد الموقع {raw!r}.",
                details={"ref": raw, "kind": kind},
            )
        elif cls == "local":
            target = Path(resolved)
            if kind == "form":
                # Form targets normally point to server routes, not files.
                if not target.exists() and not raw.startswith(("/", "http")):
                    if target.suffix.lower() in (".html", ".htm"):
                        result.error("html_refs", "missing_form_target", f"{label}: هدف النموذج مفقود: {raw!r}")
                continue
            if not target.exists():
                code = "missing_stylesheet" if kind == "style" else (
                    "missing_script" if kind == "script" else (
                        "missing_page" if kind == "page" else "missing_asset"
                    )
                )
                result.error(
                    "html_refs", code,
                    f"{label}: المرجع {raw!r} غير موجود داخل الموقع.",
                    details={"ref": raw, "expected": _rel(target, root), "kind": kind},
                )
            elif kind == "script" and target.is_file() and target.suffix.lower() in (".js", ".mjs"):
                is_mod = any(src == raw and mod for src, mod in parser.scripts_src)
                referenced_js_code.append((_rel(target, root), _decode_text(target), is_mod))
            elif kind == "style" and target.is_file() and target.suffix.lower() == ".css":
                _check_css_content(result, target, root, source_label=_rel(target, root))

    for css in parser.inline_styles + parser.style_blocks:
        for raw in _extract_css_refs(css):
            cls, resolved = _resolve_local_ref(raw, html_path, root)
            if cls == "local" and not Path(resolved).exists():
                result.error(
                    "html_refs", "missing_asset",
                    f"{label}: مورد CSS مضمّن غير موجود: {raw!r}",
                    details={"ref": raw},
                )

    known_ids: set[str] = set(parser.ids)
    inline_scripts = [(f"{label}#inline", code, mod) for mod, code in parser.scripts_inline]
    all_scripts = inline_scripts + [(p, c, m) for p, c, m in referenced_js_code]
    for _src, code, _mod in all_scripts:
        cleaned = _strip_js_comments(code)
        known_ids |= _extract_dynamic_ids(cleaned)
    for src, code, _mod in all_scripts:
        if not code.strip():
            continue
        cleaned = _strip_js_comments(code)
        for raw in _extract_js_resource_refs(cleaned):
            cls, resolved = _resolve_local_ref(raw, html_path if "#inline" in src else root / src, root)
            if cls in ("absolute", "escape"):
                result.error(
                    "js_refs", "root_absolute_path" if cls == "absolute" else "path_escape",
                    f"{label}: مرجع JavaScript {raw!r} غير مسموح.",
                )
            elif cls == "local" and not Path(resolved).exists():
                result.error(
                    "js_refs", "missing_js_resource",
                    f"{label}: المورد الذي يجلب��ه JavaScript غير موجود: {raw!r}",
                    details={"ref": raw, "expected": _rel(Path(resolved), root)},
                )
        for spec in _extract_js_import_refs(cleaned):
            script_base = html_path if "#inline" in src else root / src
            cls, resolved = _resolve_local_ref(spec, script_base, root)
            if cls == "local" and not Path(resolved).exists():
                result.error(
                    "js_refs", "missing_js_resource",
                    f"{label}: وحدة JavaScript مستوردة غير موجودة: {spec!r}",
                    details={"ref": spec},
                )
        for dom_id in sorted(_extract_js_dom_ids(cleaned)):
            if dom_id not in known_ids:
                result.warning(
                    "js_wiring", "js_missing_id",
                    f"{label}: السكربت يشير إلى العنصر #{dom_id} غير الموجود في الصفحة.",
                    details={"id": dom_id, "script": src},
                )
    result.info("html_structure", "html_checked", f"{label}: تم فحص البنية والمراجع")
    return {"ids": parser.ids, "scripts": all_scripts}


def _extract_js_import_refs(code: str) -> List[str]:
    from .site_verifier import _extract_js_import_refs as _site_imports

    return _site_imports(code)


def _check_website_project(result: GateResult, root: Path, files: List[Path]) -> None:
    if not (root / "index.html").is_file():
        result.error("site_entry", "missing_entry", "مشروع الموقع لا يحتوي على index.html في الجذر.")
    html_files = [p for p in files if p.suffix.lower() in (".html", ".htm")]
    css_files = [p for p in files if p.suffix.lower() == ".css"]
    js_files = [p for p in files if p.suffix.lower() in (".js", ".mjs")]
    if len(html_files) > 60:
        result.warning("site_size", "large_site", f"عدد صفحات HTML كبير ({len(html_files)}).")
    page_ids: Dict[Path, set] = {}
    all_ids: set[str] = set()
    referenced_scripts: Dict[str, Tuple[str, bool]] = {}
    for html_path in html_files:
        info = _check_html_file(result, html_path, root)
        page_ids[html_path] = info["ids"]
        all_ids |= info["ids"]
        for src, code, mod in info["scripts"]:
            referenced_scripts[src] = (code, mod)
    for css_path in css_files:
        _check_css_content(result, css_path, root, source_label=_rel(css_path, root))
    for js_path in js_files:
        rel_js = _rel(js_path, root)
        mod = referenced_scripts.get(rel_js, ("", js_path.suffix.lower() == ".mjs"))[1]
        _check_js_file(result, js_path, module=mod, label=rel_js)
    if html_files:
        result.info("site_pages", "pages_checked", f"تم فحص {len(html_files)} صفحة HTML")


# ---------------------------------------------------------------------------
# Source code checks
# ---------------------------------------------------------------------------

def _check_python_file(result: GateResult, path: Path) -> None:
    label = path.name
    try:
        src = _decode_text(path)
    except OSError as exc:
        result.error("python_syntax", "read_error", f"{label}: تعذر قراءة الملف: {exc}")
        return
    if not src.strip():
        result.error("python_syntax", "empty_file", f"{label}: ملف Python فارغ")
        return
    try:
        issues = inspect_python_quality(path)
    except SyntaxError as exc:
        result.error("python_syntax", "python_syntax_error", f"{label}: Python SyntaxError line {exc.lineno}: {exc.msg}")
        return
    except Exception as exc:
        result.error("python_syntax", "python_parse_error", f"{label}: تعذر تحليل Python: {exc}")
        return
    for issue in issues:
        result.error("python_syntax", "python_quality_error", f"{label}: {issue}")
    if not issues:
        result.info("python_syntax", "python_syntax_ok", f"{label}: صياغة Python سليمة")
    risky = []
    if re.search(r"\beval\s*\(", src):
        risky.append("eval()")
    if re.search(r"\bexec\s*\(", src):
        risky.append("exec()")
    if re.search(r"shell\s*=\s*True", src):
        risky.append("shell=True")
    if re.search(r"(?i)(api[_-]?key|secret|password|token)\s*=\s*[\"'][A-Za-z0-9_\-]{16,}[\"']", src):
        risky.append("possible hardcoded secret")
    if risky:
        result.warning("security", "code_security_review", f"{label}: راجع أنماطاً حساسة: {', '.join(risky)}")


def _check_shell_file(result: GateResult, path: Path) -> None:
    bash = shutil.which("bash")
    if not bash:
        result.warning("shell_syntax", "shell_checker_unavailable", f"{path.name}: bash غير متاح لفحص الصياغة")
        return
    proc = subprocess.run([bash, "-n", str(path)], capture_output=True, text=True, timeout=10)
    if proc.returncode == 0:
        result.info("shell_syntax", "shell_syntax_ok", f"{path.name}: صياغة Shell سليمة")
    else:
        result.error("shell_syntax", "shell_syntax_error", f"{path.name}: {proc.stderr.strip()[:300]}")


# ---------------------------------------------------------------------------
# Data / documents / media checks
# ---------------------------------------------------------------------------

def _infer_column_type(values: Iterable[str]) -> str:
    vals = [v.strip() for v in values if v is not None and str(v).strip() != ""]
    if not vals:
        return "empty"
    found = set()
    for v in vals[:200]:
        low = v.lower()
        if re.fullmatch(r"[-+]?\d+", v):
            found.add("int")
        elif re.fullmatch(r"[-+]?\d*\.\d+(?:[eE][-+]?\d+)?", v):
            found.add("float")
        elif low in ("true", "false", "yes", "no"):
            found.add("bool")
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?", v):
            found.add("date")
        else:
            found.add("text")
    if len(found) == 1:
        return next(iter(found))
    if found <= {"int", "float"}:
        return "number"
    return "mixed"


def _check_tabular_rows(result: GateResult, rows: List[List[str]], *, label: str, header: bool = True) -> None:
    if not rows:
        result.error("data_quality", "empty_dataset", f"{label}: لا توجد صفوف/بيانات.")
        return
    header_row = rows[0] if header else None
    data_rows = rows[1:] if header else rows
    if header_row is not None:
        cleaned = [str(c).strip() for c in header_row]
        if any(not c for c in cleaned):
            result.warning("data_quality", "blank_column_name", f"{label}: يوجد اسم عمود فارغ في الصف الأول.")
        if len(set(cleaned)) != len(cleaned):
            result.warning("data_quality", "duplicate_column_names", f"{label}: توجد أسماء أعمدة مكررة.")
    if not data_rows:
        result.warning("data_quality", "no_data_rows", f"{label}: الملف يحتوي على عناوين فقط دون صفوف بيانات.")
        return
    expected = len(rows[0])
    ragged = sum(1 for row in rows if len(row) != expected)
    if ragged:
        result.error(
            "data_structure", "inconsistent_columns",
            f"{label}: {ragged} صف/صفوف بعدد أعمدة مختلف عن المتوقع ({expected}).",
        )
    width = expected
    missing_cells = 0
    total_cells = 0
    columns: List[List[str]] = [[] for _ in range(width)]
    for row in data_rows[:10_000]:
        for idx in range(width):
            value = str(row[idx]).strip() if idx < len(row) else ""
            columns[idx].append(value)
            total_cells += 1
            if value == "":
                missing_cells += 1
    if width and total_cells:
        missing_pct = round(missing_cells * 100.0 / total_cells, 2)
        if missing_pct > 0:
            result.warning("data_quality", "missing_values", f"{label}: نسبة الخلايا الفارغة {missing_pct}% ({missing_cells}).")
    if len(data_rows) != len({tuple(str(c).strip() for c in row) for row in data_rows}):
        result.warning("data_quality", "duplicate_rows", f"{label}: توجد صفوف بيانات مكررة.")
    types = {}
    for idx, col in enumerate(columns):
        name = (header_row[idx].strip() if header_row and idx < len(header_row) else "") or f"col_{idx + 1}"
        types[name] = _infer_column_type(col)
    result.info("data_quality", "dataset_checked", f"{label}: {len(data_rows)} صفاً و{width} عموداً.", details={"column_types": types})


def _check_csv_file(result: GateResult, path: Path) -> None:
    if path.stat().st_size > _MAX_CSV_BYTES:
        result.warning("data_size", "large_csv", f"{path.name}: الملف كبير (> {_MAX_CSV_BYTES} بايت) وتم فحص جزء منه.")
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    try:
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.reader(fh, delimiter=delimiter)
            rows: List[List[str]] = []
            for idx, row in enumerate(reader):
                if idx >= _MAX_DATA_ROWS:
                    result.warning("data_size", "row_limit", f"{path.name}: تم بلوغ حد {_MAX_DATA_ROWS} صف.")
                    break
                rows.append(row)
    except csv.Error as exc:
        result.error("data_structure", "csv_parse_error", f"{path.name}: تعذر تحليل CSV: {exc}")
        return
    if not rows:
        result.error("data_structure", "empty_file", f"{path.name}: ملف الجدول فارغ")
        return
    if len(rows) == 1 and not any(c.strip() for c in rows[0]):
        result.error("data_structure", "empty_file", f"{path.name}: ملف الجدول فارغ")
        return
    _check_tabular_rows(result, rows, label=path.name)
    result.info("data_structure", "csv_parsed", f"{path.name}: CSV صالح ({len(rows)} صف)")


def _zip_xml(zf: zipfile.ZipFile, name: str, result: GateResult, path: Path) -> Optional[ET.Element]:
    try:
        raw = zf.read(name)
    except KeyError:
        result.error("office_structure", "missing_office_part", f"{path.name}: الجزء المطلوب {name} مفقود داخل الملف.")
        return None
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        result.error("office_structure", "invalid_office_xml", f"{path.name}: XML غير صالح في {name}: {exc}")
        return None


def _check_ooxml(result: GateResult, path: Path, kind: str) -> None:
    required = ["[Content_Types].xml"]
    if kind == "docx":
        required += ["word/document.xml"]
    elif kind == "xlsx":
        required += ["xl/workbook.xml"]
    elif kind == "pptx":
        required += ["ppt/presentation.xml"]
    try:
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()
            if bad is not None:
                result.error("office_structure", "corrupt_office_zip", f"{path.name}: عضو تالف داخل الحزمة: {bad}")
            names = set(zf.namelist())
            for part in required:
                if part not in names:
                    result.error("office_structure", "missing_office_part", f"{path.name}: الجزء المطلوب {part} مفقود.")
                else:
                    _zip_xml(zf, part, result, path)
            if kind == "docx" and "word/document.xml" in names:
                try:
                    root = ET.fromstring(zf.read("word/document.xml"))
                    text = "".join(root.itertext()).strip()
                    if not text:
                        result.warning("office_content", "empty_document", f"{path.name}: مستند Word لا يحتوي نصاً.")
                    else:
                        result.info("office_content", "document_checked", f"{path.name}: مستند Word صالح ({len(text)} حرف).")
                except ET.ParseError:
                    pass
            elif kind == "xlsx":
                sheet_names = [n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")]
                if not sheet_names:
                    result.error("office_structure", "missing_worksheets", f"{path.name}: لا توجد أوراق عمل داخل ملف Excel.")
                else:
                    for sheet in sorted(sheet_names)[:20]:
                        _zip_xml(zf, sheet, result, path)
                    result.info("office_content", "workbook_checked", f"{path.name}: مصنف Excel صالح ({len(sheet_names)} ورقة).")
                    _check_xlsx_data(result, path)
            elif kind == "pptx":
                slides = sorted(n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
                if not slides:
                    result.error("office_structure", "missing_slides", f"{path.name}: لا توجد شرائح داخل العرض.")
                else:
                    for slide in slides[:100]:
                        _zip_xml(zf, slide, result, path)
                    result.info("office_content", "presentation_checked", f"{path.name}: عرض تقديمي صالح ({len(slides)} شريحة).")
    except zipfile.BadZipFile:
        result.error("office_structure", "corrupt_office_zip", f"{path.name}: الملف ليس حزمة ZIP/DOCX/XLSX/PPTX صالحة.")
    except OSError as exc:
        result.error("office_structure", "read_error", f"{path.name}: تعذر قراءة الملف: {exc}")


def _check_xlsx_data(result: GateResult, path: Path) -> None:
    """Best-effort workbook data audit using openpyxl when installed."""
    try:
        import openpyxl  # type: ignore
    except Exception:
        return
    try:
        wb = openpyxl.load_workbook(filename=str(path), read_only=True, data_only=True)
    except Exception as exc:
        result.error("office_content", "workbook_unreadable", f"{path.name}: تعذر فتح المصنف عبر openpyxl: {exc}")
        return
    try:
        total_rows = 0
        for ws in wb.worksheets[:20]:
            rows_iter = ws.iter_rows(values_only=True)
            rows: List[List[str]] = []
            for idx, row in enumerate(rows_iter):
                if idx >= 5000:
                    break
                rows.append(["" if v is None else str(v) for v in row])
            total_rows += len(rows)
            if rows:
                _check_tabular_rows(result, rows, label=f"{path.name}:{ws.title}")
        if total_rows <= 1:
            result.warning("data_quality", "empty_workbook", f"{path.name}: المصنف لا يحتوي بيانات فعلية.")
    except Exception as exc:
        result.warning("data_quality", "workbook_audit_failed", f"{path.name}: تعذر تدقيق بيانات المصنف: {exc}")
    finally:
        try:
            wb.close()
        except Exception:
            pass


def _check_pdf_file(result: GateResult, path: Path) -> None:
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            head = fh.read(8)
            fh.seek(max(0, size - 2048))
            tail = fh.read()
    except OSError as exc:
        result.error("pdf_structure", "read_error", f"{path.name}: تعذر قراءة PDF: {exc}")
        return
    if not head.startswith(b"%PDF-"):
        result.error("pdf_structure", "invalid_pdf_header", f"{path.name}: الملف لا يبدأ بتوقيع PDF صالح (%PDF-).")
        return
    if b"%%EOF" not in tail:
        result.error("pdf_structure", "invalid_pdf_eof", f"{path.name}: ملف PDF يبدو مقطوعاً (لا يحتوي %%EOF).")
        return
    if size < 100:
        result.warning("pdf_structure", "tiny_pdf", f"{path.name}: حجم PDF صغير جداً ({size} بايت).")
    result.info("pdf_structure", "pdf_checked", f"{path.name}: بنية PDF صالحة ({size} بايت).")


def _check_image_file(result: GateResult, path: Path) -> None:
    ext = path.suffix.lower()
    try:
        raw = path.read_bytes()
    except OSError as exc:
        result.error("image_structure", "read_error", f"{path.name}: تعذر قراءة الصورة: {exc}")
        return
    if not raw:
        result.error("image_structure", "empty_file", f"{path.name}: ملف الصورة فارغ.")
        return
    ok = False
    if ext == ".png":
        ok = raw.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext in (".jpg", ".jpeg"):
        ok = raw.startswith(b"\xff\xd8") and b"\xff\xd9" in raw[-64:]
    elif ext == ".gif":
        ok = raw.startswith((b"GIF87a", b"GIF89a"))
    elif ext == ".webp":
        ok = raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    elif ext == ".bmp":
        ok = raw.startswith(b"BM")
    elif ext == ".svg":
        try:
            ET.fromstring(raw)
            ok = True
        except ET.ParseError as exc:
            result.error("image_structure", "invalid_svg", f"{path.name}: SVG غير صالح: {exc}")
            return
    else:
        ok = True
    if not ok:
        result.error("image_structure", "invalid_image_signature", f"{path.name}: توقيع الصورة لا يطابق الامتداد {ext}.")
    else:
        result.info("image_structure", "image_checked", f"{path.name}: صورة صالحة ({len(raw)} بايت).")


def _check_wav_file(result: GateResult, path: Path) -> None:
    try:
        with wave.open(str(path), "rb") as wf:
            frames = wf.getnframes()
            channels = wf.getnchannels()
            rate = wf.getframerate()
        if frames <= 0:
            result.error("audio_structure", "empty_audio", f"{path.name}: ملف الصوت لا يحتوي إطارات.")
        else:
            result.info("audio_structure", "audio_checked", f"{path.name}: صوت WAV صالح ({frames} إطار، {channels} قناة، {rate}Hz).")
    except Exception as exc:
        result.error("audio_structure", "invalid_wav", f"{path.name}: ملف WAV غير صالح: {exc}")


def _check_zip_file(result: GateResult, path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()
            if bad is not None:
                result.error("archive_structure", "corrupt_archive", f"{path.name}: عضو تالف داخل الأرشيف: {bad}")
            else:
                result.info("archive_structure", "archive_checked", f"{path.name}: أرشيف ZIP صالح ({len(zf.namelist())} ملف).")
    except (zipfile.BadZipFile, OSError) as exc:
        result.error("archive_structure", "invalid_archive", f"{path.name}: أرشيف ZIP غير صالح: {exc}")


def _check_markdown_file(result: GateResult, path: Path) -> None:
    try:
        issues = inspect_markdown_quality(path)
    except Exception as exc:
        result.error("markdown_structure", "markdown_error", f"{path.name}: {exc}")
        return
    for issue in issues:
        result.error("markdown_structure", "markdown_quality_error", f"{path.name}: {issue}")
    text = _decode_text(path)
    if not text.strip():
        result.error("markdown_structure", "empty_file", f"{path.name}: ملف Markdown فارغ")
    elif not issues:
        result.info("markdown_structure", "markdown_checked", f"{path.name}: Markdown صالح")


def _check_text_file(result: GateResult, path: Path) -> None:
    try:
        text = _decode_text(path)
    except OSError as exc:
        result.error("text_structure", "read_error", f"{path.name}: تعذر القراءة: {exc}")
        return
    if not text.strip():
        result.error("text_structure", "empty_file", f"{path.name}: الملف نصي فارغ")


def _check_json_file(result: GateResult, path: Path) -> None:
    try:
        text = _decode_text(path)
        json.loads(text)
        result.info("json_structure", "json_valid", f"{path.name}: JSON صالح")
    except json.JSONDecodeError as exc:
        result.error("json_structure", "json_syntax_error", f"{path.name}: JSON غير صالح: سطر {exc.lineno} عمود {exc.colno}: {exc.msg}")
    except OSError as exc:
        result.error("json_structure", "read_error", f"{path.name}: تعذر قراءة JSON: {exc}")


def _check_xml_file(result: GateResult, path: Path) -> None:
    try:
        ET.parse(path)
        result.info("xml_structure", "xml_valid", f"{path.name}: XML صالح")
    except ET.ParseError as exc:
        result.error("xml_structure", "xml_syntax_error", f"{path.name}: XML غير صالح: {exc}")
    except OSError as exc:
        result.error("xml_structure", "read_error", f"{path.name}: تعذر قراءة XML: {exc}")


_KIND_BY_EXT = {
    ".html": "website", ".htm": "website",
    ".css": "code", ".js": "code", ".mjs": "code", ".cjs": "code",
    ".py": "code", ".sh": "code", ".bash": "code",
    ".json": "code", ".xml": "code",
    ".csv": "data", ".tsv": "data", ".xlsx": "data",
    ".pdf": "document", ".docx": "document", ".pptx": "document",
    ".md": "text", ".txt": "text", ".yaml": "code", ".yml": "code",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".gif": "image",
    ".webp": "image", ".svg": "image", ".bmp": "image",
    ".wav": "audio", ".zip": "archive",
}


def infer_kind(path: Path) -> str:
    if path.is_dir():
        if (path / "index.html").is_file():
            return "website"
        return "directory"
    return _KIND_BY_EXT.get(path.suffix.lower(), "unknown")


def _check_single_file(result: GateResult, path: Path, root: Path, *, run_tests: bool = False,
                       verify_command: str = "", backend: Any = None, timeout: float = 30.0) -> None:
    ext = path.suffix.lower()
    if path.stat().st_size == 0:
        result.error("file_integrity", "empty_file", f"{path.name}: الملف فارغ (0 بايت).")
        return

    if ext in (".html", ".htm"):
        _check_html_file(result, path, root)
    elif ext == ".css":
        _check_css_content(result, path, root, source_label=_rel(path, root))
    elif ext in (".js", ".mjs", ".cjs"):
        _check_js_file(result, path, module=ext == ".mjs")
    elif ext == ".py":
        _check_python_file(result, path)
    elif ext in (".sh", ".bash"):
        _check_shell_file(result, path)
    elif ext == ".json":
        _check_json_file(result, path)
    elif ext == ".xml":
        _check_xml_file(result, path)
    elif ext in (".yaml", ".yml"):
        text = _decode_text(path)
        if "\t" in text and any(line.startswith("\t") or ":\t" in line for line in text.splitlines()):
            result.error("yaml_structure", "yaml_tab_indent", f"{path.name}: YAML لا يسمح بمسافات Tab للإزاحة.")
        else:
            result.info("yaml_structure", "yaml_checked", f"{path.name}: تم فحص YAML أساسياً")
    elif ext in (".csv", ".tsv"):
        _check_csv_file(result, path)
    elif ext == ".xlsx":
        _check_ooxml(result, path, "xlsx")
    elif ext == ".docx":
        _check_ooxml(result, path, "docx")
    elif ext == ".pptx":
        _check_ooxml(result, path, "pptx")
    elif ext == ".pdf":
        _check_pdf_file(result, path)
    elif ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"):
        _check_image_file(result, path)
    elif ext == ".wav":
        _check_wav_file(result, path)
    elif ext == ".zip":
        _check_zip_file(result, path)
    elif ext == ".md":
        _check_markdown_file(result, path)
    elif ext in (".txt", ".log", ".rtf"):
        _check_text_file(result, path)
    else:
        result.info("file_integrity", "file_present", f"{path.name}: الملف موجود ({path.stat().st_size} بايت).")

    if verify_command:
        _run_verification_command(result, root, verify_command, backend=backend, timeout=timeout)
    elif run_tests and path.suffix.lower() == ".py":
        tests_dir = root / "tests"
        if tests_dir.is_dir():
            cmd = "python3 -m unittest discover -s tests"
            _run_verification_command(result, root, cmd, backend=backend, timeout=timeout)


def _run_verification_command(
    result: GateResult,
    root: Path,
    command: str,
    *,
    backend: Any = None,
    timeout: float = 30.0,
) -> None:
    command = command.strip()
    if not command:
        return
    check = validate_verification_command(command, workspace_dir=root)
    if not check.get("allowed"):
        result.error(
            "tests", "verification_command_blocked",
            f"أمر التحقق مرفوض بواسطة السياسة: {check.get('reason') or 'unsafe command'} ({command[:160]})",
        )
        return
    try:
        if backend is not None:
            res = backend.execute(command)
        else:
            proc = subprocess.run(
                check["argv"], shell=False, cwd=str(root), capture_output=True, text=True, timeout=timeout
            )
            res = {"returncode": proc.returncode, "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}
    except Exception as exc:
        result.error("tests", "verification_command_error", f"تعذر تنفيذ أمر التحقق: {exc}")
        return
    code = int(res.get("returncode", 1) if isinstance(res, dict) else 1)
    if code == 0:
        result.info("tests", "tests_passed", f"نجح أمر التحقق: {command}")
    else:
        out = str((res or {}).get("stderr") or (res or {}).get("stdout") or "")[-800:]
        result.error("tests", "tests_failed", f"فشل أمر التحقق ({code}): {command}\n{out}")


def verify_path(
    path: str | Path,
    workspace_dir: str | Path,
    *,
    kind: str = "auto",
    run_tests: bool = False,
    verify_command: str = "",
    backend: Any = None,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """Verifies a single workspace path and returns the gate result contract."""
    workspace = Path(workspace_dir).resolve()
    raw = Path(path)
    target = raw if raw.is_absolute() else (workspace / raw)
    try:
        resolved = target.resolve()
    except OSError:
        resolved = target
    rel_display = _rel(resolved, workspace) if _inside(workspace, resolved) else str(path)
    if not _inside(workspace, resolved):
        res = GateResult(str(path), kind if kind != "auto" else "unknown")
        res.error("path_safety", "path_outside_workspace", f"المسار {path!r} يخرج خارج مساحة العمل.")
        return res.build()
    kind = kind if kind != "auto" else infer_kind(resolved)
    result = GateResult(rel_display, kind)
    if not resolved.exists():
        result.error("existence", "file_missing", f"الملف/المجلد غير موجود: {rel_display}")
        return result.build()
    if resolved.is_dir():
        files: List[Path] = []
        for item in sorted(resolved.rglob("*")):
            if not item.is_file():
                continue
            if any(part.startswith(".") for part in item.relative_to(resolved).parts):
                continue
            files.append(item)
            if len(files) >= _MAX_DIR_FILES:
                result.warning("directory_size", "file_limit", f"تم فحص أول {_MAX_DIR_FILES} ملف فقط.")
                break
        if not files:
            result.error("existence", "empty_directory", f"المجلد فارغ: {rel_display}")
            return result.build()
        if kind == "website" or (resolved / "index.html").is_file():
            result.kind = "website"
            _check_website_project(result, resolved, files)
        else:
            for item in files:
                sub = GateResult(_rel(item, workspace), infer_kind(item))
                _check_single_file(sub, item, resolved, run_tests=run_tests, timeout=timeout)
                result.merge(sub.build(), prefix="")
        if verify_command:
            _run_verification_command(result, resolved, verify_command, backend=backend, timeout=timeout)
        elif run_tests and (resolved / "tests").is_dir():
            _run_verification_command(result, resolved, "python3 -m unittest discover -s tests", backend=backend, timeout=timeout)
        return result.build()

    if kind == "website" and resolved.suffix.lower() in (".html", ".htm"):
        # A single HTML file is treated as a one-page site rooted at workspace.
        result.kind = "website"
        _check_html_file(result, resolved, workspace)
    elif kind == "code" and resolved.suffix.lower() == ".css":
        _check_css_content(result, resolved, workspace, source_label=rel_display)
    else:
        _check_single_file(
            result, resolved, workspace, run_tests=run_tests,
            verify_command=verify_command, backend=backend, timeout=timeout,
        )
    return result.build()


def verify_paths(
    paths: Sequence[str | Path],
    workspace_dir: str | Path,
    *,
    run_tests: bool = False,
    verify_command: str = "",
    backend: Any = None,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """Verifies several paths and merges them into one gate decision."""
    workspace = Path(workspace_dir).resolve()
    aggregate = GateResult("", "bundle")
    seen: set[str] = set()
    per_path: List[Dict[str, Any]] = []
    for item in paths:
        rel = str(item)
        if rel in seen:
            continue
        seen.add(rel)
        res = verify_path(item, workspace, run_tests=run_tests, verify_command="", backend=backend, timeout=timeout)
        per_path.append(res)
        aggregate.merge(res, prefix=f"{res.get('path', rel)}: " if len(paths) > 1 else "")
    if verify_command:
        _run_verification_command(aggregate, workspace, verify_command, backend=backend, timeout=timeout)
    elif run_tests and (workspace / "tests").is_dir():
        _run_verification_command(aggregate, workspace, "python3 -m unittest discover -s tests", backend=backend, timeout=timeout)
    out = aggregate.build()
    out["files"] = per_path
    out["kind"] = "bundle"
    return out


def verify_hosted_site(webapp_host: Any, slug: str, screenshot_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Hosted-site verification wrapped into the shared gate terminology.

    Delegates the actual HTTP crawl to ``site_verifier.verify_site`` while
    preserving its complete rich response (the web tools and API depend on it).
    """
    from .site_verifier import verify_site

    res = verify_site(webapp_host, slug, screenshot_dir=screenshot_dir)
    if isinstance(res, dict):
        res.setdefault("gate", "delivery_gate")
        res["passed"] = bool(res.get("ok"))
        res.setdefault(
            "checks",
            [
                {
                    "name": "hosted_site",
                    "ok": False,
                    "code": e.get("code", "site_error"),
                    "severity": "error",
                    "message": e.get("message", ""),
                }
                for e in res.get("errors", [])[:200]
            ],
        )
    return res
