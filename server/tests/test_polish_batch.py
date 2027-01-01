"""Regression tests for recent-tasks navigation, real webhook testing, wallet action, and hub responses."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.gateway import MessagingWebhookBridge
from agent.llm import MockLLMProvider
from agent.server import create_http_server

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "website" / "ethos" / "web" / "index.html"
APP = ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent"


class WebsitePolishTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = WEB.read_text(encoding="utf-8")

    def test_recent_tasks_drawer_rows_open_session(self):
        start = self.html.index("async function openRecentTasksDrawer()")
        snippet = self.html[start:start + 1200]
        self.assertIn("closeDrawer(); switchToSession(", snippet)
        self.assertIn("jsArg(s.session_id)", snippet)
        self.assertNotIn('<div class="file-row"><span>', snippet)

    def test_test_webhook_does_not_skip_outbound(self):
        start = self.html.index("function openTestWebhookModal()")
        snippet = self.html[start:start + 1800]
        self.assertNotIn("skip_outbound", snippet)
        self.assertIn("/api/webhooks/", snippet)
        self.assertIn("data.outbound", snippet)

    def test_website_exposes_real_send_test_message_modal(self):
        integrations_start = self.html.index("} else if (name === 'integrations') {")
        integrations_snippet = self.html[integrations_start:integrations_start + 3000]
        self.assertIn("openIntegrationSendModal()", integrations_snippet)
        self.assertIn("Send test message", integrations_snippet)
        start = self.html.index("function openIntegrationSendModal()")
        snippet = self.html[start:start + 1800]
        self.assertIn("/api/integrations/send", snippet)
        self.assertIn("platform", snippet)
        self.assertIn("chat_id", snippet)
        self.assertIn("target", snippet)

    def test_new_polish_strings_have_arabic_translations(self):
        for english, arabic in (
            ("Send test message", "إرسال رسالة تجريبية"),
            ("Test message sent", "تم إرسال الرسالة التجريبية"),
            ("Integration send failed", "فشل إرسال التكامل"),
            ("Webhook executed — reply sent", "تم تنفيذ الويب هوك — أُرسل الرد"),
            ("Webhook executed — outbound failed", "تم تنفيذ الويب هوك — فشل الإرسال الخارجي"),
            ("Webhook executed — configure a target to send the reply", "تم تنفيذ الويب هوك — اضبط هدفاً لإرسال الرد"),
        ):
            self.assertIn(f'"{english}": "{arabic}"', self.html)


class AppWalletActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = (APP / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")

    def test_wallet_payment_row_opens_budget_dialog(self):
        start = self.profile.index('"wallet" -> {')
        snippet = self.profile[start:start + 1800]
        self.assertIn('CardRow("Payment & Budget"', snippet)
        row_start = snippet.index('CardRow("Payment & Budget"')
        row_end = snippet.index("RowDivider()", row_start)
        row_snippet = snippet[row_start:row_end]
        self.assertIn("showChevron = true", row_snippet)
        self.assertIn("onClick = onBudget", row_snippet)


class IntegrationWebhookServerTests(unittest.TestCase):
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
        headers = {"Authorization": "Bearer user-key", "Content-Type": "application/json"}
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            return response.status, (json.loads(raw) if raw else {})
        finally:
            conn.close()

    def test_webhook_sends_outbound_when_target_saved(self):
        status, data = self._request("POST", "/api/profile/state", {
            "integrations": {"slack": {"connected": True, "webhook": "https://hooks.example.test/slack"}},
        })
        self.assertEqual(status, 200, data)
        with mock.patch.object(
            MessagingWebhookBridge, "send_slack",
            return_value={"ok": True, "response": "ok"},
        ) as send:
            status, data = self._request("POST", "/api/webhooks/slack", {
                "event": {"text": "hello", "user": "tester"},
            })
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("outbound", {}).get("attempted"), data)
        self.assertTrue(data["outbound"]["ok"], data)
        send.assert_called_once()

    def test_webhook_respects_skip_outbound_and_reports_skipped(self):
        status, data = self._request("POST", "/api/profile/state", {
            "integrations": {"slack": {"connected": True, "webhook": "https://hooks.example.test/slack"}},
        })
        self.assertEqual(status, 200, data)
        with mock.patch.object(MessagingWebhookBridge, "send_slack") as send:
            status, data = self._request("POST", "/api/webhooks/slack", {
                "event": {"text": "hello", "user": "tester"},
                "skip_outbound": True,
            })
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("outbound", {}).get("attempted", False), data)
        self.assertEqual(data["outbound"].get("reason"), "skip_outbound")
        send.assert_not_called()


class WorkspaceHubLiveResponseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        ws = root / "workspace"
        data = root / "data"
        ws.mkdir()
        data.mkdir()
        agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock", model="mock", workspace_dir=ws,
                data_dir=data, enable_reflection=False,
            ),
            llm=MockLLMProvider(),
        )
        cls.server = create_http_server(
            agent, host="127.0.0.1", port=0,
            api_keys=["user-key"], enable_cron_worker=False,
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
        headers = {"Authorization": "Bearer user-key", "Content-Type": "application/json"}
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            return response.status, (json.loads(raw) if raw else {})
        finally:
            conn.close()

    def test_auto_tab_endpoints_match_website_keys(self):
        status, data = self._request("POST", "/api/automations", {
            "name": "Lead Webhook",
            "event_type": "lead_captured",
            "prompt_template": "Handle lead {payload}",
        })
        self.assertEqual(status, 200, data)
        status, data = self._request("POST", "/api/hub/connectors", {
            "action": "register_connector",
            "provider": "github",
            "name": "Repo Bot",
        })
        self.assertEqual(status, 200, data)

        status, automations = self._request("GET", "/api/automations")
        self.assertEqual(status, 200, automations)
        self.assertIsInstance(automations.get("rules"), list)
        self.assertTrue(any(r.get("name") == "Lead Webhook" for r in automations["rules"]))

        status, hub = self._request("GET", "/api/hub/connectors")
        self.assertEqual(status, 200, hub)
        self.assertIsInstance(hub.get("configured"), list)
        self.assertIsInstance(hub.get("catalog"), list)
        self.assertIsInstance(hub.get("mcp_servers"), list)
        self.assertTrue(any(c.get("name") == "Repo Bot" for c in hub["configured"]))

        html = WEB.read_text(encoding="utf-8")
        auto_start = html.index("} else if (tab === 'auto') {")
        snippet = html[auto_start:auto_start + 1600]
        for key in ("autoR.rules", "connR.configured", "connR.catalog", "connR.mcp_servers"):
            self.assertIn(key, snippet)


if __name__ == "__main__":
    unittest.main()
