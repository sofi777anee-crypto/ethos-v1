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
        self.assertNotIn("Admin & Billing", self.home)
        self.assertNotIn("Workspace Hub", self.home)

    def test_home_shortcuts_open_real_subpages_or_screens(self):
        for subpage in ("models", "my-computer", "projects", "scheduled", "templates", "connectors"):
            self.assertIn(f'subpage = "{subpage}"', self.home)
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
        ):
            self.assertIn(f'"{english}" to "{arabic}"', self.theme)


if __name__ == "__main__":
    unittest.main()
