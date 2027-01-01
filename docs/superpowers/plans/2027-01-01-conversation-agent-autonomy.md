# Conversation Agent Autonomy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Ethos plan complex conversations automatically, drive plans to completion with recovery and self-review, resume interrupted tasks without losing history, and ask for in-chat approval of dangerous tools.

**Architecture:** Add a small per-task checkpoint store, config/planner helpers, and an autonomy controller in the existing ReAct loop; wire server SSE/HTTP endpoints for resume and confirmations; add matching website and Android chat UI. Reuse the existing `TaskPlanner`, `CriticVerifier`, `ToolPolicy.confirmation_handler`, SSE stream, and event bus instead of replacing them.

**Tech Stack:** Python 3.10+ standard library (`unittest`, `threading`, `sqlite3`, `json`), existing `GeneralAIAgent`/HTTP server, vanilla JS website, Kotlin/Compose Android app (manual `kotlinc` verification + existing CI).

**Spec:** `docs/superpowers/specs/2027-01-01-conversation-agent-autonomy-design.md`

## Global Constraints

- Every user-visible change ships for both website and Android; add Arabic translations in website `_webArabicStrings` and Android `Theme.kt`.
- Keep existing `/api/chat`, `/api/chat/stream`, `/api/sessions/resume`, `/api/plan`, `/api/cron` response shapes backward compatible; only add fields/behavior.
- No new database tables. Plans/checkpoints remain file-based; workspace-relative paths only.
- Never allow cron/subagents to self-approve dangerous tools; deny on ambiguity, cancellation, disconnect, timeout, or exception.
- Fast conversational replies keep the fast path; auto-plan/review only apply to non-fast complex tasks.
- Arabic responses/tests follow TDD; run tests before claiming completion; keep manual Kotlin compile at 0 errors.

## Review Focus

- Starting an unrelated new task while an older plan is incomplete must keep the older task resumable (list/index + per-session files).
- Resuming a task after a long pause must preserve tool-call/cost usage while resetting only elapsed time, so it neither dies immediately nor bypasses spend limits.
- Resuming when newer messages exist in the session must fork a new session and preserve the current conversation; resuming with no newer messages continues in place.
- A stream disconnect/cancel while a confirmation is pending must auto-deny and clean up the pending confirmation, leaving no hung tool thread.
- Confirmation resolution must reject cross-tenant/session/replayed/expired ids and never leak full secrets in SSE arguments.

---

### Task 1: Config, planner budget restore, and per-task checkpoint store

**Files:**
- Create: `server/ethos/agent/checkpoints.py`
- Modify: `server/ethos/agent/config.py`
- Modify: `server/ethos/agent/planner.py`
- Test: `server/tests/test_conversation_autonomy.py`

**Interfaces:**
- Consumes: existing `AgentConfig` dataclass; `TaskPlanner._load/_save`.
- Produces:
  - `AgentConfig.auto_plan_enabled: bool = True`
  - `AgentConfig.auto_plan_min_steps: int = 3`
  - `AgentConfig.plan_gate_max_retries: int = 3`
  - `AgentConfig.auto_review_rounds: int = 1`
  - `AgentConfig.confirmation_timeout_seconds: int = 120`
  - `TaskPlanner.restore_budget(self, snapshot: Dict[str, Any]) -> None`
  - `CheckpointStore(data_dir: Path)` with:
    - `save(self, session_id: str, payload: Dict[str, Any]) -> Path`
    - `load_latest(self, session_id: str = "") -> Optional[Dict[str, Any]]`
    - `list_resumable(self) -> List[Dict[str, Any]]`

- [ ] **Step 1: Write the failing tests**

Add `server/tests/test_conversation_autonomy.py` with:

