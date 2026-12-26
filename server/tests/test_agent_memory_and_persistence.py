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
from agent.llm import LLMResponse, MockLLMProvider, ToolCall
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


class WebsiteMultifileBehaviorTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        self.agent = None

    def tearDown(self):
        if self.agent is not None:
            self.agent.shutdown()
        self.temp_dir.cleanup()

    def _new_agent(self, handler):
        config = AgentConfig(
            provider="mock",
            model="mock",
            workspace_dir=self.workspace,
            data_dir=self.data_dir,
            enable_reflection=False,
        )
        self.agent = GeneralAIAgent(config=config, llm=MockLLMProvider(handler))
        return self.agent

    def test_website_intent_and_prompt_require_multifile_project(self):
        self.agent = self._new_agent(lambda messages, system_prompt, tools: LLMResponse(content="ok"))
        intent = classify_user_intent("أنشئ لي موقعاً جميلاً لمقهى")
        self.assertEqual(intent["intent"], "code_and_files")
        self.assertIn("multi-file", intent["hint"])
        prompt = self.agent._build_turn_system_prompt("أنشئ لي موقعاً جميلاً لمقهى")
        self.assertIn("<website_project_policy>", prompt)
        self.assertIn("write_workspace_file", prompt)
        self.assertIn("webapp_publish(source_dir=", prompt)
        self.assertIn("css/styles.css", prompt)
        self.assertIn("js/app.js", prompt)

        single = classify_user_intent("أنشئ صفحة هبوط من ملف واحد")
        self.assertEqual(single["intent"], "code_and_files")
        self.assertIn("single-file", single["hint"])
        single_prompt = self.agent._build_turn_system_prompt("أنشئ صفحة هبوط من ملف واحد")
        self.assertIn("طلب صراحةً صفحة من ملف واحد", single_prompt)

    def test_single_file_publish_is_blocked_until_multifile_project_is_built(self):
        phase = {"stage": 0}
        seen_guard = {"hit": False}

        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأبني لك موقعاً منظماً متعدد الملفات وأتحقق منه.")
            tool_msgs = [m for m in messages if m.role == "tool"]
            stage = phase["stage"]
            if stage == 0:
                phase["stage"] = 1
                return LLMResponse(tool_calls=[ToolCall(
                    id="call-1",
                    name="webapp_publish",
                    arguments={
                        "slug": "cafe",
                        "title": "مقهى",
                        "html_content": "<!doctype html><html><head><meta charset='utf-8'><title>cafe</title><style>body{color:#111}</style></head><body><h1>cafe</h1><script>console.log('x')</script></body></html>",
                    },
                )])
            if stage == 1:
                guard_msg = next(
                    (m.content or "" for m in tool_msgs if "multi_file_website_required" in (m.content or "")),
                    "",
                )
                self.assertIn("multi_file_website_required", guard_msg)
                self.assertIn("projects/cafe", guard_msg)
                self.assertFalse((self.workspace / "hosted_apps" / "cafe" / "index.html").exists())
                seen_guard["hit"] = True
                phase["stage"] = 2
                return LLMResponse(tool_calls=[
                    ToolCall(id="call-2", name="write_workspace_file", arguments={
                        "path": "projects/cafe/index.html",
                        "content": "<!doctype html><html lang='ar'><head><meta charset='utf-8'><title>مقهى</title><link rel='stylesheet' href='css/styles.css'></head><body><main><h1>مقهى</h1></main><script src='js/app.js'></script></body></html>",
                    }),
                    ToolCall(id="call-3", name="write_workspace_file", arguments={
                        "path": "projects/cafe/css/styles.css",
                        "content": "body { font-family: sans-serif; color: #111; }",
                    }),
                    ToolCall(id="call-4", name="write_workspace_file", arguments={
                        "path": "projects/cafe/js/app.js",
                        "content": "console.log('cafe ready');",
                    }),
                ])
            if stage == 2:
                self.assertEqual(
                    sum(1 for m in tool_msgs if m.name == "write_workspace_file"),
                    3,
                )
                phase["stage"] = 3
                return LLMResponse(tool_calls=[ToolCall(
                    id="call-5",
                    name="webapp_publish",
                    arguments={
                        "slug": "cafe",
                        "title": "مقهى",
                        "source_dir": "projects/cafe",
                    },
                )])
            if stage == 3:
                pub_msg = next(
                    (m.content or "" for m in reversed(tool_msgs) if m.name == "webapp_publish"),
                    "",
                )
                self.assertIn('"multi_file": true', pub_msg)
                self.assertIn("css/styles.css", pub_msg)
                self.assertIn("js/app.js", pub_msg)
                phase["stage"] = 4
                return LLMResponse(content="تم إنشاء موقع المقهى كمشروع متعدد الملفات ونشره بنجاح.")
            return LLMResponse(content="تم.")

        agent = self._new_agent(handler)
        result = agent.run("أنشئ لي موقعاً جميلاً لمقهى")
        self.assertTrue(seen_guard["hit"])
        self.assertEqual(phase["stage"], 4)
        self.assertIn("متعدد الملفات", result)
        for rel in ("projects/cafe/index.html", "projects/cafe/css/styles.css", "projects/cafe/js/app.js"):
            self.assertTrue((self.workspace / rel).is_file(), rel)
        self.assertTrue((self.workspace / "hosted_apps" / "cafe" / "index.html").is_file())
        self.assertTrue((self.workspace / "hosted_apps" / "cafe" / "css" / "styles.css").is_file())
        self.assertTrue((self.workspace / "hosted_apps" / "cafe" / "js" / "app.js").is_file())
        app = agent.webapp_host.get_app("cafe")
        self.assertIsNotNone(app)
        self.assertEqual(app["entry_url"], "/apps/cafe/")

    def test_explicit_single_file_request_can_publish_inline_html(self):
        phase = {"stage": 0}

        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأنشئ الصفحة المطلوبة من ملف واحد وأنشرها.")
            if phase["stage"] == 0:
                phase["stage"] = 1
                return LLMResponse(tool_calls=[ToolCall(
                    id="call-1",
                    name="webapp_publish",
                    arguments={
                        "slug": "one-page",
                        "title": "One Page",
                        "html_content": "<!doctype html><html><head><meta charset='utf-8'><title>One</title></head><body><h1>One</h1></body></html>",
                    },
                )])
            phase["stage"] = 2
            return LLMResponse(content="تم نشر الصفحة من ملف واحد.")

        agent = self._new_agent(handler)
        agent.run("أنشئ صفحة هبوط من ملف واحد")
        self.assertEqual(phase["stage"], 2)
        self.assertTrue((self.workspace / "hosted_apps" / "one-page" / "index.html").is_file())
        self.assertIsNotNone(agent.webapp_host.get_app("one-page"))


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

    def test_long_term_memory_api_conflict_search_and_restart_persistence(self):
        self._start_server()
        status, created = self._request("POST", "/api/memory", {
            "action": "remember",
            "content": "المحرر المفضل هو VS Code",
            "category": "preference",
            "key": "editor",
            "scope": "user",
            "confidence": 0.9,
        })
        self.assertEqual(status, 200, created)
        self.assertEqual(created["result"]["status"], "added")
        first_id = created["result"]["memory"]["id"]

        status, updated = self._request("POST", "/api/memory", {
            "action": "remember",
            "content": "المحرر المفضل هو Neovim",
            "category": "preference",
            "key": "editor",
            "scope": "user",
        })
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated["result"]["status"], "updated")
        self.assertEqual(updated["result"]["superseded"][0]["id"], first_id)
        new_id = updated["result"]["memory"]["id"]

        status, search = self._request("GET", "/api/memory/search?q=" + urllib.parse.quote("المحرر"))
        self.assertEqual(status, 200, search)
        self.assertEqual([f["content"] for f in search["facts"]], ["المحرر المفضل هو Neovim"])
        self.assertEqual(search["episodes"], [])

        status, patched = self._request("POST", "/api/memory", {
            "action": "patch",
            "memory_id": new_id,
            "content": "المحرر المفضل هو Helix",
            "importance": 0.95,
        })
        self.assertEqual(status, 200, patched)
        self.assertEqual(patched["result"]["memory"]["content"], "المحرر المفضل هو Helix")

        # Restart the server: the SQLite long-term memory must survive and stay searchable.
        self._stop_server()
        self._start_server()
        status, mem = self._request("GET", "/api/memory")
        self.assertEqual(status, 200, mem)
        contents = [f["content"] for f in mem["facts"]]
        self.assertIn("المحرر المفضل هو Helix", contents)
        self.assertNotIn("المحرر المفضل هو Neovim", contents)
        self.assertGreaterEqual(mem["stats"]["memories_superseded"], 1)
        status, search = self._request("GET", "/api/memory/search?q=Helix")
        self.assertEqual(status, 200, search)
        self.assertEqual([f["id"] for f in search["facts"]], [new_id])

    def test_observability_security_policy_and_audit_endpoints(self):
        self._start_server()
        status, chat = self._request("POST", "/api/chat", {"message": "مرحبا"})
        self.assertEqual(status, 200, chat)
        status, obs = self._request("GET", "/api/observability")
        self.assertEqual(status, 200, obs)
        self.assertTrue(obs["ok"], obs)
        self.assertIn("telemetry", obs)
        self.assertIn("failure_dashboard", obs)
        self.assertIn("cache", obs)
        self.assertIn("dataset", obs)
        self.assertIn("self_improve", obs)
        self.assertTrue(obs["audit"].get("ok"), obs)
        status, audit = self._request("GET", "/api/security/audit")
        self.assertEqual(status, 200, audit)
        self.assertTrue(audit["verification"]["ok"], audit)
        status, policy = self._request("GET", "/api/security/policy")
        self.assertEqual(status, 200, policy)
        pol = policy["policy"]
        self.assertTrue(pol["require_confirmation"])
        self.assertIn(".env", pol["denied_paths"])
        self.assertIn("PATH", pol["denied_env_vars"])
        status, usage = self._request("GET", "/api/usage")
        self.assertEqual(status, 200, usage)
        self.assertIn("cache", usage)
        self.assertIn("failure_dashboard", usage)


if __name__ == "__main__":
    unittest.main()
