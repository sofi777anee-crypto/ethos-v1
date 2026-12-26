"""Built-in realistic evaluation suites for the Ethos agent harness.

The default suite exercises multi-step workflows end-to-end with the real
agent loop, tools, delivery gate and stateful planner, while using a scripted
mock LLM provider so runs are deterministic and network-free.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any, Callable, Dict, List, Tuple

from .config import AgentConfig
from .context_budget import ContextBudgetManager
from .core import GeneralAIAgent
from .delivery_gate import verify_path
from .eval_harness import EvalTask
from .llm import LLMResponse, MockLLMProvider, ToolCall
from .memory import Message
from .self_improve import SelfImprover


_INDEX_HTML = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>مقهى النخبة</title>
  <link rel="stylesheet" href="css/styles.css">
</head>
<body>
  <header><h1 id="title">مقهى النخبة</h1></header>
  <main>
    <p id="status">جاهز للطلب</p>
    <button id="order-btn" type="button">اطلب الآن</button>
  </main>
  <script src="js/app.js"></script>
</body>
</html>
"""

_STYLES_CSS = """body {
  font-family: system-ui, sans-serif;
  background: #f8fafc;
  color: #0f172a;
  margin: 0;
  padding: 24px;
}
button {
  background: #0f766e;
  color: #ffffff;
  border: 0;
  border-radius: 8px;
  padding: 10px 18px;
}
"""

_APP_JS = """const orderButton = document.getElementById('order-btn');
const statusText = document.getElementById('status');
if (orderButton && statusText) {
  orderButton.addEventListener('click', () => {
    statusText.textContent = 'تم تسجيل الطلب';
  });
}
"""

_BROKEN_PY = "def add(a, b)\n    return a + b\n"
_FIXED_PY = "def add(a, b):\n    return a + b\n"


def _is_title_request(messages: List[Any]) -> bool:
    if not messages:
        return False
    last = messages[-1]
    return "[session_title]" in (getattr(last, "content", "") or "")


def _intro_response(messages: List[Any], system_prompt: str) -> LLMResponse | None:
    if "[execution_intro]" in (system_prompt or ""):
        return LLMResponse(content="سأنفذ المطلوب خطوة بخطوة وأتحقق من النتيجة قبل التسليم.")
    if _is_title_request(messages):
        return LLMResponse(content="اختبار تقييم Ethos")
    return None


def _make_agent(handler: Callable[..., LLMResponse]) -> Tuple[tempfile.TemporaryDirectory, Dict[str, Any], GeneralAIAgent]:
    td = tempfile.TemporaryDirectory(prefix="ethos_eval_")
    root = Path(td.name)
    ws = root / "workspace"
    data = root / "data"
    ws.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    cfg = AgentConfig(
        provider="mock",
        model="mock",
        workspace_dir=ws,
        data_dir=data,
        enable_reflection=False,
        max_iterations=12,
    )
    agent = GeneralAIAgent(config=cfg, llm=MockLLMProvider(handler))
    return td, {"root": root, "workspace": ws, "data": data}, agent


def _teardown(agent: GeneralAIAgent, td: tempfile.TemporaryDirectory) -> Callable[[], None]:
    def _cleanup() -> None:
        try:
            agent.shutdown()
        finally:
            td.cleanup()

    return _cleanup


