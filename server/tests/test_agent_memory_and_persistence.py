import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent, classify_user_intent
from agent.llm import LLMResponse, MockLLMProvider
from agent.tenant import TenantManager

ROOT = Path(__file__).resolve().parents[2]
SERVER_DIR = ROOT / "server" / "ethos"


def _write_profile_state(profile_data_dir: Path, state: dict) -> None:
    profile_data_dir.mkdir(parents=True, exist_ok=True)
    (profile_data_dir / "profile_state.json").write_text(
        json.dumps(state, ensure_ascii=False), encoding="utf-8"
    )


class AgentPromptInjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "profiles" / "mobile" / "workspace"
        self.data_dir = self.root / "profiles" / "mobile" / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        self.prompts = []

        def handler(messages, system_prompt, tools):
            self.prompts.append(system_prompt)
            return LLMResponse(content="ok")

        self.llm = MockLLMProvider(handler)
        self.agent = None

    def tearDown(self):
        if self.agent is not None:
            self.agent.shutdown()
        self.temp_dir.cleanup()

    def _new_agent(self):
        config = AgentConfig(
            provider="mock",
            model="mock",
            workspace_dir=self.workspace,
            data_dir=self.data_dir,
        )
        self.agent = GeneralAIAgent(config=config, llm=self.llm)
        return self.agent

    def test_fast_path_receives_name_and_freshly_added_knowledge(self):
        self.assertTrue(classify_user_intent("ما اسمي؟")["fast_path"])
        self.assertTrue(classify_user_intent("ما مشروعي المفضل؟")["fast_path"])
        _write_profile_state(self.data_dir, {
            "preferences": {"name": "سفيان"},
            "knowledge": {
                "enabled": True,
                "items": [
                    {"id": "one", "title": "ملاحظة قديمة", "content": "المستخدم يحب الشاي الأخضر", "enabled": True},
                    {"id": "disabled", "title": "سري", "content": "معلومة معطلة", "enabled": False},
                ],
            },
        })
        agent = self._new_agent()
        # The frozen prompt captured at startup must not stop per-turn injection.
        self.assertNotIn("النسر", agent._frozen_system_prompt)

        agent.run("ما اسمي؟")
        prompt = self.prompts[-1]
        self.assertIn("<user_profile>", prompt)
        self.assertIn("سفيان", prompt)
        self.assertIn("<knowledge_context>", prompt)
        self.assertIn("الشاي الأخضر", prompt)
        self.assertNotIn("معلومة معطلة", prompt)

        # Add knowledge after the session is already open; the next fast turn
        # must read the new profile state instead of a stale cached copy.
        _write_profile_state(self.data_dir, {
            "preferences": {"name": "سفيان"},
            "knowledge": {
                "enabled": True,
                "items": [
                    {"id": "one", "title": "ملاحظة قديمة", "content": "المستخدم يحب الشاي الأخضر", "enabled": True},
                    {"id": "two", "title": "المشروع", "content": "المشروع المفضل للمستخدم هو النسر", "enabled": True},
                ],
            },
        })
        self.prompts.clear()
        agent.run("ما مشروعي المفضل؟")
        prompt = self.prompts[-1]
        self.assertIn("سفيان", prompt)
        self.assertIn("النسر", prompt)

    def test_new_conversation_agent_remembers_user_name(self):
        _write_profile_state(self.data_dir, {
            "preferences": {"name": "سفيان"},
            "knowledge": {"enabled": True, "items": []},
        })
        agent = self._new_agent()
        manager = TenantManager(default_agent=agent)
        try:
            sid = agent.session_store.new_session(title="New conversation")
            conversation_agent, lock = manager.get_conversation_agent(
                "default", sid, create_isolated=True
            )
            self.assertEqual(conversation_agent.config.profile_dir, agent.config.profile_dir)
            self.assertNotEqual(conversation_agent.config.data_dir, agent.config.data_dir)
            self.prompts.clear()
            with lock:
                conversation_agent.run("ما اسمي؟")
            prompt = self.prompts[-1]
            self.assertIn("<user_profile>", prompt)
            self.assertIn("سفيان", prompt)
        finally:
            manager.shutdown_all()

    def test_legacy_placeholder_names_are_not_injected(self):
        _write_profile_state(self.data_dir, {
            "preferences": {"name": "Local User", "email": "soufyane@example.com"},
            "knowledge": {"enabled": True, "items": []},
        })
        agent = self._new_agent()
        agent.run("Who am I?")
        prompt = self.prompts[-1]
        self.assertNotIn("- Name: Local User", prompt)
        self.assertIn("soufyane@example.com", prompt)


class ServerDataRootIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Import once so we fail early if the server entrypoint cannot be found.
        assert (SERVER_DIR / "main.py").is_file()

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_root = Path(self.temp_dir.name) / "ethos-data"
        self.process = None
        self.port = self._free_port()

    def tearDown(self):
        self._stop_server()
        self.temp_dir.cleanup()

    @staticmethod
    def _free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def _start_server(self):
        self.process = subprocess.Popen(
            [
                sys.executable, "main.py",
                "--serve", "--no-docker",
                "--provider", "mock", "--model", "mock",
                "--host", "127.0.0.1", "--port", str(self.port),
                "--profile", "mobile",
                "--data-root", str(self.data_root),
            ],
            cwd=str(SERVER_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 20.0
        last_error = None
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise AssertionError(
                    "Server exited before becoming ready: "
                    + (self.process.stderr.read() if self.process.stderr else "")
                )
            try:
                status, _ = self._request("GET", "/healthz", timeout=1.0)
                if status == 200:
                    return
            except Exception as exc:  # noqa: BLE001 - connection refused while starting
                last_error = exc
            time.sleep(0.1)
        raise AssertionError(f"Server did not start in time: {last_error}")

    def _stop_server(self):
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        if self.process.stderr:
            self.process.stderr.close()
        self.process = None

    def _request(self, method, path, payload=None, headers=None, timeout=5.0):
        data = None
        request_headers = dict(headers or {})
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers=request_headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read().decode("utf-8")
                return response.status, json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8")
            return exc.code, json.loads(body) if body else {}

    def test_data_root_persists_profile_knowledge_and_cron_across_restart(self):
        self._start_server()
        status, reset = self._request("POST", "/api/sessions/reset", {})
        self.assertEqual(status, 200, reset)
        old_sid = reset["session_id"]
        status, project = self._request(
            "POST", "/api/projects",
            {"action": "create", "name": "مشروع الاختبار", "assign_current": True},
        )
        self.assertEqual(status, 200, project)
        status, _ = self._request(
            "POST", "/api/profile/state",
            {
                "preferences": {
                    "name": "سفيان",
                    "language": "العربية",
                    "appearance": "dark",
                },
                "knowledge": {
                    "enabled": True,
                    "items": [{
                        "title": "هوية المستخدم",
                        "content": "اسم المستخدم هو سفيان",
                        "enabled": True,
                    }],
                },
            },
        )
        self.assertEqual(status, 200)
        status, cron = self._request(
            "POST", "/api/cron",
            {
                "action": "create",
                "name": "مهمة يومية",
                "prompt": "راجع المهام",
                "recurrence": "daily",
                "time": "08:00",
                "timezone": "UTC",
            },
        )
        self.assertIn(status, (200, 201), cron)

        # Branching is routed to the conversation agent because it is not an
        # account-scoped path. It must still read/write the account profile state.
        status, chat = self._request(
            "POST", "/api/chat", {"message": "مرحبا"},
            headers={"X-Conversation-ID": old_sid},
        )
        self.assertEqual(status, 200, chat)
        status, branch = self._request(
            "POST", "/api/session/branch",
            {"target_session_id": old_sid},
            headers={"X-Conversation-ID": old_sid},
        )
        self.assertEqual(status, 200, branch)
        new_sid = branch["session_id"]

        status, state = self._request("GET", "/api/profile/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["preferences"]["name"], "سفيان")
        self.assertEqual(state["preferences"]["language"], "العربية")
        self.assertEqual(state["preferences"]["appearance"], "dark")
        self.assertEqual(state["knowledge"]["items"][0]["content"], "اسم المستخدم هو سفيان")
        self.assertEqual(state["session_projects"].get(old_sid), project["project"]["id"])
        self.assertEqual(state["session_projects"].get(new_sid), project["project"]["id"])

        profile_file = self.data_root / "profiles" / "mobile" / "data" / "profile_state.json"
        jobs_file = self.data_root / "profiles" / "mobile" / "data" / "jobs.json"
        self.assertTrue(profile_file.is_file())
        self.assertTrue(jobs_file.is_file())
        # Conversation isolation must not create a second profile state copy.
        self.assertFalse(
            (self.data_root / "profiles" / "mobile" / "conversations" / old_sid / "data" / "profile_state.json").is_file()
        )
        stored = json.loads(profile_file.read_text(encoding="utf-8"))
        self.assertEqual(stored["session_projects"].get(new_sid), project["project"]["id"])

        self._stop_server()
        self._start_server()
        status, state = self._request("GET", "/api/profile/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["preferences"]["name"], "سفيان")
        self.assertEqual(state["preferences"]["appearance"], "dark")
        self.assertEqual(state["knowledge"]["items"][0]["content"], "اسم المستخدم هو سفيان")
        status, cron = self._request("GET", "/api/cron")
        self.assertEqual(status, 200)
        self.assertEqual([job["name"] for job in cron["jobs"]], ["مهمة يومية"])
        status, search = self._request(
            "GET", "/api/knowledge/search?q=" + urllib.parse.quote("سفيان")
        )
        self.assertEqual(status, 200, search)
        self.assertTrue(search.get("results"), search)


if __name__ == "__main__":
    unittest.main()
