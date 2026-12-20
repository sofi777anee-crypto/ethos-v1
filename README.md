# Ethos Agent (Android)

Native Android client for the Ethos agent, built with Kotlin and Jetpack Compose.

- **Application ID:** `ai.ethos.agent`
- **Min SDK:** 29 (Android 10)
- **ABI:** `arm64-v8a`
- **UI:** Jetpack Compose; WebView/AndroidView only for external content surfaces
- **Backend:** existing Ethos Python server, either remote (HTTPS URL) or local on-device (planned)

## Build

GitHub Actions builds `app-debug.apk` on every push to `main` and uploads it as the
`ethos-agent-debug-apk` artifact.

Local build (requires JDK 17 + Android SDK platform 35):

```bash
./gradlew :app:assembleDebug
```

## Milestones

1. **Foundation:** Compose shell, Ethos design tokens, server setup (remote/local),
   authentication, home/tasks, streaming chat, profile overview.
2. **Parity:** all profile subpages, files, schedule, models, usage, sheets/drawers.
3. **Local runtime:** embedded Python + PRoot + Ubuntu rootfs in a foreground service.
4. **Native integrations:** notifications, file picker/share, downloads, deep links.
5. **Visual parity pass + release signing.**

See [docs/android-architecture.md](docs/android-architecture.md) for the
client/server contract and the current implementation boundary.
