"""Regression tests for admin portal, app attachments, task search, app manager, and translations."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import MockLLMProvider
from agent.memory import Message
from agent.server import ADMIN_PORTAL_HTML, create_http_server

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


class AdminPortalUnifiedTests(unittest.TestCase):
    def test_standalone_admin_portal_manages_registered_accounts(self):
        for marker in (
            "registered_accounts",
            "setAccountPlan",
            "setLocalPlan",
            "X-Admin-Token",
            "/api/admin/overview",
            "/api/admin/billing",
        ):
            self.assertIn(marker, ADMIN_PORTAL_HTML)


class SessionServerSearchTests(_ServerCase):
    def test_sessions_query_searches_titles_projects_and_messages(self):
        store = self.agent.session_store
        msg_sid = store.new_session(title="Unrelated title")
        store.log_message(msg_sid, Message(role="user", content="contains a secret needle topic"))
        proj_sid = store.new_session(title="Other title")
        store.log_message(proj_sid, Message(role="user", content="hello project"))
        store.update_session_meta(proj_sid, project_name="Marketing Site")

        status, data = self._request("GET", "/api/sessions?q=needle")
        self.assertEqual(status, 200, data)
        self.assertIn(msg_sid, [s["session_id"] for s in data["sessions"]])

        status, data = self._request("GET", "/api/sessions?q=Marketing")
        self.assertEqual(status, 200, data)
        self.assertIn(proj_sid, [s["session_id"] for s in data["sessions"]])

        status, data = self._request("GET", "/api/sessions?q=no-match-anywhere")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["sessions"], [])


class AppManagerServerTests(_ServerCase):
    def test_manage_hosted_games_and_mobile_apps_endpoints(self):
        status, data = self._request("POST", "/api/apps", {
            "slug": "demo-site", "title": "Demo Site", "html_content": "<h1>demo</h1>",
        })
        self.assertEqual(status, 200, data)
        status, data = self._request("POST", "/api/games", {
            "slug": "demo-game", "title": "Demo Game",
        })
        self.assertEqual(status, 200, data)
        status, data = self._request("POST", "/api/mobile-apps", {
            "slug": "demo-mobile", "title": "Demo Mobile",
        })
        self.assertEqual(status, 200, data)

        status, data = self._request("GET", "/api/apps")
        self.assertTrue(any(a["slug"] == "demo-site" for a in data["apps"]))
        status, data = self._request("GET", "/api/games")
        self.assertTrue(any(g["slug"] == "demo-game" for g in data["games"]))
        status, data = self._request("GET", "/api/mobile-apps")
        self.assertTrue(any(m["slug"] == "demo-mobile" for m in data["mobile_apps"]))

        status, data = self._request("POST", "/api/mobile-apps", {
            "action": "export_zip", "slug": "demo-mobile",
        })
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("zip_file"))

        for path, slug in (
            ("/api/apps", "demo-site"),
            ("/api/games", "demo-game"),
            ("/api/mobile-apps", "demo-mobile"),
        ):
            status, data = self._request("POST", path, {"action": "delete", "slug": slug})
            self.assertEqual(status, 200, f"{path}: {data}")


class ThirdPolishWebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = WEB.read_text(encoding="utf-8")

    def test_workspace_hub_manages_apps_games_and_mobile_apps(self):
        start = self.html.index("window.loadHubTab = async function")
        snippet = self.html[start:start + 4200]
        self.assertIn("/api/mobile-apps", snippet)
        self.assertIn("hubManageApp", snippet)
        self.assertIn("hubManageGame", snippet)
        self.assertIn("hubManageMobile", snippet)
        for fn in (
            "async function hubManageApp(",
            "async function hubManageGame(",
            "async function hubManageMobile(",
        ):
            self.assertIn(fn, self.html)

    def test_home_search_uses_server_query(self):
        self.assertIn("scheduleHomeTaskSearch()", self.html)
        self.assertIn("async function scheduleHomeTaskSearch()", self.html)
        snippet = self.html[self.html.index("async function scheduleHomeTaskSearch()"):]
        snippet = snippet[:1400]
        self.assertIn("/api/sessions?q=", snippet)
        self.assertIn("_homeSearchQuery", snippet)

    def test_new_third_batch_web_translations(self):
        for english, arabic in (
            ("Mobile Apps", "تطبيقات الجوال"),
            ("Export ZIP", "تصدير ZIP"),
            ("Unpublish", "إلغاء النشر"),
            ("Publish", "نشر"),
            ("Hosted Apps", "التطبيقات المستضافة"),
            ("Games", "الألعاب"),
        ):
            self.assertIn(f'"{english}": "{arabic}"', self.html)


class ThirdPolishAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = (APP / "data" / "EthosApi.kt").read_text(encoding="utf-8")
        cls.vm = (APP / "ui" / "EthosViewModel.kt").read_text(encoding="utf-8")
        cls.chat = (APP / "ui" / "screens" / "ChatScreen.kt").read_text(encoding="utf-8")
        cls.home = (APP / "ui" / "screens" / "HomeScreen.kt").read_text(encoding="utf-8")
        cls.profile = (APP / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")
        cls.app = (APP / "ui" / "EthosApp.kt").read_text(encoding="utf-8")
        cls.theme = (APP / "ui" / "theme" / "Theme.kt").read_text(encoding="utf-8")

    def test_attachment_picker_uploads_real_files(self):
        self.assertIn("suspend fun uploadFile(", self.api)
        self.assertIn("MultipartBody", self.api)
        self.assertIn('"/api/files"', self.api)
        self.assertIn("ActivityResultContracts.OpenDocument()", self.chat)
        self.assertIn("onAttachFile", self.chat)
        self.assertIn("OpenableColumns.DISPLAY_NAME", self.chat)
        self.assertIn("onAttachFile = viewModel::uploadAttachment", self.app)
        start = self.vm.index("fun uploadAttachment(")
        snippet = self.vm[start:start + 1600]
        self.assertIn("api.uploadFile(", snippet)
        self.assertIn("Attached file: ", snippet)

    def test_app_search_calls_server_query(self):
        start = self.api.index("suspend fun sessions(")
        snippet = self.api[start:start + 700]
        self.assertIn("query: String = \"\"", snippet)
        self.assertIn("/api/sessions?q=", snippet)
        start = self.vm.index("fun searchTasks(")
        snippet = self.vm[start:start + 1500]
        self.assertIn("api.sessions(clean)", snippet)
        self.assertIn("taskSearchResults", snippet)
        self.assertIn("onSearchTasks", self.home)
        self.assertIn("LaunchedEffect(query)", self.home)
        self.assertIn("state.taskSearchResults", self.home)
        self.assertIn("onSearchTasks = viewModel::searchTasks", self.app)

    def test_app_manager_screen_and_api(self):
        for marker in (
            "suspend fun apps(",
            "suspend fun games(",
            "suspend fun mobileApps(",
            "suspend fun manageApp(",
        ):
            self.assertIn(marker, self.api)
        self.assertIn('"app-manager" -> {', self.profile)
        self.assertIn('ProfileMenuItem("Apps & Games"', self.profile)
        start = self.profile.index('"app-manager" -> {')
        snippet = self.profile[start:start + 5000]
        for marker in (
            "Hosted Apps",
            "Games",
            "Mobile Apps",
            "Export ZIP",
            "onManageApp",
        ):
            self.assertIn(marker, snippet)
        self.assertIn("onManageApp = viewModel::manageApp", self.app)
        self.assertIn('"app-manager" ->', self.vm)

    def test_remaining_app_strings_have_arabic_translations(self):
        for english, arabic in (
            ("Add Approved Sender", "إضافة مرسل معتمد"),
            ("Add Voice Dictionary Terms", "إضافة مصطلحات قاموس الصوت"),
            ("Add Workflow Email", "إضافة بريد سير العمل"),
            ("Create Personal Skill", "إنشاء مهارة شخصية"),
            ("Create new", "إنشاء جديد"),
            ("Next ›", "التالي ›"),
            ("‹ Previous", "‹ السابق"),
            ("Back to files", "العودة إلى الملفات"),
            ("Back to tasks", "العودة إلى المهام"),
            ("No tasks recorded yet", "لا توجد مهام مسجّلة بعد"),
            ("Start a new task and Ethos will save your progress here.", "ابدأ مهمة جديدة وسيحفظ Ethos تقدّمك هنا."),
            ("Password (min 6 chars)", "كلمة المرور (6 أحرف على الأقل)"),
            ("Connect to server", "الاتصال بالخادم"),
            ("Start local server", "بدء الخادم المحلي"),
            ("Execution preview", "معاينة التنفيذ"),
            ("Voice input", "الإدخال الصوتي"),
            ("Speak to Ethos", "تحدّث إلى Ethos"),
            ("Working…", "جارٍ العمل…"),
            ("Temporary public preview", "معاينة عامة مؤقتة"),
            ("Load models", "تحميل النماذج"),
            ("Use model", "استخدام النموذج"),
            ("Task instructions", "تعليمات المهمة"),
            ("Instruction", "التعليمات"),
            ("Skill name", "اسم المهارة"),
            ("Monthly BYOK Budget (USD)", "ميزانية BYOK الشهرية (USD)"),
            ("Attached file", "ملف مرفق"),
            ("Uploaded", "تم الرفع"),
            ("Upload failed", "فشل الرفع"),
            ("Could not read selected file", "تعذّر قراءة الملف المحدد"),
            ("File picker is unavailable", "منتقي الملفات غير متاح"),
            ("Apps & Games", "التطبيقات والألعاب"),
            ("Hosted Apps", "التطبيقات المستضافة"),
            ("Games", "الألعاب"),
            ("Mobile Apps", "تطبيقات الجوال"),
            ("Export ZIP", "تصدير ZIP"),
            ("Unpublish", "إلغاء النشر"),
            ("Publish", "نشر"),
        ):
            self.assertIn(f'"{english}" to "{arabic}"', self.theme)


if __name__ == "__main__":
    unittest.main()
