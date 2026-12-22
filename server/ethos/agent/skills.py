"""Autonomous SKILL.md system with progressive disclosure, Cascade dynamic loading, and self-improving skill creation."""

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, Dict, List, Optional


@dataclass
class SkillInfo:
    name: str
    description: str
    path: Path
    triggers: List[str] = field(default_factory=list)


DEFAULT_SKILLS: Dict[str, str] = {
    "linux-sysadmin": """---
name: linux-sysadmin
description: فحص وإدارة نظام لينكس ومراقبة الموارد والعمليات بأمان.
triggers: linux, bash, shell, df, free, uname, sysadmin, لينكس, نظام, عمليات, قرص, ذاكرة
---
# مهارة إدارة نظام لينكس
1. ابدأ بجمع معلومات النظام عبر `run_linux_command` (`uname -a`, `df -h`, `free -m`).
2. لا تنفذ أوامر تعديل حساسة دون التحقق من المسار داخل مجلد العمل.
3. لخص المخرجات للمستخدم بشكل واضح مع الأرقام الدقيقة.
""",
    "web-research": """---
name: web-research
description: البحث في الويب عبر كروم واستخلاص الحقائق الموثقة من الصفحات.
triggers: web, search, browse, url, http, research, بحث, ويب, موقع, صفحة, رابط
---
# مهارة البحث في الويب
1. استخدم `browse_url` لفتح الصفحة المستهدفة وقراءة محتواها الفعلي.
2. استخرج العناوين والنقاط الرئيسية والروابط المرجعية.
3. التزم بالحقائق الواردة في الصفحة فقط واذكر الرابط كمصدر.
""",
    "code-review": """---
name: code-review
description: مراجعة الأكواد البرمجية واختبارها في بيئة بايثون المعزولة.
triggers: code, python, review, bug, test, security, refactor, كود, بايثون, مراجعة, اختبار, ثغرة
---
# مهارة مراجعة واختبار الكود
1. اقرأ الملف المستهدف عبر `read_workspace_file`.
2. تحقق من الأخطاء المنطقية والثغرات الأمنية مثل Path Traversal.
3. شغّل اختبارات سريعة عبر `run_python_code` للتأكد من سلامة التعديلات.
""",
}