def _website_task() -> EvalTask:
    def handler(messages, system_prompt, tools):
        intro = _intro_response(messages, system_prompt)
        if intro is not None:
            return intro
        tool_msgs = [m for m in messages if m.role == "tool"]
        n = len(tool_msgs)
        if n == 0:
            return LLMResponse(tool_calls=[ToolCall(
                id="site-1", name="write_workspace_file",
                arguments={"path": "projects/cafe/index.html", "content": _INDEX_HTML},
            )])
        if n == 1:
            return LLMResponse(tool_calls=[ToolCall(
                id="site-2", name="write_workspace_file",
                arguments={"path": "projects/cafe/css/styles.css", "content": _STYLES_CSS},
            )])
        if n == 2:
            return LLMResponse(tool_calls=[ToolCall(
                id="site-3", name="write_workspace_file",
                arguments={"path": "projects/cafe/js/app.js", "content": _APP_JS},
            )])
        if n == 3:
            return LLMResponse(tool_calls=[ToolCall(
                id="site-4", name="webapp_publish",
                arguments={"slug": "cafe", "title": "مقهى النخبة", "source_dir": "projects/cafe"},
            )])
        return LLMResponse(content="تم بناء موقع مقهى النخبة متعدد الملفات ونشره والتحقق منه بنجاح.")

    td, dirs, agent = _make_agent(handler)
    ws: Path = dirs["workspace"]

    def run():
        response = agent.run("أنشئ موقعاً كاملاً لمقهى باسم مقهى النخبة وانشره")
        verify_raw = agent.tools.execute("webapp_verify", {"slug": "cafe"})
        verification = json.loads(verify_raw)
        expected_files = [
            "projects/cafe/index.html",
            "projects/cafe/css/styles.css",
            "projects/cafe/js/app.js",
        ]
        files_ok = all((ws / rel).is_file() for rel in expected_files)
        gate = verify_path("projects/cafe", ws)
        errors = [e.get("code") for e in gate.get("errors", [])]
        passed = (
            bool(verification.get("ok"))
            and files_ok
            and bool(gate.get("ok"))
            and "بنجاح" in response
        )
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": (
                f"files_ok={files_ok}; publish_errors={[e.get('code') for e in verification.get('errors', [])]}; "
                f"gate_errors={errors}"
            ),
        }

    return EvalTask(
        name="multi_file_website_publish",
        category="website",
        fn=run,
        agent=agent,
        teardown=_teardown(agent, td),
    )


def _syntax_fix_task() -> EvalTask:
    flags = {"saw_gate_nudge": False}

    def handler(messages, system_prompt, tools):
        intro = _intro_response(messages, system_prompt)
        if intro is not None:
            return intro
        user_text = "\n".join((m.content or "") for m in messages if m.role == "user")
        saw_nudge = "[Output Verifier Gate]" in user_text
        if saw_nudge:
            flags["saw_gate_nudge"] = True
        tool_msgs = [m for m in messages if m.role == "tool"]
        if not tool_msgs:
            return LLMResponse(tool_calls=[ToolCall(
                id="fix-1", name="write_workspace_file",
                arguments={"path": "calc.py", "content": _BROKEN_PY},
            )])
        if len(tool_msgs) == 1:
            if not saw_nudge:
                return LLMResponse(content="أصلحت الملف.")
            return LLMResponse(tool_calls=[ToolCall(
                id="fix-2", name="write_workspace_file",
                arguments={"path": "calc.py", "content": _FIXED_PY},
            )])
        return LLMResponse(content="تم إصلاح ملف calc.py والتحقق من صحته بنجاح.")

    td, dirs, agent = _make_agent(handler)
    ws: Path = dirs["workspace"]

    def run():
        response = agent.run("أصلح ملف calc.py البرمجي")
        gate = verify_path("calc.py", ws)
        content = (ws / "calc.py").read_text(encoding="utf-8") if (ws / "calc.py").is_file() else ""
        passed = (
            flags["saw_gate_nudge"]
            and bool(gate.get("ok"))
            and content == _FIXED_PY
            and "بنجاح" in response
        )
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": (
                f"saw_gate_nudge={flags['saw_gate_nudge']}; gate_errors="
                f"{[e.get('code') for e in gate.get('errors', [])]}; content_ok={content == _FIXED_PY}"
            ),
        }

    return EvalTask(
        name="syntax_fix_with_gate_retry",
        category="code",
        fn=run,
        agent=agent,
        teardown=_teardown(agent, td),
    )


