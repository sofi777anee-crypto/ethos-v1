import json
import tempfile
import unittest
from pathlib import Path

from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.delivery_gate import verify_path, verify_paths
from agent.llm import LLMResponse, MockLLMProvider, ToolCall


class DeliveryGateFileChecksTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.ws = self.root / "workspace"
        self.ws.mkdir()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _write(self, rel: str, content: str) -> Path:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def _write_bytes(self, rel: str, content: bytes) -> Path:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def test_website_project_passes_and_missing_css_asset_fails(self):
        self._write(
            "site/index.html",
            "<!doctype html><html lang='ar'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>متجر</title><link rel='stylesheet' href='css/site.css'></head>"
            "<body><h1 id='title'>متجر</h1><button id='go'>ابدأ</button>"
            "<script src='js/app.js'></script></body></html>",
        )
        self._write("site/css/site.css", "body { color: #111; background: #fff; }\n")
        self._write(
            "site/js/app.js",
            "const b = document.getElementById('go');\n"
            "b.addEventListener('click', () => { document.getElementById('title').textContent = 'تم'; });\n",
        )
        good = verify_path("site", self.ws)
        self.assertTrue(good["ok"], good["errors"])
        self.assertEqual(good["kind"], "website")
        self.assertEqual(good["errors"], [])

        self._write("site/css/site.css", "body { background: url('../assets/missing.png'); }\n")
        broken = verify_path("site", self.ws)
        self.assertFalse(broken["ok"])
        self.assertIn("missing_asset", [e["code"] for e in broken["errors"]])

    def test_html_rejects_root_absolute_and_escaping_paths(self):
        self._write(
            "site/index.html",
            "<!doctype html><html lang='ar'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>t</title><link rel='stylesheet' href='/css/site.css'></head>"
            "<body><h1>t</h1><a href='../outside.html'>x</a></body></html>",
        )
        self._write("site/css/site.css", "body { color: #111; }\n")
        res = verify_path("site", self.ws)
        codes = [e["code"] for e in res["errors"]]
        self.assertIn("root_absolute_path", codes)
        self.assertIn("path_escape", codes)

    def test_single_html_minimal_page_has_warnings_but_passes(self):
        self._write(
            "page.html",
            "<!doctype html><html><head><meta charset='utf-8'></head><body><h1>مرحبا</h1></body></html>",
        )
        res = verify_path("page.html", self.ws)
        self.assertTrue(res["ok"], res["errors"])
        warning_codes = {w["code"] for w in res["warnings"]}
        self.assertIn("missing_viewport", warning_codes)
        self.assertIn("missing_lang", warning_codes)
        self.assertIn("missing_title", warning_codes)

    def test_es_module_script_in_html_is_accepted(self):
        self._write(
            "site/index.html",
            "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>t</title></head><body><h1 id='x'>t</h1>"
            "<script type='module' src='js/app.js'></script></body></html>",
        )
        self._write("site/js/app.js", "import { value } from './util.js';\nconsole.log(value);\n")
        self._write("site/js/util.js", "export const value = 1;\n")
        res = verify_path("site", self.ws)
        self.assertTrue(res["ok"], res["errors"])

    def test_python_json_markdown_csv_and_binary_checks(self):
        self._write("bad.py", "def broken(:\n    pass\n")
        bad_py = verify_path("bad.py", self.ws)
        self.assertFalse(bad_py["ok"])
        self.assertIn("python_syntax_error", [e["code"] for e in bad_py["errors"]])

        self._write("stub.py", "def todo():\n    raise NotImplementedError()\n")
        stub = verify_path("stub.py", self.ws)
        self.assertFalse(stub["ok"])
        self.assertIn("python_quality_error", [e["code"] for e in stub["errors"]])

        self._write("good.py", "def add(a, b):\n    return a + b\n")
        self.assertTrue(verify_path("good.py", self.ws)["ok"])

        self._write("bad.json", '{"a": 1,')
        bad_json = verify_path("bad.json", self.ws)
        self.assertFalse(bad_json["ok"])
        self.assertIn("json_syntax_error", [e["code"] for e in bad_json["errors"]])

        self._write("good.json", '{"a": 1}')
        self.assertTrue(verify_path("good.json", self.ws)["ok"])

        self._write("ragged.csv", "a,b\n1,2\n3\n4,5\n")
        csv_res = verify_path("ragged.csv", self.ws)
        self.assertFalse(csv_res["ok"])
        self.assertIn("inconsistent_columns", [e["code"] for e in csv_res["errors"]])

        self._write("report.md", "# title\n```python\nprint(1)\n")
        md = verify_path("report.md", self.ws)
        self.assertFalse(md["ok"])
        self.assertIn("markdown_quality_error", [e["code"] for e in md["errors"]])

        self._write("empty.txt", "")
        empty = verify_path("empty.txt", self.ws)
        self.assertFalse(empty["ok"])
        self.assertIn("empty_file", [e["code"] for e in empty["errors"]])

        self._write_bytes("broken.zip", b"not a zip archive")
        archive = verify_path("broken.zip", self.ws)
        self.assertFalse(archive["ok"])
        self.assertIn("invalid_archive", [e["code"] for e in archive["errors"]])

        self._write_bytes("fake.png", b"not a png")
        image = verify_path("fake.png", self.ws)
        self.assertFalse(image["ok"])
        self.assertIn("invalid_image_signature", [e["code"] for e in image["errors"]])

        self._write_bytes("doc.pdf", b"%PDF-1.4\nmissing eof\n")
        pdf = verify_path("doc.pdf", self.ws)
        self.assertFalse(pdf["ok"])
        self.assertIn("invalid_pdf_eof", [e["code"] for e in pdf["errors"]])

    def test_bundle_safety_and_missing_files(self):
        self._write("good.py", "x = 1\n")
        self._write("bad.json", "{bad")
        bundle = verify_paths(["good.py", "bad.json"], self.ws)
        self.assertFalse(bundle["ok"])
        self.assertTrue(any(e["path"] == "bad.json" for e in bundle["errors"]))
        self.assertEqual(len(bundle["files"]), 2)

        (self.root / "outside.txt").write_text("secret", encoding="utf-8")
        escaped = verify_path("../outside.txt", self.ws)
        self.assertFalse(escaped["ok"])
        self.assertEqual(escaped["errors"][0]["code"], "path_outside_workspace")

        missing = verify_path("missing.py", self.ws)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["errors"][0]["code"], "file_missing")


class DeliveryGateAgentIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.ws = self.root / "workspace"
        self.data = self.root / "data"
        self.ws.mkdir()
        self.data.mkdir()
        self.agents = []

    def tearDown(self):
        for agent in self.agents:
            agent.shutdown()
        self.temp_dir.cleanup()

    def _agent(self, handler=None) -> GeneralAIAgent:
        cfg = AgentConfig(
            provider="mock",
            model="mock",
            workspace_dir=self.ws,
            data_dir=self.data,
            enable_reflection=False,
            max_iterations=8,
        )
        llm = MockLLMProvider(handler or (lambda *_: LLMResponse(content="ok")))
        agent = GeneralAIAgent(config=cfg, llm=llm)
        self.agents.append(agent)
        return agent

    def test_deliver_file_blocks_invalid_file_until_fixed(self):
        agent = self._agent()
        written = json.loads(agent.tools.execute("write_workspace_file", {
            "path": "broken.py", "content": "def broken(:\n    pass\n",
        }))
        self.assertEqual(written["status"], "saved")
        blocked = json.loads(agent.tools.execute("deliver_file", {"path": "broken.py"}))
        self.assertEqual(blocked["error"], "delivery_verification_failed")
        self.assertFalse(blocked["verification"]["ok"])
        self.assertIn("python_syntax_error", [e["code"] for e in blocked["verification"]["errors"]])

        verify_res = json.loads(agent.tools.execute("verify_deliverable", {"path": "broken.py"}))
        self.assertFalse(verify_res["ok"])
        self.assertIn("python_syntax_error", [e["code"] for e in verify_res["errors"]])

        agent.tools.execute("write_workspace_file", {
            "path": "broken.py", "content": "def fixed(a, b):\n    return a + b\n",
        })
        ready = json.loads(agent.tools.execute("deliver_file", {"path": "broken.py"}))
        self.assertEqual(ready["status"], "ready")
        self.assertTrue(ready["verified"])
        self.assertIn("download_url", ready)
        self.assertIn("broken.py", ready["download_url"])

    def test_turn_gate_retries_broken_file_then_completes(self):
        state = {"saw_nudge": False}
        broken = "def add(a, b)\n    return a + b\n"
        fixed = "def add(a, b):\n    return a + b\n"

        def handler(messages, system_prompt, tools):
            if "[execution_intro]" in (system_prompt or ""):
                return LLMResponse(content="سأكتب الملف وأتحقق من صحته.")
            if messages and "[session_title]" in (messages[-1].content or ""):
                return LLMResponse(content="إصلاح ملف")
            user_text = "\n".join((m.content or "") for m in messages if m.role == "user")
            if "[Output Verifier Gate]" in user_text:
                state["saw_nudge"] = True
            tool_msgs = [m for m in messages if m.role == "tool"]
            if not tool_msgs:
                return LLMResponse(tool_calls=[ToolCall(
                    id="w1", name="write_workspace_file",
                    arguments={"path": "calc.py", "content": broken},
                )])
            if not state["saw_nudge"]:
                return LLMResponse(content="تم إنشاء الملف.")
            if len(tool_msgs) == 1:
                return LLMResponse(tool_calls=[ToolCall(
                    id="w2", name="write_workspace_file",
                    arguments={"path": "calc.py", "content": fixed},
                )])
            return LLMResponse(content="تم الإصلاح والتحقق من ملف calc.py.")

        agent = self._agent(handler)
        reply = agent.run("أصلح ملف calc.py البرمجي")
        self.assertTrue(state["saw_nudge"])
        self.assertIn("تم الإصلاح", reply)
        self.assertEqual((self.ws / "calc.py").read_text(encoding="utf-8"), fixed)
        self.assertTrue(verify_path("calc.py", self.ws)["ok"])
        self.assertTrue(agent._turn_ui["artifacts"], "verified file must be auto-attached for delivery")
        delivered = agent._turn_ui["artifacts"][0]["file"]
        self.assertTrue(delivered.get("verified"))
        self.assertEqual(delivered.get("path"), "calc.py")

    def test_critic_verify_reports_delivery_gate_errors(self):
        agent = self._agent()
        (self.ws / "bad.json").write_text("{broken", encoding="utf-8")
        result = agent.critic.verify(expected_files=["bad.json"])
        self.assertFalse(result["passed"])
        self.assertIsNotNone(result["delivery_gate"])
        self.assertFalse(result["delivery_gate"]["ok"])
        self.assertIn("json_syntax_error", [e["code"] for e in result["delivery_gate"]["errors"]])


if __name__ == "__main__":
    unittest.main()
