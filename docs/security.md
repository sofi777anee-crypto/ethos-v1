# Security model

This document summarises the security controls enforced by the repository and
the checks that guard them. It complements
[android-architecture.md](android-architecture.md).

## HTTP server and web UI

- **Authentication responses** never return the stored `api_key` unless the
  caller explicitly asks with `X-Request-API-Key: 1`.
- **Registration** always creates a `free` account with the default token
  quota; client-provided `plan`/`token_quota` values are ignored.
- **Admin endpoints** (`/admin`, `/api/admin/*`, MCP registry mutations) require
  `ETHOS_ADMIN_TOKEN` and are compared in constant time.
- **Cross-origin requests** from foreign `Origin` headers are rejected with
  `403`; CORS wildcards are not emitted.
- **Local-open mode** (`ETHOS_LOCAL_OPEN`) still requires a loopback `Host`
  header and is intended only for the on-device runtime.
- **Hosted apps and games** (`/apps/*`, `/games/*`) are served with a sandboxed
  CSP (no `allow-same-origin`) and the admin portal is rendered without string
  interpolation of untrusted data.
- **Frontend XSS**: the browser UI escapes dynamic values and passes identifiers
  through a single JavaScript argument encoder instead of interpolating raw
  strings into inline handlers.

Tests: `server/tests/test_http_server_security.py`.

## Agent verification commands and self-improvement

- Verification/test commands supplied by the model (`verify_command`,
  `test_command`) are validated by `validate_verification_command()` in
  `agent/security.py`:
  - shell metacharacters and redirection are rejected;
  - only single invocations of an allowlisted runner (`python -m unittest`,
    `pytest`, `npm test/run`, `node --test`, `go test`, `cargo test`,
    `make test`, ...) are accepted;
  - inline code flags (`python -c`, `node -e`, ...) and paths outside the
    workspace are rejected.
- Allowed commands run with `shell=False` after `shlex.split`, both in the
  delivery gate and in `SelfImprover`.
- `SelfImprover.propose_and_test_patch()` cannot skip the evaluation gate with
  `run_eval=False` when an eval suite or runner exists; eval regressions roll
  the patch back.
- **Hosted app databases**: `WebAppHostManager.db_exec()` accepts a single
  statement starting with an allowlisted keyword, rejects comments, and uses
  SQLite's authorizer to deny `ATTACH`/`DETACH`/`PRAGMA`, non-`main` databases,
  extension loading and file functions. `SELECT`/`WITH` queries are read-only.

Tests: `server/tests/test_agent_security_axis2.py`,
`server/tests/test_observability_self_improve.py`,
`server/tests/test_security_policy.py`.

## Android client

- Remote server URLs must use HTTPS. Bare hostnames are normalised to HTTPS;
  cleartext HTTP is only accepted for `localhost`, `127.0.0.1`, `::1` and the
  emulator alias `10.0.2.2` (`ServerUrlPolicy`). The same rule is enforced at
  the platform level by `network_security_config.xml` and
  `usesCleartextTraffic="false"`.
- URLs containing embedded credentials and non-HTTP(S) schemes are rejected.
- The on-device provider API key is stored encrypted with an Android Keystore
  AES-GCM key; the runtime service reads it from that store instead of
  receiving it through `Intent` extras.
- The local runtime verifies the Ubuntu base archive SHA-256 and rejects archive
  entries with path traversal or symlink targets escaping the rootfs.
- Backups are disabled (`android:allowBackup="false"`).
- The foreground service is not exported and its stop action uses an immutable
  `PendingIntent`.

Tests: `ServerUrlPolicyTest`, `RuntimeArchivePolicyTest`,
`RuntimeDataMigrationTest`, `EthosPreferencePolicyTest` under `app/src/test/`.

## CI and repository quality gates

`.github/workflows/android.yml` runs:

1. Python tests (`unittest discover`), then the evaluation harness with
   regression rejection;
2. Android unit tests and an unsigned debug APK build.

Both jobs declare `timeout-minutes`, concurrency cancellation and read-only
token permissions. Playwright is installed with a bounded version range.
`server/tests/test_repo_quality_gates.py` enforces these invariants and checks
that relative Markdown links in the root docs resolve.