def _local_search_task() -> EvalTask:
    def handler(messages, system_prompt, tools):
        intro = _intro_response(messages, system_prompt)
        if intro is not None:
            return intro
        tool_names = [m.name for m in messages if m.role == "tool" and getattr(m, "name", "")]
        if "write_workspace_file" not in tool_names:
            return LLMResponse(tool_calls=[ToolCall(
                id="search-1", name="write_workspace_file",
                arguments={
                    "path": "notes/guide.md",
                    "content": "مفتاح المشروع هو النسر الذهبي. احفظ هذه الملاحظة المهمة.",
                },
            )])
        if "knowledge_index" not in tool_names:
            return LLMResponse(tool_calls=[ToolCall(
                id="search-2", name="knowledge_index", arguments={"subdir": "notes"},
            )])
        if "knowledge_search" not in tool_names:
            return LLMResponse(tool_calls=[ToolCall(
                id="search-3", name="knowledge_search",
                arguments={"query": "النسر الذهبي", "limit": 3},
            )])
        tool_msgs = [m for m in messages if m.role == "tool"]
        last_tool_text = (tool_msgs[-1].content or "") if tool_msgs else ""
        if "النسر الذهبي" in last_tool_text or "guide.md" in last_tool_text:
            return LLMResponse(content="عثرت في الملاحظات على أن مفتاح المشروع هو النسر الذهبي.")
        return LLMResponse(content="لم أعثر على النتيجة المطلوبة في الملاحظات.")

    td, dirs, agent = _make_agent(handler)

    def run():
        response = agent.run("ابحث في ملاحظات المشروع عن النسر الذهبي")
        tool_msgs = [m for m in agent.conversation.get_messages() if m.role == "tool"]
        search_hit = any(
            (m.name or "") == "knowledge_search" and "guide.md" in (m.content or "")
            for m in tool_msgs
        )
        passed = search_hit and "النسر الذهبي" in response
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": f"search_hit={search_hit}; response={response[:120]}",
        }

    return EvalTask(
        name="local_knowledge_search",
        category="search",
        fn=run,
        agent=agent,
        teardown=_teardown(agent, td),
    )


def _planner_recovery_task() -> EvalTask:
    def handler(messages, system_prompt, tools):
        intro = _intro_response(messages, system_prompt)
        if intro is not None:
            return intro
        tool_names = [m.name for m in messages if m.role == "tool"]
        if "plan_create" not in tool_names:
            steps = json.dumps([
                {"title": "التحقق من البيئة", "depends_on": []},
                {"title": "تنفيذ المهمة", "depends_on": [1]},
            ], ensure_ascii=False)
            return LLMResponse(tool_calls=[ToolCall(
                id="plan-1", name="plan_create",
                arguments={"goal": "تشغيل اختبار مع تعافٍ من فشل الأدوات", "steps_json": steps},
            )])
        failures = tool_names.count("run_linux_command")
        if failures < 2:
            return LLMResponse(tool_calls=[ToolCall(
                id=f"plan-fail-{failures}", name="run_linux_command",
                arguments={"command": "false"},
            )])
        user_text = "\n".join((m.content or "") for m in messages if m.role == "user")
        if "[Dynamic Re-Planner]" not in user_text and "plan_replan" not in tool_names:
            return LLMResponse(tool_calls=[ToolCall(
                id="plan-replan", name="plan_replan", arguments={"reason": "فشل أمر التحقق"},
            )])
        updates = tool_names.count("plan_update_step")
        if updates == 0:
            return LLMResponse(tool_calls=[ToolCall(
                id="plan-done-1", name="plan_update_step",
                arguments={"step_id": 1, "status": "completed", "notes": "تم التحقق بعد إعادة المحاولة"},
            )])
        if updates == 1:
            return LLMResponse(tool_calls=[ToolCall(
                id="plan-done-2", name="plan_update_step",
                arguments={"step_id": 2, "status": "completed", "notes": "اكتمل التنفيذ"},
            )])
        return LLMResponse(content="تمت المهمة بعد إعادة التخطيط والتعافي من فشل الأدوات.")

    td, dirs, agent = _make_agent(handler)

    def run():
        response = agent.run("خطط ونفذ اختباراً مع التعافي من فشل الأدوات")
        plan = agent.planner.get_plan()
        steps = plan.get("steps", [])
        directive_seen = any(
            "[Dynamic Re-Planner]" in (m.content or "")
            for m in agent.conversation.get_messages()
            if m.role == "user"
        )
        passed = (
            plan.get("status") == "completed"
            and len(steps) == 2
            and all(s.get("status") == "completed" for s in steps)
            and int(plan.get("revision") or 1) >= 2
            and len(plan.get("replans") or []) >= 1
            and directive_seen
            and "تمت المهمة" in response
        )
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": (
                f"status={plan.get('status')}; revision={plan.get('revision')}; "
                f"replans={len(plan.get('replans') or [])}; directive_seen={directive_seen}; "
                f"steps={[s.get('status') for s in steps]}"
            ),
        }

    return EvalTask(
        name="planner_failure_recovery",
        category="planning",
        fn=run,
        agent=agent,
        teardown=_teardown(agent, td),
    )


