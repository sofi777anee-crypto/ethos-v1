"""Regression tests for real public share links and removal of fake collaboration UI."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import MockLLMProvider
from agent.memory import Message, SessionStore
from agent.server import create_http_server

ROOT = Path(__file__).resolve().parents[2]


class SessionShareStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = SessionStore(Path(self.temp.name) / "sessions.db")
        self.sid = self.store.new_session(title="Share test")

    def tearDown(self):
        self.temp.cleanup()

    def test_public_share_creates_token_and_resolves_session(self):
        state = self.store.set_session_share(self.sid, "public")
        self.assertEqual(state["share_mode"], "public")
        self.assertTrue(state["share_token"])
        found = self.store.find_public_session(state["share_token"])
        self.assertIsNotNone(found)
        self.assertEqual(found["session_id"], self.sid)
        meta = self.store.get_session_meta(self.sid)
        self.assertEqual(meta["share_mode"], "public")
        self.store.log_message(self.sid, Message(role="user", content="hello"))
        listed = {s["session_id"]: s for s in self.store.list_sessions()}
        self.assertEqual(listed[self.sid]["share_mode"], "public")

    def test_revoking_clears_token_and_resharing_rotates_token(self):
        first = self.store.set_session_share(self.sid, "public")["share_token"]
        revoked = self.store.set_session_share(self.sid, "only_me")
        self.assertEqual(revoked["share_mode"], "only_me")
        self.assertEqual(revoked["share_token"], "")
        self.assertIsNone(self.store.find_public_session(first))
        second = self.store.set_session_share(self.sid, "public")["share_token"]
        self.assertTrue(second)
        self.assertNotEqual(first, second)
        self.assertIsNone(self.store.find_public_session(first))
        self.assertIsNotNone(self.store.find_public_session(second))

    def test_set_share_mode_alias_used_by_data_controls(self):
        state = self.store.set_share_mode(self.sid, "public")
        self.assertEqual(state["share_mode"], "public")
        self.store.set_share_mode(self.sid, "only_me")
        self.assertEqual(self.store.get_session_meta(self.sid)["share_mode"], "only_me")


class ShareServerTests(unittest.TestCase):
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

    def _request(self, method, path, payload=None, auth=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {}
        if auth:
            headers["Authorization"] = "Bearer user-key"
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
            data = json.loads(raw) if raw else {}
        except Exception:
            data = {"raw": raw.decode("utf-8", errors="replace")}
        return status, data

    def test_share_endpoints_roundtrip_and_public_read_only_view(self):
        status, chat = self._request("POST", "/api/chat", {"message": "private question"})
        self.assertEqual(status, 200, chat)

        status, share = self._request("GET", "/api/session/share")
        self.assertEqual(status, 200, share)
        self.assertEqual(share["share_mode"], "only_me")

        status, share = self._request("POST", "/api/session/share", {"mode": "public"})
        self.assertEqual(status, 200, share)
        self.assertEqual(share["share_mode"], "public")
        token = share["share_token"]
        self.assertTrue(token)

        status, share = self._request("GET", "/api/session/share")
        self.assertEqual(status, 200, share)
        self.assertEqual(share["share_token"], token)

        status, public = self._request("GET", f"/api/public/share/{token}", auth=False)
        self.assertEqual(status, 200, public)
        self.assertIn("messages", public)
        self.assertTrue(any("private question" in str(m.get("content", "")) for m in public["messages"]))
        self.assertNotIn("password", json.dumps(public).lower())

        status, controls = self._request("GET", "/api/data-controls")
        self.assertEqual(status, 200, controls)
        shared_ids = [s.get("session_id") or s.get("id") for s in controls["shared_tasks"]]
        self.assertIn(public["session_id"], shared_ids)

        status, revoked = self._request("POST", "/api/session/share", {"mode": "only_me"})
        self.assertEqual(status, 200, revoked)
        self.assertEqual(revoked["share_mode"], "only_me")
        self.assertEqual(revoked["share_token"], "")

        status, gone = self._request("GET", f"/api/public/share/{token}", auth=False)
        self.assertEqual(status, 404, gone)

        status, controls = self._request("GET", "/api/data-controls")
        self.assertEqual(status, 200, controls)
        shared_ids = [s.get("session_id") or s.get("id") for s in controls["shared_tasks"]]
        self.assertNotIn(public["session_id"], shared_ids)

    def test_public_share_endpoint_rejects_invalid_token(self):
        status, data = self._request("GET", "/api/public/share/not-a-real-token", auth=False)
        self.assertEqual(status, 404, data)

    def test_share_requires_authentication(self):
        status, data = self._request("POST", "/api/session/share", {"mode": "public"}, auth=False)
        self.assertEqual(status, 401, data)


class ShareWebScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "website" / "ethos" / "web" / "index.html").read_text(encoding="utf-8")

    def test_fake_collaboration_invite_controls_removed(self):
        self.assertNotIn("Invite collaborator", self.html)
        self.assertNotIn("Share invite link", self.html)
        self.assertNotIn("submitCollaboratorInvite", self.html)

    def test_share_visibility_persists_via_share_endpoint(self):
        start = self.html.index("function setShareVisibility(")
        snippet = self.html[start:start + 1800]
        self.assertIn("/api/session/share", snippet)
        self.assertNotIn('showToast("Public access enabled")', snippet)

    def test_website_supports_public_read_only_share_view(self):
        self.assertIn("/api/public/share/", self.html)
        self.assertIn("showPublicShare", self.html)
        self.assertIn("Read-only", self.html)
        self.assertNotIn("?session=", self.html)


class ShareAndroidTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chat = (ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent" / "ui" / "screens" / "ChatScreen.kt").read_text(encoding="utf-8")
        cls.theme = (ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent" / "ui" / "theme" / "Theme.kt").read_text(encoding="utf-8")

    def test_android_share_opens_system_share_sheet(self):
        start = self.chat.index('contentDescription = "Share conversation"')
        snippet = self.chat[start - 200:start + 1000]
        self.assertIn("Intent.ACTION_SEND", snippet)
        self.assertNotIn("Conversation copied", snippet)
        self.assertIn('"Share conversation"', self.theme)


if __name__ == "__main__":
    unittest.main()