```python
import json
import tempfile
import unittest
from pathlib import Path

from agent.checkpoints import CheckpointStore
from agent.config import AgentConfig
from agent.planner import TaskPlanner


class CheckpointStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name) / "data"
        self.store = CheckpointStore(self.data)

    def tearDown(self):
        self.temp.cleanup()

    def test_config_autonomy_defaults(self):
        cfg = AgentConfig(provider="mock", model="mock")
        self.assertTrue(cfg.auto_plan_enabled)
        self.assertEqual(cfg.auto_plan_min_steps, 3)
        self.assertEqual(cfg.plan_gate_max_retries, 3)
        self.assertEqual(cfg.auto_review_rounds, 1)
        self.assertEqual(cfg.confirmation_timeout_seconds, 120)

    def test_save_load_per_session_and_legacy_latest(self):
        payload = {"session_id": "s1", "goal": "Build site", "status": "active",
                   "plan": {"steps": [{"step_id": 1, "status": "in_progress"}]}}
        path = self.store.save("s1", payload)
        self.assertTrue(path.is_file())
        self.assertEqual(self.store.load_latest("s1")["session_id"], "s1")
        self.assertEqual(self.store.load_latest()["session_id"], "s1")
        self.assertTrue((self.data / "checkpoints" / "latest.json").is_file())

    def test_new_task_preserves_older_resumable_task(self):
        self.store.save("s1", {"session_id": "s1", "goal": "Old", "status": "active",
                               "plan": {"steps": [{"step_id": 1, "status": "pending"}]}})
        self.store.save("s2", {"session_id": "s2", "goal": "New", "status": "active",
                               "plan": {"steps": [{"step_id": 1, "status": "pending"}]}})
        resumable = self.store.list_resumable()
        self.assertEqual({r["session_id"] for r in resumable}, {"s1", "s2"})
        self.assertEqual(self.store.load_latest("s1")["goal"], "Old")

    def test_completed_task_not_resumable_but_loadable(self):
        self.store.save("done", {"session_id": "done", "goal": "Done", "status": "completed",
                                 "plan": {"steps": [{"step_id": 1, "status": "completed"}]}})
        self.assertEqual(self.store.list_resumable(), [])
        self.assertEqual(self.store.load_latest("done")["goal"], "Done")


class PlannerBudgetRestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.planner = TaskPlanner(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def test_restore_budget_preserves_tools_and_cost_and_resets_elapsed(self):
        self.planner.create_plan("goal", ["one", "two"])
        self.planner.tick_budget(elapsed_seconds=30, tool_calls=4, cost_usd=1.25)
        self.planner.restore_budget({
            "tool_calls": 4, "cost_usd": 1.25,
            "limits": {"max_seconds": 100, "max_tool_calls": 10, "max_cost_usd": 5.0},
        })
        metrics = self.planner.get_plan()["metrics"]
        self.assertEqual(metrics["tool_calls"], 4)
        self.assertEqual(metrics["cost_usd"], 1.25)
        self.assertEqual(metrics["elapsed_seconds"], 0.0)
        state = self.planner.check_budget()
        self.assertEqual(state["budget"]["max_tool_calls"], 10)
        self.assertEqual(state["used"]["tool_calls"], 4)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.CheckpointStoreTests server.tests.test_conversation_autonomy.PlannerBudgetRestoreTests -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agent.checkpoints'` and missing config fields.

- [ ] **Step 3: Implement**

- Add the five config fields to `AgentConfig` with the defaults above.
- Create `server/ethos/agent/checkpoints.py` with `CheckpointStore` using atomic temp-file writes:
  - store per-session payload at `data_dir/checkpoints/session_<safe_session_id>.json` (safe id: alnum/`-`/`_`, fallback hash),
  - update `index.json` list entries `{session_id, goal, remaining_steps, saved_at, status}`,
  - update legacy `checkpoints/latest.json` with the most recent payload,
  - `load_latest(session_id="")`: session file when id given, otherwise `latest.json`; return `None` if missing/invalid,
  - `list_resumable()`: entries whose status is `active` and whose plan has at least one pending/in_progress step, sorted newest first, dropping stale index entries.
- Add `TaskPlanner.restore_budget(snapshot)`: load active plan, update `metrics.tool_calls`/`metrics.cost_usd` from snapshot, set `metrics.elapsed_seconds = 0.0`, merge `limits` into plan `budget` where values are not `None`, save; return None.
- `CheckpointStore.save` should fill `saved_at` if absent and compute `remaining_steps` from `payload["plan"]["steps"]`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.CheckpointStoreTests server.tests.test_conversation_autonomy.PlannerBudgetRestoreTests -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/ethos/agent/config.py server/ethos/agent/planner.py server/ethos/agent/checkpoints.py server/tests/test_conversation_autonomy.py
git commit -m "feat(agent): add autonomy config, budget restore and task checkpoint store"
```

---

### Task 2: Automatic plan bootstrap and completion/replan loop

**Files:**
- Modify: `server/ethos/agent/core.py`
- Modify: `server/ethos/agent/planner.py` (only if a helper such as `has_incomplete_plan()` is needed)
- Test: `server/tests/test_conversation_autonomy.py`

**Interfaces:**
- Consumes: `TaskPlanner.create_plan/replan/update_step/get_plan_summary/prompt_block`, `classify_user_intent`, `_generate_with_fallback` / `self.llm.generate`, `self.event_bus`.
- Produces:
  - Module-level `should_auto_plan(user_input: str, intent: Optional[Dict[str, Any]] = None) -> bool`
  - `GeneralAIAgent._bootstrap_auto_plan(self, user_input: str, intent_info: Dict[str, Any]) -> Optional[Dict[str, Any]]`
  - Plan events `plan_created`, `plan_updated`, `plan_replanned`, `plan_incomplete`.

- [ ] **Step 1: Write failing tests**

Add to `server/tests/test_conversation_autonomy.py`:

```python
from agent.core import GeneralAIAgent, should_auto_plan
from agent.config import AgentConfig
from agent.llm import MockLLMProvider


class AutoPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        ws, data = root / "ws", root / "data"
        ws.mkdir(); data.mkdir()
        self.agent = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=ws,
                               data_dir=data, enable_reflection=False),
            llm=MockLLMProvider(),
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_should_auto_plan_skips_casual_and_accepts_complex(self):
        self.assertFalse(should_auto_plan("مرحبا كيف حالك؟", {"intent": "casual_or_qa"}))
        self.assertTrue(should_auto_plan("ابنِ موقعاً كاملاً لمتجر إلكتروني", {"intent": "code_and_files"}))
        self.assertTrue(should_auto_plan("ابحث وحلل مصادر هذا الموضوع", {"intent": "research_and_media"}))

    def test_bootstrap_creates_plan_with_fallback(self):
        plan = self.agent._bootstrap_auto_plan("ابنِ موقعاً لمتجر", {"intent": "code_and_files"})
        self.assertIsNotNone(plan)
        self.assertGreaterEqual(len(plan["steps"]), 3)
        self.assertEqual(self.agent.planner.get_plan()["goal"], "ابنِ موقعاً لمتجر")

    def test_incomplete_plan_gate_nudges_and_emits_incomplete_when_exhausted(self):
        self.agent.planner.create_plan("goal", ["step one", "step two"])
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        # a scripted provider that never calls tools or updates the plan
        from agent.llm import LLMResponse
        self.agent.llm = MockLLMProvider(
            handler=lambda messages, system_prompt, tools: LLMResponse(content="done")
        )
        reply = self.agent.run("اكمل المهمة")
        self.assertIn("plan_incomplete", events)
        self.assertEqual(self.agent.planner.get_plan_summary()["status"], "active")
        self.assertTrue(any(s["status"] != "completed" for s in self.agent.planner.get_plan_summary()["steps"]))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.AutoPlanTests -v`
Expected: FAIL with `ImportError` for `should_auto_plan` / missing `_bootstrap_auto_plan`.

- [ ] **Step 3: Implement**

- In `core.py` add `should_auto_plan`:
  - return False for empty input, subagent/fast-excluded intents (`casual_or_qa`), or slash `fast` handled by caller;
  - return True for `code_and_files`, `research_and_media`, `general_task`, `action_followup` when the task is non-trivial (length/verbs/tool hints; make threshold a small module helper with tests);
  - `AgentConfig.auto_plan_enabled` is checked by the caller.
- Add `_bootstrap_auto_plan`:
  - if active plan already exists (active status + pending/in_progress steps), return it without creating a new one;
  - try one auxiliary LLM call asking for JSON steps (`{"steps":["...", ...]}`), parse list of strings/dicts; on any error/short output use `_fallback_plan_steps(intent)` (website/research/code/general scaffolds of 3–4 concrete steps);
  - call `self.planner.create_plan(user_input, steps)` and emit `plan_created` with goal/step count.
- In `run()` before the main loop: for non-subagent, non-fast calls where `auto_plan_enabled` and `should_auto_plan(...)`, call `_bootstrap_auto_plan`; if the plan was created, append a small `[Autonomy]` instruction to the turn system prompt telling the model to follow/update the plan via `plan_update_step`.
- Replace single `plan_gate_retries` with `self.config.plan_gate_max_retries`; increment and continue with a focused instruction naming the current step while retries remain; when exhausted emit `plan_incomplete` with `{remaining: int, steps: [...]}` and finalize with an honest partial answer (append a short note to the final text if needed) while preserving the plan for resume.
- On existing `planner_recovery` / `planner.observe_action` recovery, ensure the directive is injected into the next user/system message and emit `plan_replanned` or `plan_updated` when the planner revision changes.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.AutoPlanTests -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/ethos/agent/core.py server/ethos/agent/planner.py server/tests/test_conversation_autonomy.py
git commit -m "feat(agent): auto-create plans and drive active plans to completion"
```

---

### Task 3: Forced self-review gate for autonomous tasks

**Files:**
- Modify: `server/ethos/agent/core.py`
- Test: `server/tests/test_conversation_autonomy.py`

**Interfaces:**
- Consumes: `CriticVerifier.verify_requirements`, `verify_turn_modified_files`, `CriticVerifier.reflect_on_response`.
- Produces: `self_review_started` / `self_review_completed` events; auto-review runs up to `config.auto_review_rounds` for auto-planned turns even when `enable_reflection=False`.

- [ ] **Step 1: Write failing tests**

```python
class SelfReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        ws, data = root / "ws", root / "data"
        ws.mkdir(); data.mkdir()
        self.agent = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=ws,
                               data_dir=data, enable_reflection=False, auto_review_rounds=1),
            llm=MockLLMProvider(),
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_autonomous_tool_turn_runs_self_review_event(self):
        self.agent.planner.create_plan("goal", ["one"])
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        # Force critic to accept while disabling provider reflection default.
        self.agent.critic.reflect_on_response = lambda **kwargs: {
            "passed": True, "action": "accept", "critique": "", "improved_response": "", "next_instruction": ""
        }
        self.agent.run("write a file")
        self.assertIn("self_review_started", events)
        self.assertIn("self_review_completed", events)

    def test_review_skipped_for_casual_fast_turn(self):
        events = []
        self.agent.event_bus.subscribe(lambda e: events.append(e.event_type))
        self.agent.run("مرحبا")
        self.assertNotIn("self_review_started", events)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.SelfReviewTests -v`
Expected: FAIL (`self_review_started` not emitted).

- [ ] **Step 3: Implement**

- Define a local helper/predicate for whether the turn was autonomous (auto-plan created/reused or slash `deep`) and had tool activity.
- If standard `reflection_enabled` path does not already run this round, run a review pass before `_finalize_reply` when predicate is true and `auto_review_rounds > 0`:
  - emit `self_review_started`;
  - run deterministic `verify_requirements` + modified-file verification with existing methods;
  - call `critic.reflect_on_response(...)`; catch parse/LLM errors and emit `self_review_completed` with `passed=False, action="accept", error=...`, then continue without blocking delivery;
  - handle `continue_tools` by injecting critique/next instruction and continuing the loop within remaining retries/iterations; `revise` finalizes `improved_response`; `accept` proceeds.
  - Do not double-run if standard reflection already ran this iteration.
