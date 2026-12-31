# Android client architecture

## Scope

The app is a native Kotlin/Jetpack Compose client for the existing Ethos Python
server. The server remains the source of truth for accounts, conversations,
profile state, usage, files and agent execution.

## Source layout

The Android client is under `app/src/main/java/ai/ethos/agent/`, split into
`ui/`, `data/` and `runtime/`. Android resources are under `app/src/main/res/`,
and ARM64 PRoot libraries are under `app/src/main/jniLibs/arm64-v8a/`.

The source payload is split into `server/ethos/` (Python entry point and agent
modules) and `website/ethos/web/` (the bundled browser UI). Gradle combines both
trees into `app/src/main/assets/ethos-server.zip` before `preBuild`; the runtime
extracts that archive into `/opt/ethos` and starts `main.py`. Edit the source
trees, not the generated archive. The source marker is advanced with this split
so already-installed local runtimes extract the rebuilt payload. The Ubuntu
filesystem is downloaded during first-time setup and is absent from Git.

For a local web preview, run `python3 scripts/run_site.py -- --provider mock
--backend local --host 127.0.0.1 --port 18181`. It copies the source payload to a
temporary directory so preview state does not mix with the repository.

## Server modes

- **Remote:** use the configured server URL. Remote servers must use HTTPS
  (including bare hostnames, which are normalized to `https://`). Cleartext
  HTTP is only accepted for loopback hosts and the Android emulator alias
  (`localhost`, `127.0.0.1`, `::1`, `10.0.2.2`); the network security config
  enforces the same rule at the platform level. URLs with embedded credentials
  and unsupported schemes are rejected.
- **Local:** the app starts an ARM64 PRoot foreground service and uses
  `http://127.0.0.1:18180`. On first start it downloads the official Ubuntu 24.04.5
  ARM64 base archive, verifies its SHA-256, extracts it into app-private storage,
  installs Python with Ubuntu's package manager, and unpacks the server source.
  The rootfs and agent workspace remain in app-private storage.

The local provider key is encrypted with an Android Keystore AES-GCM key; the
runtime service reads it from that store and passes it to the Python server only
through the local service process environment, never through Intent extras.
Archive extraction rejects path traversal and symlinks that escape the rootfs.
The remote-server path remains available independently.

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
profile and the surrounding layouts remain Compose. Chat renders common GFM
blocks and inline marks natively, including fenced code, headings, lists, quotes,
tables, emphasis and strike-through. Streaming SSE tool events populate the
execution step card and the live preview sheet. The model picker, task shortcuts,
profile password update, and profile model switch call the same server APIs as
the web client. Task metadata, title edits, project assignment, pin/favorite/archive,
quote-to-new-task and delete actions use server APIs; voice input uses Android's
speech recognizer and conversation sharing copies the transcript. Profile includes
project management and a working password update entry. The SSE client accepts
standard `data:` frames with or without a following space, joins multiline data,
and reports an unexpected stream close as a transport error instead of a normal
empty response. When a text-only turn closes before any reply or tool activity,
the client retries through the server's non-streaming chat endpoint; it avoids
replaying turns that already started an execution step.

## Build and validation

GitHub Actions builds the arm64 debug APK with the checked-in Gradle Wrapper.
The artifact is unsigned beyond the standard Android debug key and is intended
for direct installation during development. Local runtime validation still
requires a real Android device or an Android emulator with arm64 support.

## Current implementation boundary

The local runtime uses the Termux PRoot ARM64 executable, its matching `loader`
payload and its two runtime libraries, packaged in `jniLibs/arm64-v8a`. The
bundled PRoot has Termux's loader path compiled in, so the app sets
`PROOT_LOADER` to its own bundled `libloader.so`; without it, PRoot tries to
execute a loader path from another app's sandbox. Ubuntu itself is downloaded on
first use rather than inflating the APK with a full root filesystem. After Python
is installed, package caches and indexes are removed; the persistent base runtime
uses about 160 MB. Initial setup needs internet access and can take several
minutes. The first implementation
supports Gemini and OpenAI provider keys entered in the local setup screen.
PRoot's link-to-symlink mode is enabled because Android app storage does not
support all hard-link operations used by Ubuntu package installation. Seccomp
acceleration is disabled for compatibility with Android kernels that do not
support PRoot's seccomp tracing mode. The app targets SDK 28 (while keeping
minSdk 29) because Android 10+ denies `exec()` of files in app-private storage
for targetSdk 29+, which PRoot needs to launch Ubuntu binaries and its loader.
Runtime extraction writes a layout marker and verifies the dynamic loader links;
an incomplete or outdated root filesystem is re-extracted automatically. Guest
commands run with a clean Ubuntu environment (`TMPDIR=/tmp`, `HOME=/root`) so
Android host paths do not leak into Debian maintainer scripts, and an unfinished
`ca-certificates` configuration is repaired with `dpkg --configure -a` before
continuing. Setup diagnostics are written to `Download/ethos-setup-*.txt` for
troubleshooting.
