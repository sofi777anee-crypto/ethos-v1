"""Chrome / Chromium web browsing controller with stateful Playwright sessions and HTTP fallback."""

import base64
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.request


def find_chrome_binary() -> Optional[str]:
    """Finds an installed Google Chrome or Chromium executable on Linux."""
    candidates = [
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _clean_html_to_text(raw_html: str) -> Dict[str, Any]:
    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.S | re.I)
    title = html.unescape(title_match.group(1)).strip() if title_match else ""

    links: List[Dict[str, str]] = []
    for href, label in re.findall(
        r'<a[^>]+href=["\'](https?://[^"\']+)["\'][^>]*>(.*?)</a>',
        raw_html,
        flags=re.S | re.I,
    ):
        clean_label = html.unescape(re.sub(r"<[^>]+>", " ", label))
        clean_label = re.sub(r"\s+", " ", clean_label).strip()
        if clean_label:
            links.append({"text": clean_label[:80], "url": href})
        if len(links) >= 15:
            break

    cleaned = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw_html, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(re.sub(r"\s+", " ", cleaned)).strip()
    return {
        "title": title,
        "text": cleaned[:10000],
        "links": links,
    }


_EXTRACT_ELEMENTS_JS = """(limit) => {
  const uniqueCss = (el) => {
    if (el.id) return '#' + CSS.escape(el.id);
    const tag = el.tagName.toLowerCase();
    const attrs = ['name', 'placeholder', 'aria-label'];
    for (const a of attrs) {
      const val = el.getAttribute(a);
      if (val) {
        const cand = `${tag}[${a}="${val.replace(/"/g, '\\"')}"]`;
        if (document.querySelectorAll(cand).length === 1) return cand;
      }
    }
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur !== document.body) {
      let part = cur.tagName.toLowerCase();
      if (cur.id) { parts.unshift('#' + CSS.escape(cur.id)); break; }
      const siblings = cur.parentElement ? Array.from(cur.parentElement.children).filter(c => c.tagName === cur.tagName) : [];
      if (siblings.length > 1) part += `:nth-of-type(${siblings.indexOf(cur) + 1})`;
      parts.unshift(part);
      cur = cur.parentElement;
    }
    return parts.join(' > ');
  };
  const els = Array.from(document.querySelectorAll('input, textarea, select, button, a[href]'));
  const out = [];
  for (const el of els) {
    if (out.length >= limit) break;
    const tag = el.tagName.toLowerCase();
    const id = el.id || '';
    const name = el.getAttribute('name') || '';
    const type = el.getAttribute('type') || '';
    const placeholder = el.getAttribute('placeholder') || '';
    const text = (el.innerText || el.value || '').trim().slice(0, 60);
    out.push({ tag, type, id, name, placeholder, text, selector: uniqueCss(el) });
  }
  return out;
}"""