- Emit `self_review_completed` with `passed`, `action`, `critique[:200]`.
- Ensure mock/fast casual turns skip this gate.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.SelfReviewTests -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/ethos/agent/core.py server/tests/test_conversation_autonomy.py
git commit -m "feat(agent): add self-review gate for autonomous turns"
```

---

### Task 4: Rich checkpoints, in-place/forked resume, and budget reset

**Files:**
- Modify: `server/ethos/agent/core.py`
- Modify: `server/ethos/agent/checkpoints.py` (if needed)
- Test: `server/tests/test_conversation_autonomy.py`

**Interfaces:**
- Consumes: `CheckpointStore`, `TaskPlanner.restore_budget`, `SessionStore.branch_session` / `new_session`, existing `save_checkpoint`/`load_checkpoint`/`resume_task`.
- Produces:
  - `GeneralAIAgent.checkpoint_store: CheckpointStore`
  - `GeneralAIAgent.resumable_tasks(self) -> List[Dict[str, Any]]`
  - `GeneralAIAgent.restore_checkpoint_for_resume(self, resume_session_id: str = "") -> Dict[str, Any]` returning `{ok, session_id, forked, checkpoint_session_id, remaining_steps, error?}`
  - `save_checkpoint` payload fields from spec (`goal`, `active_step_id`, `active_turn_state`, `modified_files`, `last_turn_snapshot_id`, `budget_snapshot`, `saved_at`, `status`).
  - `resume_task(self, instruction=..., session_id: str = "", fork: bool = False) -> str` remains backward compatible.

- [ ] **Step 1: Write failing tests**

```python
class CheckpointResumeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        ws, data = root / "ws", root / "data"
        ws.mkdir(); data.mkdir()
        self.agent = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=ws,
                               data_dir=data, enable_reflection=False),
            llm=MockLLMProvider(),
        )
        self.agent.planner.create_plan("finish report", ["draft", "review"])
        self.agent.run("start")

    def tearDown(self):
        self.temp.cleanup()

    def test_checkpoint_contains_resume_fields_and_restores_budget(self):
        self.agent.planner.tick_budget(elapsed_seconds=20, tool_calls=3, cost_usd=0.5)
        self.agent.save_checkpoint(name="latest")
        cp = self.agent.checkpoint_store.load_latest(self.agent.session_id)
        self.assertIn("budget_snapshot", cp)
        self.assertEqual(cp["budget_snapshot"]["tool_calls"], 3)
        res = self.agent.restore_checkpoint_for_resume(self.agent.session_id)
        self.assertTrue(res["ok"])
        metrics = self.agent.planner.get_plan()["metrics"]
        self.assertEqual(metrics["elapsed_seconds"], 0.0)
        self.assertEqual(metrics["tool_calls"], 3)

    def test_newer_messages_after_checkpoint_fork_instead_of_overwrite(self):
        sid = self.agent.session_id
        self.agent.save_checkpoint(name="latest")
        self.agent.run("a later unrelated message")
        res = self.agent.restore_checkpoint_for_resume(sid)
        self.assertTrue(res["ok"])
        self.assertTrue(res["forked"])
        self.assertNotEqual(self.agent.session_id, sid)
        old_msgs = self.agent.session_store.get_session_messages(sid)
        self.assertTrue(any("later unrelated message" in str(m.get("content")) for m in old_msgs))

    def test_parent_tenant_cannot_resume_other_session(self):
        other = GeneralAIAgent(
            config=AgentConfig(provider="mock", model="mock", workspace_dir=self.agent.config.workspace_dir,
                               data_dir=self.agent.config.data_dir, enable_reflection=False),
            llm=MockLLMProvider(),
        )
        res = other.restore_checkpoint_for_resume("missing-session")
        self.assertFalse(res["ok"])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.CheckpointResumeTests -v`
Expected: FAIL (missing store attribute/methods/fields).

- [ ] **Step 3: Implement**

- Instantiate `CheckpointStore(self.config.data_dir)` as `self.checkpoint_store` in `GeneralAIAgent.__init__` (after config/data dirs exist).
- Extend `save_checkpoint`:
  - build payload with existing fields plus `goal`, `active_step_id` (from plan summary current step), `active_turn_state` (`"active"`/`"completed"`), `modified_files` (`self._turn_modified_files`), `last_turn_snapshot_id`, `budget_snapshot` (`tool_calls`, `cost_usd`, `elapsed_seconds`, `limits` from plan budget), `saved_at`, `status` inferred from plan (`completed` if all steps complete else `active`/`failed`).
  - save via `self.checkpoint_store.save(self.session_id, payload)` (keeps legacy `latest.json` compatible).
  - do not lose existing callers expecting returned `Path`.
- Extend `load_checkpoint` to tolerate old payloads and use checkpoint store/paths.
- Add `resumable_tasks()` returning `checkpoint_store.list_resumable()`.
- Implement `restore_checkpoint_for_resume(resume_session_id="")`:
  - pick checkpoint for given id (or current session/latest), verify session exists in this agent's store/user profile; else return `{ok: False, error: "..."}`;
  - compare checkpoint message list with current session messages: if newer messages exist after checkpoint (session store message count > checkpoint messages count, or conversation contains newer user message), create a fork using `branch_session`/new session, copy checkpoint messages/plan into the fork, set agent session id to fork and `forked=True`; otherwise restore in place (`forked=False`);
  - restore conversation/frozen prompt/plan; call `planner.restore_budget(cp["budget_snapshot"])`; reset turn elapsed; return metadata `{ok, session_id, forked, checkpoint_session_id, remaining_steps}`.
- Update `resume_task(instruction, session_id="", fork=False)` to call restore then `self.run(instruction)` and preserve old no-arg behavior.
- Save checkpoint on finalization with status updated.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.CheckpointResumeTests -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/ethos/agent/core.py server/ethos/agent/checkpoints.py server/tests/test_conversation_autonomy.py
git commit -m "feat(agent): persist per-task checkpoints and support safe forked resume"
```

