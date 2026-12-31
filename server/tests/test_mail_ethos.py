"""Regression tests for honest Mail Ethos status tied to the real Email gateway."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import MockLLMProvider
from agent.server import _load_profile_state, create_http_server

ROOT = Path(__file__).resolve().parents[2]
LEGACY_ALIAS = "soufyane@ethos.bot"


class MailEthosProfileMigrationTests(unittest.TestCase):
    def test_load_profile_drops_legacy_mail_address_in_local_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            (data_dir / "profile_state.json").write_text(json.dumps({
                "mail_ethos": {
                    "address": LEGACY_ALIAS,
                    "workflows": [],
                    "approved_senders": [LEGACY_ALIAS],
                    "inbox": [],
                }
            }), encoding="utf-8")
            state = _load_profile_state(data_dir, account=None)
            self.assertEqual(state["mail_ethos"]["address"], "")
            self.assertNotIn(LEGACY_ALIAS, state["mail_ethos"]["approved_senders"])

    def test_load_profile_uses_configured_email_agent_address(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            (data_dir / "profile_state.json").write_text(json.dumps({
                "mail_ethos": {
                    "address": LEGACY_ALIAS,
                    "approved_senders": [LEGACY_ALIAS],
                },
                "email_agent": {
                    "address": "owner@example.com",
                    "password": "secret",
                    "smtp_host": "smtp.example.com",
                    "imap_host": "imap.example.com",
                },
            }), encoding="utf-8")
            state = _load_profile_state(data_dir, account=None)
            self.assertEqual(state["mail_ethos"]["address"], "owner@example.com")
            self.assertNotIn(LEGACY_ALIAS, state["mail_ethos"]["approved_senders"])
            self.assertTrue(state["email_agent"]["configured"])


class MailEthosServerTests(unittest.TestCase):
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
            api_keys=["user-key"], enable_cron_worker=False,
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

    def _request(self, method, path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        headers = {"Authorization": "Bearer user-key"}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        status = response.status
        conn.close()
        return status, (json.loads(raw) if raw else {})

    def test_fresh_profile_has_no_fixed_ethos_alias(self):
        status, state = self._request("GET", "/api/profile/state")
        self.assertEqual(status, 200, state)
        self.assertEqual(state["mail_ethos"]["address"], "")
        self.assertNotIn(LEGACY_ALIAS, json.dumps(state))

    def test_email_status_exposes_real_configuration_without_password(self):
        status, data = self._request("GET", "/api/email/status")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["configured"])
        self.assertFalse(data["has_password"])
        self.assertNotIn("password", data)

        status, saved = self._request("POST", "/api/profile/state", {
            "email_agent": {
                "address": "owner@example.com",
                "password": "super-secret-app-password",
                "smtp_host": "smtp.example.com",
                "smtp_port": 465,
                "imap_host": "imap.example.com",
            }
        })
        self.assertEqual(status, 200, saved)
        self.assertNotIn("super-secret-app-password", json.dumps(saved))
        self.assertTrue(saved["email_agent"]["has_password"])

        status, data = self._request("GET", "/api/email/status")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["configured"])
        self.assertEqual(data["address"], "owner@example.com")
        self.assertEqual(data["smtp_host"], "smtp.example.com")
        self.assertEqual(data["mail_ethos_address"], "owner@example.com")
        self.assertTrue(data["has_password"])
        self.assertNotIn("super-secret-app-password", json.dumps(data))

        status, state = self._request("GET", "/api/profile/state")
        self.assertEqual(state["mail_ethos"]["address"], "owner@example.com")
        self.assertNotIn("super-secret-app-password", json.dumps(state))

    def test_trigger_runs_local_agent_task_without_smtp(self):
        status, data = self._request("POST", "/api/mail-ethos/trigger", {
            "subject": "Summarize notes",
            "body": "Please summarize my notes.",
        })
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["entry"]["status"], "completed", data["entry"])
        self.assertNotIn("soufyane@ethos.bot", json.dumps(data))

        status, state = self._request("GET", "/api/profile/state")
        inbox = state["mail_ethos"]["inbox"]
        self.assertTrue(inbox)
        self.assertEqual(inbox[0]["status"], "completed")


class MailEthosWebScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "website" / "ethos" / "web" / "index.html").read_text(encoding="utf-8")

    def test_no_fixed_ethos_alias_in_website(self):
        self.assertNotIn(LEGACY_ALIAS, self.html)

    def test_mail_ethos_page_shows_email_gateway_status_and_local_task_note(self):
        start = self.html.index("} else if (name === 'mail-ethos') {")
        snippet = self.html[start:start + 4400]
        self.assertIn("email_agent", snippet)
        self.assertIn("Configure Email", snippet)
        self.assertIn("SMTP/IMAP", snippet)
        self.assertIn("local agent task", snippet)

    def test_email_page_uses_status_endpoint(self):
        start = self.html.index("} else if (name === 'email-agent') {")
        snippet = self.html[start:start + 2600]
        self.assertIn("/api/email/status", snippet)
        self.assertIn("has_password", snippet)


class MailEthosAndroidTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = (ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent" / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")
        cls.theme = (ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent" / "ui" / "theme" / "Theme.kt").read_text(encoding="utf-8")

    def test_mail_subpage_shows_email_gateway_status(self):
        start = self.profile.index("private fun MailSubpage(")
        snippet = self.profile[start:start + 2400]
        self.assertIn("emailAgent", snippet)
        self.assertIn("Email gateway", snippet)
        self.assertIn("SMTP/IMAP", snippet)
        self.assertIn("Email gateway", self.theme)


if __name__ == "__main__":
    unittest.main()
