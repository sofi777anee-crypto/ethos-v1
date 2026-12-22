# Ethos Agent (Android)

Native Android client for the Ethos agent, built with Kotlin and Jetpack Compose.

- **Application ID:** `ai.ethos.agent`
- **Min SDK:** 29 (Android 10)
- **ABI:** `arm64-v8a`
- **UI:** Jetpack Compose; WebView/AndroidView only for external content surfaces
- **Backend:** existing Ethos Python server, either remote (HTTPS URL) or local on-device through PRoot

## Repository map

This repository tracks the Android app and its build configuration. Android
client source lives under `app/src/main/java/ai/ethos/agent/`:

- `ui/` contains Compose navigation, state, chat presentation and screens.
- `data/` contains the HTTP API client, settings and local credential storage.
- `runtime/` contains the on-device PRoot/Python runtime service.
- `app/src/main/jniLibs/arm64-v8a/` contains the ARM64 PRoot support libraries.
- `app/src/main/assets/ethos-server.zip` is the source payload unpacked by the
  local runtime. It contains the Python server under `ethos/agent/`, its entry
  point at `ethos/main.py`, and the bundled web UI at `ethos/web/index.html`.
- `docs/android-architecture.md` describes how the client, bundled server,
  remote server and local runtime fit together.

The web UI and Python server are bundled inside `ethos-server.zip`; they are not
separate top-level source trees in this Android repository. Update that archive
from the corresponding Ethos sources when changing the bundled server or web UI.
Ubuntu itself is downloaded on first local-runtime setup and is not checked in.

## Build

GitHub Actions builds `app-debug.apk` on every push to `main` and uploads it as the
`ethos-agent-debug-apk` artifact.

Local build (requires JDK 17 + Android SDK platform 35):

```bash
./gradlew :app:assembleDebug
```

## Implemented areas

- Native Compose screens for setup, authentication, tasks, streaming chat,
  profile, files and related task/account tools.
- Remote server connection and an on-device ARM64 PRoot runtime.
- GitHub Actions unit tests and debug APK builds.

See the architecture document for implementation boundaries and setup details.

See [docs/android-architecture.md](docs/android-architecture.md) for the
client/server contract, source locations and current implementation boundary.
