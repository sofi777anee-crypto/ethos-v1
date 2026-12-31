"""Regression tests for the unified ConnectorsHub UI and workspace hub tabs."""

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


class ConnectorsHubServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.ws = root / "workspace"
        self.data = root / "data"
        self.ws.mkdir()
        self.data.mkdir()
        self.agent = GeneralAIAgent(
            config=AgentConfig(
                provider="mock",
                model="mock",
                workspace_dir=self.ws,
                data_dir=self.data,
                enable_reflection=False,
            ),
            llm=MockLLMProvider(),
        )
        self.server = create_http_server(
            self.agent,
            host="127.0.0.1",
            port=0,
            api_keys=["user-key"],
            enable_cron_worker=False,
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
        return status, json.loads(raw) if raw else {}

    def test_register_list_and_delete_connector(self):
        status, data = self._request(
            "POST", "/api/hub/connectors",
            {
                "action": "register_connector",
                "provider": "zapier",
                "name": "My Zap",
                "endpoint_url": "https://hooks.example.test/hook",
                "api_key": "secret-token-value",
            },
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"], data)
        connector = data["connector"]
        self.assertEqual(connector["provider"], "zapier")
        self.assertNotEqual(connector["api_key"], "secret-token-value")

        status, listing = self._request("GET", "/api/hub/connectors")
        self.assertEqual(status, 200, listing)
        self.assertTrue(any(c["name"] == "My Zap" for c in listing["configured"]))
        self.assertTrue(any(c["id"] == "zapier" for c in listing["catalog"]))

        status, deleted = self._request(
            "POST", "/api/hub/connectors",
            {"action": "delete_connector", "connector_id": connector["connector_id"]},
        )
        self.assertEqual(status, 200, deleted)
        status, listing = self._request("GET", "/api/hub/connectors")
        self.assertFalse(any(c["name"] == "My Zap" for c in listing["configured"]))

    def test_toggle_connector_updates_enabled_flag(self):
        status, data = self._request(
            "POST", "/api/hub/connectors",
            {"action": "register_connector", "provider": "github", "name": "Repo Bot"},
        )
        self.assertEqual(status, 200, data)
        connector_id = data["connector"]["connector_id"]
        status, toggled = self._request(
            "POST", "/api/hub/connectors",
            {"action": "toggle_connector", "connector_id": connector_id, "enabled": False},
        )
        self.assertEqual(status, 200, toggled)
        status, listing = self._request("GET", "/api/hub/connectors")
        target = next(c for c in listing["configured"] if c["connector_id"] == connector_id)
        self.assertFalse(target["enabled"])


class ConnectorsWebScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "website" / "ethos" / "web" / "index.html").read_text(encoding="utf-8")

    def test_sheet_loads_real_hub_connectors(self):
        start = self.html.index("async function loadConnectors()")
        snippet = self.html[start:start + 1600]
        self.assertIn('fetch("/api/hub/connectors"', snippet)
        self.assertIn("data.configured", snippet)
        self.assertIn("data.catalog", snippet)
        self.assertIn("data.mcp_servers", snippet)
        self.assertNotIn('fetch("/api/connectors")', snippet)

    def test_sheet_registers_and_deletes_hub_connectors(self):
        start = self.html.index("async function addCustomConnector()")
        snippet = self.html[start:start + 1600]
        self.assertIn('action: "register_connector"', snippet)
        self.assertIn("endpoint_url", snippet)
        self.assertIn("api_key", snippet)
        self.assertIn('action: "delete_connector"', self.html)

    def test_workspace_hub_reads_rules_catalog_and_configured(self):
        start = self.html.index("} else if (tab === 'auto') {")
        snippet = self.html[start:start + 1200]
        self.assertIn("autoR.rules", snippet)
        self.assertIn("connR.configured", snippet)
        self.assertIn("connR.catalog", snippet)
        self.assertIn("connR.mcp_servers", snippet)
        self.assertNotIn("connR.connectors", snippet)

    def test_profile_connectors_subpage_uses_hub_data(self):
        start = self.html.index("} else if (name === 'connectors') {")
        snippet = self.html[start:start + 1400]
        self.assertIn("/api/hub/connectors", snippet)
        self.assertNotIn("Find discounted flights", snippet)


if __name__ == "__main__":
    unittest.main()
