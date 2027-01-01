# Conversation Agent Autonomy — Phase 1 Design

## Intent

Raise Ethos from an agent that has planning, memory, and tool plumbing to an agent that behaves autonomously in a conversation: it plans complex work without being told to, drives the plan to completion, recovers and replans when tools fail, reviews its own result before handing it over, survives interruption without repeating completed work, and asks the user to approve dangerous actions inside the chat instead of silently failing.

This is Phase 1 of the Manus-parity roadmap. Later phases cover deeper computer/browser operation, conversation memory/branching/subagents, and deliverable/artifact UX. Phase 1 focuses on the turn controller in `core.py`, the planner, checkpoints, interactive confirmation, the HTTP streaming contract, and matching website/Android UI.

## Goals

- Automatically create a plan for complex, tool-using tasks (without the user asking and without relying on the model choosing to call `plan_create`).
- Keep working while the active plan has incomplete steps; replan after repeated tool failures; stop honestly with remaining steps visible when budget or attempts are exhausted.
- Run a structured self-review/verification gate before delivering a complex task result, and use it to revise or continue tool work.
- Persist richer checkpoints and let the user resume an interrupted task from the website and the Android app, continuing from the current incomplete step rather than restarting.
- Ask for in-chat approval of dangerous tool calls and resume/deny based on the user's answer, with no self-approval path for cron or subagents.
- Keep existing fast conversational replies fast; never force planning/tools on casual questions.
- Cover server behavior, web UI, Android UI/static parity, and Arabic translations.

## Non-goals

- Not changing the security policy's definition of dangerous tools; only wiring its existing `confirmation_handler` into interactive chat.
- Not redesigning multi-agent orchestration or moving conversation execution to a background job queue.
- Not adding a new database table; plan/checkpoint state stays file-based in the existing workspace/data directories.
- Not replacing the existing `TaskPlanner`, `CriticVerifier`, or reflection logic; this phase wires them into an automatic controller and closes the gaps.
- Not implementing Phase 2–4 (browser/computer control, conversation memory UX, artifact gallery) here.

## Anti-goals

- A plan that runs forever or repeats completed steps after resume.
- Approvals that can be granted cross-tenant, replayed after timeout, or self-granted by subagents/cron.
- Slower ordinary chat replies or unnecessary planning on short conversational turns.
- Hiding incomplete work behind a confident final answer.

## Constraints

- Both the website and Android app must receive the new plan/review/approval/resume behavior.
- Existing endpoints (`/api/chat`, `/api/chat/stream`, `/api/sessions/resume`, `/api/plan`, `/api/cron`) and response shapes used today must remain backward compatible.
- Existing policy, path restrictions, secret redaction, and tenant isolation remain in force.
- Android changes must compile with the existing manual `kotlinc` check and keep Arabic translation coverage in `Theme.kt`; website strings must be added to `_webArabicStrings`.
- TDD: behavior tests first, including failure paths, before implementation.

## Approaches considered

### A. Prompt-only nudges (smallest)

Add stronger system-prompt instructions telling the model to plan, replan, self-review, and ask before dangerous tools. No new controller code.

- Pros: tiny change, no API/UI work.
- Cons: does not guarantee plans exist; does not solve resume or approval handshakes; behavior varies by model/provider and cannot be tested reliably. Rejected.

### B. Autonomous turn controller over existing planner/critic/checkpoint primitives (chosen)

Add an explicit controller layer in the agent turn loop that ensures a plan exists for complex tasks, enforces plan completion, invokes existing verification/critic gates, persists resumable state, and wires interactive confirmations through the stream/API and both clients. Reuse existing planner tools, critic, events, and checkpoint storage.

- Pros: deterministic, testable, builds directly on working pieces, fast path preserved, client contracts explicit.
- Cons: touches `core.py`, `server.py`, and both UIs; needs careful approval/timeout and resume semantics. Chosen because this is the smallest change that makes the behavior reliable.

### C. Full multi-agent/background job rewrite

Move each complex user task into a durable background orchestrator with worker agents, queues, and a separate realtime channel.

- Pros: most scalable long-term.
- Cons: large architectural rewrite, risks existing chat/latency/streaming behavior, delays user-visible gains. Rejected for Phase 1.

## Design

### 1. Automatic plan bootstrap

- Add config flags with safe defaults: `auto_plan_enabled` (default `True`) and `auto_plan_min_steps` (default 3). Existing task budget config remains the upper bound.
- A helper decides whether a turn should be plan-driven:
  - Skip subagents, fast/instant slash commands, and empty/casual turns (`casual_or_qa`).
  - Use auto-plan for `code_and_files`, `research_and_media`, `general_task`, and `action_followup` when the task appears multi-step (e.g. not a single trivial lookup).
  - If an active plan with the same goal/continuation already exists, reuse it rather than creating a new one. If the previous plan is completed, start a fresh plan for the new request.
