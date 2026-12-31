"""Repository-level quality gates: CI workflow invariants and documentation links."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "android.yml"


def _job_block(text: str, name: str) -> str:
    match = re.search(rf"^  {re.escape(name)}:\s*$", text, re.M)
    if match is None:
        return ""
    rest = text[match.end():]
    nxt = re.search(r"^  [A-Za-z0-9_-]+:\s*$", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


class CiWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")
        self.python_job = _job_block(self.text, "python-tests")
        self.android_job = _job_block(self.text, "build-debug")

    def test_workflow_is_least_privilege_bounded_and_cancellable(self):
        self.assertRegex(self.text, r"(?m)^permissions:\s*\n\s+contents: read\s*$")
        self.assertRegex(self.text, r"(?m)^concurrency:\s*\n(?:.*\n)*?\s+cancel-in-progress: true\s*$")
        self.assertTrue(self.python_job, "python-tests job missing")
        self.assertTrue(self.android_job, "build-debug job missing")
        for job_name, block in (("python-tests", self.python_job), ("build-debug", self.android_job)):
            match = re.search(r"(?m)^\s+timeout-minutes:\s*(\d+)\s*$", block)
            self.assertIsNotNone(match, f"{job_name} has no timeout-minutes")
            self.assertGreaterEqual(int(match.group(1)), 10, f"{job_name} timeout is too small")

    def test_python_job_runs_full_tests_and_eval_gate(self):
        self.assertIn("python -W error::ResourceWarning -m unittest discover -s server/tests", self.python_job)
        self.assertIn("agent.eval_harness", self.python_job)
        self.assertIn("server/eval_baselines/default.json", self.python_job)
        self.assertRegex(
            self.python_job,
            r"(?s)name: Upload evaluation report\s+if: always\(\)",
        )

    def test_python_job_constrains_playwright_version(self):
        self.assertNotRegex(
            self.python_job,
            r"pip install\s+playwright(\s|$)",
            "unpinned playwright install is not reproducible",
        )
        self.assertRegex(self.python_job, r"playwright>=[^'\"\s]+,\s*<2")

    def test_android_job_runs_unit_tests_and_builds_apk(self):
        self.assertIn(":app:testDebugUnitTest", self.android_job)
        self.assertIn(":app:assembleDebug", self.android_job)
        self.assertIn("Run Android unit tests", self.android_job)
        self.assertIn("platforms;android-35", self.android_job)

    def test_pyproject_browser_extra_is_bounded(self):
        pyproject = (ROOT / "server" / "ethos" / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(pyproject, r"playwright>=1\.48\.0,\s*<2")


class DocumentationTests(unittest.TestCase):
    def test_security_documentation_exists_and_is_linked(self):
        security_doc = ROOT / "docs" / "security.md"
        self.assertTrue(security_doc.is_file(), "docs/security.md is missing")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("docs/security.md", readme)

    def test_relative_markdown_links_resolve(self):
        markdown_files = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
        broken = []
        for source in markdown_files:
            text = source.read_text(encoding="utf-8")
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
                target = target.strip()
                if not target or target.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                path_part = target.split("#", 1)[0]
                if not path_part:
                    continue
                resolved = (source.parent / path_part).resolve()
                if not resolved.exists():
                    broken.append((source.relative_to(ROOT).as_posix(), target))
        self.assertEqual(broken, [], f"broken relative markdown links: {broken}")


if __name__ == "__main__":
    unittest.main()