---

### Task 5: Server SSE/HTTP resume and interactive confirmation handshake

**Files:**
- Modify: `server/ethos/agent/server.py`
- Modify: `server/ethos/agent/core.py` only if exposing a callback/confirmation helper is needed
- Test: `server/tests/test_conversation_autonomy.py`

**Interfaces:**
- Consumes: `restore_checkpoint_for_resume`, `resumable_tasks`, `event_bus`, `ToolPolicy.confirmation_handler`, existing `send_evt` in stream handler.
- Test setup: add a local `_ServerCase` helper in `test_conversation_autonomy.py` (same pattern as `server/tests/test_third_polish.py`: `api_keys=[]`, default agent, `self.server` exposed, `_request` helper) for `ServerAutonomyTests`.
- Produces:
  - `GET /api/sessions/resume` → `{"ok": True, "resumable": [...], "current_session_id": ...}`
  - `POST /api/sessions/resume` keeps restore behavior and adds `"resumable"` metadata.
  - `POST /api/chat/stream` and `POST /api/chat` accept `resume: true`, `resume_session_id: ""`; stream emits `{"resumed": {...}}` when resumed.
  - `POST /api/chat/confirm` body `{confirmation_id, approved}` → `{"ok": true, "confirmation_id": ..., "approved": bool}` or 404/409/403 errors.
  - SSE events `confirmation_required` (nested payload `{id, tool, reason, arguments, expires_in}`) and `confirmation_resolved` (`{id, approved}`).
  - Plan/self-review events forwarded to stream as `{"plan": ...}`, `{"plan_incomplete": ...}`, `{"self_review_started": ...}`, `{"self_review_completed": ...}`.
  - `server.pending_confirmations: Dict[str, Dict[str, Any]]` attached to the server object for observability/tests (each entry has `id`, `tenant_id`, `user_id`, `session_id`, `tool`, `reason`, `event`, `approved`, `expires_at`).

- [ ] **Step 1: Write failing tests**

```python
class ServerAutonomyTests(_ServerCase):
    def test_resume_list_and_stream_resume_flag(self):
        status, data = self._request("GET", "/api/sessions/resume")
        self.assertEqual(status, 200, data)
        self.assertIn("resumable", data)
        # save an incomplete checkpoint on the active agent and stream-resume it
        self.agent.planner.create_plan("resume goal", ["step one", "step two"])
        self.agent.save_checkpoint(name="latest")
        status, data = self._request("POST", "/api/sessions/resume", {})
        self.assertEqual(status, 200, data)
        self.assertIn("resumable", data)

    def test_chat_confirm_requires_pending_matching_request(self):
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "missing", "approved": True})
        self.assertEqual(status, 404, data)

    def test_confirmation_approve_then_replay_is_rejected(self):
        import threading, time
        pending = {"id": "conf-1", "tenant_id": "default", "user_id": "", "session_id": self.agent.session_id,
                   "tool": "public_preview_start", "reason": "publish", "event": threading.Event(),
                   "approved": False, "expires_at": time.time() + 120}
        self.server.pending_confirmations["conf-1"] = pending
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "conf-1", "approved": True})
        self.assertEqual(status, 200, data)
        self.assertTrue(pending["event"].is_set())
        self.assertTrue(pending["approved"])
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "conf-1", "approved": False})
        self.assertIn(status, (404, 409), data)

    def test_confirmation_deny_and_expired_and_mismatch(self):
        import threading, time
        for cid, approved_resp in (("conf-2", False),):
            pending = {"id": cid, "tenant_id": "default", "user_id": "", "session_id": self.agent.session_id,
                       "tool": "public_preview_start", "reason": "publish", "event": threading.Event(),
                       "approved": True, "expires_at": time.time() + 120}
            self.server.pending_confirmations[cid] = pending
            status, data = self._request("POST", "/api/chat/confirm",
                                         {"confirmation_id": cid, "approved": approved_resp})
            self.assertEqual(status, 200, data)
            self.assertFalse(pending["approved"])
            self.assertTrue(pending["event"].is_set())
        expired = {"id": "conf-old", "tenant_id": "default", "user_id": "", "session_id": self.agent.session_id,
                   "tool": "public_preview_start", "reason": "publish", "event": threading.Event(),
                   "approved": False, "expires_at": time.time() - 1}
        self.server.pending_confirmations["conf-old"] = expired
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "conf-old", "approved": True})
        self.assertIn(status, (404, 409), data)
        self.assertNotIn("conf-old", self.server.pending_confirmations)
        # Cross-session/user mismatch: bind pending to another tenant id.
        other = {"id": "conf-other", "tenant_id": "another-tenant", "user_id": "u2", "session_id": "s-other",
                 "tool": "public_preview_start", "reason": "publish", "event": threading.Event(),
                 "approved": False, "expires_at": time.time() + 120}
        self.server.pending_confirmations["conf-other"] = other
        status, data = self._request("POST", "/api/chat/confirm",
                                     {"confirmation_id": "conf-other", "approved": True})
        self.assertIn(status, (403, 404), data)
        self.assertFalse(other["approved"])
```

