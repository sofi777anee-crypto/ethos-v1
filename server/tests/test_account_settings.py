"""Regression tests for verified account email/password updates (server, web, app)."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from agent.accounts import AccountManager
from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import MockLLMProvider
from agent.server import create_http_server

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "website" / "ethos" / "web" / "index.html"


class AccountManagerSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.manager = AccountManager(Path(self.temp.name) / "accounts.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_password_update_requires_current_password(self):
        account = self.manager.register("owner@example.com", "secret123")
        uid = account["user_id"]

        with self.assertRaisesRegex(ValueError, "Current password is required"):
            self.manager.update_account(uid, new_password="newsecret456")
        with self.assertRaisesRegex(ValueError, "Current password is incorrect"):
            self.manager.update_account(uid, new_password="newsecret456", current_password="wrong-password")
        self.assertEqual(self.manager.login("owner@example.com", "secret123")["user_id"], uid)

        updated = self.manager.update_account(
            uid, new_password="newsecret456", current_password="secret123",
        )
        self.assertEqual(updated["email"], "owner@example.com")
        with self.assertRaisesRegex(ValueError, "Invalid email or password"):
            self.manager.login("owner@example.com", "secret123")
        self.assertEqual(self.manager.login("owner@example.com", "newsecret456")["user_id"], uid)

    def test_email_update_requires_current_password_validation_and_uniqueness(self):
        owner = self.manager.register("owner@example.com", "secret123")
        other = self.manager.register("other@example.com", "secret123")

        with self.assertRaisesRegex(ValueError, "Current password is required"):
            self.manager.update_account(owner["user_id"], email="new@example.com")
        with self.assertRaisesRegex(ValueError, "Current password is incorrect"):
            self.manager.update_account(
                owner["user_id"], email="new@example.com", current_password="wrong-password",
            )
        with self.assertRaisesRegex(ValueError, "Valid email is required"):
            self.manager.update_account(
                owner["user_id"], email="not-an-email", current_password="secret123",
            )
        with self.assertRaisesRegex(ValueError, "Email already registered"):
            self.manager.update_account(
                owner["user_id"], email=other["email"], current_password="secret123",
            )
        self.assertEqual(self.manager.get_account(owner["user_id"])["email"], "owner@example.com")

        updated = self.manager.update_account(
            owner["user_id"], email="New@Example.com", current_password="secret123",
        )
        self.assertEqual(updated["email"], "new@example.com")
        with self.assertRaisesRegex(ValueError, "Invalid email or password"):
            self.manager.login("owner@example.com", "secret123")
        self.assertEqual(self.manager.login("new@example.com", "secret123")["user_id"], owner["user_id"])

    def test_short_password_is_rejected_and_account_is_unchanged(self):
        account = self.manager.register("owner@example.com", "secret123")
        with self.assertRaisesRegex(ValueError, "at least 6 characters"):
            self.manager.update_account(
                account["user_id"], new_password="12345", current_password="secret123",
            )
        self.assertEqual(self.manager.login("owner@example.com", "secret123")["user_id"], account["user_id"])


class AccountSettingsServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.ws = root / "workspace"
        self.data = root / "data"
        self.ws.mkdir()
        self.data.mkdir()
        self.agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock", model="mock", workspace_dir=self.ws,
                data_dir=self.data, enable_reflection=False,
            ),
            llm=MockLLMProvider(),
        )
        self.server = create_http_server(
            self.agent, host="127.0.0.1", port=0,
            api_keys=[], enable_cron_worker=False,
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        try:
            self.server.tenant_manager.shutdown_all()
        except Exception:
            pass
        self.temp.cleanup()

    def _request(self, method, path, payload=None, token="", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        hdrs = {"Content-Type": "application/json"}
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        hdrs.update(headers or {})
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        try:
            conn.request(method, path, body=body, headers=hdrs)
            response = conn.getresponse()
            raw = response.read()
            status = response.status
            return status, (json.loads(raw) if raw else {})
        finally:
            conn.close()

    def _register(self, email, password="secret123"):
        status, data = self._request(
            "POST", "/api/auth/register",
            {"email": email, "password": password},
            headers={"X-Request-API-Key": "1"},
        )
        self.assertEqual(status, 201, data)
        self.assertTrue(data.get("api_key"), data)
        return data

    def test_account_update_verifies_password_and_syncs_profile_email(self):
        owner = self._register("owner@example.com")
        token = owner["api_key"]

        status, data = self._request(
            "POST", "/api/account/update", {"email": "new@example.com"}, token=token,
        )
        self.assertEqual(status, 400, data)
        self.assertIn("Current password", data["error"])
        status, acct = self._request("GET", "/api/account", token=token)
        self.assertEqual(status, 200, acct)
        self.assertEqual(acct["email"], "owner@example.com")

        status, data = self._request(
            "POST", "/api/account/update",
            {"email": "new@example.com", "current_password": "wrong-password"},
            token=token,
        )
        self.assertEqual(status, 400, data)
        self.assertIn("incorrect", data["error"].lower())
        status, state = self._request("GET", "/api/profile/state", token=token)
        self.assertEqual(status, 200, state)
        self.assertNotEqual(state["preferences"].get("email"), "new@example.com")

        status, data = self._request(
            "POST", "/api/account/update",
            {"email": "New@Example.com", "current_password": "secret123"},
            token=token,
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["account"]["email"], "new@example.com")
        self.assertEqual(data["preferences"]["email"], "new@example.com")
        status, state = self._request("GET", "/api/profile/state", token=token)
        self.assertEqual(state["preferences"]["email"], "new@example.com")

        status, _ = self._request("POST", "/api/auth/login", {"email": "owner@example.com", "password": "secret123"})
        self.assertEqual(status, 401)
        status, logged_in = self._request(
            "POST", "/api/auth/login", {"email": "new@example.com", "password": "secret123"},
        )
        self.assertEqual(status, 200, logged_in)
        self.assertEqual(logged_in["user_id"], owner["user_id"])

    def test_password_update_verifies_current_password_and_changes_login(self):
        owner = self._register("owner@example.com")
        token = owner["api_key"]

        status, data = self._request(
            "POST", "/api/account/update", {"new_password": "newsecret456"}, token=token,
        )
        self.assertEqual(status, 400, data)
        self.assertIn("Current password", data["error"])
        status, data = self._request(
            "POST", "/api/account/update",
            {"new_password": "newsecret456", "current_password": "wrong-password"},
            token=token,
        )
        self.assertEqual(status, 400, data)
        status, data = self._request(
            "POST", "/api/account/update",
            {"new_password": "123", "current_password": "secret123"},
            token=token,
        )
        self.assertEqual(status, 400, data)
        self.assertIn("at least 6", data["error"])

        status, data = self._request(
            "POST", "/api/account/update",
            {"new_password": "newsecret456", "current_password": "secret123"},
            token=token,
        )
        self.assertEqual(status, 200, data)
        status, _ = self._request(
            "POST", "/api/auth/login", {"email": "owner@example.com", "password": "secret123"},
        )
        self.assertEqual(status, 401)
        status, data = self._request(
            "POST", "/api/auth/login", {"email": "owner@example.com", "password": "newsecret456"},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["user_id"], owner["user_id"])

    def test_duplicate_and_invalid_email_updates_are_rejected(self):
        owner = self._register("owner@example.com")
        other = self._register("other@example.com")
        token = owner["api_key"]

        status, data = self._request(
            "POST", "/api/account/update",
            {"email": other["email"], "current_password": "secret123"},
            token=token,
        )
        self.assertEqual(status, 400, data)
        self.assertIn("already registered", data["error"])
        status, data = self._request(
            "POST", "/api/account/update",
            {"email": "invalid-email", "current_password": "secret123"},
            token=token,
        )
        self.assertEqual(status, 400, data)
        status, acct = self._request("GET", "/api/account", token=token)
        self.assertEqual(acct["email"], "owner@example.com")

    def test_name_update_works_in_local_open_but_email_and_password_require_account(self):
        status, data = self._request("POST", "/api/account/update", {"name": "Local Owner"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["preferences"]["name"], "Local Owner")

        for payload in (
            {"email": "local@example.com"},
            {"new_password": "secret456", "current_password": "secret123"},
        ):
            status, data = self._request("POST", "/api/account/update", payload)
            self.assertEqual(status, 400, data)
            self.assertIn("Sign in", data["error"])
        status, data = self._request("GET", "/api/auth/me")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["mode"], "local_open")


class AccountWebParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = WEB.read_text(encoding="utf-8")

    def test_website_account_edits_use_real_endpoint_with_current_password(self):
        start = self.html.index("async function updateAccountSettings(")
        snippet = self.html[start:start + 1700]
        self.assertIn("/api/account/update", snippet)
        self.assertIn("data.account", snippet)
        for marker in ("function openEditEmailModal(", "function openChangePasswordModal("):
            self.assertIn(marker, self.html)
        email_start = self.html.index("function openEditEmailModal(")
        email_snippet = self.html[email_start:email_start + 1400]
        self.assertIn("current_password", email_snippet)
        self.assertIn("updateAccountSettings", email_snippet)
        password_start = self.html.index("function openChangePasswordModal(")
        password_snippet = self.html[password_start:password_start + 1400]
        self.assertIn("new_password", password_snippet)
        self.assertIn("current_password", password_snippet)
        self.assertNotIn("Workspace API keys & security active", self.html)

        account_start = self.html.index("} else if (name === 'account') {")
        account_snippet = self.html[account_start:account_start + 2600]
        self.assertIn("ethosSessionState === 'account'", account_snippet)
        self.assertIn("openEditEmailModal", account_snippet)
        self.assertIn("openChangePasswordModal", account_snippet)
        self.assertIn("Sign in with an account to change your email or password.", account_snippet)

    def test_new_account_strings_have_arabic_translations(self):
        for english, arabic in (
            ("Tap to change profile color", "اضغط لتغيير لون الملف الشخصي"),
            ("Current password", "كلمة المرور الحالية"),
            ("New password (at least 6 characters)", "كلمة مرور جديدة (6 أحرف على الأقل)"),
            ("Current password is required", "كلمة المرور الحالية مطلوبة"),
            ("Current password is incorrect.", "كلمة المرور الحالية غير صحيحة."),
            ("Email updated", "تم تحديث البريد الإلكتروني"),
            ("Password updated", "تم تحديث كلمة المرور"),
            ("Could not update account", "تعذّر تحديث الحساب"),
            ("Sign in with an account to change your email or password.", "سجّل الدخول بحساب لتغيير البريد الإلكتروني أو كلمة المرور."),
        ):
            self.assertIn(f'"{english}": "{arabic}"', self.html)


if __name__ == "__main__":
    unittest.main()
