"""Regression tests for real cloud computer provisioning from the UI."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from agent.cloud_sandbox import CloudSandboxManager
from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import MockLLMProvider
from agent.server import create_http_server

ROOT = Path(__file__).resolve().parents[2]


class _FakeRunner:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        return {"returncode": 0, "stdout": "ok", "stderr": ""}


class CloudSandboxManagerTests(unittest.TestCase):
    def test_destroy_kills_container_and_clears_state(self):
        runner = _FakeRunner()
        with tempfile.TemporaryDirectory() as tmp:
            mgr = CloudSandboxManager(Path(tmp), runner_fn=runner, e2b_api_key="")
            ws = Path(tmp) / "ws"
            ws.mkdir()
            res = mgr.provision("tenant_x", ws)
            self.assertTrue(res.get("ok"), res)
            self.assertEqual(res.get("mode"), "docker")
            destroyed = mgr.destroy("tenant_x")
            self.assertTrue(destroyed.get("ok"), destroyed)
            self.assertTrue(destroyed.get("destroyed"), destroyed)
            self.assertTrue(any("rm" in call for call in runner.calls), runner.calls)
            self.assertEqual(mgr.list_sandboxes(tenant_id="tenant_x"), [])
            again = mgr.destroy("tenant_x")
            self.assertTrue(again.get("ok"))
            self.assertFalse(again.get("destroyed"))

    def test_provision_without_runtime_returns_actionable_error(self):
        env_backup = {}
        for key in ("ETHOS_ALLOW_LOCAL_SANDBOX", "ETHOS_SANDBOX_PROVIDER", "E2B_API_KEY"):
            import os
            env_backup[key] = os.environ.pop(key, None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                mgr = CloudSandboxManager(Path(tmp), e2b_handler=None, e2b_api_key="")
                mgr.docker_available = lambda: False
                res = mgr.provision("tenant_y", Path(tmp))
                self.assertFalse(res.get("ok"))
                self.assertIn("Docker", res.get("error", ""))
        finally:
            import os
            for key, val in env_backup.items():
                if val is not None:
                    os.environ[key] = val


class CloudComputerServerTests(unittest.TestCase):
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
        return status, json.loads(raw) if raw else {}

    def test_sandboxes_status_reports_provider_and_api_key_state(self):
        status, data = self._request("GET", "/api/sandboxes")
        self.assertEqual(status, 200, data)
        self.assertIn("docker_available", data)
        self.assertIn("e2b_configured", data)
        self.assertIn("sandboxes", data)

    def test_destroy_unknown_sandbox_is_ok_and_not_destroyed(self):
        status, data = self._request("POST", "/api/sandboxes", {"action": "destroy"})
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("destroyed"))


class CloudComputerWebScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "website" / "ethos" / "web" / "index.html").read_text(encoding="utf-8")

    def test_computer_page_loads_real_sandboxes(self):
        start = self.html.index("async function loadAndRenderComputerPage(bodyEl)")
        snippet = self.html[start:start + 2600]
        self.assertIn("fetch('/api/sandboxes'", snippet)
        self.assertIn("e2b_configured", snippet)
        self.assertIn("sandboxData.sandboxes", snippet)

    def test_cloud_creation_provisions_real_sandbox_not_profile_metadata(self):
        start = self.html.index("function addComputerItem(kind)")
        snippet = self.html[start:start + 2200]
        self.assertIn("action: 'provision'", snippet)
        self.assertIn("/api/sandboxes", snippet)
        self.assertIn("if (!res.ok || !data.ok)", snippet)
        self.assertNotIn("kind: 'cloud'", snippet)

    def test_remove_cloud_calls_destroy_endpoint(self):
        start = self.html.index("async function removeComputerItem(kind, idx)")
        snippet = self.html[start:start + 1400]
        self.assertIn("action: 'destroy'", snippet)
        self.assertIn("/api/sandboxes", snippet)

    def test_pair_local_uses_desktop_pair_endpoint(self):
        start = self.html.index("function addComputerItem(kind)")
        snippet = self.html[start:start + 2400]
        self.assertIn("/api/desktop/pair", snippet)


if __name__ == "__main__":
    unittest.main()
