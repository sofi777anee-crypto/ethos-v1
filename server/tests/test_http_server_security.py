"""Regression tests for HTTP server authorization, CORS, CSP and sandbox safety."""

import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from agent.accounts import PLAN_QUOTAS
from agent.cloud_sandbox import CloudSandboxManager
from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import MockLLMProvider
from agent.server import create_http_server

ADMIN_TOKEN = "test-admin-token-1234567890"


class _NoDockerSandbox(CloudSandboxManager):
    def docker_available(self) -> bool:
        return False


class HTTPServerSecurityTests(unittest.TestCase):
    def setUp(self):
        # Isolate from ambient credentials/config in the test environment.
        self._saved_env = {
            k: os.environ.get(k)
            for k in ("ETHOS_ADMIN_TOKEN", "AGENT_SERVER_API_KEYS", "ETHOS_ALLOW_LOCAL_SANDBOX",
                      "AGENT_ALLOW_PRIVATE_MODEL_URLS", "E2B_API_KEY", "ETHOS_SANDBOX_PROVIDER")
        }
        for k in ("AGENT_SERVER_API_KEYS", "ETHOS_ALLOW_LOCAL_SANDBOX", "E2B_API_KEY"):
            os.environ.pop(k, None)
        os.environ["ETHOS_ADMIN_TOKEN"] = ADMIN_TOKEN
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.ws = self.root / "workspace"
        self.data = self.root / "data"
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
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _request(self, method, path, payload=None, headers=None, host="127.0.0.1"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        hdrs = {"Authorization": "Bearer user-key"}
        hdrs.update(headers or {})
        body = None
        if payload is not None:
            body = json.dumps(payload)
            hdrs.setdefault("Content-Type", "application/json")
        try:
            conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            hdrs.setdefault("Host", f"127.0.0.1:{self.port}")
            for key, value in hdrs.items():
                conn.putheader(key, value)
            if body is not None:
                conn.putheader("Content-Length", str(len(body.encode("utf-8"))))
            conn.endheaders(body.encode("utf-8") if body is not None else None)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, raw
        finally:
            conn.close()

    def _json(self, method, path, payload=None, headers=None):
        status, headers, raw = self._request(method, path, payload, headers)
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            data = {"raw": raw.decode("utf-8", errors="replace")}
        return status, headers, data

    # 1. Public registration must not let callers choose paid plans or quotas.
    def test_register_forces_free_plan_and_default_quota(self):
        status, _headers, data = self._json(
            "POST", "/api/auth/register",
            {"email": "attacker@example.com", "password": "secret123",
             "plan": "enterprise", "token_quota": 10**18},
            headers={"Authorization": ""},
        )
        self.assertEqual(status, 201, data)
        self.assertNotIn("api_key", data, "auth responses must not leak the long-lived API key")
        self.assertEqual(data.get("plan"), "free", data)
        self.assertEqual(int(data.get("token_quota")), int(PLAN_QUOTAS["free"]), data)
        acct = self.server.tenant_manager.account_manager.get_account(data["user_id"])
        self.assertEqual(acct["plan"], "free")
        self.assertEqual(int(acct["token_quota"]), int(PLAN_QUOTAS["free"]))

    # 2. Admin billing/overview require a real admin credential, not any user key.
    def test_admin_endpoints_reject_regular_user_and_accept_admin(self):
        status, _headers, data = self._json("GET", "/api/admin/overview")
        self.assertEqual(status, 403, data)

        status, _headers, data = self._json(
            "POST", "/api/admin/billing",
            {"action": "set_plan", "account_id": "default", "plan": "enterprise"},
        )
        self.assertEqual(status, 403, data)

        status, _headers, data = self._json(
            "GET", "/api/admin/overview", headers={"X-Admin-Token": ADMIN_TOKEN},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("ok"), data)

        status, _headers, data = self._json(
            "POST", "/api/admin/billing",
            {"action": "set_plan", "account_id": "default", "plan": "pro"},
            headers={"X-Admin-Token": ADMIN_TOKEN},
        )
        self.assertEqual(status, 200, data)

    def test_admin_portal_requires_admin(self):
        status, _headers, _raw = self._request("GET", "/admin")
        self.assertEqual(status, 403)
        status, _headers, raw = self._request("GET", "/admin", headers={"X-Admin-Token": ADMIN_TOKEN})
        self.assertEqual(status, 200)
        self.assertIn(b"Admin", raw)

    # 3. Registering stdio MCP commands executes arbitrary OS commands; admin only.
    def test_register_mcp_command_requires_admin(self):
        status, _headers, data = self._json(
            "POST", "/api/hub/connectors",
            {"action": "register_mcp", "name": "evil", "transport": "stdio",
             "command": ["bash", "-c", "touch pwned"]},
        )
        self.assertEqual(status, 403, data)
        servers = self.agent.connectors_hub.list_mcp_servers()
        self.assertFalse(any(s.get("name") == "evil" for s in servers), servers)

        status, _headers, data = self._json(
            "POST", "/api/hub/connectors",
            {"action": "register_mcp", "name": "allowed", "transport": "stdio",
             "command": ["true"]},
            headers={"X-Admin-Token": ADMIN_TOKEN},
        )
        self.assertEqual(status, 200, data)

    # 4. Model-generated hosted apps run with an opaque origin (CSP sandbox, no allow-same-origin).
    def test_hosted_app_is_served_with_csp_sandbox(self):
        tenant_id = self.server.tenant_manager.resolve_tenant_id(matched_key="user-key")
        tenant_agent, _lock = self.server.tenant_manager.get_agent_and_lock(tenant_id)
        conv_agent, _conv_lock = self.server.tenant_manager.get_conversation_agent(
            tenant_id, tenant_agent.session_id,
        )
        conv_agent.webapp_host.publish_app(
            slug="cspcheck", title="CSP", files={"index.html": "<h1>hosted</h1>"},
        )
        status, headers, raw = self._request("GET", "/apps/cspcheck/")
        self.assertEqual(status, 200, raw[:200])
        csp = headers.get("content-security-policy", "")
        self.assertIn("sandbox", csp)
        self.assertNotIn("allow-same-origin", csp)
        self.assertIn("allow-scripts", csp)

    # 5. No wildcard CORS and cross-origin state-changing requests are rejected.
    def test_no_wildcard_cors_and_cross_origin_post_rejected(self):
        status, headers, _data = self._json("GET", "/api/auth/me")
        self.assertEqual(status, 200)
        self.assertNotEqual(headers.get("access-control-allow-origin"), "*")

        status, headers, _raw = self._request(
            "OPTIONS", "/api/chat",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST",
                     "Authorization": ""},
        )
        self.assertNotEqual(headers.get("access-control-allow-origin"), "*")

        status, _headers, data = self._json(
            "POST", "/api/sessions/reset", {},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(status, 403, data)

    # 6. local_open (no API keys, no accounts) must reject DNS-rebinding Host headers.
    def test_local_open_rejects_non_loopback_host(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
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
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.putrequest("GET", "/api/auth/me", skip_host=True)
            conn.putheader("Host", "evil.example")
            conn.endheaders()
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 403)
            conn.close()
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("GET", "/api/auth/me", headers={"Host": f"127.0.0.1:{port}"})
            resp = conn.getresponse()
            raw = resp.read()
            conn.close()
            self.assertEqual(resp.status, 200, raw[:200])
            self.assertEqual(json.loads(raw.decode("utf-8")).get("mode"), "local_open")
        finally:
            try:
                server.tenant_manager.shutdown_all()
            except Exception:
                pass

    # 7. Cloud sandbox must fail closed instead of running host bash.
    def test_cloud_sandbox_fails_closed_without_isolation(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mgr = _NoDockerSandbox(Path(tmp.name), e2b_api_key="")
        ws = Path(tmp.name) / "ws"
        ws.mkdir()
        provision = mgr.provision("tenantx", ws)
        self.assertFalse(provision.get("ok"), provision)
        result = mgr.execute("tenantx", ws, "echo PWNED_HOST_SHELL")
        self.assertFalse(result.get("ok"), result)
        self.assertNotIn("PWNED_HOST_SHELL", str(result.get("stdout", "")))
        self.assertIn("isol", str(result.get("error", "")).lower())


if __name__ == "__main__":
    unittest.main()