class ChromeBrowser:
    """Controls Chrome for real JS-rendered browsing, stateful form automation, and HTTP fallback."""

    def __init__(self, workspace_dir: Path, data_dir: Optional[Path] = None) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.data_dir = data_dir.resolve() if data_dir else (self.workspace_dir / ".browser_state")
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None

    @property
    def storage_state_path(self) -> Path:
        return self.data_dir / "browser_storage_state.json"

    def _is_persist_enabled(self) -> bool:
        pfile = self.data_dir / "profile_state.json"
        if pfile.is_file():
            try:
                st = json.loads(pfile.read_text(encoding="utf-8"))
                return bool(st.get("cloud_browser", {}).get("persist_login", False))
            except Exception:
                pass
        return False

    def save_storage_state(self) -> bool:
        if self._context is None or not self._is_persist_enabled():
            return False
        try:
            self.storage_state_path.parent.mkdir(parents=True, exist_ok=True)
            self._context.storage_state(path=str(self.storage_state_path))
            return True
        except Exception:
            return False

    def list_cookies(self) -> List[Dict[str, Any]]:
        if self._context is not None:
            try:
                return list(self._context.cookies())
            except Exception:
                pass
        if self.storage_state_path.is_file():
            try:
                data = json.loads(self.storage_state_path.read_text(encoding="utf-8"))
                return list(data.get("cookies", []))
            except Exception:
                pass
        return []

    def clear_cookies(self) -> bool:
        if self._context is not None:
            try:
                self._context.clear_cookies()
            except Exception:
                pass
        if self.storage_state_path.is_file():
            try:
                self.storage_state_path.unlink()
            except Exception:
                pass
        return True

    def _has_playwright(self) -> bool:
        try:
            import playwright.sync_api  # noqa: F401
            return True
        except ImportError:
            return False

    def _ensure_page(self) -> Any:
        if self._page is not None:
            return self._page
        if not self._has_playwright():
            raise RuntimeError(
                "التصفح التفاعلي المستمر يتطلب تثبيت playwright: pip install playwright && playwright install chromium"
            )
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        ctx_kwargs: Dict[str, Any] = {"viewport": {"width": 1280, "height": 800}}
        if self._is_persist_enabled() and self.storage_state_path.is_file():
            ctx_kwargs["storage_state"] = str(self.storage_state_path)
        self._context = self._browser.new_context(**ctx_kwargs)
        self._context.on("page", lambda new_page: setattr(self, "_page", new_page))
        self._page = self._context.new_page()
        return self._page

    def _snapshot_page(self, page: Any, limit: int = 35) -> Dict[str, Any]:
        elements = page.evaluate(_EXTRACT_ELEMENTS_JS, limit)
        return {
            "url": page.url,
            "title": page.title(),
            "text": page.inner_text("body")[:8000],
            "interactive_elements": elements,
        }

    def open_page(self, url: str, wait_seconds: int = 2) -> Dict[str, Any]:
        if not url.startswith(("http://", "https://")):
            return {"error": "URL must start with http:// or https://"}
        try:
            page = self._ensure_page()
        except RuntimeError as exc:
            return {"error": str(exc)}
        page.goto(url, wait_until="domcontentloaded", timeout=25000)
        if wait_seconds > 0:
            page.wait_for_timeout(min(wait_seconds, 10) * 1000)
        return self._snapshot_page(page)

    def get_interactive_elements(self, limit: int = 40) -> Dict[str, Any]:
        if self._page is None:
            return {"error": "لا توجد صفحة مفتوحة حالياً. استخدم browser_open أولاً."}
        return self._snapshot_page(self._page, limit=limit)

    def click_element(self, selector: str) -> Dict[str, Any]:
        if self._page is None:
            return {"error": "لا توجد صفحة مفتوحة حالياً. استخدم browser_open أولاً."}
        self._page.click(selector, timeout=10000)
        self._page.wait_for_timeout(1200)
        return self._snapshot_page(self._page)

    def fill_element(self, selector: str, text: str, submit: bool = False) -> Dict[str, Any]:
        if self._page is None:
            return {"error": "لا توجد صفحة مفتوحة حالياً. استخدم browser_open أولاً."}
        self._page.fill(selector, text, timeout=10000)
        if submit:
            self._page.press(selector, "Enter")
        self._page.wait_for_timeout(1000)
        return self._snapshot_page(self._page)

    def select_option(self, selector: str, value: str) -> Dict[str, Any]:
        if self._page is None:
            return {"error": "لا توجد صفحة مفتوحة حالياً. استخدم browser_open أولاً."}
        self._page.select_option(selector, value, timeout=10000)
        self._page.wait_for_timeout(800)
        return self._snapshot_page(self._page)

    def upload_file(self, selector: str, relative_path: str) -> Dict[str, Any]:
        if self._page is None:
            return {"error": "لا توجد صفحة مفتوحة حالياً. استخدم browser_open أولاً."}
        target = (self.workspace_dir / relative_path).resolve()
        if not target.is_relative_to(self.workspace_dir) or not target.is_file():
            return {"error": f"Workspace file not found or outside workspace: {relative_path}"}
        self._page.set_input_files(selector, str(target), timeout=10000)
        self._page.wait_for_timeout(800)
        return self._snapshot_page(self._page)

    def manage_tabs(self, switch_index: int = -1) -> Dict[str, Any]:
        if self._context is None:
            return {"error": "لا توجد جلسة متصفح مفتوحة حالياً."}
        pages = list(self._context.pages)
        if 0 <= switch_index < len(pages):
            self._page = pages[switch_index]
            self._page.bring_to_front()
        tabs = [
            {"index": i, "url": p.url, "title": p.title(), "active": (p is self._page)}
            for i, p in enumerate(pages)
        ]
        return {"tabs": tabs}

    def close(self) -> Dict[str, str]:
        for obj_name in ("_page", "_context", "_browser", "_pw"):
            obj = getattr(self, obj_name, None)
            if obj is not None:
                try:
                    if obj_name == "_pw":
                        obj.stop()
                    else:
                        obj.close()
                except Exception:
                    pass
                setattr(self, obj_name, None)
        return {"status": "closed"}

    def browse(self, url: str, wait_seconds: int = 2) -> Dict[str, Any]:
        if not url.startswith(("http://", "https://")):
            return {"error": "URL must start with http:// or https://"}

        if self._has_playwright():
            try:
                return self._browse_playwright(url, wait_seconds)
            except Exception:
                pass

        chrome_bin = find_chrome_binary()
        if chrome_bin:
            res = self._browse_chrome_cli(chrome_bin, url, wait_seconds)
            if "error" not in res:
                return res

        return self._browse_http_fallback(url)

    def _browse_playwright(self, url: str, wait_seconds: int) -> Dict[str, Any]:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            if wait_seconds > 0:
                page.wait_for_timeout(min(wait_seconds, 10) * 1000)
            title = page.title()
            text = page.inner_text("body")[:10000]
            links = page.eval_on_selector_all(
                "a[href^='http']",
                "els => els.slice(0, 15).map(e => ({text: (e.innerText || '').trim().slice(0, 80), url: e.href}))",
            )
            browser.close()
            return {"engine": "playwright-chromium", "url": url, "title": title, "text": text, "links": links}

    def _browse_chrome_cli(self, chrome_bin: str, url: str, wait_seconds: int) -> Dict[str, Any]:
        cmd = [
            chrome_bin,
            "--headless=new",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            f"--virtual-time-budget={max(1, min(wait_seconds, 10)) * 1000}",
            "--dump-dom",
            url,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
        except subprocess.TimeoutExpired:
            return {"error": "Chrome CLI timed out (sandboxed environment without D-Bus)."}
        if proc.returncode != 0 and not proc.stdout.strip():
            return {"error": proc.stderr[:2000] or "Chrome headless failed"}
        parsed = _clean_html_to_text(proc.stdout)
        parsed["engine"] = f"chrome-cli ({Path(chrome_bin).name})"
        parsed["url"] = url
        return parsed

    def _browse_http_fallback(self, url: str) -> Dict[str, Any]:
        req = urllib.request.Request(url, headers={"User-Agent": "GeneralAIAgent/2.0"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read(250_000).decode("utf-8", errors="replace")
        except urllib.error.URLError as exc:
            return {"error": str(exc)}
        parsed = _clean_html_to_text(raw)
        parsed["engine"] = "http-fallback"
        parsed["url"] = url
        return parsed

    def screenshot(self, url: str, output_path: Path) -> Dict[str, Any]:
        if not url.startswith(("http://", "https://")):
            return {"error": "URL must start with http:// or https://"}
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if self._has_playwright():
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage"],
                )
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                page.goto(url, wait_until="networkidle", timeout=25000)
                page.screenshot(path=str(output_path), full_page=False)
                browser.close()
            b64 = base64.b64encode(output_path.read_bytes()).decode("ascii") if output_path.exists() else ""
            return {
                "status": "saved",
                "engine": "playwright-chromium",
                "path": output_path.name,
                "mime_type": "image/png",
                "image_base64": b64,
            }

        chrome_bin = find_chrome_binary()
        if chrome_bin:
            cmd = [
                chrome_bin,
                "--headless=new",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--window-size=1280,800",
                f"--screenshot={output_path}",
                url,
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            except subprocess.TimeoutExpired:
                return {"error": "Chrome screenshot timed out in restricted container."}
            if output_path.exists():
                b64 = base64.b64encode(output_path.read_bytes()).decode("ascii")
                return {
                    "status": "saved",
                    "engine": "chrome-cli",
                    "path": output_path.name,
                    "mime_type": "image/png",
                    "image_base64": b64,
                }
            return {"error": proc.stderr[:2000] or "Screenshot failed"}

        return {"error": "Chrome / Playwright غير مثبت في النظام."}


    def screenshot_current(self, output_path: Path, full_page: bool = False) -> Dict[str, Any]:
        """Captures a screenshot of the currently open stateful browser page for vision analysis."""
        if self._page is None:
            return {"error": "لا توجد صفحة مفتوحة حالياً. استخدم browser_open أولاً."}
        output_path.parent.mkdir(parents=True, exist_ok=True)
        self._page.screenshot(path=str(output_path), full_page=full_page)
        b64 = base64.b64encode(output_path.read_bytes()).decode("ascii") if output_path.exists() else ""
        return {
            "status": "saved",
            "engine": "playwright-stateful",
            "path": output_path.name,
            "url": self._page.url,
            "title": self._page.title(),
            "mime_type": "image/png",
            "image_base64": b64,
        }


    def click_xy(
        self,
        x: int,
        y: int,
        auto_screenshot_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Clicks at exact viewport coordinates (x, y) and optionally captures an updated screenshot."""
        if self._page is None:
            return {"error": "لا توجد صفحة مفتوحة حالياً. استخدم browser_open أولاً."}
        self._page.mouse.click(float(x), float(y))
        self._page.wait_for_timeout(400)
        res: Dict[str, Any] = {
            "status": "clicked_xy",
            "x": x,
            "y": y,
            "url": self._page.url,
            "title": self._page.title(),
        }
        if auto_screenshot_path is not None:
            shot = self.screenshot_current(auto_screenshot_path)
            if "image_base64" in shot:
                res["path"] = shot["path"]
                res["mime_type"] = shot["mime_type"]
                res["image_base64"] = shot["image_base64"]
        return res

    def scroll(
        self,
        direction: str = "down",
        amount: int = 600,
        auto_screenshot_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Scrolls the currently open page (up/down/left/right) and optionally captures a screenshot."""
        if self._page is None:
            return {"error": "لا توجد صفحة مفتوحة حالياً. استخدم browser_open أولاً."}
        d = (direction or "down").lower().strip()
        dx, dy = 0, 0
        if d == "down":
            dy = abs(int(amount))
        elif d == "up":
            dy = -abs(int(amount))
        elif d == "right":
            dx = abs(int(amount))
        elif d == "left":
            dx = -abs(int(amount))
        else:
            return {"error": f"Unsupported scroll direction: {direction}"}
        self._page.mouse.wheel(dx, dy)
        self._page.wait_for_timeout(300)
        res: Dict[str, Any] = {
            "status": "scrolled",
            "direction": d,
            "amount": abs(int(amount)),
            "url": self._page.url,
            "title": self._page.title(),
        }
        if auto_screenshot_path is not None:
            shot = self.screenshot_current(auto_screenshot_path)
            if "image_base64" in shot:
                res["path"] = shot["path"]
                res["mime_type"] = shot["mime_type"]
                res["image_base64"] = shot["image_base64"]
        return res


    def crawl_markdown(self, url: str) -> Dict[str, Any]:
        """Extracts clean LLM-ready Markdown from a URL (uses Crawl4AI if installed, else built-in parser)."""
        if not url.startswith(("http://", "https://")):
            return {"error": "URL must start with http:// or https://"}
        try:
            import asyncio
            from crawl4ai import AsyncWebCrawler

            async def _run() -> str:
                async with AsyncWebCrawler() as crawler:
                    res = await crawler.arun(url=url)
                    return getattr(res, "markdown", "") or ""

            md = asyncio.run(_run())
            if md:
                return {"status": "ok", "engine": "crawl4ai", "url": url, "markdown": md[:12000]}
        except ImportError:
            pass
        except Exception:
            pass

        fetched = self.browse_url(url)
        if "error" in fetched:
            return fetched
        title = fetched.get("title", "")
        text = fetched.get("text", "")
        links = fetched.get("links", [])
        md_lines = [f"# {title}" if title else f"# {url}", "", text]
        if links:
            md_lines.extend(["", "## الروابط الرئيسية"] + [f"- [{l.get('text', '')}]({l.get('url', '')})" for l in links[:10]])
        return {"status": "ok", "engine": fetched.get("engine", "fallback"), "url": url, "markdown": "\n".join(md_lines)[:12000]}

    def interact(self, url: str, selector: str, action: str = "click", text: str = "") -> Dict[str, Any]:
        if not self._has_playwright():
            return {
                "error": "التفاعل المتقدم مع العناصر (click/fill) يتطلب تثبيت playwright: pip install playwright && playwright install chromium"
            }
        res = self.open_page(url, wait_seconds=1)
        if "error" in res:
            return res
        if action == "click":
            return self.click_element(selector)
        if action == "fill":
            return self.fill_element(selector, text, submit=False)
        if action == "submit":
            return self.fill_element(selector, text, submit=True)
        return {"error": f"Unsupported action: {action}"}
