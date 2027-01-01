"""Regression tests for data-controls classification, voice dictionary, composer clarity, help/version."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import MockLLMProvider
from agent.server import ETHOS_VERSION, create_http_server
from agent.voice_dictionary import apply_voice_dictionary

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "website" / "ethos" / "web" / "index.html"
APP = ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent"


class _ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        cls.ws = root / "workspace"
        cls.data = root / "data"
        cls.ws.mkdir()
        cls.data.mkdir()
        cls.agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock", model="mock", workspace_dir=cls.ws,
                data_dir=cls.data, enable_reflection=False,
            ),
            llm=MockLLMProvider(),
        )
        cls.server = create_http_server(
            cls.agent, host="127.0.0.1", port=0,
            api_keys=[], enable_cron_worker=False,
        )
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        try:
            cls.server.tenant_manager.shutdown_all()
        except Exception:
            pass
        cls.temp.cleanup()

    def _request(self, method, path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        headers = {"Content-Type": "application/json"}
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            return response.status, (json.loads(raw) if raw else {})
        finally:
            conn.close()


class DataControlsClassificationTests(_ServerCase):
    def test_classifies_real_workspace_files_published_apps_and_code(self):
        (self.ws / "notes.txt").write_text("hello", encoding="utf-8")
        (self.ws / "landing.html").write_text("<h1>draft</h1>", encoding="utf-8")
        (self.ws / "script.py").write_text("print('ok')\n", encoding="utf-8")
        self.agent.webapp_host.publish_app(
            slug="demo", title="Demo App", files={"index.html": "<h1>demo</h1>"},
        )

        status, data = self._request("GET", "/api/data-controls")
        self.assertEqual(status, 200, data)
        workspace_names = {f["name"] for f in data["workspace_files"]}
        self.assertIn("notes.txt", workspace_names)
        self.assertIn("landing.html", workspace_names)
        self.assertIn("script.py", workspace_names)
        self.assertEqual(data["shared_files"], data["workspace_files"])

        websites = data["deployed_websites"]
        self.assertEqual(len(websites), 1, websites)
        self.assertEqual(websites[0]["slug"], "demo")
        self.assertEqual(websites[0]["title"], "Demo App")
        self.assertNotIn("landing.html", {w.get("name") for w in websites})

        code_names = {f["name"] for f in data["code_files"]}
        self.assertIn("script.py", code_names)
        self.assertNotIn("landing.html", code_names)
        self.assertEqual(data["apps"], data["code_files"])

    def test_delete_app_and_delete_file_actions_use_real_targets(self):
        self.agent.webapp_host.publish_app(
            slug="remove-me", title="Remove Me", files={"index.html": "<h1>x</h1>"},
        )
        (self.ws / "remove.txt").write_text("x", encoding="utf-8")

        status, data = self._request(
            "POST", "/api/data-controls/action",
            {"action": "delete_app", "file_name": "remove-me"},
        )
        self.assertEqual(status, 200, data)
        status, data = self._request("GET", "/api/data-controls")
        self.assertFalse(any(w["slug"] == "remove-me" for w in data["deployed_websites"]))

        status, data = self._request(
            "POST", "/api/data-controls/action",
            {"action": "delete_file", "file_name": "remove.txt"},
        )
        self.assertEqual(status, 200, data)
        status, data = self._request("GET", "/api/data-controls")
        self.assertNotIn("remove.txt", {f["name"] for f in data["workspace_files"]})


class VoiceDictionaryTests(unittest.TestCase):
    def test_apply_voice_dictionary_supports_mappings_and_canonical_terms(self):
        text = "ask athos about claude code and category"
        result = apply_voice_dictionary(
            text, ["athos=Ethos", "claude code -> Claude Code", "category"],
        )
        self.assertEqual(result, "ask Ethos about Claude Code and category")

    def test_apply_voice_dictionary_handles_arabic_and_empty_entries(self):
        result = apply_voice_dictionary("افتح أثوس الآن", ["", "أثوس=إيثوس"])
        self.assertEqual(result, "افتح إيثوس الآن")


class VoiceDictionaryServerTests(_ServerCase):
    def test_chat_message_is_corrected_by_saved_voice_dictionary(self):
        status, data = self._request(
            "POST", "/api/profile/state",
            {"voice_dictionary": ["athos=Ethos", "Claude Code"]},
        )
        self.assertEqual(status, 200, data)
        status, data = self._request(
            "POST", "/api/chat",
            {"message": "ask athos about claude code"},
        )
        self.assertEqual(status, 200, data)
        reply = data.get("reply", "")
        self.assertIn("Ethos", reply)
        self.assertIn("Claude Code", reply)
        self.assertNotIn("athos", reply)


class VersionHelpTests(unittest.TestCase):
    def test_healthz_exposes_version(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        ws = root / "ws"
        data_dir = root / "data"
        ws.mkdir()
        data_dir.mkdir()
        agent = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=ws,
                               data_dir=data_dir, enable_reflection=False),
            llm=MockLLMProvider(),
        )
        server = create_http_server(agent, host="127.0.0.1", port=0, api_keys=[], enable_cron_worker=False)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(timeout=5)))
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/healthz")
        resp = conn.getresponse()
        data = json.loads(resp.read())
        conn.close()
        self.assertEqual(resp.status, 200)
        self.assertEqual(data.get("version"), ETHOS_VERSION)


class SecondPolishWebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = WEB.read_text(encoding="utf-8")

    def test_website_data_controls_use_honest_categories(self):
        self.assertIn("Workspace files", self.html)
        self.assertIn("Code files", self.html)
        start = self.html.index("async function openDataControlCategory(")
        snippet = self.html[start:start + 2200]
        self.assertIn("workspace_files", snippet)
        self.assertIn("code_files", snippet)
        self.assertIn("delete_app", snippet)
        self.assertIn("deployed_websites", snippet)
        self.assertIn("it.slug", snippet)

    def test_composer_modes_are_labeled_as_prompt_starters(self):
        self.assertIn("Prompt starters add a prefix to your message only", self.html)
        self.assertIn("do not change tools or output format", self.html)
        start = self.html.index("function setComposerMode(")
        snippet = self.html[start:start + 900]
        self.assertIn("prompt starter", snippet)

    def test_website_help_and_version_are_real(self):
        self.assertIn("openVersionModal()", self.html)
        start = self.html.index("async function openVersionModal()")
        snippet = self.html[start:start + 1200]
        self.assertIn("/healthz", snippet)
        self.assertIn("server version", snippet.lower())
        help_start = self.html.index("function openHelpModal()")
        help = self.html[help_start:help_start + 1400]
        self.assertIn("server/tests", help)
        self.assertIn("scripts/run_site.py", help)
        self.assertNotIn("discover -s tests", help)
        self.assertNotIn("Ethos v68.0", self.html)

    def test_voice_dictionary_shows_mapping_syntax_and_applies_it_client_side(self):
        self.assertIn("heard=correct", self.html)
        start = self.html.index("function applyVoiceDictionary(")
        snippet = self.html[start:start + 1500]
        self.assertIn("_voiceDictEntry", snippet)
        self.assertIn("=>", snippet)
        self.assertIn("correct", snippet)

    def test_second_polish_web_translations(self):
        for english, arabic in (
            ("Workspace files", "ملفات مساحة العمل"),
            ("Code files", "ملفات الكود"),
            ("Prompt starters add a prefix to your message only — they do not change tools or output format.", "بادئات التوجيه تضيف بادئة لرسالتك فقط — لا تغيّر الأدوات أو تنسيق الإخراج."),
            ("prompt starter", "بادئة توجيه"),
            ("Server version", "إصدار الخادم"),
            ("heard=correct", "المسموع=الصحيح"),
        ):
            self.assertIn(f'"{english}": "{arabic}"', self.html)


class SecondPolishAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = (APP / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")
        cls.api = (APP / "data" / "EthosApi.kt").read_text(encoding="utf-8")
        cls.vm = (APP / "ui" / "EthosViewModel.kt").read_text(encoding="utf-8")
        cls.theme = (APP / "ui" / "theme" / "Theme.kt").read_text(encoding="utf-8")

    def test_app_data_controls_categories_and_actions(self):
        start = self.profile.index("private fun DataControlsSubpage(")
        snippet = self.profile[start:start + 2400]
        for marker in (
            '"workspace_files"',
            '"Workspace files"',
            '"code_files"',
            '"Code files"',
            '"deployed_websites"',
            '"delete_app"',
        ):
            self.assertIn(marker, snippet)

    def test_app_voice_dictionary_explains_mapping_and_server_usage(self):
        self.assertIn("heard=correct", self.profile)
        self.assertIn("Applied on the server when messages are sent.", self.profile)

    def test_app_version_dialog_reads_server_version(self):
        self.assertIn("suspend fun healthzInfo(", self.api)
        self.assertIn("/healthz", self.api)
        self.assertIn("val serverVersion: String", self.vm)
        self.assertIn("versionDialog = true", self.profile)
        self.assertIn("VersionDialog(", self.profile)
        start = self.profile.index("private fun VersionDialog(")
        snippet = self.profile[start:start + 1500]
        self.assertIn("Server version", snippet)
        self.assertIn("App version", snippet)
        self.assertIn("Unavailable", snippet)

    def test_app_help_has_real_server_commands(self):
        start = self.profile.index('"help" -> {')
        snippet = self.profile[start:start + 1600]
        self.assertIn("server/tests", snippet)
        self.assertIn("scripts/run_site.py", snippet)
        self.assertIn("PYTHONPATH=server/ethos", snippet)

    def test_second_polish_app_translations(self):
        for english, arabic in (
            ("Workspace files", "ملفات مساحة العمل"),
            ("Code files", "ملفات الكود"),
            ("heard=correct", "المسموع=الصحيح"),
            ("Applied on the server when messages are sent.", "يُطبَّق على الخادم عند إرسال الرسائل."),
            ("App version", "إصدار التطبيق"),
            ("Server version", "إصدار الخادم"),
            ("Unavailable", "غير متاح"),
        ):
            self.assertIn(f'"{english}" to "{arabic}"', self.theme)


if __name__ == "__main__":
    unittest.main()
