# Project Workspace Implementation Plan

> **For agentic workers:** Execute inline task-by-task. Steps use checkboxes.

**Goal:** Unify projects on the server API and expose a project workspace in both the website and the Android app.

**Architecture:** Extend `/api/projects` with update/unassign/delete cleanup; the browser drops localStorage and renders tasks/memory/instructions from server APIs; Android adds API methods, a pure project model helper, ViewModel state and a Compose workspace section.

**Tech Stack:** Python unittest HTTP server, vanilla JS in `website/ethos/web/index.html`, Kotlin/Compose, JUnit.

**Spec:** `docs/superpowers/specs/2026-12-31-project-workspace-design.md`

## Global Constraints

- Changes must include both website and Android app.
- Existing `/api/projects` create/assign/delete response keys stay backward compatible.
- Arabic UI strings must have English/Arabic entries where the app translates labels.

## Review Focus

- Unassigning a task clears `project_name` in session metadata.
- Deleting a project clears stale session-project mappings and metadata.
- Updating a project's name updates linked task metadata.
- Legacy browser localStorage project names migrate without duplicate entries.
- Project workspace task filtering prefers id mapping and falls back to legacy project names.

---

### Task 1: Server project API semantics

**Files:**
- Modify: `server/ethos/agent/server.py`
- Test: `server/tests/test_projects_workspace.py`

- [ ] Write HTTP tests for create/list, update instructions+name with linked task metadata refresh, memory learn/list/clear, unassign clearing metadata, delete cleanup, and unknown/duplicate handling.
- [ ] Run tests and watch them fail for update/unassign/cleanup.
- [ ] Implement `create` (idempotent by name), `update`, `assign` (empty id unassigns), `delete` cleanup, and `GET /api/projects` `ok` flag.
- [ ] Run the new test file until green.

### Task 2: Website unified projects and workspace

**Files:**
- Modify: `website/ethos/web/index.html`
- Test: `server/tests/test_web_ui_accessibility.py` (and/or new `server/tests/test_projects_workspace.py` static checks)

- [ ] Add failing tests asserting the browser no longer reads/writes `agent_projects`, loads `/api/projects`, migrates legacy names, exposes project task/memory/instruction actions and uses server project ids for assignment.
- [ ] Run tests to watch fail.
- [ ] Replace localStorage project state with server-backed state; update dots menu, create, schedule selects, and the Projects subpage workspace (tasks, memory, edit, activate/unassign, delete).
- [ ] Run web UI tests until green; verify inline scripts with `node --check`.

### Task 3: Android project workspace

**Files:**
- Create: `app/src/main/java/ai/ethos/agent/ui/ProjectWorkspaceModel.kt`
- Create: `app/src/main/java/ai/ethos/agent/ui/screens/ProjectWorkspaceSection.kt` (or components)
- Create: `app/src/test/java/ai/ethos/agent/ui/ProjectWorkspaceModelTest.kt`
- Modify: `app/src/main/java/ai/ethos/agent/data/EthosApi.kt`
- Modify: `app/src/main/java/ai/ethos/agent/ui/EthosViewModel.kt`
- Modify: `app/src/main/java/ai/ethos/agent/ui/screens/ProfileScreen.kt`
- Modify: `app/src/main/java/ai/ethos/agent/ui/EthosApp.kt`
- Modify: `app/src/main/java/ai/ethos/agent/ui/screens/ChatScreen.kt` if needed

- [ ] Write failing JUnit tests for project list/session-map/active-project/memory parsing and task filtering with id-first fallback.
- [ ] Add pure model helper and make tests pass (manual Kotlin compile + JUnit).
- [ ] Extend EthosApi with update instructions, always-sent project_id for assign/unassign and project memory GET/POST.
- [ ] Add ViewModel state/actions for memory, updates, workspace reload and active-project assignment.
- [ ] Render workspace in Android Projects subpage: tasks (open on tap), instructions edit, active/unassign, memory add/clear; wire callbacks through EthosApp.
- [ ] Compile affected Kotlin and run JUnit tests.

### Task 4: Full verification

- [ ] Run full Python suite `PYTHONPATH=server/ethos python3 -W error::ResourceWarning -m unittest discover -s server/tests`.
- [ ] Verify doc links and git diff; commit branch; merge/push as requested.
