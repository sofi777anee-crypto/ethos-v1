# Android client architecture

## Scope

The app is a native Kotlin/Jetpack Compose client for the existing Ethos Python
server. The server remains the source of truth for accounts, conversations,
profile state, usage, files and agent execution.

## Server modes

- **Remote:** use the configured server URL. HTTPS is recommended; HTTP is
  accepted for loopback and private-network development endpoints.
- **Local:** the UI will use `http://127.0.0.1:<port>` after the embedded Python
  runtime starts. The local runtime, persistent rootfs and Android foreground
  service are a separate milestone; the first APK does not claim local execution.

The current first-run screen makes this distinction explicit and offers remote
connection while local runtime packaging is being built.

## API client

`EthosApi` uses OkHttp. It persists the server's `ethos_token` cookie and sends
`X-Conversation-ID` on conversation-scoped `/api/` calls. Chat streaming reads
the server's Server-Sent Events endpoint and exposes progress, tool activity,
partial response text and final replies to the Compose state holder.

The app does not persist passwords. Authentication uses the server-issued
HttpOnly cookie. Server URL, selected appearance/language and the active
conversation ID are held in app-private preferences.

## Compose UI

The initial native screens are setup, login/register, task list, streaming chat,
usage/rating, and the profile hub. Profile subpages use the existing profile,
skills, connectors, data controls, wallet, cache, cookies, evaluation, mail and
scheduled-task APIs where available.

External HTML, browser and hosted-app content will be hosted in AndroidView only
inside the relevant native screen. Navigation, menus, account controls, chat,
profile and the surrounding layouts remain Compose.

## Build and validation

GitHub Actions builds the arm64 debug APK with the checked-in Gradle Wrapper.
The artifact is unsigned beyond the standard Android debug key and is intended
for direct installation during development. Local runtime validation still
requires a real Android device or an Android emulator with arm64 support.

## Current implementation boundary

This repository starts with the remote-server path and the native UI foundation.
The local Python + PRoot + Ubuntu runtime is not bundled yet. Some less common
profile sections and home shortcuts are still being connected to their matching
server routes; those controls must be completed before claiming full website
feature parity.
