"""Regression tests for Android app parity: real shortcuts, dialogs, and model provider handling."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "src" / "main" / "java" / "ai" / "ethos" / "agent"


class AndroidHomeShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = (APP / "ui" / "screens" / "HomeScreen.kt").read_text(encoding="utf-8")
        cls.app = (APP / "ui" / "EthosApp.kt").read_text(encoding="utf-8")

    def test_home_has_no_coming_soon_handlers(self):
        self.assertNotIn("onComingSoon", self.home)
        self.assertNotIn("coming in the next parity milestone", self.home)
        self.assertNotIn("Design Studio", self.home)
        self.assertNotIn("Workspace Hub", self.home)

    def test_home_shortcuts_open_real_subpages_or_screens(self):
        for subpage in ("models", "my-computer", "projects", "scheduled", "templates", "connectors", "admin-billing"):
            self.assertIn(f'subpage = "{subpage}"', self.home)
        self.assertIn("Admin & Billing", self.home)
        self.assertIn("opensFiles = true", self.home)
        self.assertIn("opensProfile = true", self.home)
        self.assertIn("onOpenSubpage = viewModel::openProfileAt", self.app)
        self.assertIn("onOpenSubpage: (String) -> Unit", self.home)


class AndroidProfileRealActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = (APP / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")
        cls.app = (APP / "ui" / "EthosApp.kt").read_text(encoding="utf-8")

    def test_profile_removes_fake_or_coming_soon_controls(self):
        self.assertNotIn("onComingSoon", self.profile)
        self.assertNotIn("coming in the next parity pass", self.profile)
        self.assertNotIn("soon(", self.profile)
        self.assertNotIn("Rate this app", self.profile)
        self.assertNotIn("next channel pass", self.profile)

    def test_profile_wires_email_phone_integrations_and_templates(self):
        for fn in (
            "EmailConfigDialog",
            "EmailSendDialog",
            "IntegrationsDialog",
            "IntegrationSendDialog",
            "PhoneCommandDialog",
            "onConfigureEmail",
            "onSendEmail",
            "onSyncEmail",
            "onScanPhoneDevices",
            "onRunPhoneCommand",
            "onSaveIntegrations",
            "onSendIntegration",
            "onUseTemplate",
        ):
            self.assertIn(fn, self.profile)
        self.assertIn('"models" ->', self.profile)
        self.assertIn('"templates" ->', self.profile)
        self.assertIn("onConfigureEmail = viewModel::configureEmail", self.app)
        self.assertIn("onSendEmail = viewModel::sendEmail", self.app)
        self.assertIn("onSyncEmail = viewModel::syncEmail", self.app)
        self.assertIn("onScanPhoneDevices = viewModel::scanPhoneDevices", self.app)
        self.assertIn("onRunPhoneCommand = viewModel::runPhoneCommand", self.app)
        self.assertIn("onSaveIntegrations = viewModel::saveIntegrations", self.app)
        self.assertIn("onSendIntegration = viewModel::sendIntegrationTest", self.app)
        self.assertIn("onUseTemplate = viewModel::createTaskFromTemplate", self.app)

    def test_profile_model_picker_supports_custom_provider(self):
        self.assertIn("ModelPickerDialog(", self.profile)
        self.assertIn("onDiscoverModels = viewModel::discoverCustomModels", self.app)
        self.assertIn("onChooseCustomModel = viewModel::selectCustomModel", self.app)
        self.assertNotIn("ProfileModelDialog", self.profile)


class AndroidApiAndModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = (APP / "data" / "EthosApi.kt").read_text(encoding="utf-8")
        cls.vm = (APP / "ui" / "EthosViewModel.kt").read_text(encoding="utf-8")

    def test_api_calls_real_server_endpoints(self):
        for endpoint in (
            "/api/templates",
            "/api/email/send",
            "/api/email/sync",
            "/api/phone/devices",
            "/api/phone/command",
            "/api/integrations/send",
        ):
            self.assertIn(endpoint, self.api)
        self.assertIn("suspend fun sendEmail(", self.api)
        self.assertIn("suspend fun syncEmail(", self.api)
        self.assertIn("suspend fun phoneDevices(", self.api)
        self.assertIn("suspend fun phoneCommand(", self.api)
        self.assertIn("suspend fun sendIntegration(", self.api)

    def test_select_model_preserves_provider_and_uses_policy(self):
        start = self.vm.index("fun selectModel(")
        snippet = self.vm[start:start + 1500]
        self.assertIn("ModelPresetPolicy.selection(", snippet)
        self.assertNotIn('Triple("gemini"', snippet)
        self.assertIn("reinitLlm = true", snippet)
        self.assertIn("modelProvider = selection.provider", snippet)
        self.assertIn("modelId = selection.model", snippet)

    def test_model_settings_loaded_into_state(self):
        self.assertIn("modelProvider: String", self.vm)
        self.assertIn("modelBaseUrl: String", self.vm)
        self.assertIn("applyModelSettings(model)", self.vm)
        self.assertIn('val modelBaseUrl = model?.str("base_url")', self.vm)

    def test_copy_task_link_uses_public_share_endpoint(self):
        chat = (APP / "ui" / "screens" / "ChatScreen.kt").read_text(encoding="utf-8")
        self.assertNotIn("?session=", chat)
        self.assertIn("onCopyShareLink", chat)
        self.assertIn("/api/session/share", self.api)
        self.assertIn("setShareMode", self.api)
        start = self.vm.index("fun copyShareLink(")
        snippet = self.vm[start:start + 1400]
        self.assertIn('api.setShareMode("public")', snippet)
        self.assertIn("?share=$token", snippet)
        self.assertIn("ClipboardManager", snippet)


class AndroidCronOptionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = (APP / "data" / "EthosApi.kt").read_text(encoding="utf-8")
        cls.vm = (APP / "ui" / "EthosViewModel.kt").read_text(encoding="utf-8")
        cls.profile = (APP / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")

    def test_cron_api_sends_advanced_options(self):
        for marker in ("suspend fun createScheduledTask(", "suspend fun updateScheduledTask("):
            start = self.api.index(marker)
            snippet = self.api[start:start + 2400]
            for field in (
                'put("interval_minutes"',
                'put("project"',
                'put("run_option"',
                'put("agent"',
                'put("sandbox"',
            ):
                self.assertIn(field, snippet, f"{marker} missing {field}")

    def test_view_model_forwards_advanced_schedule_options(self):
        for marker in ("fun createScheduledTask(", "fun updateScheduledTask("):
            start = self.vm.index(marker)
            snippet = self.vm[start:start + 2600]
            for param in (
                "intervalMinutes: Int",
                "project: String",
                "runOption: String",
                "agent: String",
                "sandbox: String",
            ):
                self.assertIn(param, snippet, f"{marker} missing {param}")
            for forwarded in (
                "intervalMinutes = intervalMinutes",
                "project = project",
                "runOption = runOption",
                "agent = agent",
                "sandbox = sandbox",
            ):
                self.assertIn(forwarded, snippet, f"{marker} missing {forwarded}")

    def test_scheduled_task_dialog_exposes_advanced_options(self):
        start = self.profile.index("private fun ScheduledTaskDialog(")
        end = self.profile.index("private fun SmallAction(", start)
        snippet = self.profile[start:end]
        for label in (
            '"Interval"',
            '"Interval (minutes)"',
            '"Advanced settings"',
            '"Run option"',
            '"Same task"',
            '"New task"',
            '"Agent"',
            '"Fast"',
            '"Pro"',
            '"Project"',
            '"None"',
            '"Execution sandbox"',
            '"Auto (Docker)"',
            '"Local"',
        ):
            self.assertIn(label, snippet, f"ScheduledTaskDialog missing {label}")
        self.assertIn("projects: List<JsonObject>", snippet)
        self.assertIn("intervalMinutes", snippet)
        self.assertIn("onSave(", snippet)

    def test_dialog_receives_projects_and_forwards_options(self):
        start = self.profile.index("if (scheduledTaskDialog) ScheduledTaskDialog(")
        snippet = self.profile[start:start + 2200]
        self.assertIn("projects = state.projects", snippet)
        for field in (
            "intervalMinutes",
            "project",
            "runOption",
            "agent",
            "sandbox",
        ):
            self.assertIn(field, snippet)


class AndroidAccountSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = (APP / "data" / "EthosApi.kt").read_text(encoding="utf-8")
        cls.vm = (APP / "ui" / "EthosViewModel.kt").read_text(encoding="utf-8")
        cls.profile = (APP / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")

    def test_update_account_sends_current_password(self):
        start = self.api.index("suspend fun updateAccount(")
        snippet = self.api[start:start + 900]
        self.assertIn("currentPassword: String? = null", snippet)
        self.assertIn('put("current_password", currentPassword)', snippet)
        self.assertIn('put("new_password", newPassword)', snippet)

    def test_view_model_verifies_before_email_and_password_changes(self):
        email_start = self.vm.index("fun updateProfileEmail(")
        email_snippet = self.vm[email_start:email_start + 1200]
        self.assertIn("currentPassword: String", email_snippet)
        self.assertIn("api.updateAccount(email = clean, currentPassword = currentPassword)", email_snippet)
        self.assertIn('toast = "Email updated"', email_snippet)
        password_start = self.vm.index("fun updatePassword(")
        password_snippet = self.vm[password_start:password_start + 1200]
        self.assertIn("currentPassword: String", password_snippet)
        self.assertIn("newPassword: String", password_snippet)
        self.assertIn("api.updateAccount(newPassword = newPassword, currentPassword = currentPassword)", password_snippet)
        self.assertIn('toast = "Password updated"', password_snippet)

    def test_profile_uses_credential_dialogs_and_local_open_is_explicit(self):
        self.assertIn("private fun AccountCredentialsDialog(", self.profile)
        for marker in (
            'title = "Edit Email"',
            'title = "Change Password"',
            '"Current password"',
            'secondPassword = true',
            'firstPassword = true',
            "onUpdateEmail(email, currentPassword)",
            "onUpdatePassword(currentPassword, newPassword)",
        ):
            self.assertIn(marker, self.profile)
        account_start = self.profile.index('"account" -> {')
        account_snippet = self.profile[account_start:account_start + 2600]
        self.assertIn("state.accountMode", account_snippet)
        self.assertIn("onClick = if (canManageAccount) onEditEmail else null", account_snippet)
        self.assertIn("onClick = if (canManageAccount) onEditPassword else null", account_snippet)
        self.assertIn("Sign in with an account to change your email or password.", account_snippet)
        self.assertIn("onCycleAvatar", account_snippet)
        self.assertGreaterEqual(self.vm.count("accountMode = true"), 2)
        self.assertIn("accountMode = false", self.vm)


class AndroidAdminBillingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = (APP / "data" / "EthosApi.kt").read_text(encoding="utf-8")
        cls.vm = (APP / "ui" / "EthosViewModel.kt").read_text(encoding="utf-8")
        cls.profile = (APP / "ui" / "screens" / "ProfileScreen.kt").read_text(encoding="utf-8")
        cls.home = (APP / "ui" / "screens" / "HomeScreen.kt").read_text(encoding="utf-8")
        cls.app = (APP / "ui" / "EthosApp.kt").read_text(encoding="utf-8")

    def test_api_supports_admin_overview_and_plan_update_with_token_header(self):
        start = self.api.index("suspend fun adminOverview(")
        snippet = self.api[start:start + 1100]
        self.assertIn("/api/admin/overview", snippet)
        self.assertIn("X-Admin-Token", snippet)
        self.assertIn("suspend fun adminSetPlan(", snippet)
        self.assertIn("/api/admin/billing", snippet)
        self.assertIn('put("action", "set_plan")', snippet)
        self.assertIn('put("account_id", accountId)', snippet)
        self.assertIn("headers: Map<String, String> = emptyMap()", self.api)

    def test_view_model_loads_admin_data_and_applies_real_plan(self):
        self.assertIn("val adminData: JsonObject? = null", self.vm)
        self.assertIn("val adminToken: String = \"\"", self.vm)
        start = self.vm.index("fun loadAdminBilling(")
        snippet = self.vm[start:start + 1500]
        self.assertIn("api.adminOverview(", snippet)
        self.assertIn("adminData = data", snippet)
        plan_start = self.vm.index("fun setAccountPlan(")
        plan_snippet = self.vm[plan_start:plan_start + 1600]
        self.assertIn("api.adminSetPlan(", plan_snippet)
        self.assertIn("api.adminOverview(", plan_snippet)
        self.assertIn('toast = "Plan updated"', plan_snippet)

    def test_profile_exposes_admin_billing_subpage_and_callbacks(self):
        self.assertIn('ProfileMenuItem("Admin & Billing"', self.profile)
        self.assertIn('"admin-billing" -> {', self.profile)
        start = self.profile.index('"admin-billing" -> {')
        snippet = self.profile[start:start + 12000]
        for marker in (
            "registered_accounts",
            "Admin token (ETHOS_ADMIN_TOKEN)",
            "Load admin overview",
            "onLoadAdminBilling",
            "onSetAccountPlan",
            "Local portal",
            "No registered accounts yet.",
        ):
            self.assertIn(marker, snippet)
        self.assertIn("onLoadAdminBilling = viewModel::loadAdminBilling", self.app)
        self.assertIn("onSetAccountPlan = viewModel::setAccountPlan", self.app)

    def test_home_shortcut_opens_admin_billing(self):
        self.assertIn('HomeShortcut("Admin & Billing"', self.home)
        self.assertIn('subpage = "admin-billing"', self.home)


class AndroidTranslationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme = (APP / "ui" / "theme" / "Theme.kt").read_text(encoding="utf-8")

    def test_new_profile_strings_have_arabic_translations(self):
        for english, arabic in (
            ("Configure integrations", "تهيئة التكاملات"),
            ("Send test message", "إرسال رسالة تجريبية"),
            ("Email SMTP/IMAP settings", "إعدادات البريد SMTP/IMAP"),
            ("Configure SMTP/IMAP", "تهيئة SMTP/IMAP"),
            ("Sync inbox", "مزامنة البريد الوارد"),
            ("Send email", "إرسال بريد"),
            ("Scan ADB devices", "فحص أجهزة ADB"),
            ("Run ADB command", "تشغيل أمر ADB"),
            ("Command output", "مخرجات الأمر"),
            ("Use template", "استخدام القالب"),
            ("No templates available", "لا توجد قوالب متاحة"),
            ("Interval", "فاصل زمني"),
            ("Interval (minutes)", "الفاصل الزمني (دقائق)"),
            ("Advanced settings", "إعدادات متقدمة"),
            ("Run option", "خيار التشغيل"),
            ("Same task", "نفس المهمة"),
            ("New task", "مهمة جديدة"),
            ("Agent", "الوكيل"),
            ("Fast", "سريع"),
            ("Pro", "احترافي"),
            ("Project", "المشروع"),
            ("None", "بلا"),
            ("Execution sandbox", "بيئة التنفيذ"),
            ("Auto (Docker)", "تلقائي (Docker)"),
            ("Local", "محلي"),
            ("Tap to change profile color", "اضغط لتغيير لون الملف الشخصي"),
            ("Current password", "كلمة المرور الحالية"),
            ("New password (at least 6 characters)", "كلمة مرور جديدة (6 أحرف على الأقل)"),
            ("Current password is required", "كلمة المرور الحالية مطلوبة"),
            ("Email updated", "تم تحديث البريد الإلكتروني"),
            ("Password updated", "تم تحديث كلمة المرور"),
            ("Could not update account", "تعذّر تحديث الحساب"),
            ("Sign in with an account to change your email or password.", "سجّل الدخول بحساب لتغيير البريد الإلكتروني أو كلمة المرور."),
            ("Admin & Billing", "الإدارة والفواتير"),
            ("Admin token (ETHOS_ADMIN_TOKEN)", "رمز المشرف (ETHOS_ADMIN_TOKEN)"),
            ("Admin token is required", "رمز المشرف مطلوب"),
            ("Load admin overview", "تحميل نظرة المشرف"),
            ("Registered accounts", "الحسابات المسجّلة"),
            ("No registered accounts yet.", "لا توجد حسابات مسجّلة بعد."),
            ("Local portal", "البوابة المحلية"),
            ("Plan updated", "تم تحديث الخطة"),
            ("Could not update plan", "تعذّر تحديث الخطة"),
            ("Enter the server's ETHOS_ADMIN_TOKEN. Plans applied to a registered account update its real token quota and login plan.", "أدخل رمز ETHOS_ADMIN_TOKEN الخاص بالخادم. تطبيق الخطة على حساب مسجّل يحدّث حصة الرموز الحقيقية وخطة تسجيل الدخول."),
            ("Enter the admin token to load accounts and billing.", "أدخل رمز المشرف لتحميل الحسابات والفواتير."),
        ):
            self.assertIn(f'"{english}" to "{arabic}"', self.theme)


if __name__ == "__main__":
    unittest.main()
