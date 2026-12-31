import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from agent.memory import Message, SessionStore

ROOT = Path(__file__).resolve().parents[2]
SERVER_DIR = ROOT / "server" / "ethos"


class ProjectWorkspaceServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert (SERVER_DIR / "main.py").is_file()

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_root = Path(self.temp_dir.name) / "ethos-data"
        self.process = None
        self.port = self._free_port()
        self._start_server()
        status, reset = self._request("POST", "/api/sessions/reset", {})
        self.assertEqual(status, 200, reset)
        self.session_id = reset["session_id"]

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
            try:
                body = exc.read().decode("utf-8")
            finally:
                exc.close()
            return exc.code, json.loads(body) if body else {}

    def _create_project(self, name="Alpha", instructions="", assign=True):
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "create", "name": name, "instructions": instructions, "assign_current": assign},
        )
        self.assertEqual(status, 200, data)
        return data["project"]

    def _new_session(self):
        status, data = self._request("POST", "/api/sessions/reset", {})
        self.assertEqual(status, 200, data)
        return data["session_id"]

    def test_list_returns_ok_and_project_assignments(self):
        project = self._create_project("Alpha", "Use tests")
        status, data = self._request("GET", "/api/projects")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["projects"][0]["id"], project["id"])
        self.assertEqual(data["projects"][0]["instructions"], "Use tests")
        self.assertEqual(data["session_projects"][self.session_id], project["id"])
        self.assertEqual(data["active_project_id"], project["id"])

    def test_create_is_idempotent_by_name(self):
        first = self._create_project("Alpha")
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "create", "name": " Alpha ", "assign_current": False},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["project"]["id"], first["id"])
        status, listing = self._request("GET", "/api/projects")
        self.assertEqual(len(listing["projects"]), 1)

    def test_update_renames_project_and_refreshes_linked_task_metadata(self):
        status, chat = self._request("POST", "/api/chat", {"message": "hello"})
        self.assertEqual(status, 200, chat)
        project = self._create_project("Alpha", "old")
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "update", "project_id": project["id"], "name": "Beta", "instructions": "new"},
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["project"]["name"], "Beta")
        self.assertEqual(data["project"]["instructions"], "new")
        status, meta = self._request("GET", "/api/session/meta")
        self.assertEqual(status, 200, meta)
        self.assertEqual(meta["project_name"], "Beta")
        status, sessions = self._request("GET", "/api/sessions")
        linked = next(s for s in sessions["sessions"] if s["session_id"] == self.session_id)
        self.assertEqual(linked["project_name"], "Beta")

    def test_update_rejects_unknown_project_and_duplicate_name(self):
        alpha = self._create_project("Alpha")
        self._create_project("Beta", assign=False)
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "update", "project_id": "missing", "instructions": "x"},
        )
        self.assertEqual(status, 404, data)
        self.assertFalse(data["ok"])
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "update", "project_id": alpha["id"], "name": "Beta"},
        )
        self.assertEqual(status, 400, data)
        self.assertFalse(data["ok"])

    def test_assign_empty_unassigns_and_clears_task_metadata(self):
        project = self._create_project("Alpha")
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "assign", "project_id": ""},
        )
        self.assertEqual(status, 200, data)
        status, listing = self._request("GET", "/api/projects")
        self.assertNotIn(self.session_id, listing["session_projects"])
        self.assertEqual(listing["active_project_id"], "")
        status, meta = self._request("GET", "/api/session/meta")
        self.assertEqual(meta["project_name"], "")

    def test_assign_unknown_project_is_rejected(self):
        self._create_project("Alpha")
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "assign", "project_id": "missing"},
        )
        self.assertEqual(status, 404, data)
        self.assertFalse(data["ok"])

    def test_delete_cleans_mappings_task_metadata_and_memory(self):
        project = self._create_project("Alpha")
        pid = project["id"]
        status, data = self._request(
            "POST", f"/api/projects/{pid}/memory",
            {"action": "learn", "category": "fact", "content": "Alpha uses PostgreSQL"},
        )
        self.assertEqual(status, 200, data)
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "delete", "project_id": pid},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        status, listing = self._request("GET", "/api/projects")
        self.assertEqual(listing["projects"], [])
        self.assertNotIn(self.session_id, listing["session_projects"])
        status, meta = self._request("GET", "/api/session/meta")
        self.assertEqual(meta["project_name"], "")
        status, memory = self._request("GET", f"/api/projects/{pid}/memory")
        self.assertEqual(status, 200, memory)
        self.assertEqual(memory["items"], [])

    def test_delete_unknown_project_is_rejected(self):
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "delete", "project_id": "missing"},
        )
        self.assertEqual(status, 404, data)
        self.assertFalse(data["ok"])

    def test_project_memory_learn_list_and_clear(self):
        project = self._create_project("Alpha")
        pid = project["id"]
        status, data = self._request(
            "POST", f"/api/projects/{pid}/memory",
            {"action": "learn", "category": "fact", "content": "Alpha uses PostgreSQL"},
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["item"]["content"])
        status, memory = self._request("GET", f"/api/projects/{pid}/memory")
        self.assertEqual(status, 200, memory)
        self.assertEqual(len(memory["items"]), 1)
        self.assertEqual(memory["items"][0]["content"], "Alpha uses PostgreSQL")
        status, data = self._request("POST", f"/api/projects/{pid}/memory", {"action": "clear"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["items"], [])
        status, memory = self._request("GET", f"/api/projects/{pid}/memory")
        self.assertEqual(memory["items"], [])

    def test_projects_get_uses_conversation_context_for_active_project(self):
        project = self._create_project("Alpha")
        other_session = self._new_session()
        status, data = self._request("GET", "/api/projects", headers={"X-Conversation-ID": self.session_id})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["active_project_id"], project["id"])
        status, data = self._request("GET", "/api/projects", headers={"X-Conversation-ID": other_session})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["active_project_id"], "")
        status, data = self._request("GET", f"/api/projects?session_id={self.session_id}")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["active_project_id"], project["id"])

    def test_create_and_assign_honor_explicit_or_header_session(self):
        old_session = self.session_id
        account_session = self._new_session()
        status, data = self._request(
            "POST", "/api/projects",
            {
                "action": "create",
                "name": "Alpha",
                "assign_current": True,
                "target_session_id": old_session,
            },
        )
        self.assertEqual(status, 200, data)
        pid = data["project"]["id"]
        status, listing = self._request("GET", "/api/projects")
        self.assertEqual(status, 200, listing)
        self.assertEqual(listing["session_projects"].get(old_session), pid)
        self.assertNotIn(account_session, listing["session_projects"])
        status, meta = self._request("GET", "/api/session/meta", headers={"X-Conversation-ID": old_session})
        self.assertEqual(status, 200, meta)
        self.assertEqual(meta["project_name"], "Alpha")

        third_session = self._new_session()
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "assign", "project_id": pid},
            headers={"X-Conversation-ID": old_session},
        )
        self.assertEqual(status, 200, data)
        status, listing = self._request("GET", "/api/projects")
        self.assertEqual(listing["session_projects"].get(old_session), pid)
        self.assertNotIn(third_session, listing["session_projects"])

    def test_legacy_migration_create_binds_sessions_by_project_name(self):
        legacy_session = self.session_id
        status, data = self._request(
            "POST", "/api/session/meta",
            {"project_name": "Legacy"},
            headers={"X-Conversation-ID": legacy_session},
        )
        self.assertEqual(status, 200, data)
        other_session = self._new_session()
        status, data = self._request(
            "POST", "/api/session/meta",
            {"project_name": "Other"},
            headers={"X-Conversation-ID": other_session},
        )
        self.assertEqual(status, 200, data)
        status, data = self._request(
            "POST", "/api/projects",
            {
                "action": "create",
                "name": "Legacy",
                "assign_current": False,
                "bind_legacy_sessions": True,
            },
        )
        self.assertEqual(status, 200, data)
        pid = data["project"]["id"]
        status, listing = self._request("GET", "/api/projects")
        self.assertEqual(status, 200, listing)
        self.assertEqual(listing["session_projects"].get(legacy_session), pid)
        self.assertNotIn(other_session, listing["session_projects"])

    def test_update_and_delete_clean_sessions_missing_from_recent_list(self):
        old_sessions = []
        for _ in range(3):
            sid = self._new_session()
            status, data = self._request(
                "POST", "/api/session/meta",
                {"project_name": "Alpha"},
                headers={"X-Conversation-ID": sid},
            )
            self.assertEqual(status, 200, data)
            old_sessions.append(sid)
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "create", "name": "Alpha", "assign_current": False},
        )
        self.assertEqual(status, 200, data)
        pid = data["project"]["id"]
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "update", "project_id": pid, "name": "Beta"},
        )
        self.assertEqual(status, 200, data)
        for sid in old_sessions:
            status, meta = self._request("GET", "/api/session/meta", headers={"X-Conversation-ID": sid})
            self.assertEqual(status, 200, meta)
            self.assertEqual(meta["project_name"], "Beta")
        status, data = self._request(
            "POST", "/api/projects",
            {"action": "delete", "project_id": pid},
        )
        self.assertEqual(status, 200, data)
        for sid in old_sessions:
            status, meta = self._request("GET", "/api/session/meta", headers={"X-Conversation-ID": sid})
            self.assertEqual(status, 200, meta)
            self.assertEqual(meta["project_name"], "")

    def test_project_memory_rejects_empty_content(self):
        project = self._create_project("Alpha")
        pid = project["id"]
        status, data = self._request(
            "POST", f"/api/projects/{pid}/memory",
            {"action": "learn", "content": ""},
        )
        self.assertEqual(status, 400, data)


class ProjectSessionStoreBulkMetaTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = SessionStore(Path(self.temp_dir.name) / "sessions.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_project_meta_bulk_operations_cover_more_than_recent_limit(self):
        sids = []
        for index in range(60):
            sid = self.store.new_session(title=f"Task {index}")
            self.store.log_message(sid, Message(role="user", content=f"message {index}"))
            self.store.update_session_meta(sid, project_name="Alpha")
            sids.append(sid)
        self.assertEqual(len(self.store.session_ids_for_project("Alpha")), 60)
        self.assertEqual(self.store.rename_project_meta("Alpha", "Beta"), 60)
        for sid in sids:
            self.assertEqual(self.store.get_session_meta(sid)["project_name"], "Beta")
        self.assertEqual(self.store.clear_project_meta("Beta"), 60)
        for sid in sids:
            self.assertEqual(self.store.get_session_meta(sid)["project_name"], "")


class WebProjectWorkspaceStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "website" / "ethos" / "web" / "index.html").read_text(encoding="utf-8")

    def test_browser_no_longer_keeps_its_own_project_registry(self):
        self.assertNotIn('localStorage.setItem("agent_projects"', self.html)
        self.assertNotIn("localStorage.setItem('agent_projects'", self.html)
        self.assertNotRegex(self.html, r"projectsList\s*=\s*JSON\.parse\(localStorage")
        self.assertEqual(self.html.count("agent_projects"), 1, "legacy key should only appear in migration")
        self.assertIn("migrateLegacyProjects", self.html)

    def test_browser_loads_projects_from_server(self):
        self.assertIn("async function loadProjects", self.html)
        self.assertIn("fetch(endpoint)", self.html)
        self.assertIn("/api/projects?session_id=", self.html)
        self.assertIn('action: "assign"', self.html)
        self.assertNotIn("updateMeta({ project_name: val }", self.html)

    def test_projects_workspace_exposes_tasks_memory_and_editing(self):
        for marker in (
            "function projectTasks",
            "updateProjectItem",
            "action: \"update\"",
            "/memory",
            "clearProjectMemory",
            "addProjectMemory",
            "unassignProject",
        ):
            self.assertTrue(marker in self.html, f"missing project workspace behavior: {marker}")

    def test_browser_migration_is_retryable_and_binds_legacy_sessions(self):
        start = self.html.index("async function migrateLegacyProjects")
        end = self.html.index("async function loadProjects")
        migration = self.html[start:end]
        self.assertIn("bind_legacy_sessions: true", migration)
        self.assertIn("if (!res.ok)", migration)
        self.assertIn("return false", migration)
        self.assertIn("removeItem(LEGACY_PROJECTS_STORAGE_KEY)", migration)
        self.assertLess(migration.index("return false"), migration.index("removeItem(LEGACY_PROJECTS_STORAGE_KEY)"))

    def test_browser_passes_current_session_for_project_context(self):
        self.assertIn("session_id=${encodeURIComponent(currentMeta.session_id)}", self.html)
        self.assertIn('target_session_id: currentMeta.session_id || ""', self.html)
        self.assertGreaterEqual(self.html.count('target_session_id: currentMeta.session_id || ""'), 5)