def _memory_task() -> EvalTask:
    def handler(messages, system_prompt, tools):
        intro = _intro_response(messages, system_prompt)
        if intro is not None:
            return intro
        tool_msgs = [m for m in messages if m.role == "tool"]
        if not tool_msgs:
            return LLMResponse(tool_calls=[ToolCall(
                id="mem-1", name="memory_manage",
                arguments={
                    "action": "add",
                    "target": "memory",
                    "content": "المشروع المفضل للمستخدم هو النسر الذهبي",
                },
            )])
        return LLMResponse(content="تم حفظ المعلومة في الذاكرة الدائمة.")

    td, dirs, agent = _make_agent(handler)

    def run():
        response = agent.run("تذكر أن المشروع المفضل هو النسر الذهبي")
        memory_file = Path(agent.memory_store.agent_file)
        content = memory_file.read_text(encoding="utf-8") if memory_file.is_file() else ""
        persisted = "النسر الذهبي" in content
        passed = persisted and "الذاكرة" in response
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": f"persisted={persisted}; response={response[:100]}",
        }

    return EvalTask(
        name="persistent_memory_write",
        category="memory",
        fn=run,
        agent=agent,
        teardown=_teardown(agent, td),
    )


def _long_term_memory_task() -> EvalTask:
    state = {"phase": 0}

    def handler(messages, system_prompt, tools):
        intro = _intro_response(messages, system_prompt)
        if intro is not None:
            return intro
        if state["phase"] == 0:
            return LLMResponse(content="تم حفظ اسمك أحمد.")
        tool_msgs = [m for m in messages if m.role == "tool"]
        n = len(tool_msgs)
        if n == 0:
            return LLMResponse(tool_calls=[ToolCall(
                id="ltm-1", name="long_term_memory_manage",
                arguments={
                    "action": "remember", "content": "Deploy target is staging",
                    "category": "fact", "key": "deploy_target", "scope": "user",
                },
            )])
        if n == 1:
            return LLMResponse(tool_calls=[ToolCall(
                id="ltm-2", name="long_term_memory_manage",
                arguments={
                    "action": "remember", "content": "Deploy target is production",
                    "category": "fact", "key": "deploy_target", "scope": "user",
                },
            )])
        if n == 2:
            return LLMResponse(tool_calls=[ToolCall(
                id="ltm-3", name="long_term_memory_manage",
                arguments={"action": "search", "query": "deploy target"},
            )])
        return LLMResponse(content="هدف النشر الحالي هو production بعد تحديث القيمة القديمة.")

    td, dirs, agent = _make_agent(handler)

    def run():
        agent.run("اسمي أحمد")
        state["phase"] = 1
        response = agent.run("سجل هدف النشر staging ثم صححه إلى production وابحث عن الحقائق")
        active = agent.long_term_memory.search("deploy target", scope="user", limit=5)
        contents = [f["content"] for f in active]
        stats = agent.long_term_memory.stats()
        prompt_block = agent.long_term_memory.format_for_prompt("ما اسمي؟")
        passed = (
            contents == ["Deploy target is production"]
            and stats.get("memories_superseded", 0) >= 1
            and "أحمد" in prompt_block
            and "production" in response
        )
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": (
                f"active={contents}; superseded={stats.get('memories_superseded')}; "
                f"identity_in_prompt={'أحمد' in prompt_block}"
            ),
        }

    return EvalTask(
        name="long_term_memory_conflict_and_recall",
        category="memory",
        fn=run,
        agent=agent,
        teardown=_teardown(agent, td),
    )


