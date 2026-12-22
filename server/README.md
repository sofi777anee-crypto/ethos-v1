# Bundled Python server

`ethos/` is the Python server source used by the on-device PRoot runtime.
`ethos/main.py` starts the HTTP/API server and `ethos/agent/` contains its
agent, model, tools, storage and integration modules.

The Android build packages this tree together with `website/ethos/web/` as
`app/src/main/assets/ethos-server.zip`. Edit source files here; the ZIP is a
generated Android asset.
