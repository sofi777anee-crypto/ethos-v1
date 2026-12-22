"""1-Click Agent Task Templates Hub (00.32.0 v)."""

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional
import uuid


DEFAULT_TEMPLATES: List[Dict[str, Any]] = [
    {
        "id": "tpl_video_summary",
        "category": "Media & Research",
        "icon": "🎬",
        "title_en": "Summarize Any Video (Whisper + Web)",
        "title_ar": "تلخيص أي فيديو بالصوت والترجمة",
        "desc_en": "Extract transcript or transcribe audio locally with Whisper from YouTube, TikTok, Reels, or X.",
        "desc_ar": "استخرج النص أو فرّغ الصوت محلياً عبر Whisper من يوتيوب أو تيك توك أو ريلز أو إكس.",
        "prompt_en": "Use media_extract_video_info on this link and give me a structured Arabic/English summary with key takeaways: [PASTE VIDEO URL]",
        "prompt_ar": "استخدم أداة media_extract_video_info على هذا الرابط ولخّص لي المحتوى في نقاط عملية واضحة: [ضع رابط الفيديو هنا]",
    },
    {
        "id": "tpl_wide_research",
        "category": "Research",
        "icon": "🔎",
        "title_en": "Competitor & Market Wide Research",
        "title_ar": "بحث سوق ومقارنة منافسين شاملة",
        "desc_en": "Spawn parallel subagents to compare products, pricing, and strengths into a structured table.",
        "desc_ar": "أطلق وكلاء متوازيين لمقارنة المنتجات والأسعار ونقاط القوة في جدول منظم.",
        "prompt_en": "Run wide research comparing the top 5 competitors for: [TOPIC / PRODUCT], and export a comparison table.",
        "prompt_ar": "قم ببحث متوازي (Wide Research) لمقارنة أفضل 5 منافسين في مجال: [اكتب المجال هنا] مع جدول مقارنة تفصيلي.",
    },
    {
        "id": "tpl_landing_leads",
        "category": "Build & Host",
        "icon": "🚀",
        "title_en": "Build Landing Page + Lead Collector",
        "title_ar": "بناء صفحة هبوط + نموذج عملاء حي",
        "desc_en": "Design, code, and host a live responsive web app with an isolated SQLite WAL lead database.",
        "desc_ar": "صمّم وانشر صفحة هبوط متجاوبة مع قاعدة بيانات SQLite مستقلة لاستقبال طلبات العملاء.",
        "prompt_en": "Build and publish a responsive landing page for [BUSINESS NAME] with a lead form connected to /api/apps/[slug]/collect.",
        "prompt_ar": "صمّم وانشر صفحة هبوط احترافية لمشروع [اسم المشروع] مع نموذج تسجيل عملاء مربوط بقاعدة بيانات.",
    },
    {
        "id": "tpl_data_report",
        "category": "Data & Docs",
        "icon": "📊",
        "title_en": "Analyze Data & Export PDF / Excel",
        "title_ar": "تحليل البيانات وتصدير PDF أو Excel",
        "desc_en": "Inspect CSV/Excel files, calculate KPIs, generate charts, and export a polished report.",
        "desc_ar": "حلّل ملفات البيانات واحسب المؤشرات وأنشئ رسوماً بيانية وصدّر تقريراً جاهزاً.",
        "prompt_en": "Analyze my uploaded dataset, compute key metrics and trends, and export both a summary PDF and Excel workbook.",
        "prompt_ar": "حلّل ملف البيانات المرفق، واستخرج أهم المؤشرات والاتجاهات، وصدّر ملخصاً بصيغة PDF وExcel.",
    },
    {
        "id": "tpl_automation_alert",
        "category": "Automation",
        "icon": "⚡",
        "title_en": "Create Lead Capture Automation",
        "title_ar": "إنشاء أتمتة ذكية عند تسجيل عميل",
        "desc_en": "Trigger an automated workflow and webhook notification whenever a new visitor submits a form.",
        "desc_ar": "فعّل قاعدة أتمتة ترسل تنبيهاً فورياً أو تشغّل Webhook عند تسجيل أي عميل جديد.",
        "prompt_en": "Create an event automation rule triggered on 'lead_captured' that logs and notifies my webhook.",
        "prompt_ar": "أنشئ قاعدة أتمتة تعمل تلقائياً عند حدث lead_captured لتسجيل العميل وإرسال إشعار فوري.",
    },
    {
        "id": "tpl_game_sandbox",
        "category": "Creative",
        "icon": "🎮",
        "title_en": "Build & Host Playable Web Game",
        "title_ar": "بناء ونشر لعبة ويب تفاعلية",
        "desc_en": "Create an HTML5 Canvas game with sound effects, mobile touch controls, and a live leaderboard.",
        "desc_ar": "أنشئ لعبة HTML5 تفاعلية متوافقة مع الهاتف والحاسوب مع لوحة صدارة حية.",
        "prompt_en": "Create and host an arcade HTML5 game titled [GAME NAME] with mobile controls and leaderboard support.",
        "prompt_ar": "أنشئ وانشر لعبة ويب تفاعلية بعنوان [اسم اللعبة] تدعم اللمس على الهاتف ولوحة الصدارة.",
    },
    {
        "id": "tpl_mobile_pwa",
        "category": "Build & Host",
        "icon": "📱",
        "title_en": "Scaffold Mobile PWA + Expo App",
        "title_ar": "بناء تطبيق جوال (PWA + React Native)",
        "desc_en": "Generate an installable Progressive Web App alongside an Expo React Native App.tsx scaffold.",
        "desc_ar": "ولّد تطبيق ويب تقدمي قابل للتثبيت مع شيفرة Expo React Native جاهزة.",
        "prompt_en": "Build a mobile app scaffold for [APP IDEA] as both an installable PWA and Expo React Native project.",
        "prompt_ar": "ابنِ تطبيق جوال لفكرة [فكرة التطبيق] بصيغة PWA قابلة للتثبيت مع مشروع Expo React Native.",
    },
    {
        "id": "tpl_system_backup",
        "category": "System",
        "icon": "🛡️",
        "title_en": "Security Audit & Atomic WAL Backup",
        "title_ar": "فحص النظام والنسخ الاحتياطي الذري",
        "desc_en": "Verify SQLite WAL health, check sandbox status, and create a safe atomic backup archive.",
        "desc_ar": "تحقق من حالة قاعدة البيانات WAL وصناديق الرمل وأنشئ نسخة احتياطية ذرية آمنة.",
        "prompt_en": "Check storage WAL stats, verify isolated sandbox status, and create an atomic backup archive.",
        "prompt_ar": "افحص إحصاءات SQLite WAL وحالة صناديق الرمل، وأنشئ نسخة احتياطية ذرية كاملة.",
    },
]


