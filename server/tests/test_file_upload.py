"""Regression tests for multipart file uploads used by the web composer."""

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


class FileUploadServerTests(unittest.TestCase):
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

    def _multipart(self, filename, content, content_type="application/octet-stream", field="file"):
        boundary = "----ethos-test-boundary"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
        body += content
        body += f"\r\n--{boundary}--\r\n".encode("utf-8")
        return body, f"multipart/form-data; boundary={boundary}"

    def _request(self, method, path, raw=None, content_type=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        headers = {"Authorization": "Bearer user-key"}
        if content_type:
            headers["Content-Type"] = content_type
        conn.request(method, path, body=raw, headers=headers)
        response = conn.getresponse()
        data = response.read()
        status = response.status
        conn.close()
        return status, data

    def test_multipart_upload_writes_binary_file_and_downloads_it(self):
        payload = b"\x89PNG\r\n\x1a\n\x00\x01\x02binary-data"
        body, ctype = self._multipart("photo.png", payload, "image/png")
        status, raw = self._request("POST", "/api/files", raw=body, content_type=ctype)
        self.assertEqual(status, 200, raw.decode("utf-8", errors="replace"))
        data = json.loads(raw)
        self.assertEqual(data["status"], "uploaded")
        self.assertEqual(data["name"], "photo.png")
        self.assertEqual(data["size"], len(payload))

        status, downloaded = self._request("GET", "/api/files/download?name=photo.png")
        self.assertEqual(status, 200)
        self.assertEqual(downloaded, payload)

    def test_multipart_upload_strips_directory_from_filename(self):
        payload = "hello upload".encode("utf-8")
        body, ctype = self._multipart("../../evil/notes.txt", payload, "text/plain")
        status, raw = self._request("POST", "/api/files", raw=body, content_type=ctype)
        self.assertEqual(status, 200, raw.decode("utf-8", errors="replace"))
        data = json.loads(raw)
        self.assertEqual(data["name"], "notes.txt")
        status, downloaded = self._request("GET", "/api/files/download?name=notes.txt")
        self.assertEqual(status, 200)
        self.assertEqual(downloaded, payload)
        status, missing = self._request("GET", "/api/files/download?name=evil/notes.txt")
        self.assertEqual(status, 404)
        self.assertEqual((self.ws.parent / "evil").exists(), False)

    def test_json_file_write_remains_supported(self):
        body = json.dumps({"name": "plain.txt", "content": "plain text"}).encode("utf-8")
        status, raw = self._request("POST", "/api/files", raw=body, content_type="application/json")
        self.assertEqual(status, 200, raw.decode("utf-8", errors="replace"))
        status, downloaded = self._request("GET", "/api/files/download?name=plain.txt")
        self.assertEqual(status, 200)
        self.assertEqual(downloaded.decode("utf-8"), "plain text")


class WebUploadUIScriptTests(unittest.TestCase):
    def test_upload_handler_reports_errors_and_resets_input(self):
        html = (Path(__file__).resolve().parents[2] / "website" / "ethos" / "web" / "index.html").read_text(encoding="utf-8")
        start = html.index("async function uploadFile(inp)")
        snippet = html[start:start + 700]
        self.assertIn("const res = await fetch(\"/api/files\", { method: \"POST\", body: fd });", snippet)
        self.assertIn("if (!res.ok)", snippet)
        self.assertIn("showToast", snippet)
        self.assertIn("inp.value = \"\"", snippet)


if __name__ == "__main__":
    unittest.main()
