"""Real HTTP crawl, asset checks, and behaviour verification for hosted websites.

The verifier serves the published app through an ephemeral loopback HTTP server
backed by ``WebAppHostManager.resolve_app_file`` (the same resolver used by the
production server), then crawls every reachable page and referenced asset:
HTML links, CSS ``url()``/``@import`` references, scripts, images, fonts,
forms, and local resources fetched by JavaScript. It reports concrete errors
(missing files, root-absolute paths, path escapes, JS/CSS syntax errors) so a
site is not delivered while broken. When Playwright + Chromium are available it
also renders the site at desktop and mobile viewports, captures screenshots,
and reports console errors, failed requests, and horizontal overflow.
"""

from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import posixpath
import re
import threading
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request

from .ui_verifier import verify_ui_content


_MAX_PAGES = 60
_MAX_FILES = 500
_MAX_BODY_BYTES = 2_000_000
_MAX_ERRORS = 80
_MAX_WARNINGS = 80
_EXTERNAL_PREFIXES = ("http://", "https://", "//")
_IGNORED_PREFIXES = (
    "data:", "blob:", "mailto:", "tel:", "javascript:", "sms:", "ftp:", "file:", "about:",
)
_JS_MIME_TYPES = frozenset({
    "",
    "text/javascript",
    "application/javascript",
    "application/ecmascript",
    "text/ecmascript",
})
_KIND_ERROR_CODES = {
    "entry": "unreachable_entry",
    "page": "missing_page",
    "form": "missing_form_target",
    "style": "missing_stylesheet",
    "script": "missing_script",
    "asset": "missing_asset",
    "js_resource": "missing_js_resource",
    "css_resource": "missing_asset",
}