if __name__ == "__main__":
    unittest.main()


class AndroidProjectWorkspaceStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent"
        cls.api = (app / "data" / "EthosApi.kt").read_text(encoding="utf-8")
        cls.view_model = (app / "ui" / "EthosViewModel.kt").read_text(encoding="utf-8")
        cls.profile = (app / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")
        cls.app = (app / "ui" / "EthosApp.kt").read_text(encoding="utf-8")
        cls.theme = (app / "ui" / "theme" / "Theme.kt").read_text(encoding="utf-8")

    def test_api_supports_project_update_and_memory(self):
        self.assertIn("suspend fun projectMemory(", self.api)
        self.assertIn("suspend fun manageProjectMemory(", self.api)
        self.assertIn('put("instructions", instructions)', self.api)
        self.assertIn('put("project_id", projectId)', self.api)

    def test_view_model_exposes_project_workspace_actions(self):
        for marker in (
            "val sessionProjects: Map<String, String>",
            "val projectTasksList: List<ProjectTask>",
            "val projectMemory: Map<String, List<String>>",
            "fun updateProject(",
            "fun addProjectMemory(",
            "fun clearProjectMemory(",
            "ProjectWorkspaceModel.parseProjects",
            "ProjectWorkspaceModel.parseSessions",
            "ProjectWorkspaceModel.parseMemory",
        ):
            self.assertTrue(marker in self.view_model, f"missing Android ViewModel behavior: {marker}")

    def test_profile_ui_renders_tasks_memory_and_editing(self):
        for marker in (
            "ProjectWorkspaceModel.tasksForProject",
            "onOpenTask",
            "onUpdateProject",
            "onAssignProject",
            "onAddProjectMemory",
            "onClearProjectMemory",
            "Add project memory",
            "Remove from Current Task",
            "Edit project",
        ):
            self.assertTrue(marker in self.profile, f"missing Android project workspace UI: {marker}")

    def test_app_wires_project_callbacks(self):
        for marker in (
            "onUpdateProject = viewModel::updateProject",
            "onAssignProject = viewModel::assignCurrentTaskToProject",
            "onAddProjectMemory = viewModel::addProjectMemory",
            "onClearProjectMemory = viewModel::clearProjectMemory",
            "onOpenTask = viewModel::openTask",
        ):
            self.assertTrue(marker in self.app, f"missing project callback wiring: {marker}")

    def test_arabic_labels_exist_for_project_workspace(self):
        for label in ("Project memory", "Add memory", "Clear memory", "Use in Current Task", "Remove from Current Task", "Edit project"):
            self.assertIn(f'"{label}" to "', self.theme)