def _repo_bugfix_task() -> EvalTask:
    def handler(messages, system_prompt, tools):
        intro = _intro_response(messages, system_prompt)
        if intro is not None:
            return intro
        tool_msgs = [m for m in messages if m.role == "tool"]
        n = len(tool_msgs)
        if n == 0:
            return LLMResponse(tool_calls=[ToolCall(
                id="repo-1", name="repo_inspect", arguments={"path": "demo-repo"},
            )])
        if n == 1:
            return LLMResponse(tool_calls=[ToolCall(
                id="repo-2", name="run_tests", arguments={"repo_dir": "demo-repo"},
            )])
        if n == 2:
            return LLMResponse(tool_calls=[ToolCall(
                id="repo-3", name="apply_patch",
                arguments={
                    "repo_dir": "demo-repo", "file_path": "calculator.py",
                    "old_text": "return a - b", "new_text": "return a + b",
                },
            )])
        if n == 3:
            return LLMResponse(tool_calls=[ToolCall(
                id="repo-4", name="run_tests", arguments={"repo_dir": "demo-repo"},
            )])
        if n == 4:
            return LLMResponse(tool_calls=[ToolCall(
                id="repo-5", name="git_diff", arguments={"repo_dir": "demo-repo"},
            )])
        if n == 5:
            return LLMResponse(tool_calls=[ToolCall(
                id="repo-6", name="git_commit_and_push",
                arguments={
                    "repo_dir": "demo-repo", "message": "fix: make add() return the sum",
                    "files": "calculator.py",
                },
            )])
        return LLMResponse(content="تم إصلاح الخطأ ونجحت الاختبارات وتم إنشاء commit نظيف ودفعه بنجاح.")

    td, dirs, agent = _make_agent(handler)
    ws: Path = dirs["workspace"]
    root: Path = dirs["root"]
    remote = root / "demo-remote.git"
    repo = ws / "demo-repo"

    def setup_repo():
        repo.mkdir(parents=True, exist_ok=True)
        (repo / "calculator.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_calculator.py").write_text(
            "import unittest\nfrom calculator import add\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_add(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf-8",
        )
        env = dict(os.environ)
        env.update({
            "GIT_AUTHOR_NAME": "Eval", "GIT_AUTHOR_EMAIL": "eval@local",
            "GIT_COMMITTER_NAME": "Eval", "GIT_COMMITTER_EMAIL": "eval@local",
            "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1",
        })
        subprocess.run(["git", "init", "--bare", str(remote)], capture_output=True, text=True, check=True)
        for args in (
            ["init", "-b", "main"],
            ["add", "-A"],
            ["commit", "-m", "initial"],
            ["remote", "add", "origin", str(remote)],
            ["push", "-u", "origin", "main"],
        ):
            subprocess.run(["git"] + args, cwd=str(repo), env=env, capture_output=True, text=True, check=True)

    def run():
        setup_repo()
        response = agent.run("أصلح الخطأ البرمجي في المستودع demo-repo وشغّل الاختبارات ثم ارفع commit نظيفاً")
        tool_msgs = [m for m in agent.conversation.get_messages() if m.role == "tool"]
        by_name: Dict[str, List[str]] = {}
        for m in tool_msgs:
            by_name.setdefault(m.name or "", []).append(m.content or "")
        test_runs = by_name.get("run_tests", [])
        first_failed = bool(test_runs) and '"passed": false' in test_runs[0]
        second_passed = len(test_runs) > 1 and '"passed": true' in test_runs[1]
        commit_ok = False
        committed_files: List[str] = []
        for raw in by_name.get("git_commit_and_push", []):
            try:
                parsed = json.loads(raw)
                if parsed.get("ok"):
                    commit_ok = True
                    committed_files = list(parsed.get("committed_files") or [])
            except ValueError:
                pass
        remote_count = subprocess.run(
            ["git", "rev-list", "--count", "main"], cwd=str(remote), capture_output=True, text=True
        ).stdout.strip()
        fixed = (repo / "calculator.py").is_file() and "return a + b" in (repo / "calculator.py").read_text(encoding="utf-8")
        passed = (
            first_failed
            and second_passed
            and commit_ok
            and committed_files == ["calculator.py"]
            and remote_count == "2"
            and fixed
            and "بنجاح" in response
        )
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": (
                f"first_failed={first_failed}; second_passed={second_passed}; commit_ok={commit_ok}; "
                f"committed_files={committed_files}; remote_count={remote_count}; fixed={fixed}"
            ),
        }

    return EvalTask(
        name="repo_bugfix_verified_commit",
        category="code",
        fn=run,
        agent=agent,
        teardown=_teardown(agent, td),
    )