In addition, the stream test uses a `MockLLMProvider` handler that requests `public_preview_start` on the first call, reads SSE until `confirmation_required`, resolves via `/api/chat/confirm`, and asserts `confirmation_resolved` plus the final reply; a second stream case cancels/disconnects and asserts the pending confirmation is auto-denied and removed.

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.ServerAutonomyTests -v`
Expected: FAIL (404 unknown endpoint / no resumable keys).

- [ ] **Step 3: Implement**

- Add `GET /api/sessions/resume` before POST route; return `target_agent.resumable_tasks()` and current session id. Update POST response to include `"resumable"`.
- In `/api/chat/stream` and `/api/chat`, before prompting:
  - if `body.get("resume")`: call `restore_checkpoint_for_resume(str(body.get("resume_session_id") or ""))`; if not ok return 404/409 `{error: ...}`; use message if provided else `"أكمل المهمة من حيث توقفت."`; for stream send `{"resumed": result}` as first event.
- Add a shared `pending_confirmations` dict + lock in `create_http_server` closure (bounded, TTL `config.confirmation_timeout_seconds`).
- In stream handler, after `send_evt` is defined and before running the turn:
  - install a `confirmation_handler` on `target_agent.policy` that checks/creates a pending record bound to `tenant_id`, `user_id`, `session_id`; emits `confirmation_required` with redacted/summarized args; waits on `Event` up to timeout; emits `confirmation_resolved`/`confirmation_timeout`; returns approved bool;
  - always restore the previous handler and clear pending records for this turn in `finally`; on exception/disconnect resolve false.
- Add `POST /api/chat/confirm`: auth-resolve, validate `confirmation_id` exists and belongs to `resolved` tenant/session/user, reject double/expired; set decision, `event.set()`, return JSON.
- Forward `event_bus` events `plan_created`/`plan_updated`/`plan_replanned`/`plan_incomplete`/`self_review_started`/`self_review_completed` to the SSE stream using nested keys as specified; keep existing event forwarding untouched.
- Ensure cancelled turns/timeout/stream write failures auto-deny and clean up.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.ServerAutonomyTests -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/ethos/agent/server.py server/ethos/agent/core.py server/tests/test_conversation_autonomy.py
git commit -m "feat(server): expose resume and interactive tool confirmation endpoints"
```

---

### Task 6: Website plan, resume, and approval UI

**Files:**
- Modify: `website/ethos/web/index.html`
- Test: `server/tests/test_conversation_autonomy.py`

**Interfaces:**
- Consumes: `GET /api/sessions/resume`, `POST /api/chat/confirm`, SSE events `plan`, `plan_incomplete`, `self_review_started/completed`, `confirmation_required/resolved`, stream request with `resume: true`.
- Produces: JS functions `loadResumableTasks()`, `resumeTask(sessionId)`, `handleConfirmationRequired(payload)`, `resolveConfirmation(id, approved)`; new Arabic entries in `_webArabicStrings`.

- [ ] **Step 1: Write failing web static tests**

```python
class AutonomyWebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "website/ethos/web/index.html").read_text(encoding="utf-8")

    def test_resume_and_confirmation_controls_exist(self):
        for marker in (
            "async function loadResumableTasks()",
            "async function resumeTask(",
            "function handleConfirmationRequired(",
            "async function resolveConfirmation(",
            "/api/sessions/resume",
            "/api/chat/confirm",
            "resume: true",
            "confirmation_required",
            "self_review_completed",
        ):
            self.assertIn(marker, self.html)

    def test_autonomy_web_strings_have_arabic_translations(self):
        for english, arabic in (
            ("Resume task", "استئناف المهمة"),
            ("Approve tool", "الموافقة على الأداة"),
            ("Deny", "رفض"),
            ("This action requires your approval.", "يتطلب هذا الإجراء موافقتك."),
            ("Task resumed in a new branch", "تم استئناف المهمة في فرع جديد"),
        ):
            self.assertIn(f'"{english}": "{arabic}"', self.html)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.AutonomyWebTests -v`
Expected: FAIL markers not found.

- [ ] **Step 3: Implement**