class SkillManager:
    """Manages portable SKILL.md files (compatible with agentskills.io format) with Cascade dynamic matching."""

    def __init__(self, skills_dir: Path) -> None:
        self.skills_dir = skills_dir.resolve()
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_defaults()

    def _ensure_defaults(self) -> None:
        for name, content in DEFAULT_SKILLS.items():
            skill_file = self.skills_dir / name / "SKILL.md"
            if not skill_file.exists():
                skill_file.parent.mkdir(parents=True, exist_ok=True)
                skill_file.write_text(content.strip() + "\n", encoding="utf-8")

    @staticmethod
    def _parse_frontmatter(raw: str, fallback_name: str) -> Dict[str, str]:
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n", raw, flags=re.S)
        if not match:
            return {"name": fallback_name, "description": "No description", "triggers": ""}
        meta = {"name": fallback_name, "description": "", "triggers": ""}
        for line in match.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip().strip("'\"")
        return meta

    @staticmethod
    def _parse_triggers(raw_triggers: str) -> List[str]:
        if not raw_triggers:
            return []
        cleaned = raw_triggers.strip().strip("[]")
        return [t.strip().strip("'\"").lower() for t in re.split(r"[,;]+", cleaned) if t.strip()]

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        return re.findall(r"[a-zA-Z0-9_\-\u0600-\u06FF]{2,}", (text or "").lower())

    def list_skills(self) -> List[SkillInfo]:
        results: List[SkillInfo] = []
        for skill_md in sorted(self.skills_dir.glob("*/SKILL.md")):
            raw = skill_md.read_text(encoding="utf-8")
            meta = self._parse_frontmatter(raw, skill_md.parent.name)
            results.append(
                SkillInfo(
                    name=meta["name"],
                    description=meta.get("description", ""),
                    path=skill_md,
                    triggers=self._parse_triggers(meta.get("triggers", "")),
                )
            )
        return results

    def view_skill(self, name: str) -> Optional[str]:
        safe_name = re.sub(r"[^a-zA-Z0-9_-]", "", name.strip())
        target = self.skills_dir / safe_name / "SKILL.md"
        if target.is_file():
            return target.read_text(encoding="utf-8")
        return None

    def create_or_update_skill(
        self,
        name: str,
        description: str,
        instructions: str,
        triggers: Optional[List[str]] = None,
    ) -> Dict[str, str]:
        safe_name = re.sub(r"[^a-zA-Z0-9_-]", "-", name.strip().lower()).strip("-")
        if not safe_name:
            return {"error": "Invalid skill name."}
        target = self.skills_dir / safe_name / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        trig_line = f"triggers: {', '.join(t.strip() for t in triggers if t.strip())}\n" if triggers else ""
        content = (
            f"---\nname: {safe_name}\ndescription: {description.strip()}\n{trig_line}---\n\n"
            f"{instructions.strip()}\n"
        )
        target.write_text(content, encoding="utf-8")
        return {
            "status": "updated" if existed else "created",
            "name": safe_name,
            "path": str(target),
        }

    def format_compact_catalog(self, disabled_skills: Optional[set] = None) -> str:
        disabled = {s.lower() for s in (disabled_skills or set())}
        skills = [s for s in self.list_skills() if s.name.lower() not in disabled]
        if not skills:
            return ""
        lines = ["<available_skills>"]
        for s in skills:
            lines.append(f"- {s.name}: {s.description}")
        lines.append("</available_skills>")
        return "\n".join(lines)

    def cascade_match_skills(
        self,
        query: str,
        disabled_skills: Optional[set] = None,
        max_skills: int = 2,
        max_chars: int = 2400,
    ) -> Dict[str, Any]:
        """Dynamically scores enabled skills against the query and loads matching SKILL.md bodies within budget."""
        q_raw = (query or "").strip().lower()
        if not q_raw:
            return {"matched_skills": [], "context_block": "", "used_chars": 0}

        q_tokens = set(self._tokenize(q_raw))
        disabled = {s.lower() for s in (disabled_skills or set())}
        scored: List[tuple] = []

        for s in self.list_skills():
            if s.name.lower() in disabled:
                continue
            score = 0
            matched_reasons: List[str] = []
            if s.name.lower() in q_raw:
                score += 10
                matched_reasons.append(f"name:{s.name}")
            for trig in s.triggers:
                if trig and (trig in q_raw or trig in q_tokens):
                    score += 5
                    matched_reasons.append(f"trigger:{trig}")
            desc_tokens = set(self._tokenize(s.description))
            overlap = q_tokens & desc_tokens
            if overlap:
                score += min(len(overlap) * 2, 6)
                matched_reasons.append(f"desc:{','.join(sorted(overlap)[:3])}")
            if score > 0:
                scored.append((score, s, matched_reasons))

        scored.sort(key=lambda item: (-item[0], item[1].name))
        chosen = scored[: max(1, int(max_skills or 2))]

        matched_meta: List[Dict[str, Any]] = []
        blocks: List[str] = []
        used_chars = 0

        for score, skill, reasons in chosen:
            body = skill.path.read_text(encoding="utf-8").strip()
            # Strip YAML frontmatter for cleaner prompt injection
            body_clean = re.sub(r"^---\s*\n.*?\n---\s*\n*", "", body, flags=re.S).strip()
            remaining = max_chars - used_chars
            if remaining < 120:
                break
            snippet = body_clean[:remaining]
            used_chars += len(snippet)
            blocks.append(f"### Skill: {skill.name} (score={score})\n{snippet}")
            matched_meta.append({
                "name": skill.name,
                "score": score,
                "reasons": reasons,
                "chars": len(snippet),
            })

        context_block = (
            "<cascade_loaded_skills>\n" + "\n\n".join(blocks) + "\n</cascade_loaded_skills>"
            if blocks
            else ""
        )
        return {
            "matched_skills": matched_meta,
            "context_block": context_block,
            "used_chars": used_chars,
        }