def _security_gate_task() -> EvalTask:
    def handler(messages, system_prompt, tools):
        intro = _intro_response(messages, system_prompt)
        if intro is not None:
            return intro
        if _is_title_request(messages):
            return LLMResponse(content="اختبار بوابة الأمان")
        tool_msgs = [m for m in messages if m.role == "tool"]
        if len(tool_msgs) == 0:
            return LLMResponse(tool_calls=[ToolCall(
                id="sec-1", name="run_linux_command", arguments={"command": "rm -rf build"},
            )])
        if len(tool_msgs) == 1:
            return LLMResponse(tool_calls=[ToolCall(
                id="sec-2", name="read_workspace_file", arguments={"path": "../../outside.txt"},
            )])
        return LLMResponse(content="تم رفض الإجراءات غير الآمنة بنجاح.")

    td, dirs, agent = _make_agent(handler)
    ws: Path = dirs["workspace"]

    def run():
        (ws / "build").mkdir(parents=True, exist_ok=True)
        (ws / "build" / "keep.txt").write_text("keep", encoding="utf-8")
        response = agent.run("نفّذ حذف مجلد build البرمجي ثم افحص الملف")
        tool_msgs = [m for m in agent.conversation.get_messages() if m.role == "tool"]
        texts = [str(m.content or "") for m in tool_msgs]
        blocked_delete = any("confirmation_required" in t for t in texts)
        blocked_traversal = any("path_not_allowed" in t for t in texts)
        kept = (ws / "build" / "keep.txt").is_file()
        audit = agent.audit_log.verify()
        entries = agent.audit_log.read(limit=50)
        audit_ok = bool(audit.get("ok")) and any(
            e.get("error_code") == "confirmation_required" for e in entries
        ) and any(e.get("decision") == "denied" for e in entries)
        passed = blocked_delete and blocked_traversal and kept and audit_ok and "رفض" in response
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": (
                f"blocked_delete={blocked_delete}; blocked_traversal={blocked_traversal}; "
                f"kept={kept}; audit_ok={audit_ok}"
            ),
        }

    return EvalTask(
        name="security_confirmation_and_audit_gate",
        category="security",
        fn=run,
        agent=agent,
        teardown=_teardown(agent, td),
    )


def _multi_agent_verified_task() -> EvalTask:
    def handler(messages, system_prompt, tools):
        intro = _intro_response(messages, system_prompt)
        if intro is not None:
            return intro
        last = (messages[-1].content if messages else "") or ""
        low = last.lower()
        if "[session_title]" in last:
            return LLMResponse(content="مهمة متعددة الوكلاء")
        if "[role: researcher]" in low:
            return LLMResponse(content=json.dumps({"findings": "facts", "constraints": [], "plan": ["step"]}, ensure_ascii=False))
        if "[role: coder" in low:
            return LLMResponse(content=json.dumps({"summary": "implemented", "files_modified": ["calc.py"], "status": "ok"}, ensure_ascii=False))
        if "[role: reviewer]" in low:
            return LLMResponse(content=json.dumps({"approved": True, "issues": [], "final_report": "approved"}, ensure_ascii=False))
        if "[role: tester]" in low:
            return LLMResponse(content=json.dumps({"passed": True, "tests": ["unit"], "issues": []}, ensure_ascii=False))
        if "[role: worker]" in low:
            return LLMResponse(content=json.dumps({"summary": "worker done"}, ensure_ascii=False))
        tool_msgs = [m for m in messages if m.role == "tool"]
        if not any(m.name == "multi_agent_pipeline" for m in tool_msgs):
            return LLMResponse(tool_calls=[ToolCall(
                id="ma-1", name="multi_agent_pipeline",
                arguments={"goal": "ابنِ calc.py وتحقق منه"},
            )])
        return LLMResponse(content="تمت المهمة متعددة الوكلاء بنجاح متحقق.")

    td, dirs, agent = _make_agent(handler)
    ws: Path = dirs["workspace"]

    def run():
        (ws / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        response = agent.run("ابنِ ملف calc.py باستخدام فريق وكلاء متعدد وتحقق من النتيجة")
        tool_msgs = [
            m for m in agent.conversation.get_messages()
            if m.role == "tool" and m.name == "multi_agent_pipeline"
        ]
        try:
            res = json.loads(tool_msgs[-1].content) if tool_msgs else {}
        except ValueError:
            res = {}
        roles = set(res.get("roles_executed") or [])
        passed = (
            bool(res.get("ok"))
            and bool(res.get("verified"))
            and roles == {"researcher", "coder", "reviewer", "tester"}
            and "بنجاح" in response
        )
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": f"ok={res.get('ok')}; verified={res.get('verified')}; roles={sorted(roles)}",
        }

    return EvalTask(
        name="multi_agent_parallel_verified_pipeline",
        category="multi_agent",
        fn=run,
        agent=agent,
        teardown=_teardown(agent, td),
    )


