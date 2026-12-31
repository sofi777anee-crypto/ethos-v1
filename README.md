# Ethos Agent — Android, Python runtime and web UI

Repository for the native Android app and the source payload used by its local
Python runtime. The Android client is built with Kotlin and Jetpack Compose.

- **Application ID:** `ai.ethos.agent`
- **Min SDK:** 29 (Android 10)
- **ABI:** `arm64-v8a`
- **UI:** Jetpack Compose; WebView/AndroidView only for external content surfaces
- **Backend:** existing Ethos Python server, either remote (HTTPS URL) or local on-device through PRoot

## Repository map

The project is split by what runs on each side:

- `app/` is the Android application. Compose screens/state are in
  `app/src/main/java/ai/ethos/agent/ui/`; networking and settings are in `data/`;
  the on-device runtime service is in `runtime/`.
- `app/src/main/jniLibs/arm64-v8a/` contains the ARM64 PRoot support libraries.
- `server/ethos/` is the Python server and agent source. Its entry point is
  `server/ethos/main.py` and the agent modules live in `server/ethos/agent/`.
- `website/ethos/web/` is the server's bundled browser UI and vendor assets.
- `app/src/main/assets/ethos-server.zip` is the packaged runtime asset generated
  from `server/` and `website/` by Gradle before the Android build.
- `scripts/run_site.py` runs the source server and site in temporary runtime
  storage, keeping test data out of the tracked source tree.
- `docs/android-architecture.md` describes the client/server contract and local
  runtime setup.

Edit `server/` and `website/` as the sources of truth. Do not edit the generated
ZIP by hand. The Ubuntu filesystem is downloaded on first local-runtime setup
and is not checked in.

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
client/server contract and current implementation boundary, and
[docs/security.md](docs/security.md) for the security controls and their
regression tests.
