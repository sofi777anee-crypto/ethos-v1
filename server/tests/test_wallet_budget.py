"""Regression tests for real wallet budget reporting and enforcement."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import MockLLMProvider
from agent.server import create_http_server

ROOT = Path(__file__).resolve().parents[2]


class WalletBudgetServerTests(unittest.TestCase):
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
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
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
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw.decode("utf-8", "replace")}
        return status, parsed

    def _set_cost(self, usd):
        agents = list(getattr(self.server.tenant_manager, "_agents", {}).values())
        self.assertTrue(agents, "tenant agents should exist after an authenticated request")
        for tenant_agent in agents:
            tenant_agent.telemetry.estimated_cost_usd = usd

    def test_wallet_reports_remaining_and_exceeded(self):
        status, data = self._request("POST", "/api/wallet/budget", {"budget_limit_usd": 1.0})
        self.assertEqual(status, 200, data)
        status, wallet = self._request("GET", "/api/wallet")
        self.assertEqual(status, 200, wallet)
        w = wallet["wallet"]
        self.assertAlmostEqual(w["budget_limit_usd"], 1.0)
        self.assertAlmostEqual(w["budget_remaining_usd"], 1.0)
        self.assertFalse(w["budget_exceeded"])

        self._set_cost(1.5)
        status, wallet = self._request("GET", "/api/wallet")
        w = wallet["wallet"]
        self.assertAlmostEqual(w["budget_remaining_usd"], 0.0)
        self.assertTrue(w["budget_exceeded"])

        status, data = self._request("POST", "/api/wallet/budget", {"budget_limit_usd": 0})
        self.assertEqual(status, 200, data)
        status, wallet = self._request("GET", "/api/wallet")
        w = wallet["wallet"]
        self.assertIsNone(w["budget_remaining_usd"])
        self.assertFalse(w["budget_exceeded"])

    def test_chat_stream_blocked_when_budget_exceeded(self):
        self._request("POST", "/api/wallet/budget", {"budget_limit_usd": 0.01})
        self._set_cost(1.0)
        status, data = self._request("POST", "/api/chat/stream", {"message": "hello"})
        self.assertEqual(status, 402, data)
        self.assertIn("budget", data.get("error", "").lower())

    def test_chat_blocked_and_completions_blocked_when_budget_exceeded(self):
        self._request("POST", "/api/wallet/budget", {"budget_limit_usd": 0.01})
        self._set_cost(1.0)
        status, data = self._request("POST", "/api/chat", {"message": "hello"})
        self.assertEqual(status, 402, data)
        self.assertIn("budget", data.get("error", "").lower())
        status, data = self._request("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(status, 402, data)

    def test_zero_budget_means_unlimited(self):
        self._request("POST", "/api/wallet/budget", {"budget_limit_usd": 0})
        self._set_cost(1000.0)
        status, data = self._request("POST", "/api/chat", {"message": "hello"})
        self.assertEqual(status, 200, data)
        self.assertIn("reply", data)


class WalletWebScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "website" / "ethos" / "web" / "index.html").read_text(encoding="utf-8")

    def test_wallet_page_shows_enforcement_and_remaining(self):
        start = self.html.index("async function loadAndRenderWalletPage(bodyEl)")
        snippet = self.html[start:start + 3200]
        self.assertIn("budget_exceeded", snippet)
        self.assertIn("budget_remaining_usd", snippet)
        self.assertIn("Budget enforcement", snippet)
        self.assertIn("BYOK", snippet)
        self.assertNotIn("Link Payment", snippet)

    def test_budget_modal_checks_response_before_success_toast(self):
        start = self.html.index("function openSetBudgetModal(cur)")
        snippet = self.html[start:start + 1200]
        self.assertIn("if (!res.ok", snippet)
        self.assertLess(snippet.index("if (!res.ok"), snippet.index("Budget limit updated"))

    def test_fake_payment_metadata_modal_removed(self):
        self.assertNotIn("function openAddPaymentModal", self.html)


class WalletAndroidTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = (ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent" / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")
        cls.theme = (ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent" / "ui" / "theme" / "Theme.kt").read_text(encoding="utf-8")

    def test_wallet_screen_shows_remaining_and_enforcement(self):
        start = self.profile.index('"wallet" -> {')
        snippet = self.profile[start:start + 2400]
        self.assertIn("budget_remaining_usd", snippet)
        self.assertIn("budget_exceeded", snippet)
        self.assertIn("Budget enforcement", snippet)
        self.assertIn("No limit set", self.theme)
        self.assertIn("Exceeded (chat requests blocked)", self.theme)


if __name__ == "__main__":
    unittest.main()
