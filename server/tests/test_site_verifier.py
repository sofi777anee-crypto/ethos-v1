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
from agent.core import GeneralAIAgent
from agent.llm import LLMResponse, MockLLMProvider
from agent.site_verifier import verify_site
from agent.ui_verifier import verify_ui_content
from agent.webapp_host import WebAppHostManager

ROOT = Path(__file__).resolve().parents[2]
SERVER_DIR = ROOT / "server" / "ethos"


def valid_site_files() -> dict:
    return {
        "index.html": (
            "<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>مقهى النخبة</title><link rel='stylesheet' href='css/styles.css'></head>"
            "<body><header><h1 id='title'>مقهى النخبة</h1></header>"
            "<main><p id='status'>أهلاً بك</p>"
            "<button id='action' type='button'>اطلب الآن</button>"
            "<img src='assets/logo.svg' alt='شعار المقهى'>"
            "<form action='/api/apps/demo/collect' method='post'>"
            "<input id='name' name='name' type='text' placeholder='الاسم'>"
            "<button type='submit'>إرسال</button></form>"
            "<a href='pages/about.html'>عن المقهى</a></main>"
            "<script src='js/app.js'></script><script src='js/data.js'></script>"
            "<script type='module' src='js/module.js'></script></body></html>"
        ),
        "pages/about.html": (
            "<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>عن المقهى</title><link rel='stylesheet' href='../css/styles.css'></head>"
            "<body><h1>عن المقهى</h1><a href='../index.html'>الرئيسية</a>"
            "<script src='../js/app.js'></script></body></html>"
        ),
        "css/styles.css": (
            "@import 'theme.css';\n"
            "body { font-family: sans-serif; background: url('../assets/logo.svg') no-repeat; }\n"
        ),
        "css/theme.css": ":root { --brand: #b45309; }",
        "js/app.js": (
            "(function () {\n"
            "  const button = document.getElementById('action');\n"
            "  const status = document.getElementById('status');\n"
            "  if (button && status) {\n"
            "    button.addEventListener('click', () => { status.textContent = 'تم الطلب'; });\n"
            "  }\n"
            "})();\n"
        ),
        "js/data.js": (
            "fetch('data/info.json').then((r) => r.json()).then((data) => {\n"
            "  document.getElementById('status').dataset.ready = String(data.ok);\n"
            "});\n"
        ),
        "js/module.js": "import { greet } from './helper.js';\nconsole.log(greet('cafe'));\n",
        "js/helper.js": "export function greet(name) { return 'hello ' + name; }\n",
        "data/info.json": '{"ok": true, "items": [1, 2, 3]}',
        "assets/logo.svg": (
            "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' width='24' height='24'>"
            "<circle cx='12' cy='12' r='10' fill='#b45309'/></svg>"
        ),
    }


class SiteVerifierUnitTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        self.host = WebAppHostManager(self.workspace, self.data_dir)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_valid_multifile_site_passes_http_crawl_and_wiring_checks(self):
        self.host.publish_app("demo", "مقهى النخبة", files=valid_site_files())
        result = verify_site(self.host, "demo", screenshot_dir=self.data_dir / "verification")

        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        self.assertIn("http-crawl", result["engine"])
        self.assertEqual(result["slug"], "demo")
        self.assertEqual(result["entry_url"], "/apps/demo/")
        summary = result["summary"]
        self.assertEqual(summary["pages"], 2)
        self.assertEqual(summary["styles"], 2)
        self.assertEqual(summary["scripts"], 4)
        self.assertEqual(summary["assets"], 2)
        self.assertEqual(summary["forms"], 1)
        self.assertEqual(summary["buttons"], 2)
        self.assertEqual(summary["inputs"], 1)
        self.assertGreaterEqual(summary["event_handlers"], 1)
        self.assertEqual(summary["missing_refs"], 0)
        pages = {page["path"]: page for page in result["details"]["pages"]}
        self.assertEqual(pages["index.html"]["title"], "مقهى النخبة")
        self.assertEqual(pages["index.html"]["lang"], "ar")
        self.assertTrue(pages["index.html"]["viewport"])
        self.assertEqual(pages["pages/about.html"]["title"], "عن المقهى")
        self.assertIn("pages/about.html", {p["path"] for p in result["details"]["pages"]})
        self.assertIn("assets/logo.svg", result["details"]["assets"])
        self.assertIn("data/info.json", result["details"]["assets"])

    def test_missing_assets_pages_absolute_and_escape_paths_are_reported(self):
        self.host.publish_app("broken", "Broken", files={
            "index.html": (
                "<!doctype html><html><head><meta charset='utf-8'><title>Broken</title>"
                "<link rel='stylesheet' href='css/missing.css'></head><body>"
                "<a href='/root-absolute.html'>root</a>"
                "<a href='../outside.html'>escape</a>"
                "<a href='missing-page.html'>missing</a>"
                "<a href='section'>no slash</a>"
                "<img src='img/missing.png'>"
                "<script src='js/missing.js'></script>"
                "<form action='submit.php'></form>"
                "<script>fetch('data/missing.json');"
                "document.getElementById('ghost').textContent='x';</script>"
                "</body></html>"
            ),
        })
        result = verify_site(self.host, "broken")

        self.assertFalse(result["ok"])
        errors = result["errors"]
        by_code = {}
        for err in errors:
            by_code.setdefault(err["code"], []).append(err["path"])
        self.assertEqual(by_code["missing_stylesheet"], ["css/missing.css"])
        self.assertEqual(by_code["root_absolute_path"], ["/root-absolute.html"])
        self.assertEqual(by_code["path_escape"], ["../outside.html"])
        self.assertIn("missing-page.html", by_code["missing_page"])
        self.assertIn("section", by_code["missing_page"])
        self.assertEqual(by_code["missing_asset"], ["img/missing.png"])
        self.assertEqual(by_code["missing_script"], ["js/missing.js"])
        self.assertEqual(by_code["missing_js_resource"], ["data/missing.json"])
        self.assertEqual(by_code["missing_form_target"], ["submit.php"])
        self.assertEqual(result["summary"]["missing_refs"], 9)
        warning_codes = {w["code"] for w in result["warnings"]}
        self.assertIn("js_missing_id", warning_codes)
        self.assertIn("images_missing_alt", warning_codes)
        self.assertIn("missing_lang", warning_codes)
        self.assertIn("missing_viewport", warning_codes)
        missing_id = next(w for w in result["warnings"] if w["code"] == "js_missing_id")
        self.assertEqual(missing_id["detail"], "ghost")
        self.assertEqual(missing_id["path"], "index.html")

    def test_js_module_css_syntax_and_css_relative_refs(self):
        self.host.publish_app("syntax", "Syntax", files={
            "index.html": (
                "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                "<title>Syntax</title><link rel='stylesheet' href='css/styles.css'></head><body>"
                "<h1>Syntax</h1>"
                "<script src='js/classic.js'></script>"
                "<script src='js/esm-classic.js'></script>"
                "<script type='module' src='js/mod.js'></script>"
                "<script type='module'>import { x } from './js/helper.js'; console.log(x);</script>"
                "<script type='application/ld+json'>{\"@context\": \"https://schema.org\"}</script>"
                "</body></html>"
            ),
            "css/styles.css": "body { color: red;\n.broken { background: url('img/missing.png');\n",
            "js/classic.js": "function broken( {",
            "js/esm-classic.js": "export const y = 2;",
            "js/mod.js": "import { x } from './helper.js';\nconsole.log(x);\n",
            "js/helper.js": "export const x = 42;\n",
        })
        result = verify_site(self.host, "syntax")

        self.assertFalse(result["ok"])
        errors = result["errors"]
        codes_paths = {(err["code"], err["path"]) for err in errors}
        self.assertIn(("js_syntax_error", "js/classic.js"), codes_paths)
        self.assertIn(("es_module_without_type_module", "js/esm-classic.js"), codes_paths)
        self.assertIn(("css_syntax_error", "css/styles.css"), codes_paths)
        self.assertIn(("missing_asset", "css/img/missing.png"), codes_paths)
        # Valid ES modules (script type=module and relative static import) must pass.
        js_error_paths = {err["path"] for err in errors if "js" in err["code"] or err["code"] == "js_syntax_error"}
        self.assertNotIn("js/helper.js", js_error_paths)
        self.assertNotIn("js/mod.js", js_error_paths)
        self.assertNotIn("index.html", js_error_paths)

    def test_unpublished_and_unknown_sites_fail_clearly(self):
        missing = verify_site(self.host, "does-not-exist")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"], "app_not_found")

        self.host.publish_app("hidden", "Hidden", files={
            "index.html": "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>H</title></head><body><h1>H</h1></body></html>",
        })
        self.host.set_published("hidden", False)
        hidden = verify_site(self.host, "hidden")
        self.assertFalse(hidden["ok"])
        self.assertEqual(hidden["error"], "app_not_published")

    def test_empty_entry_and_empty_referenced_page(self):
        self.host.publish_app("empty", "Empty", files={
            "index.html": (
                "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Empty</title></head>"
                "<body><h1>Empty</h1><a href='blank.html'>blank</a></body></html>"
            ),
            "blank.html": "",
        })
        result = verify_site(self.host, "empty")
        self.assertFalse(result["ok"])
        errors = result["errors"]
        self.assertTrue(any(e["code"] == "empty_page" and e["path"] == "blank.html" for e in errors), errors)
        warning_codes = {w["code"] for w in result["warnings"]}
        self.assertIn("empty_file", warning_codes)