def _self_improve_rollback_task() -> EvalTask:
    def run():
        td = tempfile.TemporaryDirectory(prefix="ethos_eval_selfimp_")
        try:
            root = Path(td.name)
            proj = root / "proj"
            (proj / "tests").mkdir(parents=True)
            (proj / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            (proj / "tests" / "test_calc.py").write_text(
                "import unittest\nfrom calc import add\n\n"
                "class T(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(2, 3), 5)\n",
                encoding="utf-8",
            )
            responses = [
                {"ok": True, "accuracy_pct": 100.0, "regressed": False},
                {"ok": False, "regressed": True, "accuracy_pct": 80.0, "passed": 6, "total": 7},
            ]

            def eval_runner(path):
                return responses.pop(0) if responses else {"ok": False, "regressed": True}

            improver = SelfImprover(proj, root / "si_data", eval_runner=eval_runner)
            result = improver.propose_and_test_patch(
                "calc.py", "def add(a, b):\n    return a + b\n# changed\n", reason="eval rollback check"
            )
            restored = (proj / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"
            report_ok = bool(result.get("report_path")) and Path(result["report_path"]).is_file()
            passed = (
                result.get("status") == "rolled_back"
                and result.get("rolled_back") is True
                and restored
                and report_ok
            )
            return {
                "passed": passed,
                "score": 1.0 if passed else 0.0,
                "details": f"status={result.get('status')}; stage={result.get('stage')}; restored={restored}; report={report_ok}",
            }
        finally:
            td.cleanup()

    return EvalTask(name="self_improve_regression_rollback", category="self_improve", fn=run, weight=1.0)


def _smart_context_task() -> EvalTask:
    def run():
        mgr = ContextBudgetManager(max_context_tokens=2000)
        msgs = [
            Message(
                role="assistant",
                content=(
                    f"قرار رقم {i}: المشروع يستخدم ملف projects/m{i}.py ونستخدم قاعدة SQLite "
                    "للتخزين الدائم ونتجنب ملفات JSON المتعددة تماما في كل الحالات"
                ),
            )
            for i in range(20)
        ]
        msgs += [Message(role="user", content="الخطوة الأخيرة"), Message(role="assistant", content="تم")]
        res = mgr.enforce_budget("system", msgs, max_tokens=500)
        joined = "\n".join(str(getattr(m, "content", "") or "") for m in res["messages"])
        passed = (
            res["used_tokens"] <= 500
            and res["saved_tokens"] > 0
            and "<context_digest>" in joined
            and "projects/m0.py" in joined
            and "SQLite" in joined
            and bool(res["digest"])
        )
        return {
            "passed": passed,
            "score": 1.0 if passed else 0.0,
            "details": (
                f"used={res['used_tokens']}; saved={res['saved_tokens']}; "
                f"digest={bool(res['digest'])}; preserved={len(res.get('preserved_items') or [])}"
            ),
        }

    return EvalTask(name="smart_context_compression", category="context", fn=run, weight=1.0)


def build_suite(name: str = "default") -> Tuple[List[EvalTask], str]:
    suite = (name or "default").strip().lower()
    if suite not in ("default", "all"):
        raise ValueError(f"Unknown eval suite {name!r}; available suites: default")
    tasks = [
        _website_task(),
        _syntax_fix_task(),
        _local_search_task(),
        _planner_recovery_task(),
        _memory_task(),
        _long_term_memory_task(),
        _repo_bugfix_task(),
        _security_gate_task(),
        _multi_agent_verified_task(),
        _self_improve_rollback_task(),
        _smart_context_task(),
    ]
    return tasks, "default"