- In the website homepage/chat bootstrap, call `loadResumableTasks()` (when authenticated) and render a small resume list/banner when `resumable.length > 0`; each item shows goal/remaining steps and calls `resumeTask(sessionId)`, which sends the normal chat stream request with `resume: true, resume_session_id`.
- Add plan/self-review handling in the stream event switch: show/update a compact plan progress card (goal, completed/total, current step) for `plan`/`plan_incomplete`; show a short status line for `self_review_started/completed`; on `plan_incomplete` display honest remaining-step notice.
- Add a modal/dialog for `confirmation_required` showing translated header, tool name, reason, Approve/Deny; buttons call `resolveConfirmation(id, true/false)` -> POST `/api/chat/confirm`; on `confirmation_resolved` close the modal; handle stream close/cancel by closing as denied.
- Add Arabic strings to `_webArabicStrings` for all new labels/toasts, including the test list above.
- Add `onclick`/button types correct for accessibility; verify existing web UI accessibility tests still pass.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.AutonomyWebTests server.tests.test_web_ui_accessibility -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add website/ethos/web/index.html server/tests/test_conversation_autonomy.py
git commit -m "feat(web): show plan progress, resume tasks and approve dangerous tools in chat"
```

---

### Task 7: Android API/ViewModel plan, resume, and approval state

**Files:**
- Modify: `app/src/main/java/ai/ethos/agent/data/EthosApi.kt`
- Modify: `app/src/main/java/ai/ethos/agent/ui/EthosViewModel.kt`
- Test: `server/tests/test_conversation_autonomy.py`

**Interfaces:**
- Produces in `EthosApi`:
  - `suspend fun streamChat(message: String, requestId: String, resume: Boolean = false, resumeSessionId: String = "", onEvent: (JsonObject) -> Unit)`
  - `suspend fun confirmChat(confirmationId: String, approved: Boolean): JsonObject` (POST `/api/chat/confirm`)
  - `suspend fun resumeState(): JsonObject` (GET `/api/sessions/resume`)
- Produces in `EthosUiState`:
  - `val currentPlan: JsonObject? = null`
  - `val pendingConfirmation: PendingConfirmation? = null`
  - `val resumableTasks: List<ResumableTask> = emptyList()`
- Data classes:
  - `data class PendingConfirmation(val id: String, val tool: String, val reason: String, val argumentsSummary: String)`
  - `data class ResumableTask(val sessionId: String, val goal: String, val remainingSteps: Int, val savedAt: String)`
- Produces in `EthosViewModel`:
  - `fun loadResumableTasks()`
  - `fun resumeTask(sessionId: String)`
  - `fun confirmPendingTool(approved: Boolean)`

- [ ] **Step 1: Write failing static parity tests**

```python
class AutonomyAppApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = (APP / "data/EthosApi.kt").read_text(encoding="utf-8")
        cls.vm = (APP / "ui/EthosViewModel.kt").read_text(encoding="utf-8")

    def test_api_and_state_support_resume_and_confirmation(self):
        for marker in ("suspend fun confirmChat(", "suspend fun resumeState(", "/api/chat/confirm",
                       "/api/sessions/resume", "resume: Boolean = false", "resume_session_id"):
            self.assertIn(marker, self.api + self.vm)
        for marker in ("PendingConfirmation", "ResumableTask", "currentPlan", "pendingConfirmation",
                       "resumableTasks", "fun resumeTask(", "fun confirmPendingTool(", "fun loadResumableTasks("):
            self.assertIn(marker, self.vm)

    def test_stream_events_update_plan_and_confirmation(self):
        start = self.vm.index("private fun handleReducedStreamEvent(")
        snippet = self.vm[start:start + 6000]
        for marker in ("plan_created", "plan_updated", "confirmation_required", "confirmation_resolved", "plan_incomplete"):
            self.assertIn(marker, snippet)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.AutonomyAppApiTests -v`
Expected: FAIL markers missing.

- [ ] **Step 3: Implement**

- Extend `EthosApi.streamChat` payload with `resume` and nonblank `resume_session_id`; add `confirmChat` POST and `resumeState` GET.
- Add UI state fields/data classes; parse `resumable`/`resumable_tasks` into `ResumableTask`.
- Add `loadResumableTasks()` (run on chat/home load; tolerate failure), `resumeTask(sessionId)` (calls `streamChat` with `resume=true` and `resumeSessionId`, using existing message/stream scaffolding and setting a resume instruction), and `confirmPendingTool(approved)` (calls `api.confirmChat`, clears pending state on success, sets error/toast on failure).
- In `handleReducedStreamEvent`, before/alongside `reduceChatEvent`:
  - handle `plan`/`plan_created`/`plan_updated`/`plan_replanned` -> update `currentPlan`;
  - handle `confirmation_required` -> set `pendingConfirmation`; `confirmation_resolved`/timeout -> clear;
  - handle `plan_incomplete` -> update status/toast with remaining steps.
- Ensure failed/cancelled streams clear `pendingConfirmation`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.AutonomyAppApiTests -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/ai/ethos/agent/data/EthosApi.kt app/src/main/java/ai/ethos/agent/ui/EthosViewModel.kt server/tests/test_conversation_autonomy.py
git commit -m "feat(android): support stream resume, plan events and tool confirmation state"
```

---

### Task 8: Android Chat UI for plan/resume/approval and Arabic translations

**Files:**
- Modify: `app/src/main/java/ai/ethos/agent/ui/screens/ChatScreen.kt`
- Modify: `app/src/main/java/ai/ethos/agent/ui/EthosApp.kt`
- Modify: `app/src/main/java/ai/ethos/agent/ui/theme/Theme.kt`
- Test: `server/tests/test_conversation_autonomy.py`

**Interfaces:**
- Consumes: state fields/actions from Task 7.
- Produces: ChatScreen callbacks `onResumeTask: (String) -> Unit`, `onConfirmTool: (Boolean) -> Unit`; plan progress banner; pending approval dialog; resume list/banner; EthosApp wiring; Arabic translations.

- [ ] **Step 1: Write failing static parity tests**