- Plan creation:
  - First ask the model for a compact JSON plan (3–7 concrete step titles, optional dependencies) with tools disabled, using the current provider (fast model route when available).
  - Parse and validate through `TaskPlanner.create_plan`; if the model output is invalid/unavailable, fall back to an intent-specific deterministic scaffold (website, research, code/files, general execution).
  - Apply task budget settings from config; emit `plan_created` and publish the plan event to the stream.
  - Mark the first ready step `in_progress` (existing planner behavior). The model remains responsible for updating step status through `plan_update_step`, and the plan prompt block tells it not to repeat completed steps.
- The auto-plan step must not consume a normal tool-call budget in a way that blocks the work; it is one auxiliary model call and degrades to the deterministic scaffold on error.

### 2. Completion and replanning loop

- Raise the existing `plan_gate_retries` behavior from a single retry to a configurable limit (default 3, bounded by `max_iterations` and task budget). While the plan is active and has pending/in-progress steps, inject a focused continuation instruction naming the current step and continue the loop.
- If the model repeatedly stops without tools or updates while steps remain, emit `plan_incomplete` with remaining steps and finalize with an honest partial-result answer (not a claim of full completion). Keep the plan/checkpoint resumable.
- When tool failures trigger `planner.observe_action` recovery or consecutive error detection:
  - surface the existing `planner_recovery` directive into the next turn instruction,
  - call/provoke `plan_replan` when a step exceeds attempts or becomes blocked, and
  - emit `plan_replanned`/`plan_updated` events so the UI sees the changed plan.
- Completed steps must never be restarted automatically; blocked/failed steps remain visible in the plan summary and final status.
- Respect existing task budgets and cancellation; when a budget expires, keep the existing `_synthesize_on_limit` path but include remaining plan steps in the final explanation/event.

### 3. Self-review / verification gate

- For auto-plan/complex turns with tool activity (and existing deep mode), force the verification stage even if the provider's default reflection setting is off. Keep the existing file/syntax/delivery verification and requirement checks.
- Run in this order before final reply:
  1. deterministic checks (`verify_requirements`, modified-file/delivery verification),
  2. existing `CriticVerifier.reflect_on_response` with recent tool traces and verification result, up to `max_review_rounds` (default 1 for auto-plan, respecting existing `max_reflection_rounds`).
- Handle critic actions as today: `continue_tools` injects the next instruction and continues the loop; `revise` uses the improved response; `accept` finalizes. If the critic call fails/invalid JSON, do not block delivery; record the failure event and proceed with deterministic checks.
- Emit `self_review_started` / `self_review_completed` events with `passed`, `action`, and a short critique. The web and app can show a concise status in the existing execution timeline.
- Skip the forced gate for fast conversational replies, empty/no-tool turns, subagents, and when the user explicitly disables verification (`fast` slash mode).

### 4. Resumable checkpoints

- Storage is **per session and per task**, not a single global latest file:
  - Save task checkpoints under the profile/data directory keyed by session id (with a small index/list of resumable tasks containing session id, title/goal, remaining step count, saved time, status).
  - Keep writing compatibility for the legacy `checkpoints/latest.json` (also update it to the most recent checkpoint) so existing resume callers/older clients still work, but lookup for resume uses the active session's task checkpoint first.
  - Starting a new unrelated task must not destroy an older incomplete task's resumable checkpoint. Both remain listed/resumable.
- Extend checkpoint payload (backward compatible; older files still load) with:
  - session id, frozen prompt, full message list, plan (existing),
  - current user goal, active turn state (`in_progress` step id/status),
  - modified files list and last turn snapshot id,
  - task budget usage snapshot (tool calls/cost + elapsed time and budget limits),
  - `saved_at` and `status` (`active` / `completed` / `failed`).
- Save checkpoints after plan creation/updates, after tool executions (existing), and on finalization; include only workspace-relative file paths.
- Resume behavior:
  - Keep `POST /api/sessions/resume` restore-only for compatibility, and include `resumable` metadata (`has_plan`, `remaining_steps`, `saved_at`, plus the list of resumable tasks for the current session/tenant) in the response.
  - Add `resume: true` support to `/api/chat/stream` and `/api/chat`, optionally with a `resume_session_id`/checkpoint reference so the user can pick one of the saved incomplete tasks. Verify it belongs to the active tenant; then run the continuation instruction with the restored plan/messages. Completed steps are skipped; the plan prompt and completion loop continue from the first pending/in-progress step.
  - **Budget on resume**: restore accumulated tool-call and cost counters/limits, but reset the elapsed-time counter and grant a fresh continuation time budget. This prevents a parked task from being killed immediately by time spent paused while still preventing repeated resume from bypassing tool/cost limits. The final status/event reports the resumed budget state.
  - **Conversation-history conflict**: if the session has no messages newer than the checkpoint, resume in place. If newer user/assistant messages exist after the checkpoint, do not overwrite or discard them: create a new forked session for the resumed task (using `SessionStore.branch_session`/equivalent) seeded from the checkpoint's messages/plan, keep the current conversation intact, and tell the user the task was resumed in a fork.
  - Never resume a checkpoint from another tenant; fail closed with a clear error.
  - If no incomplete plan exists, return a clear no-resume response without creating a new task.
