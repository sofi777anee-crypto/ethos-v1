"""Static accessibility, modal semantics and script-integrity checks for the bundled web UI."""

from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "website" / "ethos" / "web" / "index.html"


class _UiParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.buttons = []
        self.dialogs = []
        self.elements_with_id = {}
        self.toast = None
        self.star_buttons = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        element_id = attrs.get("id")
        if element_id:
            self.ids.append(element_id)
            self.elements_with_id[element_id] = attrs
        classes = set((attrs.get("class") or "").split())
        if tag == "button":
            self.buttons.append(attrs)
            if "star-btn" in classes:
                self.star_buttons.append(attrs)
        if attrs.get("role") == "dialog":
            self.dialogs.append(attrs)
        if element_id == "toast":
            self.toast = attrs


def _parse():
    parser = _UiParser()
    parser.feed(INDEX.read_text(encoding="utf-8"))
    return parser


class WebUiAccessibilityTests(unittest.TestCase):
    def setUp(self):
        self.html = INDEX.read_text(encoding="utf-8")
        self.parsed = _parse()

    def test_static_buttons_declare_button_type(self):
        missing = [b for b in self.parsed.buttons if (b.get("type") or "").lower() != "button"]
        self.assertEqual(missing, [], f"{len(missing)} static buttons missing type=button")

    def test_no_duplicate_element_ids(self):
        duplicates = [key for key, count in Counter(self.parsed.ids).items() if count > 1]
        self.assertEqual(duplicates, [])

    def test_dialogs_are_modal_and_have_accessible_names(self):
        self.assertTrue(self.parsed.dialogs, "no dialog roles found")
        for attrs in self.parsed.dialogs:
            label = (attrs.get("aria-label") or "").strip()
            labelledby = (attrs.get("aria-labelledby") or "").strip()
            self.assertEqual(attrs.get("aria-modal"), "true", attrs)
            self.assertTrue(label or labelledby, f"dialog without accessible name: {attrs}")
            for ref in labelledby.split():
                self.assertIn(ref, self.parsed.elements_with_id, f"aria-labelledby target '{ref}' is missing")

    def test_backdrop_overlays_have_dialog_semantics(self):
        class_re = re.compile(r'class="[^"]*\b(?:bottom-sheet-backdrop|modal-backdrop|drawer-backdrop|send-choice-backdrop|ethos-modal-backdrop|subpage-overlay)\b[^"]*"')
        tags = re.findall(r"<div\b[^>]*>", self.html)
        overlays = [tag for tag in tags if class_re.search(tag)]
        self.assertGreaterEqual(len(overlays), 12, "expected the known backdrop overlays")
        for tag in overlays:
            self.assertIn('role="dialog"', tag, tag[:160])
            self.assertIn('aria-modal="true"', tag, tag[:160])

    def test_rating_stars_have_accessible_names(self):
        self.assertEqual(len(self.parsed.star_buttons), 5)
        for attrs in self.parsed.star_buttons:
            self.assertTrue((attrs.get("aria-label") or attrs.get("title") or "").strip(), attrs)

    def test_toast_is_a_live_region(self):
        self.assertIsNotNone(self.parsed.toast, "toast element missing")
        self.assertIn(self.parsed.toast.get("role"), ("status", "alert"))
        self.assertIn(self.parsed.toast.get("aria-live"), ("polite", "assertive"))

    def test_overlay_manager_handles_escape_tab_and_focus_restore(self):
        self.assertIn("function _ethosTopOverlay", self.html)
        self.assertRegex(self.html, r"\.key === ['\"]Escape['\"]")
        self.assertRegex(self.html, r"\.key === ['\"]Tab['\"]")
        self.assertIn("MutationObserver", self.html)
        self.assertIn("focusin", self.html)

    def test_files_page_reports_load_failures_instead_of_empty_state(self):
        self.assertIn("Could not load files", self.html)

    @unittest.skipUnless(shutil.which("node"), "node is required for JavaScript syntax check")
    def test_inline_scripts_parse_with_node(self):
        blocks = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", self.html, re.S)
        self.assertGreaterEqual(len(blocks), 4)
        with tempfile.TemporaryDirectory() as temp:
            for index, script in enumerate(blocks):
                path = Path(temp) / f"inline-{index}.js"
                path.write_text(script, encoding="utf-8")
                proc = subprocess.run(
                    ["node", "--check", str(path)],
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(proc.returncode, 0, f"inline script {index} failed syntax check:\n{proc.stderr[-1500:]}")


if __name__ == "__main__":
    unittest.main()
