"""Persistent Background Process & Interactive PTY Manager for Linux."""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import pty
import select
import signal
import subprocess
import threading
from typing import Deque, Dict, List, Optional

from .backends import build_safe_env, is_blocked_command


@dataclass
class ManagedProcess:
    proc_id: str
    command: str
    pid: int
    started_at: str
    use_pty: bool
    process: subprocess.Popen
    master_fd: Optional[int] = None
    output_lines: Deque[str] = field(default_factory=lambda: deque(maxlen=500))
    status: str = "running"
    returncode: Optional[int] = None


class ProcessManager:
    """Manages long-running background commands and interactive PTY sessions."""

    def __init__(self, workspace_dir: Path, command_builder=None) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self._processes: Dict[str, ManagedProcess] = {}
        self._counter = 0
        self._lock = threading.Lock()
        self._command_builder = command_builder

    def start(self, command: str, use_pty: bool = False) -> Dict[str, object]:
        if is_blocked_command(command):
            return {"error": "Blocked potentially destructive Linux command."}
        with self._lock:
            self._counter += 1
            proc_id = f"proc_{self._counter}"

        clean_env = build_safe_env()
        argv = (self._command_builder(command) if self._command_builder
                else ["bash", "--noprofile", "--norc", "-c", command])
        master_fd: Optional[int] = None

        if use_pty:
            master_fd, slave_fd = pty.openpty()
            proc = subprocess.Popen(
                argv,
                cwd=str(self.workspace_dir),
                env=clean_env,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
                start_new_session=True,
            )
            os.close(slave_fd)
        else:
            proc = subprocess.Popen(
                argv,
                cwd=str(self.workspace_dir),
                env=clean_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )

        mp = ManagedProcess(
            proc_id=proc_id,
            command=command,
            pid=proc.pid,
            started_at=datetime.now(timezone.utc).isoformat(),
            use_pty=use_pty,
            process=proc,
            master_fd=master_fd,
        )
        with self._lock:
            self._processes[proc_id] = mp

        reader = threading.Thread(target=self._read_loop, args=(mp,), daemon=True)
        reader.start()

        return {"proc_id": proc_id, "pid": proc.pid, "status": "running", "pty": use_pty}

    def _read_loop(self, mp: ManagedProcess) -> None:
        try:
            if mp.use_pty and mp.master_fd is not None:
                while True:
                    r, _, _ = select.select([mp.master_fd], [], [], 0.2)
                    if r:
                        try:
                            chunk = os.read(mp.master_fd, 4096).decode("utf-8", errors="replace")
                        except OSError:
                            break
                        if not chunk:
                            break
                        for line in chunk.splitlines():
                            mp.output_lines.append(line)
                    elif mp.process.poll() is not None:
                        break
            elif mp.process.stdout is not None:
                for line in mp.process.stdout:
                    mp.output_lines.append(line.rstrip("\n"))
        finally:
            rc = mp.process.wait()
            mp.returncode = rc
            mp.status = "exited"
            if mp.master_fd is not None:
                try:
                    os.close(mp.master_fd)
                except OSError:
                    pass

    def write_input(self, proc_id: str, text: str) -> Dict[str, object]:
        mp = self._processes.get(proc_id)
        if not mp:
            return {"error": f"Unknown process: {proc_id}"}
        if mp.process.poll() is not None:
            return {"error": f"Process {proc_id} already exited with code {mp.returncode}"}
        payload = text if text.endswith("\n") else text + "\n"
        if mp.use_pty and mp.master_fd is not None:
            os.write(mp.master_fd, payload.encode("utf-8"))
        elif mp.process.stdin is not None:
            mp.process.stdin.write(payload)
            mp.process.stdin.flush()
        return {"status": "sent", "proc_id": proc_id}

    def read_output(self, proc_id: str, tail: int = 50) -> Dict[str, object]:
        mp = self._processes.get(proc_id)
        if not mp:
            return {"error": f"Unknown process: {proc_id}"}
        if mp.process.poll() is not None and mp.status == "running":
            mp.returncode = mp.process.returncode
            mp.status = "exited"
        lines = list(mp.output_lines)[-max(1, tail) :]
        return {
            "proc_id": proc_id,
            "status": mp.status,
            "returncode": mp.returncode,
            "output": "\n".join(lines),
        }

    def list_processes(self) -> List[Dict[str, object]]:
        items = []
        for mp in self._processes.values():
            if mp.process.poll() is not None and mp.status == "running":
                mp.returncode = mp.process.returncode
                mp.status = "exited"
            items.append(
                {
                    "proc_id": mp.proc_id,
                    "pid": mp.pid,
                    "command": mp.command[:80],
                    "status": mp.status,
                    "returncode": mp.returncode,
                    "pty": mp.use_pty,
                }
            )
        return items

    def kill(self, proc_id: str) -> Dict[str, object]:
        mp = self._processes.get(proc_id)
        if not mp:
            return {"error": f"Unknown process: {proc_id}"}
        if mp.process.poll() is None:
            try:
                os.killpg(os.getpgid(mp.pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                mp.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                mp.process.kill()
        mp.status = "terminated"
        mp.returncode = mp.process.returncode
        return {"status": "terminated", "proc_id": proc_id, "returncode": mp.returncode}

    def shutdown_all(self) -> None:
        for proc_id in list(self._processes.keys()):
            mp = self._processes[proc_id]
            if mp.process.poll() is None:
                self.kill(proc_id)