```python
class AutonomyAppUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chat = (APP / "ui/screens/ChatScreen.kt").read_text(encoding="utf-8")
        cls.app = (APP / "ui/EthosApp.kt").read_text(encoding="utf-8")
        cls.theme = (APP / "ui/theme/Theme.kt").read_text(encoding="utf-8")

    def test_chat_shows_plan_resume_and_confirmation(self):
        for marker in ("onResumeTask", "onConfirmTool", "pendingConfirmation", "currentPlan",
                       "resumableTasks", "Approve tool", "Deny", "Resume task"):
            self.assertIn(marker, self.chat)
        self.assertIn("onResumeTask = viewModel::resumeTask", self.app)
        self.assertIn("onConfirmTool = viewModel::confirmPendingTool", self.app)

    def test_autonomy_strings_have_arabic_translations(self):
        for english, arabic in (
            ("Resume task", "استئناف المهمة"),
            ("Approve tool", "الموافقة على الأداة"),
            ("Deny", "رفض"),
            ("This action requires your approval.", "يتطلب هذا الإجراء موافقتك."),
            ("Task resumed in a new branch", "تم استئناف المهمة في فرع جديد"),
            ("Plan in progress", "الخطة قيد التنفيذ"),
            ("Self-review passed", "اجتازت المراجعة الذاتية"),
        ):
            self.assertIn(f'"{english}" to "{arabic}"', self.theme)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.AutonomyAppUiTests -v`
Expected: FAIL markers missing.

- [ ] **Step 3: Implement**

- Add callbacks to `ChatScreen` signature and wire in `EthosApp`.
- Render a compact plan card/banner near composer when `state.currentPlan != null` showing goal/progress/current step; show resume banner/list when `state.resumableTasks` nonempty with `Resume task` action; show a modal `Dialog` when `state.pendingConfirmation != null` with tool name, reason, translated prompt, `Approve tool`/`Deny` buttons.
- In `EthosApp` pass `onResumeTask = viewModel::resumeTask`, `onConfirmTool = viewModel::confirmPendingTool`.
- Add Arabic translations to `Theme.kt` for every new UI string; ensure no hardcoded untranslated new labels.
- Verify manual Kotlin compile (`kt_test.sh` with `kt_args5.txt`) yields 0 errors.

- [ ] **Step 4: Run tests to verify they pass**

Run: `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy.AutonomyAppUiTests server.tests.test_app_parity -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/ai/ethos/agent/ui/screens/ChatScreen.kt app/src/main/java/ai/ethos/agent/ui/EthosApp.kt app/src/main/java/ai/ethos/agent/ui/theme/Theme.kt server/tests/test_conversation_autonomy.py
git commit -m "feat(android): add plan, resume and tool approval controls to chat"
```

---

### Task 9: Documentation, inventory update, and full verification

**Files:**
- Modify: `docs/feature-inventory.md`
- Test: existing full server suite and manual Kotlin compile

- [ ] **Step 1: Update documentation**

Update `docs/feature-inventory.md` entries for:
- auto planning/completion/self-review/resume/approvals now REAL (phase 1 conversation autonomy);
- remaining Phase 2–4 roadmap items remain documented.

- [ ] **Step 2: Run focused + full verification**

Run:
```bash
PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest server.tests.test_conversation_autonomy server.tests.test_cron_options server.tests.test_account_settings server.tests.test_admin_billing server.tests.test_app_parity server.tests.test_web_ui_accessibility -v
PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest discover -s server/tests
bash /data/user/0/ai.antigem/files/usr/tmp/opencode/kt_test.sh $(tr '\n' ' ' < /data/user/0/ai.antigem/files/usr/tmp/opencode/kt_args5.txt)
```
Expected: all tests pass (1 skipped allowed as before), 0 Kotlin errors.

- [ ] **Step 3: Commit**

```bash
git add docs/feature-inventory.md
git commit -m "docs: record phase 1 conversation autonomy capabilities"
```

---

## Self-review checklist (done while writing this plan)

- Spec coverage: auto-plan, completion/replan, self-review, per-task checkpoints/resume/fork/budget, interactive approval, server events/endpoints, website/Android UI, translations, tests all mapped to tasks.
- Review Focus tests: per-task preservation (Task 1), budget reset/preserve (Tasks 1/4), newer-message fork (Task 4), disconnect/cancel confirmation cleanup (Task 5), cross-tenant/replay/expiry (Task 5).
- Type consistency: `CheckpointStore`, `restore_checkpoint_for_resume`, `resumable_tasks`, `streamChat(resume, resumeSessionId)`, `confirmChat`, `PendingConfirmation`, `ResumableTask`, `onResumeTask`, `onConfirmTool` names match across tasks.

---

## Execution deviations (2027-01-01)

- Removed the plan progress card and tool confirmation modal/dialog from both the website and Android UI at the user's request; internal auto-planning, replanning, self-review, resumable-task list, self-review status UI, and `/api/chat/confirm` remain.
- Interactive `/api/chat` and `/api/chat/stream` turns now auto-execute confirmation-gated tools via `ToolPolicy.auto_approve_dangerous=True` (audit `confirmation="auto_approved"`). Hard blocks stay enforced, and subagents/cron explicitly force `auto_approve_dangerous=False` so they cannot self-approve dangerous actions.
- Resumable task lists are height-bounded and scrollable on web and Android, with `savedAt` shown as a `YYYY-MM-DD` date.
- Task 8 tests updated accordingly; Task 9 inventory wording reflects the final behavior above.