- UI:
  - Website: Plan/resume area shows a `Resume task` action/list when resumable checkpoints/incomplete plans exist, allowing selection when multiple tasks are saved; it calls `/api/chat/stream` with `resume:true` and renders normal stream events. Existing workspace Resume button remains compatible.
  - Android: when opening a task/chat with a resumable plan, show a resume action/banner in the chat/plan area (list if multiple resumable tasks); it calls the stream API with `resume:true`, shows existing progress UI, and uses translated strings.

### 5. In-chat tool approvals

- Use the policy's existing `confirmation_handler(tool_name, args, reason) -> bool` hook. Do not change which calls are dangerous.
- Server interactive stream turns install a per-turn handler that:
  1. creates a single-use `confirmation_id`, stores `{tenant_id, user_id, session_id, tool, args_summary, reason, created_at, event, decision}` in a bounded TTL map (e.g. 120s),
  2. emits an SSE event `confirmation_required` containing id, tool, redacted/short arguments, reason, and expiry,
  3. blocks the tool thread on a `threading.Event` until a decision arrives, timeout cancels it, or the turn is cancelled.
- Add authenticated `POST /api/chat/confirm` with `{confirmation_id, approved: bool}`:
  - Only the same tenant/session/user may resolve the pending request; unknown/expired/replayed ids return 404/409 without side effects.
  - Resolve wakes the waiting handler, emits `confirmation_resolved`, and records the decision in the audit log. Approval executes the tool once; denial returns the existing `confirmation_denied` tool result.
- Cancellation, stream disconnect, timeout, or server shutdown auto-denies pending confirmations. No pending approvals are persisted across restart.
- Non-streaming `/api/chat` keeps the current safe behavior (no handler → `confirmation_required`) so a caller cannot hang without a channel to approve. Cron/subagents keep `confirmation_handler=None` and cannot self-approve.
- Website and Android chat UIs render an approval dialog for `confirmation_required` with tool name, reason, and Approve/Deny; the decision calls `/api/chat/confirm` and the stream continues. Add Arabic translations for all new labels/messages.

### 6. API and event contract

- Stream/chat request additions: optional `resume: true`.
- New endpoint: `POST /api/chat/confirm`.
- New SSE events (names finalizable by builder, but keep stable and documented):
  - `plan_created`, `plan_updated`, `plan_replanned`, `plan_incomplete`
  - `self_review_started`, `self_review_completed`
  - `confirmation_required`, `confirmation_resolved`, `confirmation_timeout`
- Existing events (`status`, `draft_token`, `tool_call`, `tool_step`, `tool_result`, `progress_note`, `plan`, `done`, `heartbeat`, etc.) remain unchanged in shape.
- `/api/plan` continues returning the current plan; optionally include resumable metadata without breaking existing keys.

### 7. Security and reliability

- Confirmation ids use unguessable random tokens, are single-use, TTL-bound, and bound to the authenticated tenant/session. Deny by default on any ambiguity, disconnect, cancellation, or exception.
- Tool arguments in events are summarized/redacted (no secrets); full execution arguments stay server-side.
- Checkpoint files remain under the profile/data directory with existing path confinement; no arbitrary workspace files or secrets added.
- Bound plan retries, review rounds, confirmation map size, and loop iterations; cancellation must interrupt waiting approvals and long loops.
- No regression to fast-path latency: auto-plan and forced review only run for non-fast complex tasks.

### 8. Testing plan

- Unit tests for plan bootstrap (complex vs casual, LLM valid/invalid fallback, reuse active plan), completion loop (retries, blocked step, honest incomplete), recovery/replan directive, self-review gate (accept/revise/continue/failure fallback), checkpoint round-trip and old-format compatibility, per-task preservation when a new task starts, budget restore (tool/cost preserved, elapsed reset), history-conflict fork behavior, tenant isolation on resume.
- HTTP tests: stream `resume:true` (in-place and forked resume), resumable task listing, `POST /api/chat/confirm` approve/deny/expired/cross-tenant/double-resolve, SSE event emission, audit entries, cancellation auto-deny.
- Website and Android parity tests for plan/resume/approval controls, API calls, dialog behavior, and new Arabic strings.
- Manual Kotlin compile check must stay at 0 errors.

## What is left to the builder

- Exact heuristics/thresholds for "complex enough to auto-plan" and the deterministic fallback step templates (should stay short, concrete, and intent-aware).
- Final event payload key names beyond those explicitly required above, as long as clients and server agree and tests cover them.
- Whether automatic plan creation is exposed as a user setting (default on) in profile/UI; it must at least be configurable in `AgentConfig`.
- Exact visual placement of plan/resume/approval UI in the existing website timeline/plan pane and Android chat/plan surfaces, keeping the existing styling and translations.
- Timeout/map size values within the stated bounds (default 120s TTL, bounded pending confirmations).
