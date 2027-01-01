"""Self-Reflection & Critic Verification Gate (Manus + Reflexion style)."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .delivery_gate import verify_paths
from .memory import Message
from .planner import TaskPlanner
from .security import validate_verification_command


class CriticVerifier:
    """Verifies plan completion, workspace deliverables, and runs LLM-based self-reflection."""

    def __init__(self, workspace_dir: Path, planner: TaskPlanner) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.planner = planner
        self.reflection_history: List[Dict[str, Any]] = []

    def record_reflection(
        self,
        thought: str,
        assessment: str = "",
        next_step: str = "",
        source: str = "tool",
        rejected_response: str = "",
    ) -> Dict[str, Any]:
        entry = {
            "round": len(self.reflection_history) + 1,
            "source": source,
            "thought": thought.strip(),
            "assessment": assessment.strip(),
            "next_step": next_step.strip(),
            "rejected_response": rejected_response.strip(),
        }
        self.reflection_history.append(entry)
        return entry

    def verify(
        self,
        expected_files: List[str] | None = None,
        verify_command: str = "",
        run_tests: bool = False,
        backend: Any = None,
    ) -> Dict[str, Any]:
        import py_compile

        plan = self.planner.get_plan()
        steps = plan.get("steps", [])
        incomplete = [s for s in steps if s["status"] not in ("completed",)]
        missing_files: List[str] = []
        syntax_errors: List[Dict[str, str]] = []
        for f in expected_files or []:
            target = (self.workspace_dir / f).resolve()
            if not target.is_relative_to(self.workspace_dir) or not target.exists():
                missing_files.append(f)
            elif target.suffix == ".py":
                try:
                    py_compile.compile(str(target), doraise=True)
                except py_compile.PyCompileError as exc:
                    syntax_errors.append({"file": f, "error": str(exc)})

        command_result: Optional[Dict[str, Any]] = None
        cmd_to_run = (verify_command or "").strip()
        if not cmd_to_run and run_tests and (self.workspace_dir / "tests").is_dir():
            cmd_to_run = "python3 -m unittest discover -s tests"

        if cmd_to_run:
            check = validate_verification_command(cmd_to_run, workspace_dir=self.workspace_dir)
            if not check.get("allowed"):
                command_result = {
                    "returncode": 126,
                    "stdout": "",
                    "stderr": check.get("reason") or "unsafe verification command",
                    "error": check.get("reason") or "unsafe verification command",
                    "blocked": True,
                }
            elif backend is not None:
                command_result = backend.execute(cmd_to_run)
            else:
                import subprocess
                proc = subprocess.run(
                    check["argv"],
                    shell=False,
                    cwd=str(self.workspace_dir),
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                command_result = {
                    "returncode": proc.returncode,
                    "stdout": proc.stdout[-2000:],
                    "stderr": proc.stderr[-2000:],
                }

        cmd_ok = True if command_result is None else (command_result.get("returncode", 1) == 0)
        gate_result: Optional[Dict[str, Any]] = None
        gate_ok = True
        existing_files = [f for f in (expected_files or []) if f not in missing_files]
        if existing_files:
            gate_result = verify_paths(existing_files, self.workspace_dir)
            gate_ok = bool(gate_result.get("ok"))
        passed = (
            (len(incomplete) == 0)
            and (len(missing_files) == 0)
            and (len(syntax_errors) == 0)
            and cmd_ok
            and gate_ok
        )
        return {
            "passed": passed,
            "plan_goal": plan.get("goal", ""),
            "total_steps": len(steps),
            "incomplete_steps": [{"step_id": s["step_id"], "title": s["title"], "status": s["status"]} for s in incomplete],
            "missing_files": missing_files,
            "syntax_errors": syntax_errors,
            "command_result": command_result,
            "delivery_gate": gate_result,
        }

    def reflect_on_response(
        self,
        llm: Any,
        user_input: str,
        draft_response: str,
        tool_registry_empty: Any,
        recent_messages: Optional[List[Message]] = None,
        verify_result: Optional[Dict[str, Any]] = None,
        *,
        strict: bool = False,
    ) -> Dict[str, Any]:
        """Runs a structured self-reflection critic pass on the draft response before finalizing.

        When strict=True, provider errors and invalid/incomplete JSON are raised instead of
        falling back to an accepting result, so callers running a forced review can report
        the failure.
        """
        plan_status = verify_result if verify_result is not None else self.verify()
        grounding = self.verify_grounding(draft_response, recent_messages=recent_messages)
        tool_traces: List[str] = []
        recent_tools = [m for m in (recent_messages or []) if m.role == "tool"][-4:]
        for m in recent_tools:
            content = m.content or ""
            if len(content) > 900:
                excerpt = f"{content[:450]}\n[... حُذف {len(content) - 900} حرفاً ...]\n{content[-450:]}"
            else:
                excerpt = content
            tool_traces.append(f"- [{m.name or 'tool'}]: {excerpt}")

        critic_prompt = (
            "أنت ناقد ذاتي (Self-Reflection Critic) تراجع مسودة رد الوكيل قبل تسليمها للمستخدم.\n"
            f"طلب المستخدم الأصلي:\n{user_input}\n\n"
            f"حالة خطة العمل:\n{json.dumps(plan_status, ensure_ascii=False)}\n\n"
            f"فحص التوثيق (ملفات وروابط):\n{json.dumps(grounding, ensure_ascii=False)}\n\n"
            f"ملخص آخر نتائج الأدوات:\n{chr(10).join(tool_traces) if tool_traces else 'لا توجد أدوات مستدعاة'}\n\n"
            f"مسودة الرد الحالية:\n{draft_response}\n\n"
            "قيّم المسودة بدقة وأجب بصيغة JSON فقط بالمفاتيح التالية:\n"
            "- passed: (boolean) هل الرد دقيق ومكتمل ويجيب على طلب المستخدم دون أخطاء؟\n"
            "- action: (string) إما 'accept' إذا كان الرد ممتازاً، أو 'revise' إذا كان يحتاج تحسيناً في الصياغة فقط، أو 'continue_tools' إذا كانت هناك خطوات ناقصة أو أخطاء تتطلب استدعاء أدوات إضافية.\n"
            "- critique: (string) نقد موجز يوضح سبب القرار أو ما ينقص.\n"
            "- improved_response: (string) الرد المحسّن إذا كان action هو 'revise'، وإلا اتركه فارغاً.\n"
            "- next_instruction: (string) التوجيه الدقيق للخطوة التالية إذا كان action هو 'continue_tools'، وإلا اتركه فارغاً."
        )

        parsed: Any = None
        try:
            resp = llm.generate(
                messages=[Message(role="user", content=critic_prompt)],
                system_prompt="أنت مراجع جودة صارم. أجب دائماً بكائن JSON صالح فقط بدون أي نص إضافي.",
                tools=tool_registry_empty,
            )
            raw = (resp.content or "").strip()
            if raw.startswith("```"):
                raw = raw.strip("`").strip()
                if raw.lower().startswith("json"):
                    raw = raw[4:].strip()
            parsed = json.loads(raw)
        except Exception:
            if strict:
                raise
            parsed = None
        if isinstance(parsed, dict) and "action" in parsed:
            action = str(parsed.get("action", "accept")).strip().lower()
            if action not in ("accept", "revise", "continue_tools"):
                action = "accept"
            result = {
                "passed": bool(parsed.get("passed", action == "accept")),
                "action": action,
                "critique": str(parsed.get("critique", "")).strip(),
                "improved_response": str(parsed.get("improved_response", "")).strip(),
                "next_instruction": str(parsed.get("next_instruction", "")).strip(),
            }
            self.record_reflection(
                thought=result["critique"] or "مراجعة ذاتية للمسودة",
                assessment=result["action"],
                next_step=result["next_instruction"],
                source="auto_critic",
                rejected_response=draft_response,
            )
            return result
        if strict:
            raise ValueError("Critic returned invalid or incomplete self-review JSON")
        return {
            "passed": True,
            "action": "accept",
            "critique": "",
            "improved_response": "",
            "next_instruction": "",
        }

    def verify_grounding(
        self,
        response_text: str,
        recent_messages: Optional[List[Message]] = None,
    ) -> Dict[str, Any]:
        """Checks whether file paths and URLs mentioned in a response exist in workspace or tool outputs."""
        import re as _re

        text = response_text or ""
        # Check referenced local file extensions
        mentioned_files = set(
            _re.findall(r"\b([A-Za-z0-9_./-]+\.(?:py|html|md|csv|xlsx|pdf|pptx|json|txt))\b", text)
        )
        missing_files: List[str] = []
        for mf in sorted(mentioned_files):
            p = (self.workspace_dir / mf).resolve()
            if not p.is_relative_to(self.workspace_dir) or not p.exists():
                # Also check if mentioned in tool outputs (e.g. project files)
                tool_blob = "\n".join((m.content or "") for m in (recent_messages or []) if m.role == "tool")
                if mf not in tool_blob:
                    missing_files.append(mf)

        mentioned_urls = set(_re.findall(r"https?://[^\s\)\]>\"']+", text))
        tool_blob = "\n".join((m.content or "") for m in (recent_messages or []))
        unverified_urls = [u for u in sorted(mentioned_urls) if u not in tool_blob]

        return {
            "grounded": (len(missing_files) == 0) and (len(unverified_urls) == 0),
            "missing_files": missing_files,
            "unverified_urls": unverified_urls,
        }

    def verify_requirements(self, user_input: str, response_text: str) -> Dict[str, Any]:
        """Verifies concrete file deliverables and checks for unfulfilled placeholders."""
        import re as _re
        issues: List[str] = []
        missing_files: List[str] = []
        placeholders: List[str] = []

        # Detect explicit filenames mentioned in user_input when creation/writing is implied
        create_verbs = ("create", "write", "save", "build", "export", "generate", "أنشئ", "اكتب", "احفظ", "صدّر")
        if any(v in (user_input or "").lower() for v in create_verbs):
            candidates = _re.findall(r"(?:^|[\s\"\'`])(\.{1,2}/[^\s\"\'`]+|[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.(?:py|html|htm|md|txt|json|csv|pdf|docx|xlsx|pptx|js|ts))(?=$|[\s\"\'`.,!?;:])", user_input or "")
            for fname in candidates:
                if ".." in Path(fname).parts:
                    continue
                clean = fname.lstrip("./")
                p = (self.workspace_dir / clean).resolve()
                if p.is_relative_to(self.workspace_dir) and not p.exists():
                    # Check basename fallback in workspace
                    if not any(self.workspace_dir.rglob(Path(clean).name)):
                        missing_files.append(clean)
                        issues.append(f"Missing requested file in workspace: {clean}")

        for tok in ("[TBD]", "[Insert ", "[TODO]", "[XX]"):
            if tok.lower() in (response_text or "").lower():
                placeholders.append(tok)
                issues.append(f"Unfilled placeholder detected: {tok}")

        return {
            "passed": len(issues) == 0,
            "missing_files": missing_files,
            "placeholders": placeholders,
            "issues": issues,
        }
