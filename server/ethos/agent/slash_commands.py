"""Productivity Slash Commands Engine (/fast, /deep, /stats, /verify, /help) (00.41.0 v)."""

import re
from pathlib import Path
from typing import Any, Dict, List, Optional


SLASH_COMMANDS: List[Dict[str, str]] = [
    {"command": "/fast", "usage": "/fast <سؤالك>", "description": "تنفيذ فائق السرعة باستخدام النموذج السريع وبدون مراجعة مطولة"},
    {"command": "/deep", "usage": "/deep <مهمتك>", "description": "تحليل عميق باستخدام النموذج الأقوى مع تفعيل المراجعة الذاتية"},
    {"command": "/stats", "usage": "/stats", "description": "عرض إحصائيات الأداء والذاكرة المؤقتة فوراً بدون استهلاك نموذج"},
    {"command": "/verify", "usage": "/verify", "description": "فحص ملفات مساحة العمل للتحقق من خلوها من الأخطاء البرمجية والبنيوية"},
    {"command": "/help", "usage": "/help", "description": "عرض قائمة الأوامر السريعة المتاحة"},
]

_SLASH_RE = re.compile(r"^\s*(/[a-zA-Z_-]+)(?:\s+(.*))?$", re.DOTALL)


def parse_slash_command(user_input: str) -> Optional[Dict[str, str]]:
    m = _SLASH_RE.match(user_input or "")
    if not m:
        return None
    cmd = m.group(1).lower().strip()
    arg = (m.group(2) or "").strip()
    known = {c["command"] for c in SLASH_COMMANDS}
    if cmd not in known:
        return None
    return {"command": cmd, "arg": arg}


def execute_instant_slash_command(agent: Any, cmd: str, arg: str = "") -> Optional[str]:
    """Executes deterministic slash commands instantly without an LLM call."""
    if cmd == "/help":
        lines = ["**الأوامر السريعة المتاحة (Slash Commands):**"]
        for item in SLASH_COMMANDS:
            lines.append(f"- `{item['usage']}` — {item['description']}")
        return "\n".join(lines)

    if cmd == "/stats":
        tel = agent.telemetry.summary() if hasattr(agent, "telemetry") else {}
        cache_st = agent.llm_cache.stats() if hasattr(agent, "llm_cache") else {}
        mem_entries = len(getattr(getattr(agent, "cross_session_tool_cache", None), "_store", {}))
        return (
            "**إحصائيات الأداء والسرعة:**\n"
            f"- **النموذج الحالي:** `{agent.config.model}`\n"
            f"- **الجلسات/الدورات:** `{tel.get('turns', 0)}` | **إجمالي التوكنز:** `{tel.get('total_tokens', 0)}`\n"
            f"- **متوسط زمن الاستجابة:** `{round(float(tel.get('avg_latency_ms', 0.0)), 2)} ms`\n"
            f"- **إصابات ذاكرة LLM:** `{cache_st.get('hits', 0)}` | **عناصر كاش الأدوات المشترك:** `{mem_entries}`"
        )

    if cmd == "/verify":
        ws = agent.config.workspace_dir.resolve()
        targets = list(dict.fromkeys(getattr(agent, "_turn_modified_files", []) or []))
        if not targets and ws.is_dir():
            for p in sorted(ws.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".py", ".json", ".html", ".htm", ".css", ".js", ".md"):
                    try:
                        targets.append(str(p.relative_to(ws)))
                    except Exception:
                        pass
                if len(targets) >= 25:
                    break
        if not targets:
            return "لا توجد ملفات برمجية أو واجهات في مساحة العمل للفحص حالياً."
        prev = getattr(agent, "_turn_modified_files", [])
        agent._turn_modified_files = targets
        try:
            issues = agent.verify_turn_modified_files()
        finally:
            agent._turn_modified_files = prev
        if not issues:
            return f"تم فحص **{len(targets)}** ملف(ات) بنجاح — لم يتم العثور على أي أخطاء."
        return "**نتائج الفحص (تم اكتشاف ملاحظات):**\n- " + "\n- ".join(issues[:15])

    return None
