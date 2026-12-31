# Project Workspace Design

## Intent

Make server-side projects the single source of truth across the HTTP API, the browser UI and the Android client, and turn projects into a shared workspace containing instructions, linked tasks, active-project selection and project memory.

## Goals

- Remove the browser-local `agent_projects` list and migrate legacy names to server projects.
- Extend `/api/projects` with update, unassign and cleanup-on-delete semantics while keeping existing responses backward compatible.
- Surface project tasks, editable instructions, memory add/clear and active-task assignment in both the website Projects page and the Android Projects subpage.
- Cover server behavior, web UI invariants and Android pure project model helpers with tests.

## Non-goals

- Moving files or hosted apps into project ownership.
- Adding a new project database table; projects stay in profile state and project memory stays in the existing store.

## Constraints

- Every user-visible change must ship for both the website and the Android app.
- Existing `/api/projects` create/assign/delete behavior and response shapes remain compatible.
- HTTPS and existing authentication/security rules stay unchanged.
