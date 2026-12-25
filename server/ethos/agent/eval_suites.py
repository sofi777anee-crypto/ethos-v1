"""Built-in realistic evaluation suites for the Ethos agent harness.

The default suite exercises multi-step workflows end-to-end with the real
agent loop, tools, delivery gate and stateful planner, while using a scripted
mock LLM provider so runs are deterministic and network-free.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
from typing import Any, Callable, Dict, List, Tuple

from .config import AgentConfig
from .core import GeneralAIAgent
from .delivery_gate import verify_path
from .eval_harness import EvalTask
from .llm import LLMResponse, MockLLMProvider, ToolCall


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
    ]
    return tasks, "default"