_CSS_URL_RE = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)'"\s]+))\s*\)""", re.IGNORECASE)
_CSS_IMPORT_STRING_RE = re.compile(r"""@import\s+(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_JS_FETCH_RE = re.compile(r"""\bfetch\(\s*(["'])([^"'\\\n]{1,300})\1\s*(?=[),])""")
_JS_XHR_GET_RE = re.compile(
    r"""\.open\(\s*(["'])(?:GET|HEAD)\1\s*,\s*(["'])([^"'\\\n]{1,300})\2\s*(?=[),])""",
    re.IGNORECASE,
)
_JS_AUDIO_RE = re.compile(r"""\bnew\s+Audio\(\s*(["'])([^"'\\\n]{1,300})\1\s*\)""")
_JS_IMPORT_FROM_RE = re.compile(r"""\b(?:import|export)\s+[^;'"\n]*?\bfrom\s*(["'])([^"'\\\n]{1,300})\1""")
_JS_IMPORT_SIDE_EFFECT_RE = re.compile(r"""\bimport\s*(["'])([^"'\\\n]{1,300})\1""")
_JS_IMPORT_DYNAMIC_RE = re.compile(r"""\bimport\(\s*(["'])([^"'\\\n]{1,300})\1\s*\)""")
_JS_LOCAL_SPECIFIER_EXT_RE = re.compile(
    r"""\.(?:js|mjs|cjs|json|css|svg|png|jpe?g|webp|gif|woff2?|ttf|wasm)(?:[?#].*)?$""",
    re.IGNORECASE,
)
_JS_GET_BY_ID_RE = re.compile(r"""\bgetElementById\(\s*(["'])([A-Za-z][\w:.-]{0,80})\1\s*\)""")
_JS_QS_ID_RE = re.compile(r"""\bquerySelector(?:All)?\(\s*(["'])#([A-Za-z][\w-]{0,80})\1\s*\)""")
_JS_DYNAMIC_ID_MARKUP_RE = re.compile(r"""\bid\s*=\s*\\?["'`]([A-Za-z][\w:-]{0,80})\\?["'`]""")
_JS_DYNAMIC_ID_PROP_RE = re.compile(r"""\.id\s*=\s*(["'])([A-Za-z][\w:.-]{0,80})\1""")
_JS_DYNAMIC_ID_ATTR_RE = re.compile(
    r"""setAttribute\(\s*(["'])id\1\s*,\s*(["'])([A-Za-z][\w:.-]{0,80})\2"""
)
_JS_EVENT_RE = re.compile(r"""addEventListener\(\s*["']([a-zA-Z]{2,30})["']""")


def _srcset_urls(value: str) -> List[str]:
    text = (value or "").strip()
    if not text or text.lower().startswith("data:"):
        return []
    urls: List[str] = []
    for part in text.split(","):
        candidate = part.strip().split()
        if candidate and candidate[0]:
            urls.append(candidate[0])
    return urls


def _extract_css_refs(css: str) -> List[str]:
    cleaned = re.sub(r"/\*.*?\*/", " ", css or "", flags=re.DOTALL)
    refs: List[str] = []
    for match in _CSS_URL_RE.finditer(cleaned):
        url = next((group for group in match.groups() if group is not None), "").strip()
        if url:
            refs.append(url)
    for match in _CSS_IMPORT_STRING_RE.finditer(cleaned):
        url = next((group for group in match.groups() if group is not None), "").strip()
        if url:
            refs.append(url)
    return refs


def _strip_js_comments(code: str) -> str:
    cleaned = re.sub(r"/\*.*?\*/", " ", code or "", flags=re.DOTALL)
    return re.sub(r"(?m)^\s*//.*$", "", cleaned)


def _extract_js_resource_refs(code: str) -> List[str]:
    refs: List[str] = []
    for match in _JS_FETCH_RE.finditer(code):
        refs.append(match.group(2))
    for match in _JS_XHR_GET_RE.finditer(code):
        refs.append(match.group(3))
    for match in _JS_AUDIO_RE.finditer(code):
        refs.append(match.group(2))
    return refs


def _extract_js_import_refs(code: str) -> List[str]:
    """Local module specifiers (resolved relative to the script URL in browsers)."""
    refs: List[str] = []
    candidates: List[str] = []
    for pattern in (_JS_IMPORT_FROM_RE, _JS_IMPORT_SIDE_EFFECT_RE, _JS_IMPORT_DYNAMIC_RE):
        for match in pattern.finditer(code):
            candidates.append(match.group(2))
    for spec in candidates:
        if spec.startswith(("./", "../", "/")) or _JS_LOCAL_SPECIFIER_EXT_RE.search(spec):
            refs.append(spec)
    return refs


def _extract_js_dom_ids(code: str) -> Set[str]:
    refs: Set[str] = set()
    for match in _JS_GET_BY_ID_RE.finditer(code):
        refs.add(match.group(2))
    for match in _JS_QS_ID_RE.finditer(code):
        refs.add(match.group(2))
    return refs


def _extract_dynamic_ids(code: str) -> Set[str]:
    ids: Set[str] = set()
    for match in _JS_DYNAMIC_ID_MARKUP_RE.finditer(code):
        ids.add(match.group(1))
    for match in _JS_DYNAMIC_ID_PROP_RE.finditer(code):
        ids.add(match.group(2))
    for match in _JS_DYNAMIC_ID_ATTR_RE.finditer(code):
        ids.add(match.group(3))
    return ids


def _classify_ref(ref: str, current_rel: str) -> Tuple[str, str]:
    """Classifies a reference relative to the current app-relative file.

    Returns ``(kind, value)`` where kind is one of: ignore, external, api,
    absolute, escape, local.
    """
    raw = (ref or "").strip()
    if not raw or raw.startswith("#"):
        return "ignore", ""
    low = raw.lower()
    if low.startswith(_EXTERNAL_PREFIXES):
        return "external", raw
    if low.startswith(_IGNORED_PREFIXES):
        return "ignore", ""
    if "{{" in raw or "${" in raw or "<%" in raw:
        return "ignore", ""
    try:
        split = urllib.parse.urlsplit(raw)
    except ValueError:
        return "ignore", ""
    if split.scheme or split.netloc:
        return "external", raw
    path_part = split.path
    if not path_part:
        # Query-only references stay on the current page.
        return "ignore", ""
    decoded = urllib.parse.unquote(path_part).replace("\\", "/")
    if decoded.startswith("/"):
        if decoded == "/api" or decoded.startswith("/api/"):
            return "api", raw
        return "absolute", raw
    base_dir = posixpath.dirname(current_rel) if current_rel else ""
    trailing_slash = decoded.endswith("/") or decoded.endswith("/.") or decoded == "."
    joined = posixpath.normpath(posixpath.join(base_dir, decoded))
    if joined == ".." or joined.startswith("../"):
        return "escape", raw
    if joined in (".", ""):
        joined = ""
    if trailing_slash or not joined:
        joined = posixpath.join(joined, "index.html") if joined else "index.html"
    return "local", joined


class _PageParser(HTMLParser):
    """Collects references, inline scripts/styles, metadata, and UI wiring hints."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.refs: List[Tuple[str, str]] = []
        self.base_hrefs: List[str] = []
        self.ids: Set[str] = set()
        self.title_parts: List[str] = []
        self.text_parts: List[str] = []
        self.inline_styles: List[str] = []
        self.style_blocks: List[str] = []
        self.scripts_inline: List[Tuple[bool, str]] = []
        self.scripts_src: List[Tuple[str, bool]] = []
        self.inline_handlers = 0
        self.forms = 0
        self.buttons = 0
        self.inputs = 0
        self.images_missing_alt = 0
        self.lang = ""
        self.has_viewport = False
        self._in_title = False
        self._script_buf: Optional[List[str]] = None
        self._script_module = False
        self._script_is_js = False
        self._style_buf: Optional[List[str]] = None

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = (tag or "").lower()
        attr_map: Dict[str, str] = {}
        for key, value in attrs:
            if key:
                attr_map.setdefault(key.lower(), value if value is not None else "")
        if attr_map.get("id", "").strip():
            self.ids.add(attr_map["id"].strip())
        for key in attr_map:
            if re.fullmatch(r"on[a-z]+", key):
                self.inline_handlers += 1
                break
        if attr_map.get("style", "").strip():
            self.inline_styles.append(attr_map["style"])
        if tag == "html":
            self.lang = attr_map.get("lang", "").strip()
        elif tag == "meta":
            if attr_map.get("name", "").strip().lower() == "viewport" and attr_map.get("content", "").strip():
                self.has_viewport = True
        elif tag == "title":
            self._in_title = True
        elif tag == "base":
            if attr_map.get("href"):
                self.base_hrefs.append(attr_map["href"])
        elif tag in ("a", "area"):
            if attr_map.get("href"):
                self.refs.append(("page", attr_map["href"]))
        elif tag == "link":
            href = attr_map.get("href", "")
            if href:
                if "stylesheet" in attr_map.get("rel", "").lower().split():
                    self.refs.append(("style", href))
                else:
                    self.refs.append(("asset", href))
        elif tag == "script":
            src = attr_map.get("src", "").strip()
            script_type = attr_map.get("type", "").strip().lower()
            is_module = script_type == "module"
            is_js = is_module or script_type in _JS_MIME_TYPES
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
            if attr_map.get("src"):
                self.refs.append(("asset", attr_map["src"]))
            for url in _srcset_urls(attr_map.get("srcset", "")):
                self.refs.append(("asset", url))
            if "alt" not in attr_map:
                self.images_missing_alt += 1
        elif tag == "source":
            if attr_map.get("src"):
                self.refs.append(("asset", attr_map["src"]))
            for url in _srcset_urls(attr_map.get("srcset", "")):
                self.refs.append(("asset", url))
        elif tag == "video":
            for name in ("src", "poster"):
                if attr_map.get(name):
                    self.refs.append(("asset", attr_map[name]))
        elif tag in ("audio", "track", "embed"):
            if attr_map.get("src"):
                self.refs.append(("asset", attr_map["src"]))
        elif tag == "object":
            if attr_map.get("data"):
                self.refs.append(("asset", attr_map["data"]))
        elif tag == "input":
            input_type = attr_map.get("type", "text").strip().lower()
            if input_type != "hidden":
                self.inputs += 1
            if input_type == "image" and attr_map.get("src"):
                self.refs.append(("asset", attr_map["src"]))
        elif tag == "button":
            self.buttons += 1
        elif tag == "form":
            self.forms += 1
            action = attr_map.get("action", "").strip()
            if action:
                self.refs.append(("form", action))
        elif tag in ("iframe", "frame"):
            if attr_map.get("src"):
                self.refs.append(("page", attr_map["src"]))
        elif tag in ("use", "image"):
            href = attr_map.get("href") or attr_map.get("xlink:href") or ""
            if href:
                self.refs.append(("asset", href))

    def handle_endtag(self, tag: str) -> None:
        tag = (tag or "").lower()
        if tag == "title":
            self._in_title = False
        elif tag == "script":
            if self._script_buf is not None:
                if self._script_is_js:
                    self.scripts_inline.append((self._script_module, "".join(self._script_buf)))
                self._script_buf = None
                self._script_is_js = False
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


class _LocalSiteServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _make_site_handler(webapp_host: Any, slug: str):
    class _Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            try:
                parsed = urllib.parse.urlsplit(self.path)
                rel = urllib.parse.unquote(parsed.path).lstrip("/") or "index.html"
                if rel.endswith("/"):
                    rel += "index.html"
                resolved = webapp_host.resolve_app_file(slug, rel)
            except Exception:
                resolved = None
            if not resolved:
                body = b'{"error": "Not found"}'
                self.send_response(404)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            fpath, mime = resolved
            try:
                data = fpath.read_bytes()
            except OSError:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            ctype = (
                f"{mime}; charset=utf-8"
                if mime.startswith("text/") or "json" in mime or "javascript" in mime
                else mime
            )
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_HEAD(self) -> None:
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return _Handler


@contextmanager
def _local_site_server(webapp_host: Any, slug: str) -> Iterator[str]:
    server = _LocalSiteServer(("127.0.0.1", 0), _make_site_handler(webapp_host, slug))
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.05},
        daemon=True,
    )
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


_PROOT_PW_CACHE: Optional[bool] = None


def _local_playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


def _map_proot_path(path_str: str) -> str:
    p = str(path_str or "")
    if p.startswith("/data/user/0/"):
        return "/data/data/" + p[len("/data/user/0/"):]
    return p


def _unmap_proot_path(path_str: str) -> str:
    p = str(path_str or "")
    if p.startswith("/data/data/"):
        return "/data/user/0/" + p[len("/data/data/"):]
    return p


def _proot_rootfs_dir() -> Optional[Path]:
    import shutil as _shutil

    exe = _shutil.which("proot-distro")
    if not exe:
        return None
    prefix = Path(exe).resolve().parent.parent
    base = prefix / "var" / "lib" / "proot-distro"
    for candidate in (
        base / "containers" / "ubuntu" / "rootfs",
        base / "installed-rootfs" / "ubuntu",
    ):
        if candidate.is_dir():
            return candidate
    return None


def _proot_playwright_available() -> bool:
    """Detects Playwright + Chromium (and its shared libs) in the device's proot Ubuntu rootfs.

    This inspects the rootfs files directly so it stays instantaneous and never
    blocks HTTP handlers on a proot login.
    """
    global _PROOT_PW_CACHE
    if _PROOT_PW_CACHE is not None:
        return _PROOT_PW_CACHE
    _PROOT_PW_CACHE = False
    try:
        rootfs = _proot_rootfs_dir()
        if rootfs is None:
            return False
        has_pw = bool(
            list(rootfs.glob("usr/local/lib/python*/dist-packages/playwright"))
            + list(rootfs.glob("usr/lib/python*/dist-packages/playwright"))
        )
        has_chrome = bool(
            list(rootfs.glob("root/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux-*/chrome-headless-shell"))
            + list(rootfs.glob("root/.cache/ms-playwright/chromium-*/chrome-linux*/chrome"))
        )
        lib_dir = rootfs / "usr" / "lib" / "aarch64-linux-gnu"
        required_libs = ("libatk-1.0.so.0", "libatk-bridge-2.0.so.0", "libnss3.so", "libgbm.so.1", "libxkbcommon.so.0", "libasound.so.2")
        libs_ok = all((lib_dir / name).exists() for name in required_libs)
        _PROOT_PW_CACHE = has_pw and has_chrome and libs_ok
    except Exception:
        _PROOT_PW_CACHE = False
    return _PROOT_PW_CACHE


def _playwright_available() -> bool:
    return _local_playwright_available() or _proot_playwright_available()


def _run_playwright_probe_via_proot(
    base_url: str,
    slug: str,
    screenshot_dir: Optional[Path] = None,
    page_paths: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Runs the Playwright probe inside proot Ubuntu when the host Python lacks Playwright."""
    global _PROOT_PW_CACHE
    try:
        import shlex
        import shutil as _shutil
        import subprocess as _sp

        if not _shutil.which("proot-distro"):
            return {
                "available": False, "checked": False, "reason": "playwright_not_installed",
                "errors": [], "warnings": [],
            }
        server_ethos = _map_proot_path(str(Path(__file__).resolve().parents[2] / "ethos"))
        payload = {
            "base_url": base_url,
            "slug": slug,
            "screenshot_dir": _map_proot_path(str(screenshot_dir)) if screenshot_dir is not None else "",
            "page_paths": list(page_paths or []),
        }
        inner = f"cd /tmp && PYTHONPATH={shlex.quote(server_ethos)} python3 -m agent.playwright_probe_runner"
        proc = _sp.run(
            ["proot-distro", "login", "ubuntu", "--", "sh", "-c", inner],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True, text=True, timeout=150,
        )
        if proc.returncode != 0:
            return {
                "available": False, "checked": False, "reason": "playwright_bridge_failed",
                "detail": ((proc.stderr or proc.stdout or "")[:300]), "errors": [], "warnings": [],
            }
        try:
            data = json.loads(proc.stdout or "{}")
        except ValueError:
            return {
                "available": False, "checked": False, "reason": "playwright_bridge_bad_output",
                "detail": (proc.stdout or "")[:300], "errors": [], "warnings": [],
            }
        if isinstance(data, dict) and isinstance(data.get("screenshots"), list):
            data["screenshots"] = [_unmap_proot_path(p) for p in data["screenshots"]]
        if isinstance(data, dict) and data.get("reason") == "browser_launch_failed":
            # Remember a broken Chromium launch for this process so later
            # verifications go straight to the Node DOM fallback.
            _PROOT_PW_CACHE = False
        return data
    except Exception as exc:
        return {
            "available": False, "checked": False, "reason": "playwright_bridge_failed",
            "detail": str(exc)[:300], "errors": [], "warnings": [],
        }


_PW_METRICS_JS = r"""() => {
  const doc = document;
  const root = doc.documentElement;
  const innerWidth = window.innerWidth || 0;
  const scrollWidth = Math.max(root ? root.scrollWidth : 0, doc.body ? doc.body.scrollWidth : 0);
  const overflowing = [];
  if (scrollWidth > innerWidth + 2) {
    for (const el of doc.querySelectorAll('body *')) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0 && (r.right > innerWidth + 2 || r.left < -2)) {
        const style = getComputedStyle(el);
        if (style.visibility === 'hidden' || style.display === 'none') continue;
        overflowing.push({
          tag: el.tagName.toLowerCase(),
          id: el.id || '',
          cls: String(el.className || '').slice(0, 60),
          left: Math.round(r.left),
          right: Math.round(r.right),
          width: Math.round(r.width),
        });
        if (overflowing.length >= 8) break;
      }
    }
  }
  const labelOf = (el) => (
    el.getAttribute('aria-label') || el.getAttribute('title') ||
    (el.innerText || '').trim() || (el.tagName === 'INPUT' ? (el.value || '') : '') ||
    el.getAttribute('alt') || ''
  ).trim();
  const controlsWithoutName = [];
  for (const el of doc.querySelectorAll('button, a[href], [role="button"], input[type="button"], input[type="submit"]')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    if (!labelOf(el)) controlsWithoutName.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : ''));
    if (controlsWithoutName.length >= 8) break;
  }
  const inputsWithoutLabel = [];
  for (const el of doc.querySelectorAll('input:not([type="hidden"]):not([type="submit"]):not([type="button"]):not([type="reset"]), textarea, select')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    let hasLabel = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') ||
      el.getAttribute('placeholder') || el.getAttribute('title') || el.closest('label');
    if (!hasLabel && el.id) {
      try { hasLabel = doc.querySelector('label[for="' + CSS.escape(el.id) + '"]'); } catch (e) {}
    }
    if (!hasLabel) inputsWithoutLabel.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : ''));
    if (inputsWithoutLabel.length >= 8) break;
  }
  const imgs = Array.from(doc.querySelectorAll('img'));
  const imgsMissingAlt = imgs.filter((i) => !i.hasAttribute('alt')).map((i) => i.getAttribute('src') || '').slice(0, 8);
  return {
    title: doc.title || '',
    lang: (root && root.getAttribute('lang')) || '',
    text_length: doc.body ? (doc.body.innerText || '').trim().length : 0,
    scroll_width: scrollWidth,
    inner_width: innerWidth,
    body_width: doc.body ? Math.round(doc.body.getBoundingClientRect().width) : 0,
    buttons: doc.querySelectorAll('button').length,
    inputs: doc.querySelectorAll('input, textarea, select').length,
    links: doc.querySelectorAll('a[href]').length,
    forms: doc.querySelectorAll('form').length,
    overflowing: overflowing,
    a11y: {
      lang: (root && root.getAttribute('lang')) || '',
      title: doc.title || '',
      images: imgs.length,
      images_missing_alt: imgsMissingAlt,
      controls_without_name: controlsWithoutName,
      inputs_without_label: inputsWithoutLabel,
      headings: doc.querySelectorAll('h1,h2,h3,h4,h5,h6').length,
    },
  };
}"""


_PW_INTERACTIVE_JS = r"""() => {
  const uniq = (el) => {
    if (el.id) return '#' + CSS.escape(el.id);
    const tag = el.tagName.toLowerCase();
    for (const a of ['name', 'type', 'aria-label', 'role', 'data-toggle']) {
      const v = el.getAttribute(a);
      if (v) {
        const sel = tag + '[' + a + '="' + String(v).replace(/"/g, '\\"') + '"]';
        if (document.querySelectorAll(sel).length === 1) return sel;
      }
    }
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur !== document.body) {
      let part = cur.tagName.toLowerCase();
      if (cur.id) { parts.unshift('#' + CSS.escape(cur.id)); break; }
      const sib = cur.parentElement ? Array.from(cur.parentElement.children).filter((c) => c.tagName === cur.tagName) : [];
      if (sib.length > 1) part += ':nth-of-type(' + (sib.indexOf(cur) + 1) + ')';
      parts.unshift(part);
      cur = cur.parentElement;
    }
    return parts.join(' > ');
  };
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const buttons = [];
  for (const el of document.querySelectorAll('button, [role="button"], input[type="button"], summary, [aria-expanded], [aria-haspopup], .menu-toggle, [data-toggle]')) {
    if (!visible(el) || el.disabled) continue;
    if (el.tagName.toLowerCase() === 'button' && (el.getAttribute('type') || '').toLowerCase() === 'submit' && el.closest('form')) continue;
    const sel = uniq(el);
    if (buttons.some((b) => b.selector === sel)) continue;
    buttons.push({
      selector: sel,
      text: (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().slice(0, 60),
      aria_expanded: el.hasAttribute('aria-expanded'),
    });
    if (buttons.length >= 6) break;
  }
  const links = [];
  for (const el of document.querySelectorAll('a[href]')) {
    if (!visible(el)) continue;
    const href = el.getAttribute('href') || '';
    if (!href || href.startsWith('#') || /^(https?:|mailto:|tel:|javascript:)/i.test(href)) continue;
    const sel = uniq(el);
    if (!links.some((l) => l.selector === sel)) links.push({ selector: sel, href: href.slice(0, 160) });
    if (links.length >= 4) break;
  }
  const inputs = [];
  for (const el of document.querySelectorAll('input:not([type="hidden"]):not([type="submit"]):not([type="button"]):not([type="reset"]):not([type="file"]), textarea')) {
    if (!visible(el) || el.disabled || el.readOnly) continue;
    const sel = uniq(el);
    if (!inputs.some((i) => i.selector === sel)) {
      inputs.push({ selector: sel, type: (el.getAttribute('type') || el.tagName.toLowerCase()).toLowerCase() });
    }
    if (inputs.length >= 4) break;
  }
  const selects = [];
  for (const el of document.querySelectorAll('select')) {
    if (!visible(el) || el.disabled) continue;
    selects.push({ selector: uniq(el) });
    if (selects.length >= 2) break;
  }
  const forms = [];
  for (const form of document.querySelectorAll('form')) {
    if (!visible(form)) continue;
    const fields = [];
    for (const el of form.querySelectorAll('input:not([type="hidden"]):not([type="submit"]):not([type="button"]):not([type="reset"]):not([type="file"]), textarea')) {
      if (!visible(el) || el.disabled || el.readOnly) continue;
      const sel = uniq(el);
      if (!fields.some((f) => f.selector === sel)) {
        fields.push({ selector: sel, type: (el.getAttribute('type') || el.tagName.toLowerCase()).toLowerCase() });
      }
      if (fields.length >= 6) break;
    }
    let submitSel = '';
    const submitEl = form.querySelector('button[type="submit"], button:not([type]), input[type="submit"]');
    if (submitEl && visible(submitEl)) submitSel = uniq(submitEl);
    forms.push({ selector: uniq(form), fields: fields, submit: submitSel });
    if (forms.length >= 2) break;
  }
  return { buttons: buttons, links: links, inputs: inputs, selects: selects, forms: forms };
}"""


def _run_playwright_probe(
    base_url: str,
    slug: str,
    screenshot_dir: Optional[Path] = None,
    page_paths: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Renders the site in headless Chromium: console/network errors, overflow,
    accessibility, desktop/mobile screenshots and real click/form/navigation interactions."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return _run_playwright_probe_via_proot(base_url, slug, screenshot_dir, page_paths)
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    screenshots: List[str] = []
    metrics: Dict[str, Any] = {}
    accessibility: Dict[str, Any] = {}
    interactions: Dict[str, Any] = {
        "clicks_tested": 0, "forms_tested": 0, "inputs_tested": 0,
        "links_clicked": 0, "menus_toggled": 0, "skipped": 0,
    }
    seen: Set[Tuple[str, str]] = set()

    def add(target: List[Dict[str, Any]], code: str, path: str, message: str, viewport: str, **extra: Any) -> None:
        key = (code, f"{str(path)[:200]}|{message[:120]}")
        if key in seen or len(target) >= 60:
            return
        seen.add(key)
        item: Dict[str, Any] = {
            "code": code, "path": str(path)[:300],
            "message": message[:300], "viewport": viewport,
        }
        item.update({k: v for k, v in extra.items() if v})
        target.append(item)

    def is_local(url: str) -> bool:
        try:
            return urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost")
        except Exception:
            return False

    def rel_from_url(url: str) -> str:
        try:
            path = urllib.parse.urlsplit(url).path.lstrip("/")
            return path or "index.html"
        except Exception:
            return "index.html"

    urls: List[Tuple[str, str]] = [("index.html", base_url)]
    for rel in list(page_paths or []):
        clean = str(rel or "").lstrip("/")
        if clean and clean != "index.html" and len(urls) < 8:
            urls.append((clean, urllib.parse.urljoin(base_url, urllib.parse.quote(clean, safe="/"))))

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            try:
                for name, viewport in (
                    ("desktop", {"width": 1280, "height": 800}),
                    ("mobile", {"width": 390, "height": 844}),
                ):
                    context = browser.new_context(viewport=viewport, locale="ar")
                    try:
                        page = context.new_page()
                        state = {"phase": "load", "path": "index.html", "vp": name}

                        def on_console(msg: Any) -> None:
                            try:
                                if msg.type == "error":
                                    text = str(msg.text)
                                    if state["phase"] == "form" and "Failed to load resource" in text:
                                        # A static site's form endpoint may not exist locally;
                                        # only real JS errors matter during form interaction.
                                        return
                                    add(errors, "browser_console_error", state["path"], text, state["vp"], phase=state["phase"])
                            except Exception:
                                pass

                        def on_pageerror(exc: Any) -> None:
                            try:
                                code = "browser_interaction_error" if state["phase"] in ("click", "form", "input") else "browser_page_error"
                                add(errors, code, state["path"], str(exc), state["vp"], phase=state["phase"])
                            except Exception:
                                pass

                        def on_requestfailed(request: Any) -> None:
                            try:
                                if state["phase"] == "form":
                                    return
                                url = str(request.url)
                                if is_local(url):
                                    failure = getattr(request, "failure", "") or "failed"
                                    add(errors, "browser_request_failed", rel_from_url(url), f"فشل تحميل المورد: {failure}", state["vp"], phase=state["phase"])
                                elif not url.startswith(("data:", "blob:")):
                                    add(warnings, "external_resource_failed", rel_from_url(url), "تعذر تحميل مورد خارجي (قد تكون الشبكة غير متاحة).", state["vp"])
                            except Exception:
                                pass

                        def on_response(resp: Any) -> None:
                            try:
                                if state["phase"] == "form":
                                    return
                                url = str(resp.url)
                                if (
                                    resp.status >= 400 and is_local(url)
                                    and not url.split("?", 1)[0].rstrip("/").endswith("/favicon.ico")
                                ):
                                    add(errors, "browser_http_error", rel_from_url(url), f"استجابة HTTP {resp.status} من الموقع.", state["vp"], phase=state["phase"])
                            except Exception:
                                pass

                        def on_dialog(dialog: Any) -> None:
                            try:
                                dialog.dismiss()
                            except Exception:
                                pass

                        page.on("console", on_console)
                        page.on("pageerror", on_pageerror)
                        page.on("requestfailed", on_requestfailed)
                        page.on("response", on_response)
                        page.on("dialog", on_dialog)

                        def safe_goto(target_url: str, idle: bool = True) -> None:
                            page.goto(target_url, wait_until="load", timeout=12000)
                            if idle:
                                try:
                                    page.wait_for_load_state("networkidle", timeout=350)
                                except Exception:
                                    pass
                            page.wait_for_timeout(60)

                        for rel, url in urls:
                            state["phase"] = "load"
                            state["path"] = rel
                            try:
                                safe_goto(url, idle=(rel == "index.html"))
                            except Exception as exc:
                                add(errors, "browser_load_failed", rel, f"فشل تحميل الصفحة في المتصفح: {str(exc)[:160]}", name)
                                continue
                            try:
                                info = page.evaluate(_PW_METRICS_JS)
                            except Exception as exc:
                                add(warnings, "browser_metrics_failed", rel, f"تعذر قياس الصفحة: {str(exc)[:120]}", name)
                                info = {}
                            if info:
                                metrics[f"{name}:{rel}"] = info
                                if info.get("text_length", 0) == 0:
                                    add(warnings, "browser_no_visible_text", rel, "لا يظهر نص بعد معالجة JavaScript.", name)
                                if int(info.get("inner_width") or 0) and int(info.get("scroll_width") or 0) > int(info["inner_width"]) + 2:
                                    offenders = info.get("overflowing") or []
                                    offender_text = ", ".join(
                                        f"{o.get('tag', '')}{('#' + o['id']) if o.get('id') else ''}"
                                        for o in offenders[:4]
                                    )
                                    add(
                                        errors, "layout_horizontal_overflow", rel,
                                        f"محتوى الصفحة أوسع من الشاشة ({info.get('scroll_width')}px > {info.get('inner_width')}px) مما يسبب تمريراً أفقياً."
                                        + (f" العناصر: {offender_text}" if offender_text else ""),
                                        name,
                                        overflow_px=int(info.get("scroll_width", 0)) - int(info.get("inner_width", 0)),
                                    )
                                a11y = info.get("a11y") or {}
                                accessibility.setdefault(rel, a11y)
                                if not a11y.get("lang"):
                                    add(warnings, "a11y_missing_lang", rel, "وسم <html> يفتقر إلى سمة lang لتحديد لغة الصفحة.", name)
                                if not a11y.get("title"):
                                    add(warnings, "a11y_missing_title", rel, "الصفحة تفتقر إلى عنوان <title> وصفي.", name)
                                missing_alt = a11y.get("images_missing_alt") or []
                                if missing_alt:
                                    add(warnings, "a11y_image_missing_alt", rel, f"صور بدون نص بديل alt: {', '.join(str(x) for x in missing_alt[:4])}", name)
                                unnamed = a11y.get("controls_without_name") or []
                                if unnamed:
                                    add(warnings, "a11y_control_without_name", rel, f"أزرار أو روابط بدون اسم وصول: {', '.join(str(x) for x in unnamed[:4])}", name)
                                unlabeled = a11y.get("inputs_without_label") or []
                                if unlabeled:
                                    add(warnings, "a11y_input_without_label", rel, f"حقول إدخال بدون تسمية أو aria-label: {', '.join(str(x) for x in unlabeled[:4])}", name)
                            if screenshot_dir is not None and rel == "index.html":
                                try:
                                    out_dir = Path(screenshot_dir)
                                    out_dir.mkdir(parents=True, exist_ok=True)
                                    out_path = out_dir / f"{slug}-{name}.png"
                                    page.screenshot(path=str(out_path), full_page=True)
                                    screenshots.append(str(out_path))
                                except Exception as exc:
                                    add(warnings, "browser_screenshot_failed", rel, str(exc)[:120], name)

                        # Real interactions on the entry page (desktop viewport; mobile
                        # still gets rendering, overflow and accessibility checks).
                        if name != "desktop":
                            continue
                        state["phase"] = "load"
                        state["path"] = "index.html"
                        try:
                            safe_goto(base_url)
                            specs = page.evaluate(_PW_INTERACTIVE_JS) or {}
                        except Exception as exc:
                            add(warnings, "browser_interaction_discovery_failed", "index.html", str(exc)[:140], name)
                            specs = {}

                        def at_base() -> bool:
                            try:
                                return page.url.split("?", 1)[0].split("#", 1)[0] == base_url
                            except Exception:
                                return False

                        def run_interaction(phase: str, fn: Any, *, reload_first: bool = False) -> bool:
                            state["phase"] = phase
                            state["path"] = "index.html"
                            try:
                                if reload_first or not at_base():
                                    safe_goto(base_url, idle=False)
                            except Exception:
                                interactions["skipped"] += 1
                                state["phase"] = "load"
                                return False
                            try:
                                fn()
                                page.wait_for_timeout(90)
                                return True
                            except Exception:
                                interactions["skipped"] += 1
                                return False
                            finally:
                                state["phase"] = "load"

                        for btn in (specs.get("buttons") or []):
                            selector = btn.get("selector")
                            if not selector:
                                continue
                            ok = run_interaction("click", lambda s=selector: page.locator(s).first.click(timeout=1500))
                            if ok:
                                interactions["clicks_tested"] += 1
                                if btn.get("aria_expanded"):
                                    interactions["menus_toggled"] += 1

                        for inp in (specs.get("inputs") or [])[:2]:
                            selector = inp.get("selector")
                            if not selector:
                                continue
                            value = "test@example.com" if inp.get("type") == "email" else "test"
                            ok = run_interaction("input", lambda s=selector, v=value: page.locator(s).first.fill(v, timeout=1500))
                            if ok:
                                interactions["inputs_tested"] += 1

                        for sel in (specs.get("selects") or [])[:1]:
                            selector = sel.get("selector")
                            if not selector:
                                continue
                            def pick(s: str = selector) -> None:
                                loc = page.locator(s).first
                                options = loc.locator("option")
                                if options.count() > 1:
                                    loc.select_option(index=1, timeout=1200)
                            if run_interaction("input", pick):
                                interactions["inputs_tested"] += 1

                        for link in (specs.get("links") or [])[:2]:
                            selector = link.get("selector")
                            if not selector:
                                continue
                            ok = run_interaction(
                                "click", lambda s=selector: page.locator(s).first.click(timeout=1500),
                                reload_first=True,
                            )
                            if ok:
                                interactions["links_clicked"] += 1

                        for form in (specs.get("forms") or [])[:2]:
                            def submit_form(spec: Dict[str, Any] = form) -> None:
                                for field in spec.get("fields") or []:
                                    ftype = field.get("type") or "text"
                                    val = "test@example.com" if ftype == "email" else ("1234567890" if ftype == "tel" else "test")
                                    page.locator(field["selector"]).first.fill(val, timeout=1200)
                                submit_sel = spec.get("submit")
                                if submit_sel:
                                    page.locator(submit_sel).first.click(timeout=1500)
                                else:
                                    page.locator(spec["selector"]).first.evaluate("f => (f.requestSubmit ? f.requestSubmit() : f.submit())")
                            if run_interaction("form", submit_form, reload_first=True):
                                interactions["forms_tested"] += 1
                    finally:
                        try:
                            context.close()
                        except Exception:
                            pass
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as exc:
        return {
            "available": False, "checked": False, "reason": "browser_launch_failed",
            "detail": str(exc)[:200], "errors": [], "warnings": [],
        }
    return {
        "available": True, "checked": True, "visual": True, "engine": "playwright-chromium",
        "errors": errors, "warnings": warnings, "screenshots": screenshots, "metrics": metrics,
        "interactions": interactions, "accessibility": accessibility,
    }


def _run_node_dom_probe(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Runs the dependency-free Node DOM interaction fallback when Playwright is absent."""
    import json as _json
    import shutil as _shutil
    import subprocess as _subprocess

    node_bin = _shutil.which("node")
    script = Path(__file__).with_name("dom_probe.mjs")
    if not node_bin or not script.is_file():
        return {
            "available": False, "checked": False, "reason": "node_not_available",
            "errors": [], "warnings": [],
        }
    try:
        proc = _subprocess.run(
            [node_bin, str(script)],
            input=_json.dumps(payload, ensure_ascii=False),
            capture_output=True, text=True, timeout=25,
        )
    except Exception as exc:
        return {
            "available": False, "checked": False, "reason": "node_probe_failed",
            "detail": str(exc)[:160], "errors": [], "warnings": [],
        }
    if proc.returncode != 0:
        return {
            "available": False, "checked": False, "reason": "node_probe_failed",
            "detail": (proc.stderr or proc.stdout or "")[:200], "errors": [], "warnings": [],
        }
    try:
        data = _json.loads(proc.stdout or "{}")
    except ValueError:
        return {
            "available": False, "checked": False, "reason": "node_probe_bad_output",
            "detail": (proc.stdout or "")[:200], "errors": [], "warnings": [],
        }
    data.setdefault("available", True)
    data.setdefault("checked", True)
    data["visual"] = False
    data["engine"] = "node-dom-fallback"
    return data


class _SiteVerifier:
    def __init__(
        self,
        webapp_host: Any,
        slug: str,
        base_url: str,
        screenshot_dir: Optional[Path] = None,
    ) -> None:
        self.webapp_host = webapp_host
        self.slug = slug
        self.base_url = base_url
        self.screenshot_dir = screenshot_dir
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.errors: List[Dict[str, Any]] = []
        self.warnings: List[Dict[str, Any]] = []
        self._error_keys: Set[Tuple[str, str]] = set()
        self._warning_keys: Set[Tuple[str, str, str]] = set()
        self.files: Dict[str, Dict[str, Any]] = {}
        self.pages_info: Dict[str, Dict[str, Any]] = {}
        self.assets: Set[str] = set()
        self.styles: Set[str] = set()
        self.scripts: Set[str] = set()
        self.external: List[str] = []
        self._external_seen: Set[str] = set()
        self.module_scripts: Set[str] = set()
        self._pending_pages: deque[str] = deque()
        self._pending_styles: deque[str] = deque()
        self._queued: Set[str] = set()
        self._processed_pages: Set[str] = set()
        self._processed_styles: Set[str] = set()
        self._js_refs_seen: Set[Tuple[str, str]] = set()
        self._known_ids: Set[str] = set()
        self._dom_id_candidates: List[Tuple[str, str, str]] = []
        self.refs_checked = 0
        self.missing_refs = 0
        self.event_handlers = 0
        self.forms = 0
        self.buttons = 0
        self.inputs = 0
        self.images_missing_alt = 0
        self._limits_warned: Set[str] = set()

    def add_error(self, code: str, path: str, message: str, **extra: Any) -> None:
        key = (code, path)
        if key in self._error_keys or len(self.errors) >= _MAX_ERRORS:
            return
        self._error_keys.add(key)
        item: Dict[str, Any] = {"code": code, "path": path, "message": message}
        item.update({k: v for k, v in extra.items() if v})
        self.errors.append(item)

    def add_warning(self, code: str, path: str, message: str, **extra: Any) -> None:
        detail = str(extra.get("detail") or "")
        key = (code, path, detail)
        if key in self._warning_keys or len(self.warnings) >= _MAX_WARNINGS:
            return
        self._warning_keys.add(key)
        item: Dict[str, Any] = {"code": code, "path": path, "message": message}
        item.update({k: v for k, v in extra.items() if v})
        self.warnings.append(item)

    def _warn_limit_once(self, kind: str, message: str) -> None:
        if kind not in self._limits_warned:
            self._limits_warned.add(kind)
            self.add_warning(f"{kind}_limit_reached", "", message, detail=kind)

    def _fetch(self, rel: str) -> Dict[str, Any]:
        if rel in self.files:
            return self.files[rel]
        url = self.base_url + urllib.parse.quote(rel, safe="/@")
        req = urllib.request.Request(url, headers={"User-Agent": "Ethos-SiteVerifier/1.0"})
        try:
            with self.opener.open(req, timeout=5.0) as resp:
                raw = resp.read(_MAX_BODY_BYTES + 1)
                entry: Dict[str, Any] = {
                    "status": int(getattr(resp, "status", 200)),
                    "content_type": resp.headers.get("Content-Type", ""),
                    "body": raw[:_MAX_BODY_BYTES],
                    "truncated": len(raw) > _MAX_BODY_BYTES,
                }
        except urllib.error.HTTPError as exc:
            try:
                exc.read(2048)
            except Exception:
                pass
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            entry = {"status": int(exc.code), "content_type": "", "body": b"", "truncated": False}
        except Exception as exc:
            entry = {
                "status": 0, "content_type": "", "body": b"", "truncated": False,
                "transport_error": str(exc)[:160],
            }
        self.files[rel] = entry
        return entry

    def _register(self, rel: str, res: Dict[str, Any]) -> None:
        if res.get("status") != 200 or "role" in res:
            return
        size = len(res.get("body") or b"")
        if size == 0:
            self.add_warning("empty_file", rel, "الملف موجود لكنه فارغ (0 بايت).", detail="empty")
        ext = posixpath.splitext(rel)[1].lower()
        ctype = (res.get("content_type") or "").lower()
        if ext in (".html", ".htm") or ctype.startswith("text/html"):
            res["role"] = "page"
            if rel not in self._queued:
                self._queued.add(rel)
                self._pending_pages.append(rel)
        elif ext == ".css" or ctype.startswith("text/css"):
            res["role"] = "style"
            self.styles.add(rel)
            if rel not in self._queued:
                self._queued.add(rel)
                self._pending_styles.append(rel)
        elif ext in (".js", ".mjs") or "javascript" in ctype:
            res["role"] = "script"
            self.scripts.add(rel)
        else:
            res["role"] = "asset"
            self.assets.add(rel)

    def _resolve_and_check(
        self,
        raw_ref: str,
        current_rel: str,
        kind: str,
        source: str,
        module_target: bool = False,
    ) -> None:
        classification, value = _classify_ref(raw_ref, current_rel)
        if classification in ("ignore", "api"):
            return
        self.refs_checked += 1
        if classification == "external":
            if value not in self._external_seen and len(self.external) < 200:
                self._external_seen.add(value)
                self.external.append(value)
            return
        if classification == "absolute":
            self.missing_refs += 1
            self.add_error(
                "root_absolute_path", value,
                "مسار جذري مطلق غير مدعوم في المواقع المستضافة (تعمل فقط تحت /apps/<slug>/). "
                "استخدم مساراً نسبياً مثل css/styles.css أو js/app.js أو ../assets/...",
                source=source, ref=raw_ref[:200], kind=kind,
            )
            return
        if classification == "escape":
            self.missing_refs += 1
            self.add_error(
                "path_escape", value,
                "المرجع يخرج خارج مجلد الموقع عبر ../ وهو مرفوض.",
                source=source, ref=raw_ref[:200], kind=kind,
            )
            return
        target = value
        if target not in self.files and len(self.files) >= _MAX_FILES:
            self._warn_limit_once("file", f"تم بلوغ حد فحص {_MAX_FILES} ملف؛ بعض المراجع لم تُفحص.")
            self.missing_refs += 1
            return
        res = self._fetch(target)
        if res.get("status") != 200:
            self.missing_refs += 1
            code = _KIND_ERROR_CODES.get(kind, "missing_asset")
            hint = ""
            if kind == "page" and "." not in posixpath.basename(target):
                hint = " (للمجلدات استخدم رابطاً منتهياً بشرطة مثل pages/about/)"
            if res.get("status") == 0:
                msg = f"تعذر الوصول إلى {target}: {res.get('transport_error', 'no response')}"
            else:
                msg = f"المرجع {raw_ref!r} لا يوجد داخل الموقع (HTTP {res.get('status')}).{hint}"
            self.add_error(code, target, msg, source=source, ref=raw_ref[:200], kind=kind)
            return
        self._register(target, res)
        if module_target and posixpath.splitext(target)[1].lower() in (".js", ".mjs"):
            self.module_scripts.add(target)

    def _process_style(self, rel: str) -> None:
        res = self.files.get(rel)
        if not res or res.get("status") != 200:
            return
        text = res["body"].decode("utf-8", errors="replace")
        for issue in verify_ui_content(text, ".css"):
            self.add_error("css_syntax_error", rel, issue)
        for ref in _extract_css_refs(text):
            self._resolve_and_check(ref, rel, "css_resource", rel)

    def _process_page(self, rel: str) -> None:
        res = self.files.get(rel)
        if not res or res.get("status") != 200:
            return
        text = res["body"].decode("utf-8", errors="replace")
        if not text.strip():
            self.add_error("empty_page", rel, "الصفحة فارغة تماماً (0 بايت).")
            self.pages_info[rel] = {
                "title": "", "lang": "", "viewport": False, "visible_text_chars": 0,
                "scripts": 0, "stylesheets": 0, "forms": 0, "buttons": 0,
                "inputs": 0, "event_handlers": 0,
            }
            return
        for issue in verify_ui_content(text, ".html"):
            self.add_error("html_syntax_error", rel, issue)
        parser = _PageParser()
        try:
            parser.feed(text)
            parser.close()
        except Exception as exc:
            self.add_error("html_parse_error", rel, f"تعذر تحليل HTML: {str(exc)[:160]}")
            return

        for base in parser.base_hrefs:
            base_kind, base_val = _classify_ref(base, rel)
            if base_kind == "absolute":
                self.add_error(
                    "root_absolute_path", base_val,
                    "<base href> بمسار جذري مطلق يكسر الموقع تحت /apps/<slug>/؛ استخدم مسارات نسبية.",
                    source=rel, ref=base[:200], kind="base",
                )
            elif base_kind == "local":
                self.add_warning(
                    "base_tag_present", rel,
                    f"<base href={base!r}> قد يغيّر دلالة المسارات النسبية؛ تحقق من الروابط.",
                    detail=base,
                )

        for kind, raw_ref in parser.refs:
            self._resolve_and_check(raw_ref, rel, kind, rel)
        for css in parser.inline_styles + parser.style_blocks:
            for cref in _extract_css_refs(css):
                self._resolve_and_check(cref, rel, "css_resource", rel)

        title = re.sub(r"\s+", " ", " ".join(parser.title_parts)).strip()
        if not title:
            self.add_warning("missing_title", rel, "الصفحة لا تحتوي على <title> غير فارغ.", detail="title")
        visible = re.sub(r"\s+", " ", " ".join(parser.text_parts)).strip()
        if not visible:
            self.add_warning("no_visible_text", rel, "لا يوجد نص مرئي في HTML (قد يعتمد الموقع على JavaScript فقط).", detail="text")
        if not parser.has_viewport:
            self.add_warning(
                "missing_viewport", rel,
                'أضف <meta name="viewport" content="width=device-width, initial-scale=1"> لدعم الجوال.',
                detail="viewport",
            )
        if not parser.lang:
            self.add_warning("missing_lang", rel, 'أضف سمة lang على <html> (مثل lang="ar" أو lang="en").', detail="lang")
        if parser.images_missing_alt:
            self.add_warning(
                "images_missing_alt", rel,
                f"{parser.images_missing_alt} صورة بدون alt؛ أضف نصاً بديلاً لتحسين الوصول.",
                detail=str(parser.images_missing_alt),
            )
        self.forms += parser.forms
        self.buttons += parser.buttons
        self.inputs += parser.inputs
        self.images_missing_alt += parser.images_missing_alt
        self.event_handlers += parser.inline_handlers

        scripts_code: List[Tuple[str, str, bool, str]] = []
        for is_module, code in parser.scripts_inline:
            scripts_code.append((f"{rel}#inline-script", code, is_module, rel))
        for src, is_module in parser.scripts_src:
            cls, target = _classify_ref(src, rel)
            if cls != "local":
                continue
            if is_module:
                self.module_scripts.add(target)
            sres = self.files.get(target)
            if sres and sres.get("status") == 200:
                scripts_code.append((target, sres["body"].decode("utf-8", errors="replace"), is_module, target))

        dynamic_ids: Set[str] = set(parser.ids)
        for _label, code, _is_module, _base in scripts_code:
            dynamic_ids |= _extract_dynamic_ids(code)
        self._known_ids |= dynamic_ids

        for label, code, _is_module, script_base in scripts_code:
            if not code.strip():
                continue
            cleaned = _strip_js_comments(code)
            self.event_handlers += len(_JS_EVENT_RE.findall(cleaned))
            for ref in _extract_js_resource_refs(cleaned):
                key = (rel, ref)
                if key in self._js_refs_seen:
                    continue
                self._js_refs_seen.add(key)
                self._resolve_and_check(ref, rel, "js_resource", label)
            for spec in _extract_js_import_refs(cleaned):
                key = (f"{label}\0{script_base}", spec)
                if key in self._js_refs_seen:
                    continue
                self._js_refs_seen.add(key)
                self._resolve_and_check(spec, script_base, "js_resource", label, module_target=True)
            for dom_id in sorted(_extract_js_dom_ids(cleaned)):
                if dom_id in dynamic_ids:
                    continue
                self._dom_id_candidates.append((rel, label, dom_id))

        self.pages_info[rel] = {
            "title": title,
            "lang": parser.lang,
            "viewport": bool(parser.has_viewport),
            "visible_text_chars": len(visible),
            "scripts": len(parser.scripts_src) + len(parser.scripts_inline),
            "stylesheets": sum(1 for kind, _ in parser.refs if kind == "style"),
            "forms": parser.forms,
            "buttons": parser.buttons,
            "inputs": parser.inputs,
            "event_handlers": parser.inline_handlers,
        }

    def _validate_scripts(self) -> None:
        for rel in sorted(self.scripts):
            res = self.files.get(rel)
            if not res or res.get("status") != 200:
                continue
            code = res["body"].decode("utf-8", errors="replace")
            if not code.strip():
                continue
            is_module = rel in self.module_scripts or rel.endswith(".mjs")
            errs = verify_ui_content(code, ".js", module=is_module)
            if not errs:
                continue
            if not is_module:
                esm_errs = verify_ui_content(code, ".js", module=True)
                if not esm_errs:
                    self.add_error(
                        "es_module_without_type_module", rel,
                        'الملف يستخدم صيغة ES Module لكنه يُحمّل كسكربت عادي؛ أضف type="module" إلى وسم <script> أو أزل import/export.',
                    )
                    continue
            for err in errs:
                self.add_error("js_syntax_error", rel, err)

    def _dom_probe_payload(self) -> Dict[str, Any]:
        """Collects the already-fetched site files for the dependency-free Node DOM fallback."""
        def _text(rel: str) -> str:
            res = self.files.get(rel)
            if not res or res.get("status") != 200:
                return ""
            return (res.get("body") or b"").decode("utf-8", errors="replace")

        pages = {rel: _text(rel) for rel in self.pages_info if _text(rel)}
        scripts = {rel: _text(rel) for rel in self.scripts if _text(rel)}
        styles = {rel: _text(rel) for rel in self.styles if _text(rel)}
        data: Dict[str, str] = {}
        for rel, res in self.files.items():
            if rel in pages or rel in scripts or rel in styles:
                continue
            if res.get("status") != 200 or len(res.get("body") or b"") > 500_000:
                continue
            ext = posixpath.splitext(rel)[1].lower()
            if ext in (".json", ".txt", ".xml", ".csv", ".svg", ""):
                data[rel] = _text(rel)
        return {
            "slug": self.slug,
            "entry": "index.html",
            "viewport_width": 390,
            "pages": pages,
            "scripts": scripts,
            "styles": styles,
            "data": data,
        }

    def _browser_check(self) -> Dict[str, Any]:
        page_paths = list(self.pages_info.keys())
        probe: Dict[str, Any] = {}
        if _playwright_available():
            probe = _run_playwright_probe(
                self.base_url, self.slug, self.screenshot_dir, page_paths=page_paths
            )
        if not probe or not probe.get("checked"):
            fallback = _run_node_dom_probe(self._dom_probe_payload())
            if fallback.get("checked"):
                if probe:
                    fallback["fallback_reason"] = probe.get("reason") or probe.get("detail") or ""
                probe = fallback
        if not probe:
            probe = {
                "available": False, "checked": False, "reason": "browser_unavailable",
                "errors": [], "warnings": [],
            }
        for err in probe.pop("errors", []):
            extra = {k: v for k, v in err.items() if k not in ("code", "path", "message")}
            self.add_error(
                err.get("code", "browser_error"), err.get("path", "/"), err.get("message", ""),
                **extra,
            )
        for warn in probe.pop("warnings", []):
            extra = {k: v for k, v in warn.items() if k not in ("code", "path", "message")}
            extra.setdefault("detail", warn.get("viewport", ""))
            self.add_warning(
                warn.get("code", "browser_warning"), warn.get("path", "/"), warn.get("message", ""),
                **extra,
            )
        return probe

    def _result(self, browser: Dict[str, Any]) -> Dict[str, Any]:
        engine_suffix = ""
        if browser.get("checked"):
            engine_suffix = "+" + str(browser.get("engine") or "playwright-chromium")
        return {
            "ok": len(self.errors) == 0,
            "slug": self.slug,
            "entry_url": f"/apps/{self.slug}/",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "engine": "http-crawl+static-analysis" + engine_suffix,
            "summary": {
                "pages": len(self.pages_info),
                "assets": len(self.assets),
                "styles": len(self.styles),
                "scripts": len(self.scripts),
                "refs_checked": self.refs_checked,
                "missing_refs": self.missing_refs,
                "external_refs": len(self.external),
                "forms": self.forms,
                "buttons": self.buttons,
                "inputs": self.inputs,
                "event_handlers": self.event_handlers,
                "errors": len(self.errors),
                "warnings": len(self.warnings),
            },
            "errors": self.errors,
            "warnings": self.warnings,
            "browser": browser,
            "details": {
                "pages": [{"path": path, **info} for path, info in self.pages_info.items()],
                "assets": sorted(self.assets)[:200],
                "styles": sorted(self.styles)[:100],
                "scripts": sorted(self.scripts)[:100],
                "external": self.external[:50],
                "screenshots": list(browser.get("screenshots", [])),
                "interactions": browser.get("interactions", {}),
                "accessibility": browser.get("accessibility", {}),
            },
        }

    def run(self) -> Dict[str, Any]:
        entry = self._fetch("index.html")
        if entry.get("status") != 200:
            self.missing_refs += 1
            self.add_error(
                "missing_entry", "index.html",
                f"الموقع لا يحتوي على index.html صالح عند المسار الجذري (HTTP {entry.get('status')}).",
            )
        else:
            self._register("index.html", entry)
            while self._pending_pages or self._pending_styles:
                while self._pending_pages:
                    rel = self._pending_pages.popleft()
                    if rel in self._processed_pages:
                        continue
                    if len(self.pages_info) >= _MAX_PAGES:
                        self._warn_limit_once("page", f"تم بلوغ حد فحص {_MAX_PAGES} صفحة؛ بعض الصفحات لم تُفحص.")
                        continue
                    self._processed_pages.add(rel)
                    self._process_page(rel)
                while self._pending_styles:
                    rel = self._pending_styles.popleft()
                    if rel in self._processed_styles:
                        continue
                    self._processed_styles.add(rel)
                    self._process_style(rel)
            self._validate_scripts()
        for page_rel, label, dom_id in self._dom_id_candidates:
            # Shared scripts (loaded on every page) often reference elements that
            # only exist on some pages; only warn when the id is absent site-wide.
            if dom_id in self._known_ids:
                continue
            self.add_warning(
                "js_missing_id", page_rel,
                f"السكربت {label} يشير إلى العنصر #{dom_id} غير الموجود في أي صفحة من الموقع.",
                detail=dom_id, script=label,
            )
        browser = self._browser_check()
        return self._result(browser)


def _early_failure(slug: str, error: str, message: str) -> Dict[str, Any]:
    return {
        "ok": False,
        "slug": slug,
        "entry_url": f"/apps/{slug}/",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "engine": "none",
        "error": error,
        "summary": {"errors": 1, "warnings": 0},
        "errors": [{"code": error, "path": slug, "message": message}],
        "warnings": [],
        "browser": {"available": False, "checked": False},
        "details": {"pages": [], "assets": [], "styles": [], "scripts": [], "external": [], "screenshots": []},
    }


def verify_site(
    webapp_host: Any,
    slug: str,
    screenshot_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Verifies a hosted app through real HTTP serving and static/behaviour checks."""
    clean_slug = str(slug or "").strip()
    try:
        app = webapp_host.get_app(clean_slug)
    except Exception:
        app = None
    if not app:
        return _early_failure(clean_slug, "app_not_found", "الموقع غير موجود؛ انشره أولاً عبر webapp_publish.")
    if not app.get("published"):
        return _early_failure(clean_slug, "app_not_published", "الموقع غير منشور حالياً؛ أعد نشره قبل التحقق.")
    try:
        with _local_site_server(webapp_host, app["slug"]) as base_url:
            verifier = _SiteVerifier(
                webapp_host,
                app["slug"],
                base_url,
                screenshot_dir=Path(screenshot_dir) if screenshot_dir is not None else None,
            )
            result = verifier.run()
        if screenshot_dir is not None and isinstance(result, dict):
            try:
                out_dir = Path(screenshot_dir)
                out_dir.mkdir(parents=True, exist_ok=True)
                report_path = out_dir / f"{app['slug']}-verification.json"
                report_path.write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                result.setdefault("details", {})["evidence_report"] = str(report_path)
            except Exception:
                pass
        return result
    except Exception as exc:
        return _early_failure(
            app["slug"], "verifier_error",
            f"تعذر تشغيل التحقق الفعلي: {type(exc).__name__}: {str(exc)[:200]}",
        )