class TaskTemplatesManager:
    """Thread-safe manager for built-in and user-created 1-click task templates."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.custom_file = self.data_dir / "custom_templates.json"
        self._lock = threading.RLock()
        if not self.custom_file.exists():
            self.custom_file.write_text("[]", encoding="utf-8")

    def _load_custom(self) -> List[Dict[str, Any]]:
        try:
            data = json.loads(self.custom_file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_custom(self, items: List[Dict[str, Any]]) -> None:
        self.custom_file.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def list_templates(self, category: str = "") -> List[Dict[str, Any]]:
        with self._lock:
            all_items = [dict(t, builtin=True) for t in DEFAULT_TEMPLATES] + [
                dict(t, builtin=False) for t in self._load_custom()
            ]
        cat = (category or "").strip().lower()
        if cat:
            all_items = [t for t in all_items if str(t.get("category") or "").strip().lower() == cat]
        return all_items

    def create_template(
        self,
        title_en: str,
        prompt_en: str,
        title_ar: str = "",
        prompt_ar: str = "",
        category: str = "Custom",
        icon: str = "✨",
        desc_en: str = "",
        desc_ar: str = "",
    ) -> Dict[str, Any]:
        clean_title = (title_en or title_ar or "").strip()
        clean_prompt = (prompt_en or prompt_ar or "").strip()
        if not clean_title or not clean_prompt:
            raise ValueError("Template title and prompt are required.")
        if len(clean_title) > 120 or len(clean_prompt) > 4000:
            raise ValueError("Template title or prompt exceeds maximum allowed length.")
        rec = {
            "id": f"tpl_{uuid.uuid4().hex[:8]}",
            "category": (category or "Custom").strip(),
            "icon": (icon or "✨").strip()[:4],
            "title_en": clean_title,
            "title_ar": (title_ar or clean_title).strip(),
            "desc_en": (desc_en or clean_prompt[:100]).strip(),
            "desc_ar": (desc_ar or desc_en or clean_prompt[:100]).strip(),
            "prompt_en": clean_prompt,
            "prompt_ar": (prompt_ar or clean_prompt).strip(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "builtin": False,
        }
        with self._lock:
            items = self._load_custom()
            if len(items) >= 100:
                raise ValueError("Maximum custom templates limit (100) reached.")
            items.append(rec)
            self._save_custom(items)
        return rec