class UiVerifierModuleTests(unittest.TestCase):
    def test_inline_module_scripts_and_non_js_script_types(self):
        html = (
            "<!doctype html><html><head><meta charset='utf-8'><title>t</title></head><body>"
            "<script type='module'>import { x } from './x.js'; console.log(x);</script>"
            "<script type='application/ld+json'>{\"@context\": \"https://schema.org\"}</script>"
            "<script>function ok() { return 1; }</script>"
            "</body></html>"
        )
        self.assertEqual(verify_ui_content(html, ".html"), [])

        broken = (
            "<!doctype html><html><head><meta charset='utf-8'><title>t</title></head><body>"
            "<script type='module'>function broken( {</script>"
            "</body></html>"
        )
        errors = verify_ui_content(broken, ".html")
        self.assertTrue(errors, "broken module script must be reported")
        self.assertTrue(all("SyntaxError" in err or "delimiter" in err.lower() for err in errors), errors)

    def test_content_level_js_module_check(self):
        self.assertEqual(verify_ui_content("import x from './x.js';\n", ".js", module=True), [])
        self.assertTrue(verify_ui_content("function broken( {\n", ".js"))


class WebsitePublishVerificationToolTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.workspace = self.root / "workspace"
        self.data_dir = self.root / "data"
        self.workspace.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        config = AgentConfig(
            provider="mock",
            model="mock",
            workspace_dir=self.workspace,
            data_dir=self.data_dir,
            enable_reflection=False,
        )
        self.agent = GeneralAIAgent(config=config, llm=MockLLMProvider(lambda *_: LLMResponse(content="ok")))

    def tearDown(self):
        self.agent.shutdown()
        self.temp_dir.cleanup()

    def test_publish_blocks_broken_site_until_fixed_and_verify_tool_reports(self):
        broken = (
            "<!doctype html><html lang='ar'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>موقع</title><link rel='stylesheet' href='css/site.css'></head>"
            "<body><h1>مرحباً</h1></body></html>"
        )
        failed = json.loads(self.agent.tools.execute("webapp_publish", {
            "slug": "cafe", "title": "مقهى", "html_content": broken,
        }))
        self.assertEqual(failed["error"], "site_verification_failed")
        self.assertFalse(failed["verification"]["ok"])
        self.assertEqual(failed["verification"]["errors"][0]["code"], "missing_stylesheet")
        self.assertIn("webapp_verify", failed["message"])
        self.assertIn("css/site.css", failed["message"])

        verify_failed = json.loads(self.agent.tools.execute("webapp_verify", {"slug": "cafe"}))
        self.assertFalse(verify_failed["ok"])
        self.assertEqual(verify_failed["errors"][0]["code"], "missing_stylesheet")

        good = (
            "<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            "<title>مقهى</title><style>body{font-family:sans-serif}</style></head>"
            "<body><h1 id='title'>مقهى النخبة</h1><button id='go'>اطلب</button>"
            "<script>document.getElementById('go').addEventListener('click',"
            " () => { document.getElementById('title').textContent = 'تم'; });</script>"
            "</body></html>"
        )
        published = json.loads(self.agent.tools.execute("webapp_publish", {
            "slug": "cafe", "title": "مقهى", "html_content": good,
        }))
        self.assertNotIn("error", published)
        self.assertTrue(published["verified"])
        self.assertTrue(published["verification"]["ok"])
        self.assertGreaterEqual(published["verification"]["summary"]["event_handlers"], 1)
        self.assertEqual(published["verification"]["errors"], [])

        verify_ok = json.loads(self.agent.tools.execute("webapp_verify", {"slug": "cafe"}))
        self.assertTrue(verify_ok["ok"])
        self.assertEqual(verify_ok["summary"]["pages"], 1)

        missing = json.loads(self.agent.tools.execute("webapp_verify", {"slug": "ghost"}))
        self.assertEqual(missing["error"], "app_not_found")

    def test_website_scoped_registry_exposes_verify_tool(self):
        scoped = self.agent.tools.scoped_for_task("أنشئ موقعاً لمقهى وانشره")
        names = {tool.name for tool in scoped.list_tools()}
        self.assertIn("webapp_publish", names)
        self.assertIn("webapp_verify", names)


