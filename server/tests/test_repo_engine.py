"""Tests for the software engineering engine: inspect, apply_patch, tests/lint/typecheck, diff/revert and verified git push/PR."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import LLMResponse, MockLLMProvider, ToolCall
from agent.repo_engine import RepoEngine
from agent.tools import create_default_registry


_CALC_BUGGY = "def add(a, b):\n    return a - b\n"
_CALC_FIXED = "def add(a, b):\n    return a + b\n"
_TEST_FILE = (
    "import unittest\n"
    "from calculator import add\n\n"
    "class CalculatorTests(unittest.TestCase):\n"
    "    def test_add(self):\n"
    "        self.assertEqual(add(2, 3), 5)\n"
)


class RepoEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        self.git_env = dict(os.environ)
        self.git_env.update({
            "GIT_AUTHOR_NAME": "Test User",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test User",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "GIT_TERMINAL_PROMPT": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        self.registry = create_default_registry(
            workspace_dir=self.workspace,
            repo_backup_dir=self.data_dir / "repo_backups",
        )
        self.engine = RepoEngine(self.workspace, backup_dir=self.data_dir / "repo_backups")

    def tearDown(self):
        self.temp_dir.cleanup()

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _git(self, args, cwd):
        res = subprocess.run(
            ["git"] + list(args), cwd=str(cwd), env=self.git_env,
            capture_output=True, text=True, timeout=30,
        )
        return res

    def _make_git_repo(self, name="demo-repo", calculator=_CALC_BUGGY, with_remote=False, with_tests=True):
        repo = self.workspace / name
        repo.mkdir(parents=True)
        (repo / "calculator.py").write_text(calculator, encoding="utf-8")
        if with_tests:
            (repo / "tests").mkdir()
            (repo / "tests" / "test_calculator.py").write_text(_TEST_FILE, encoding="utf-8")
        (repo / "pyproject.toml").write_text("[project]\nname = 'demo'\nversion = '0.1.0'\n", encoding="utf-8")
        self.assertEqual(self._git(["init", "-b", "main"], repo).returncode, 0)
        self.assertEqual(self._git(["add", "-A"], repo).returncode, 0)
        commit = self._git(["commit", "-m", "initial"], repo)
        self.assertEqual(commit.returncode, 0, commit.stderr + commit.stdout)
        remote_path = None
        if with_remote:
            remote_path = self.root / f"{name}-remote.git"
            self.assertEqual(
                subprocess.run(["git", "init", "--bare", str(remote_path)], capture_output=True, text=True).returncode, 0
            )
            self.assertEqual(self._git(["remote", "add", "origin", str(remote_path)], repo).returncode, 0)
            push = self._git(["push", "-u", "origin", "main"], repo)
            self.assertEqual(push.returncode, 0, push.stderr + push.stdout)
        return repo, remote_path

    def _tool(self, name, args):
        return json.loads(self.registry.execute(name, args))

    # ------------------------------------------------------------------
    # repo_inspect
    # ------------------------------------------------------------------
    def test_repo_inspect_detects_git_python_project_and_commands(self):
        repo, _ = self._make_git_repo(with_tests=True)
        (repo / "src").mkdir()
        (repo / "src" / "helpers.py").write_text("VALUE = 1\n", encoding="utf-8")
        result = self._tool("repo_inspect", {"path": "demo-repo"})
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["is_git_repo"])
        self.assertEqual(result["path"], "demo-repo")
        self.assertEqual(result["git"]["branch"], "main")
        self.assertFalse(result["git"]["clean"])
        self.assertTrue(any("src/helpers.py" in line for line in result["git"]["status"]))
        self.assertIn("Python", result["languages"])
        self.assertGreaterEqual(result["languages"]["Python"], 2)
        self.assertIn("pyproject.toml", result["manifests"])
        self.assertIn("calculator.py", result["files"])
        self.assertIn("tests/test_calculator.py", result["files"])
        self.assertIn("unittest", result["commands"]["test"])
        self.assertEqual(result["commands"]["test_framework"], "unittest")
        self.assertTrue(result["git"]["recent_commits"])

        plain = self.workspace / "plain"
        plain.mkdir()
        (plain / "notes.md").write_text("hello\n", encoding="utf-8")
        plain_res = self._tool("repo_inspect", {"path": "plain"})
        self.assertTrue(plain_res["ok"])
        self.assertFalse(plain_res["is_git_repo"])
        self.assertIn("notes.md", plain_res["files"])
        missing = self._tool("repo_inspect", {"path": "does-not-exist"})
        self.assertFalse(missing["ok"])

    # ------------------------------------------------------------------
    # apply_patch / revert
    # ------------------------------------------------------------------
    def test_apply_patch_search_replace_unified_diff_and_revert(self):
        proj = self.workspace / "proj"
        proj.mkdir()
        app = proj / "app.py"
        app.write_text(_CALC_BUGGY, encoding="utf-8")
        util = proj / "util.py"
        util.write_text("def double(x):\n    return x * 3\n", encoding="utf-8")

        # 1) Precise search/replace patch.
        patched = self._tool("apply_patch", {
            "repo_dir": "proj", "file_path": "app.py",
            "old_text": "return a - b", "new_text": "return a + b",
        })
        self.assertTrue(patched["ok"], patched)
        self.assertEqual(patched["status"], "patched")
        self.assertEqual(patched["files"], ["proj/app.py"])
        self.assertTrue(patched["backup_id"])
        self.assertIn("return a + b", app.read_text(encoding="utf-8"))

        # Errors are explicit and do not mutate files.
        missing = self._tool("apply_patch", {
            "repo_dir": "proj", "file_path": "app.py",
            "old_text": "not present", "new_text": "x",
        })
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"], "old_text_not_found")

        ambiguous_file = proj / "dup.txt"
        ambiguous_file.write_text("same\nsame\n", encoding="utf-8")
        ambiguous = self._tool("apply_patch", {
            "repo_dir": "proj", "file_path": "dup.txt", "old_text": "same", "new_text": "new",
        })
        self.assertFalse(ambiguous["ok"])
        self.assertEqual(ambiguous["error"], "old_text_not_unique")
        replaced_all = self._tool("apply_patch", {
            "repo_dir": "proj", "file_path": "dup.txt", "old_text": "same", "new_text": "new",
            "replace_all": True,
        })
        self.assertTrue(replaced_all["ok"])
        self.assertEqual(replaced_all["replacements"], 2)
        self.assertEqual(ambiguous_file.read_text(encoding="utf-8"), "new\nnew\n")

        escape = self._tool("apply_patch", {
            "repo_dir": "proj", "file_path": "../outside.py", "old_text": "a", "new_text": "b",
        })
        self.assertFalse(escape["ok"])
        self.assertEqual(escape["error"], "path_not_allowed")

        # 2) Unified diff patch.
        diff = (
            "diff --git a/util.py b/util.py\n"
            "--- a/util.py\n"
            "+++ b/util.py\n"
            "@@ -1,2 +1,2 @@\n"
            " def double(x):\n"
            "-    return x * 3\n"
            "+    return x * 2\n"
        )
        applied = self._tool("apply_patch", {"repo_dir": "proj", "patch": diff})
        self.assertTrue(applied["ok"], applied)
        self.assertEqual(applied["status"], "applied")
        self.assertEqual(applied["mode"], "unified_diff")
        self.assertEqual(applied["files"], ["proj/util.py"])
        self.assertIn("x * 2", util.read_text(encoding="utf-8"))

        # 3) New file via unified diff and revert of each backup.
        add_diff = (
            "diff --git a/new_file.py b/new_file.py\n"
            "new file mode 100644\n"
            "--- /dev/null\n"
            "+++ b/new_file.py\n"
            "@@ -0,0 +1,2 @@\n"
            "+VALUE = 42\n"
            "+print(VALUE)\n"
        )
        created = self._tool("apply_patch", {"repo_dir": "proj", "patch": add_diff})
        self.assertTrue(created["ok"], created)
        self.assertEqual(created["created"], ["proj/new_file.py"])
        self.assertTrue((proj / "new_file.py").is_file())

        reverted_new = self._tool("git_revert_change", {"repo_dir": "proj", "patch_id": created["backup_id"]})
        self.assertTrue(reverted_new["ok"], reverted_new)
        self.assertFalse((proj / "new_file.py").exists())
        self.assertEqual(reverted_new["reverted_files"], ["proj/new_file.py"])

        reverted_diff = self._tool("git_revert_change", {"repo_dir": "proj", "patch_id": applied["backup_id"]})
        self.assertTrue(reverted_diff["ok"], reverted_diff)
        self.assertIn("x * 3", util.read_text(encoding="utf-8"))

        # Latest backup for app.py restores the original buggy line.
        reverted_search = self._tool("git_revert_change", {"repo_dir": "proj", "file_path": "app.py"})
        self.assertTrue(reverted_search["ok"], reverted_search)
        self.assertIn("return a - b", app.read_text(encoding="utf-8"))

        # Malicious/escaping diff paths are rejected before applying anything.
        evil_diff = "--- a/../evil.py\n+++ b/../evil.py\n@@ -1 +1 @@\n-a\n+b\n"
        evil = self._tool("apply_patch", {"repo_dir": "proj", "patch": evil_diff})
        self.assertFalse(evil["ok"])
        self.assertFalse((self.workspace / "evil.py").exists())

        # A broken diff is rejected and does not create a lingering backup.
        broken_diff = "diff --git a/util.py b/util.py\n--- a/util.py\n+++ b/util.py\n@@ -1,2 +1,2 @@\n wrong context\n-x\n+y\n"
        backups_before = len(list((self.data_dir / "repo_backups").glob("*.json")))
        broken = self._tool("apply_patch", {"repo_dir": "proj", "patch": broken_diff})
        self.assertFalse(broken["ok"])
        self.assertEqual(broken["error"], "patch_apply_failed")
        backups_after = len(list((self.data_dir / "repo_backups").glob("*.json")))
        self.assertEqual(backups_after, backups_before)

    # ------------------------------------------------------------------
    # run_tests / lint / typecheck
    # ------------------------------------------------------------------
    def test_run_tests_lint_and_typecheck_tools(self):
        repo, _ = self._make_git_repo(calculator=_CALC_BUGGY, with_tests=True)
        failing = self._tool("run_tests", {"repo_dir": "demo-repo"})
        self.assertFalse(failing["ok"])
        self.assertFalse(failing["passed"])
        self.assertNotEqual(failing["returncode"], 0)
        self.assertIn("unittest", failing["command"])
        self.assertEqual(failing["summary"].get("tests_run"), 1)
        self.assertIn("AssertionError", failing["output"])

        (repo / "calculator.py").write_text(_CALC_FIXED, encoding="utf-8")
        passing = self._tool("run_tests", {"repo_dir": "demo-repo"})
        self.assertTrue(passing["ok"], passing)
        self.assertTrue(passing["passed"])
        self.assertEqual(passing["returncode"], 0)
        self.assertEqual(passing["summary"].get("tests_run"), 1)

        custom = self._tool("run_tests", {"repo_dir": "demo-repo", "command": "python3 -c \"print('custom ok')\""})
        self.assertTrue(custom["ok"])
        self.assertIn("custom ok", custom["output"])

        plain = self.workspace / "no-tests"
        plain.mkdir()
        (plain / "main.py").write_text("print('hi')\n", encoding="utf-8")
        no_tests = self._tool("run_tests", {"repo_dir": "no-tests"})
        self.assertFalse(no_tests["ok"])
        self.assertEqual(no_tests["error"], "no_test_command_detected")

        clean_lint = self._tool("lint", {"repo_dir": "demo-repo"})
        self.assertTrue(clean_lint["ok"], clean_lint)
        self.assertEqual(clean_lint["mode"], "builtin_syntax")
        self.assertGreaterEqual(clean_lint["files_checked"], 2)

        (repo / "broken.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
        bad_lint = self._tool("lint", {"repo_dir": "demo-repo"})
        self.assertFalse(bad_lint["ok"])
        self.assertFalse(bad_lint["passed"])
        self.assertTrue(any("broken.py" in e["file"] for e in bad_lint["errors"]))

        no_typecheck = self._tool("typecheck", {"repo_dir": "demo-repo"})
        self.assertTrue(no_typecheck["ok"])
        self.assertTrue(no_typecheck.get("skipped"))
        self.assertEqual(no_typecheck["reason"], "no_typecheck_configured")
        failing_typecheck = self._tool("typecheck", {
            "repo_dir": "demo-repo", "command": "python3 -c \"import sys; sys.exit(2)\"",
        })
        self.assertFalse(failing_typecheck["ok"])
        self.assertFalse(failing_typecheck["passed"])
        self.assertEqual(failing_typecheck["returncode"], 2)

    # ------------------------------------------------------------------
    # Acceptance: failing test -> fix -> tests pass -> clean verified commit
    # ------------------------------------------------------------------
    def test_acceptance_fix_bug_with_failing_test_then_clean_commit(self):
        repo, remote = self._make_git_repo(with_remote=True)
        # Unintended files that must never end up in the clean commit.
        (repo / "scratch.txt").write_text("do not commit me\n", encoding="utf-8")
        (repo / "debug.log").write_text("log noise\n", encoding="utf-8")
        (repo / "__pycache__").mkdir()
        (repo / "__pycache__" / "old.pyc").write_bytes(b"\x00\x01")
        (repo / ".kotlin").mkdir()
        (repo / ".kotlin" / "state").write_text("cache", encoding="utf-8")
        (repo / ".eval_results").mkdir()
        (repo / ".eval_results" / "report.json").write_text("{}", encoding="utf-8")

        inspected = self._tool("repo_inspect", {"path": "demo-repo"})
        self.assertTrue(inspected["ok"])
        self.assertIn("unittest", inspected["commands"]["test"])

        failing = self._tool("run_tests", {"repo_dir": "demo-repo"})
        self.assertFalse(failing["passed"])

        # Push is blocked by mandatory verification while the test fails.
        blocked = self._tool("git_commit_and_push", {
            "repo_dir": "demo-repo", "message": "should not be pushed",
        })
        self.assertEqual(blocked.get("error"), "repo_verification_failed", blocked)
        self.assertIn("فشلت الاختبارات", blocked["message"])
        self.assertFalse(blocked["verification"]["ok"])
        self.assertEqual(self._git(["rev-list", "--count", "HEAD"], repo).stdout.strip(), "1")
        self.assertEqual(self._git(["rev-list", "--count", "main"], remote).stdout.strip(), "1")

        # Apply the precise fix.
        patched = self._tool("apply_patch", {
            "repo_dir": "demo-repo", "file_path": "calculator.py",
            "old_text": "return a - b", "new_text": "return a + b",
        })
        self.assertTrue(patched["ok"], patched)
        self.assertEqual(patched["files"], ["demo-repo/calculator.py"])
        self.assertEqual((repo / "calculator.py").read_text(encoding="utf-8"), _CALC_FIXED)

        passing = self._tool("run_tests", {"repo_dir": "demo-repo"})
        self.assertTrue(passing["passed"], passing)

        diff = self._tool("git_diff", {"repo_dir": "demo-repo"})
        self.assertTrue(diff["ok"], diff)
        self.assertIn("+    return a + b", diff["diff"])
        self.assertIn("calculator.py", diff["changed_files"])
        self.assertEqual(diff["branch"], "main")
        self.assertIn("scratch.txt", diff["untracked"])

        # Commit only the intended file; verification must pass first.
        pushed = self._tool("git_commit_and_push", {
            "repo_dir": "demo-repo",
            "message": "fix: make add() return the sum",
            "files": "calculator.py",
        })
        self.assertTrue(pushed.get("ok"), pushed)
        self.assertEqual(pushed["committed_files"], ["calculator.py"])
        self.assertEqual(pushed["branch"], "main")
        self.assertEqual(pushed["commit"]["returncode"], 0)
        self.assertEqual(pushed["push"]["returncode"], 0)
        self.assertTrue(pushed["verification"]["ok"])
        self.assertTrue(pushed["verification"]["tests"]["passed"])
        self.assertTrue(pushed["verification"]["syntax"]["ok"])

        # Local commit and remote tree are clean: only calculator.py changed.
        local_count = self._git(["rev-list", "--count", "HEAD"], repo).stdout.strip()
        remote_count = self._git(["rev-list", "--count", "main"], remote).stdout.strip()
        self.assertEqual(local_count, "2")
        self.assertEqual(remote_count, "2")
        remote_log = self._git(["log", "-1", "--pretty=%s", "main"], remote).stdout.strip()
        self.assertEqual(remote_log, "fix: make add() return the sum")
        committed = self._git(["show", "--name-only", "--pretty=format:", "main"], remote).stdout.split()
        self.assertEqual(committed, ["calculator.py"])
        remote_tree = self._git(["ls-tree", "-r", "--name-only", "main"], remote).stdout.split()
        for unwanted in ("scratch.txt", "debug.log", ".kotlin/state", ".eval_results/report.json", "__pycache__/old.pyc"):
            self.assertNotIn(unwanted, remote_tree)
        # The unintended local scratch file stays untouched and uncommitted.
        self.assertTrue((repo / "scratch.txt").is_file())
        self.assertIn("scratch.txt", self._git(["status", "--porcelain"], repo).stdout)

        after = self._tool("git_diff", {"repo_dir": "demo-repo"})
        self.assertEqual(after["diff"], "")
        self.assertEqual(after["changed_files"], [])

        # Creating a PR is also blocked by mandatory verification when tests fail.
        (repo / "calculator.py").write_text(_CALC_BUGGY, encoding="utf-8")
        pr_blocked = self._tool("github_create_pr", {
            "repo": "owner/demo", "title": "Fix add", "head": "main", "base": "main",
            "repo_dir": "demo-repo",
        })
        self.assertEqual(pr_blocked.get("error"), "repo_verification_failed", pr_blocked)
        self.assertFalse(pr_blocked["verification"]["ok"])

    def test_default_commit_excludes_unrelated_untracked_and_cache_files(self):
        repo, remote = self._make_git_repo(with_remote=True)
        for rel, content in (
            ("scratch.txt", "unrelated\n"),
            ("debug.log", "log noise\n"),
            (".kotlin/state", "cache\n"),
            (".eval_results/report.json", "{}"),
            ("__pycache__/old.pyc", "bytecode"),
        ):
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        patched = self._tool("apply_patch", {
            "repo_dir": "demo-repo", "file_path": "calculator.py",
            "old_text": "return a - b", "new_text": "return a + b",
        })
        self.assertTrue(patched["ok"], patched)
        # No explicit files list: apply_patch tracking + default excludes keep the commit clean.
        pushed = self._tool("git_commit_and_push", {
            "repo_dir": "demo-repo", "message": "fix: verified default clean commit",
        })
        self.assertTrue(pushed.get("ok"), pushed)
        self.assertEqual(pushed["committed_files"], ["calculator.py"])
        self.assertEqual(self._git(["rev-list", "--count", "main"], remote).stdout.strip(), "2")
        self.assertIn("?? scratch.txt", self._git(["status", "--porcelain"], repo).stdout)
        self.assertNotIn("scratch.txt", self._git(["show", "--name-only", "--pretty=format:", "main"], remote).stdout.split())

    # ------------------------------------------------------------------
    # git_clone + push through tools
    # ------------------------------------------------------------------
    def test_git_clone_and_push_through_tools_are_verified(self):
        src_repo, _ = self._make_git_repo(name="source-repo", calculator=_CALC_FIXED, with_tests=True)
        bare = self.root / "origin.git"
        self.assertEqual(
            subprocess.run(["git", "clone", "--bare", str(src_repo), str(bare)], capture_output=True, text=True).returncode, 0
        )
        cloned = self._tool("git_clone", {"repo_url": str(bare), "target_dir": "cloned"})
        self.assertEqual(cloned.get("returncode"), 0, cloned)
        self.assertTrue((self.workspace / "cloned" / ".git").exists())

        # Break the code and the test expectation: verification blocks the push.
        (self.workspace / "cloned" / "calculator.py").write_text(
            _CALC_BUGGY + "# regression\n", encoding="utf-8"
        )
        blocked = self._tool("git_commit_and_push", {"repo_dir": "cloned", "message": "bad"})
        self.assertEqual(blocked.get("error"), "repo_verification_failed", blocked)
        self.assertEqual(self._git(["rev-list", "--count", "main"], bare).stdout.strip(), "1")

        fixed = self._tool("apply_patch", {
            "repo_dir": "cloned", "file_path": "calculator.py",
            "old_text": "return a - b", "new_text": "return a + b",
        })
        self.assertTrue(fixed["ok"], fixed)
        pushed = self._tool("git_commit_and_push", {
            "repo_dir": "cloned", "message": "fix: verified clone push", "files": "calculator.py",
        })
        self.assertTrue(pushed.get("ok"), pushed)
        self.assertEqual(pushed["committed_files"], ["calculator.py"])
        self.assertEqual(self._git(["rev-list", "--count", "main"], bare).stdout.strip(), "2")

    # ------------------------------------------------------------------
    # Agent loop integration: apply_patch is tracked by the core gate
    # ------------------------------------------------------------------
    def test_agent_apply_patch_is_tracked_by_core_and_verification(self):
        proj = self.workspace / "proj"
        proj.mkdir()
        (proj / "app.py").write_text(_CALC_BUGGY, encoding="utf-8")
        state = {"called": False}

        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأصلح دالة الجمع وأتحقق منها.")
            if messages and "[session_title]" in (messages[-1].content or ""):
                return LLMResponse(content="إصلاح دالة الجمع")
            tool_msgs = [m for m in messages if m.role == "tool"]
            if not state["called"]:
                state["called"] = True
                return LLMResponse(tool_calls=[ToolCall(
                    id="patch-1", name="apply_patch",
                    arguments={
                        "repo_dir": "proj", "file_path": "app.py",
                        "old_text": "return a - b", "new_text": "return a + b",
                    },
                )])
            return LLMResponse(content="تم إصلاح الدالة والتحقق من صحة الملف.")

        cfg = AgentConfig(
            provider="mock", model="mock", workspace_dir=self.workspace,
            data_dir=self.data_dir, enable_reflection=False,
        )
        agent = GeneralAIAgent(config=cfg, llm=MockLLMProvider(handler))
        try:
            response = agent.run("أصلح الخطأ البرمجي في ملف Python داخل المستودع proj")
            self.assertIn("return a + b", (proj / "app.py").read_text(encoding="utf-8"))
            self.assertIn("proj/app.py", agent._turn_modified_files)
            self.assertEqual(agent.verify_turn_modified_files(), [])
            self.assertTrue(response)
            tool_events = [
                m.content for m in agent.conversation.get_messages()
                if m.role == "tool" and (m.name or "") == "apply_patch"
            ]
            self.assertTrue(tool_events)
            self.assertIn("patched", tool_events[0])
        finally:
            agent.shutdown()


if __name__ == "__main__":
    unittest.main()
