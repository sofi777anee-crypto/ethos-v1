"""Short-lived public previews of a single workspace site using Cloudflare tunnels."""

from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import uuid


class _PreviewHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/__ethos_preview_check/" + self.server.preview_token:
            body = self.server.preview_token.encode("ascii")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def translate_path(self, path):
        target = Path(super().translate_path(path)).resolve()
        root = Path(self.directory).resolve()
        if not target.is_relative_to(root) or any(p.startswith(".") for p in target.relative_to(root).parts):
            return str(root / ".preview-not-found")
        return str(target)

    def log_message(self, *_args):
        pass


class PublicPreviewManager:
    def __init__(self, workspace_dir: Path, data_dir: Path) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.log_dir = data_dir / "public_previews"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._previews = {}
        self._lock = threading.RLock()

    def start(self, source_dir: str, duration_minutes: int = 60) -> dict:
        source = (self.workspace_dir / source_dir).resolve()
        if not source.is_relative_to(self.workspace_dir) or not source.is_dir():
            raise ValueError("source_dir must be a directory inside the workspace.")
        if source == self.workspace_dir:
            raise ValueError("Publish a dedicated site subdirectory, not the whole workspace.")
        index = source / "index.html"
        if not index.is_file() or not index.resolve().is_relative_to(source):
            raise ValueError("The site directory must contain index.html.")
        binary = shutil.which("cloudflared")
        if not binary:
            raise RuntimeError("cloudflared is not installed. Install it to enable public previews.")
        duration = max(1, min(int(duration_minutes), 1440))
        with self._lock:
            for record in self._previews.values():
                if record["source_dir"] == source_dir and record["process"].poll() is None:
                    return self._info(record)
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_PreviewHandler, directory=str(source)))
        server.preview_token = uuid.uuid4().hex
        threading.Thread(target=server.serve_forever, daemon=True).start()
        preview_id = uuid.uuid4().hex[:12]
        log_path = self.log_dir / f"{preview_id}.log"
        log = log_path.open("wb")
        try:
            process = subprocess.Popen(
                [binary, "tunnel", "--url", f"http://127.0.0.1:{server.server_port}",
                 "--no-autoupdate", "--protocol", "http2"],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except Exception:
            log.close()
            server.shutdown()
            server.server_close()
            raise
        log.close()
        record = dict(preview_id=preview_id, source_dir=source_dir, server=server,
                      process=process, public_url="", verified=False,
                      expires_at=time.time() + duration * 60, log_path=log_path)
        with self._lock:
            self._previews[preview_id] = record
        timer = threading.Timer(duration * 60, self.stop, args=(preview_id,))
        timer.daemon = True
        record["timer"] = timer
        timer.start()
        try:
            # A new quick-tunnel hostname can take over a minute to reach the
            # device's DNS resolver even after the tunnel is registered.
            deadline = time.monotonic() + 125
            last_error = "Tunnel did not return a public URL."
            while time.monotonic() < deadline and process.poll() is None:
                if not record["public_url"]:
                    text = log_path.read_text(errors="replace")
                    match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", text)
                    if match:
                        record["public_url"] = match.group(0)
                if record["public_url"]:
                    try:
                        req = urllib.request.Request(record["public_url"] + "/__ethos_preview_check/" + server.preview_token, headers={"User-Agent": "Ethos-Preview-Check/1.0", "Cache-Control": "no-cache"})
                        with urllib.request.urlopen(req, timeout=5) as response:
                            actual = response.read(8192).decode("utf-8", errors="replace")
                            if response.status == 200 and actual == server.preview_token:
                                record["verified"] = True
                                return self._info(record)
                            last_error = "Public URL did not reach this site's verification endpoint."
                    except Exception as exc:
                        last_error = f"Public verification failed: {exc}"
                time.sleep(1)
            raise RuntimeError(last_error)
        except Exception:
            self.stop(preview_id)
            raise

    def _info(self, record: dict) -> dict:
        return {"preview_id": record["preview_id"], "source_dir": record["source_dir"],
                "public_url": record["public_url"], "verified": record["verified"],
                "expires_at": datetime.fromtimestamp(record["expires_at"], timezone.utc).isoformat(),
                "running": record["process"].poll() is None}

    def list(self) -> list:
        with self._lock:
            return [self._info(r) for r in self._previews.values() if r["process"].poll() is None]

    def stop(self, preview_id: str) -> dict:
        with self._lock:
            record = self._previews.pop(preview_id, None)
        if not record:
            return {"stopped": False, "preview_id": preview_id}
        record["timer"].cancel()
        process = record["process"]
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        record["server"].shutdown()
        record["server"].server_close()
        return {"stopped": True, "preview_id": preview_id}

    def shutdown(self) -> None:
        for preview_id in list(self._previews):
            self.stop(preview_id)