class WebsiteLiveServerVerificationTests(unittest.TestCase):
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
                status, _headers, _body = self._raw_request("GET", "/healthz", timeout=1.0)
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

    def _raw_request(self, method, path, payload=None, headers=None, timeout=5.0):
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
                return response.status, dict(response.headers.items()), response.read()
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, dict(exc.headers.items()), exc.read()
            finally:
                exc.close()

    def _json_request(self, method, path, payload=None, headers=None, timeout=5.0):
        status, _headers, body = self._raw_request(method, path, payload=payload, headers=headers, timeout=timeout)
        return status, json.loads(body.decode("utf-8")) if body else {}

    def test_published_site_is_served_verified_and_analytics_recorded(self):
        self._start_server()
        status, reset = self._json_request("POST", "/api/sessions/reset", {})
        self.assertEqual(status, 200, reset)

        status, published = self._json_request("POST", "/api/apps", {
            "action": "publish",
            "slug": "live-demo",
            "title": "Live Demo",
            "files": valid_site_files(),
        }, timeout=45.0)
        self.assertEqual(status, 200, published)
        app = published["app"]
        self.assertEqual(app["slug"], "live-demo")
        self.assertTrue(app["multi_file"])
        self.assertEqual(app["file_count"], len(valid_site_files()))
        verification = app["verification"]
        self.assertTrue(verification["ok"], verification["errors"])
        self.assertEqual(verification["summary"]["pages"], 2)
        self.assertEqual(verification["errors"], [])

        status, headers, body = self._raw_request("GET", "/apps/live-demo/")
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("Content-Type", "").startswith("text/html"))
        self.assertIn("مقهى النخبة", body.decode("utf-8"))
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")

        status, headers, body = self._raw_request("GET", "/apps/live-demo/css/styles.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers.get("Content-Type", ""))
        self.assertIn(b"--brand", self._raw_request("GET", "/apps/live-demo/css/theme.css")[2])

        status, headers, body = self._raw_request("GET", "/apps/live-demo/js/app.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers.get("Content-Type", ""))
        self.assertIn(b"addEventListener", body)

        status, headers, body = self._raw_request("GET", "/apps/live-demo/assets/logo.svg")
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", headers.get("Content-Type", ""))
        self.assertIn(b"<svg", body)

        status, headers, body = self._raw_request("GET", "/apps/live-demo/pages/about.html")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("عن المقهى", body.decode("utf-8"))

        status, _headers, body = self._raw_request("GET", "/apps/live-demo/missing.css")
        self.assertEqual(status, 404)
        self.assertIn("not found", body.decode("utf-8").lower())

        status, _headers, _body = self._raw_request("GET", "/apps/live-demo/%2e%2e/%2e%2e/data/profile_state.json")
        self.assertEqual(status, 404)

        status, analytics = self._json_request("GET", "/api/apps/live-demo/analytics")
        self.assertEqual(status, 200, analytics)
        self.assertGreaterEqual(analytics["total_pageviews"], 2)
        self.assertIn("live-demo", {a["slug"] for a in self._json_request("GET", "/api/apps")[1]["apps"]})

        status, broken = self._json_request("POST", "/api/apps", {
            "action": "publish",
            "slug": "live-broken",
            "title": "Broken",
            "files": {
                "index.html": (
                    "<!doctype html><html lang='ar'><head><meta charset='utf-8'><title>Broken</title>"
                    "<link rel='stylesheet' href='css/none.css'></head><body><h1>Broken</h1></body></html>"
                ),
            },
        }, timeout=45.0)
        self.assertEqual(status, 200, broken)
        broken_verification = broken["app"]["verification"]
        self.assertFalse(broken_verification["ok"])
        self.assertEqual(broken_verification["errors"][0]["code"], "missing_stylesheet")
        self.assertEqual(broken_verification["errors"][0]["path"], "css/none.css")


if __name__ == "__main__":
    unittest.main()
