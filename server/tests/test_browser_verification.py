"""Real visual/interactive browser verification tests (Playwright when present, Node DOM fallback otherwise)."""

import json
import tempfile
import unittest
from pathlib import Path

from agent.site_verifier import _playwright_available, verify_site
from agent.tools import create_default_registry
from agent.webapp_host import WebAppHostManager


_LOGO_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' width='24' height='24'>"
    "<circle cx='12' cy='12' r='10' fill='#0f766e'/></svg>"
)


def _html(extra_body: str = "", title: str = "اختبار المتصفح", lang: str = "ar") -> str:
    lang_attr = f" lang='{lang}'" if lang else ""
    title_tag = f"<title>{title}</title>" if title is not None else ""
    return (
        f"<!doctype html><html{lang_attr} dir='rtl'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"{title_tag}<link rel='stylesheet' href='css/styles.css'></head>"
        "<body><main><h1>مرحباً</h1><p id='status'>جاهز</p>"
        "<button id='action' type='button'>اضغط</button>"
        "<img src='assets/logo.svg' alt='شعار'>"
        "<form id='form' action='/api/apps/test/collect' method='post'>"
        "<label for='name'>الاسم</label><input id='name' name='name' type='text' placeholder='الاسم'>"
        "<button type='submit'>إرسال</button></form>"
        "<select id='mode' aria-label='الوضع'><option value='a'>أ</option><option value='b'>ب</option></select>"
        "<a href='about.html'>حول</a>"
        f"{extra_body}</main><script src='js/app.js'></script></body></html>"
    )


def _valid_app_js() -> str:
    return (
        "(function () {\n"
        "  const action = document.getElementById('action');\n"
        "  const status = document.getElementById('status');\n"
        "  if (action && status) {\n"
        "    action.addEventListener('click', () => { status.textContent = 'تم الضغط'; });\n"
        "  }\n"
        "  const form = document.getElementById('form');\n"
        "  if (form) {\n"
        "    form.addEventListener('submit', (e) => {\n"
        "      e.preventDefault();\n"
        "      if (status) status.textContent = 'تم الإرسال';\n"
        "    });\n"
        "  }\n"
        "  const mode = document.getElementById('mode');\n"
        "  if (mode && status) {\n"
        "    mode.addEventListener('change', () => { status.dataset.mode = mode.value; });\n"
        "  }\n"
        "})();\n"
    )


def _site_files(app_js: str = None, styles_css: str = None, index_html: str = None, extra_files: dict = None) -> dict:
    files = {
        "index.html": index_html if index_html is not None else _html(),
        "about.html": (
            "<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>حول</title><link rel='stylesheet' href='css/styles.css'></head>"
            "<body><main><h1>حول الموقع</h1><a href='index.html'>الرئيسية</a></main></body></html>"
        ),
        "css/styles.css": styles_css if styles_css is not None else (
            "body { font-family: system-ui, sans-serif; margin: 0; padding: 16px; }\n"
            "main { max-width: 720px; margin: 0 auto; }\n"
            "button { padding: 8px 14px; }\n"
        ),
        "js/app.js": app_js if app_js is not None else _valid_app_js(),
        "assets/logo.svg": _LOGO_SVG,
    }
    if extra_files:
        files.update(extra_files)
    return files


class BrowserVerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        self.host = WebAppHostManager(self.workspace, self.data_dir)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _verify(self, slug: str, files: dict, screenshots: bool = True) -> dict:
        self.host.publish_app(slug, "اختبار", files=files)
        return verify_site(
            self.host,
            slug,
            screenshot_dir=(self.data_dir / "verification") if screenshots else None,
        )

    def test_valid_site_passes_interactive_verification_and_saves_evidence(self):
        result = self._verify("valid", _site_files())
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        browser = result["browser"]
        self.assertTrue(browser["checked"])
        self.assertIn(browser["engine"], ("playwright-chromium", "node-dom-fallback"))
        self.assertIn(browser["engine"], result["engine"])
        interactions = browser["interactions"]
        self.assertGreaterEqual(interactions["clicks_tested"], 1)
        self.assertGreaterEqual(interactions["forms_tested"], 1)
        self.assertGreaterEqual(interactions["inputs_tested"], 2)  # text input + select
        self.assertGreaterEqual(interactions["links_clicked"], 1)
        a11y = result["details"]["accessibility"]
        self.assertEqual(a11y["index.html"]["lang"], "ar")
        self.assertEqual(a11y["index.html"]["images_missing_alt"], [])
        self.assertEqual(a11y["index.html"]["controls_without_name"], [])
        self.assertEqual(a11y["index.html"]["inputs_without_label"], [])
        report_path = Path(result["details"]["evidence_report"])
        self.assertTrue(report_path.is_file())
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["slug"], "valid")
        self.assertTrue(report["browser"]["checked"])

    def test_click_handler_js_error_is_rejected_and_publish_fails_clearly(self):
        broken_js = (
            "document.getElementById('action').addEventListener('click', function () {\n"
            "  missingFunctionThatDoesNotExist();\n"
            "});\n"
        )
        files = _site_files(app_js=broken_js)
        result = self._verify("brokenclick", files)
        self.assertFalse(result["ok"])
        codes = {(e["code"], e["path"]) for e in result["errors"]}
        self.assertTrue(
            any(code == "browser_interaction_error" and path == "index.html" for code, path in codes),
            result["errors"],
        )
        self.assertTrue(any("missingFunctionThatDoesNotExist" in e["message"] for e in result["errors"]))
        report = json.loads(Path(result["details"]["evidence_report"]).read_text(encoding="utf-8"))
        self.assertFalse(report["ok"])
        self.assertTrue(report["errors"])

        # The publish tool must reject the broken site before delivery.
        site_dir = self.workspace / "site"
        (site_dir / "css").mkdir(parents=True)
        (site_dir / "js").mkdir(parents=True)
        (site_dir / "assets").mkdir(parents=True)
        for rel, content in files.items():
            target = site_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        registry = create_default_registry(workspace_dir=self.workspace, webapp_host=self.host)
        published = json.loads(registry.execute(
            "webapp_publish", {"slug": "brokenpub", "title": "broken", "source_dir": "site"}
        ))
        self.assertEqual(published.get("error"), "site_verification_failed", published)
        self.assertTrue(published.get("message"))
        self.assertFalse(published["verification"]["ok"])

    def test_horizontal_overflow_is_rejected(self):
        files = _site_files(styles_css="body { width: 1400px; }\nmain { max-width: 720px; }\n")
        result = self._verify("overflowcss", files)
        self.assertFalse(result["ok"])
        self.assertTrue(
            any(e["code"] == "layout_horizontal_overflow" for e in result["errors"]),
            result["errors"],
        )

        inline_html = _html(extra_body="<div style='width: 1200px'>محتوى عريض</div>")
        result2 = self._verify("overflowinline", _site_files(index_html=inline_html))
        self.assertFalse(result2["ok"])
        self.assertTrue(
            any(e["code"] == "layout_horizontal_overflow" for e in result2["errors"]),
            result2["errors"],
        )

    def test_responsive_max_width_wide_element_is_not_flagged(self):
        html = _html(extra_body="<div class='wide'>محتوى متجاوب</div>")
        css = (
            "body { font-family: system-ui, sans-serif; margin: 0; padding: 16px; }\n"
            "main { max-width: 720px; margin: 0 auto; }\n"
            ".wide { width: 1200px; max-width: 100%; }\n"
        )
        result = self._verify("responsive", _site_files(index_html=html, styles_css=css))
        self.assertTrue(result["ok"], result["errors"])

    def test_form_submit_js_error_is_rejected(self):
        broken_js = (
            "document.getElementById('form').addEventListener('submit', function (e) {\n"
            "  e.preventDefault();\n"
            "  throw new Error('form exploded');\n"
            "});\n"
        )
        result = self._verify("brokenform", _site_files(app_js=broken_js))
        self.assertFalse(result["ok"])
        self.assertTrue(
            any(e["code"] == "browser_interaction_error" and e.get("phase") == "form" for e in result["errors"]),
            result["errors"],
        )
        self.assertTrue(any("form exploded" in e["message"] for e in result["errors"]))

    def test_menu_toggle_interaction_is_exercised(self):
        html = _html(
            extra_body=(
                "<button id='menu-toggle' type='button' aria-expanded='false' aria-controls='menu'>القائمة</button>"
                "<nav id='menu' hidden><a href='about.html'>عن الموقع</a></nav>"
            )
        )
        js = _valid_app_js() + (
            "(function () {\n"
            "  const toggle = document.getElementById('menu-toggle');\n"
            "  const menu = document.getElementById('menu');\n"
            "  if (toggle && menu) {\n"
            "    toggle.addEventListener('click', () => {\n"
            "      const open = toggle.getAttribute('aria-expanded') === 'true';\n"
            "      toggle.setAttribute('aria-expanded', String(!open));\n"
            "      menu.hidden = open;\n"
            "    });\n"
            "  }\n"
            "})();\n"
        )
        result = self._verify("menu", _site_files(index_html=html, app_js=js))
        self.assertTrue(result["ok"], result["errors"])
        self.assertGreaterEqual(result["browser"]["interactions"]["menus_toggled"], 1)

    def test_basic_accessibility_warnings_are_reported(self):
        html = (
            "<!doctype html><html dir='rtl'><head><meta charset='utf-8'>"
            "<link rel='stylesheet' href='css/styles.css'></head>"
            "<body><img src='assets/logo.svg'>"
            "<button id='bare'></button>"
            "<input id='unlabeled' type='text'>"
            "<script src='js/app.js'></script></body></html>"
        )
        js = "document.getElementById('bare').addEventListener('click', function () {});\n"
        files = _site_files(index_html=html, app_js=js)
        files.pop("about.html")
        result = self._verify("a11y", files)
        self.assertTrue(result["ok"], result["errors"])
        codes = {w["code"] for w in result["warnings"]}
        for expected in (
            "a11y_missing_lang",
            "a11y_missing_title",
            "a11y_image_missing_alt",
            "a11y_control_without_name",
            "a11y_input_without_label",
        ):
            self.assertIn(expected, codes, result["warnings"])

    @unittest.skipUnless(_playwright_available(), "Playwright/Chromium not available")
    def test_playwright_probe_captures_desktop_and_mobile_screenshots(self):
        result = self._verify("shots", _site_files())
        browser = result["browser"]
        if browser.get("engine") != "playwright-chromium":
            self.skipTest(
                "Chromium could not be launched in this environment: "
                + str(browser.get("fallback_reason") or browser.get("reason") or "unknown")
            )
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(browser["engine"], "playwright-chromium")
        self.assertTrue(browser.get("visual"))
        shots = browser.get("screenshots") or []
        self.assertTrue(any("shots-desktop.png" in s for s in shots), shots)
        self.assertTrue(any("shots-mobile.png" in s for s in shots), shots)
        for shot in shots:
            self.assertTrue(Path(shot).is_file(), shot)
            self.assertGreater(Path(shot).stat().st_size, 100)
        metrics = browser.get("metrics") or {}
        self.assertIn("desktop:index.html", metrics)
        self.assertIn("mobile:index.html", metrics)


if __name__ == "__main__":
    unittest.main()
