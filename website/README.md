# Bundled Ethos web UI

`ethos/web/index.html` and `ethos/web/vendor/` are the browser UI served by the
Python runtime in `server/`. The Android build combines this tree with
`server/ethos/` into the runtime ZIP asset.

Run a temporary local preview from the repository root:

```bash
python3 scripts/run_site.py -- --provider mock --backend local --host 127.0.0.1 --port 18181
```
