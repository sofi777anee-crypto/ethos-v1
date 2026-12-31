"""Regression tests for admin plan changes linked to real account quotas."""

import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from agent.accounts import PLAN_QUOTAS
from agent.config import AgentConfig
from agent.core import GeneralAIAgent
from agent.llm import MockLLMProvider
from agent.server import create_http_server

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "website" / "ethos" / "web" / "index.html"
ADMIN_TOKEN = "admin-test-token-1234567890"


class AdminBillingServerTests(unittest.TestCase):
    def setUp(self):
        self._saved_admin = os.environ.get("ETHOS_ADMIN_TOKEN")
        os.environ["ETHOS_ADMIN_TOKEN"] = ADMIN_TOKEN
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
            api_keys=[], enable_cron_worker=False,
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
        if self._saved_admin is None:
            os.environ.pop("ETHOS_ADMIN_TOKEN", None)
        else:
            os.environ["ETHOS_ADMIN_TOKEN"] = self._saved_admin

    def _request(self, method, path, payload=None, token="", admin=False, extra_headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        hdrs = {"Content-Type": "application/json"}
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        if admin:
            hdrs["X-Admin-Token"] = ADMIN_TOKEN
        hdrs.update(extra_headers or {})
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        try:
            conn.request(method, path, body=body, headers=hdrs)
            response = conn.getresponse()
            raw = response.read()
            status = response.status
            return status, (json.loads(raw) if raw else {})
        finally:
            conn.close()

    def _register(self, email, password="secret123"):
        status, data = self._request(
            "POST", "/api/auth/register",
            {"email": email, "password": password},
            extra_headers={"X-Request-API-Key": "1"},
        )
        self.assertEqual(status, 201, data)
        return data

    def test_admin_overview_lists_registered_accounts_with_real_plans_and_quotas(self):
        owner = self._register("owner@example.com")
        status, data = self._request("GET", "/api/admin/overview", admin=True)
        self.assertEqual(status, 200, data)
        overview = data["overview"]
        accounts = overview["registered_accounts"]
        self.assertEqual(overview["registered_accounts_count"], 1)
        target = next(a for a in accounts if a["user_id"] == owner["user_id"])
        self.assertEqual(target["email"], "owner@example.com")
        self.assertEqual(target["plan"], "free")
        self.assertEqual(target["token_quota"], PLAN_QUOTAS["free"])
        self.assertEqual(target["remaining_tokens"], PLAN_QUOTAS["free"])

    def test_admin_set_plan_updates_real_account_quota_and_login_plan(self):
        owner = self._register("owner@example.com")
        token = owner["api_key"]
        status, data = self._request(
            "POST", "/api/admin/billing",
            {"action": "set_plan", "account_id": owner["user_id"], "plan": "pro"},
            admin=True,
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data.get("scope"), "account")
        self.assertEqual(data["account"]["plan"], "pro")
        self.assertEqual(data["account"]["token_quota"], PLAN_QUOTAS["pro"])

        status, acct = self._request("GET", "/api/account", token=token)
        self.assertEqual(status, 200, acct)
        self.assertEqual(acct["plan"], "pro")
        self.assertEqual(acct["token_quota"], PLAN_QUOTAS["pro"])
        ok, remaining = self.server.tenant_manager.account_manager.check_quota(owner["user_id"])
        self.assertTrue(ok)
        self.assertEqual(remaining, PLAN_QUOTAS["pro"])

        status, me = self._request("GET", "/api/auth/me", token=token)
        self.assertEqual(status, 200, me)
        self.assertEqual(me["user"]["plan"], "pro")

        status, data = self._request("GET", "/api/admin/overview", admin=True)
        overview = data["overview"]
        target = next(a for a in overview["registered_accounts"] if a["user_id"] == owner["user_id"])
        self.assertEqual(target["plan"], "pro")
        self.assertEqual(target["token_quota"], PLAN_QUOTAS["pro"])

        # Admins can also address a real account by email.
        status, data = self._request(
            "POST", "/api/admin/billing",
            {"action": "set_plan", "account_id": "owner@example.com", "plan": "enterprise"},
            admin=True,
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["account"]["plan"], "enterprise")
        self.assertEqual(data["account"]["token_quota"], PLAN_QUOTAS["enterprise"])

    def test_admin_default_plan_stays_local_and_unknown_account_is_rejected(self):
        status, data = self._request(
            "POST", "/api/admin/billing",
            {"action": "set_plan", "account_id": "default", "plan": "pro"},
            admin=True,
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data.get("scope"), "local")
        self.assertEqual(data["billing"]["plan"], "pro")
        self.assertEqual(self.server.tenant_manager.account_manager.list_accounts(), [])

        status, data = self._request(
            "POST", "/api/admin/billing",
            {"action": "set_plan", "account_id": "missing-account", "plan": "pro"},
            admin=True,
        )
        self.assertEqual(status, 404, data)
        self.assertIn("not found", data["error"].lower())

    def test_admin_plan_update_requires_admin_and_valid_plan(self):
        owner = self._register("owner@example.com")
        status, data = self._request(
            "POST", "/api/admin/billing",
            {"action": "set_plan", "account_id": owner["user_id"], "plan": "pro"},
        )
        self.assertEqual(status, 403, data)
        status, data = self._request(
            "POST", "/api/admin/billing",
            {"action": "set_plan", "account_id": owner["user_id"], "plan": "unlimited"},
            admin=True,
        )
        self.assertEqual(status, 400, data)
        acct = self.server.tenant_manager.account_manager.get_account(owner["user_id"])
        self.assertEqual(acct["plan"], "free")


class AdminBillingWebParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = WEB.read_text(encoding="utf-8")

    def test_home_card_opens_in_app_admin_modal_instead_of_unauthenticated_admin_route(self):
        card_start = self.html.index("Admin &amp; Billing</span>")
        snippet = self.html[card_start - 500:card_start + 200]
        self.assertIn("openAdminBillingModal()", snippet)
        self.assertNotIn("window.open('/admin'", snippet)
        self.assertIn('id="admin-billing-modal"', self.html)
        self.assertIn('role="dialog"', self.html[self.html.index('id="admin-billing-modal"') - 200:self.html.index('id="admin-billing-modal"') + 200])

    def test_admin_modal_uses_real_admin_endpoints_and_accounts(self):
        for marker in (
            "function openAdminBillingModal()",
            "async function loadAdminBilling()",
            "async function adminSetPlan(",
            "async function adminSetLocalPlan()",
        ):
            self.assertIn(marker, self.html)
        start = self.html.index("async function loadAdminBilling()")
        snippet = self.html[start:start + 2600]
        self.assertIn("/api/admin/overview", snippet)
        self.assertIn("X-Admin-Token", snippet)
        self.assertIn("registered_accounts", snippet)
        plan_start = self.html.index("async function adminSetPlan(")
        plan_snippet = self.html[plan_start:plan_start + 1600]
        self.assertIn("/api/admin/billing", plan_snippet)
        self.assertIn("set_plan", plan_snippet)
        self.assertIn("X-Admin-Token", plan_snippet)

    def test_new_admin_strings_have_arabic_translations(self):
        for english, arabic in (
            ("Admin & Billing", "الإدارة والفواتير"),
            ("Admin token (ETHOS_ADMIN_TOKEN)", "رمز المشرف (ETHOS_ADMIN_TOKEN)"),
            ("Admin token is required.", "رمز المشرف مطلوب."),
            ("Load admin overview", "تحميل نظرة المشرف"),
            ("Registered accounts", "الحسابات المسجّلة"),
            ("No registered accounts yet.", "لا توجد حسابات مسجّلة بعد."),
            ("Local portal", "البوابة المحلية"),
            ("Plan updated", "تم تحديث الخطة"),
            ("Could not update plan", "تعذّر تحديث الخطة"),
        ):
            self.assertIn(f'"{english}": "{arabic}"', self.html)


if __name__ == "__main__":
    unittest.main()
