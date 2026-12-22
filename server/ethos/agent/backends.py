"""Pluggable Linux Execution Backends: Local, Docker container, Docker Sandbox, and Remote SSH."""

from abc import ABC, abstractmethod
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
from .cancellation import run_cancellable
from typing import Any, Callable, Dict, List, Optional


_BLOCKED_BASH_PATTERNS = [
    r"\brm\s+-rf\s+/\s*$",
    r"\brm\s+-rf\s+/\*",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r":\(\)\s*\{\s*:\|:\s*&\s*\};:",
    r"\bshutdown\b",
    r"\breboot\b",
]

_SAFE_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TERM",
    "TMPDIR",
    "TZ",
    "USER",
    "LOGNAME",
)


def build_safe_env(extra_env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Builds a minimal sanitized environment excluding API keys, tokens, and secrets."""
    env = {k: os.environ[k] for k in _SAFE_ENV_ALLOWLIST if k in os.environ}
    if "PATH" not in env:
        env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
    if extra_env:
        for k, v in extra_env.items():
            if k not in ("BASH_ENV", "ENV"):
                env[k] = v
    return env


def is_blocked_command(command: str) -> bool:
    return any(re.search(pattern, command) for pattern in _BLOCKED_BASH_PATTERNS)


class ExecutionBackend(ABC):
    """Abstract execution backend for Linux shell commands."""

    name: str = "base"

    @abstractmethod
    def execute(self, command: str, timeout: int = 30) -> Dict[str, object]:
        pass


class LocalLinuxBackend(ExecutionBackend):
    name = "local"

    def __init__(
        self,
        workspace_dir: Path,
        *,
        resource_limited: bool = False,
        max_file_bytes: int = 1024 * 1024 * 1024,
    ) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.resource_limited = resource_limited
        self.max_file_bytes = max(1024, int(max_file_bytes))
        self._taskset = shutil.which("taskset") if resource_limited else None
        allowed_cpus = sorted(os.sched_getaffinity(0)) if resource_limited and hasattr(os, "sched_getaffinity") else []
        self._cpus = allowed_cpus[:2]

    def build_argv(self, command: str) -> list[str]:
        argv = ["bash", "--noprofile", "--norc", "-c", command]
        if self.resource_limited:
            if not self._taskset or not self._cpus:
                raise RuntimeError("Per-conversation CPU affinity limits are unavailable on this host.")
            file_size_blocks = self.max_file_bytes // 1024
            limit_script = (
                f"ulimit -f {file_size_blocks} || exit $?; "
                "exec bash --noprofile --norc -c \"$1\""
            )
            argv = [
                self._taskset, "-c", ",".join(str(cpu) for cpu in self._cpus),
                "bash", "--noprofile", "--norc", "-c", limit_script,
                "conversation-limits", command,
            ]
        return argv

    def environment_info(self) -> Dict[str, Any]:
        return {
            "runtime": "host-local",
            "isolated_rootfs": False,
            "cpu_affinity": list(self._cpus) if self.resource_limited else None,
            "cpu_seconds_per_process": None,
            "max_file_bytes_per_process": self.max_file_bytes if self.resource_limited else None,
            "memory_limit_bytes": None,
            "workspace_quota_bytes": None,
        }

    def execute(self, command: str, timeout: Optional[int] = None) -> Dict[str, object]:
        if is_blocked_command(command):
            return {"error": "Blocked potentially destructive Linux command."}
        argv = self.build_argv(command)
        proc = run_cancellable(
            argv,
            cwd=str(self.workspace_dir),
            env=build_safe_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "backend": self.name,
            "returncode": proc.returncode,
            "stdout": proc.stdout[:10000],
            "stderr": proc.stderr[:4000],
        }


class ProotConversationBackend(LocalLinuxBackend):
    """Persistent, per-conversation Ubuntu rootfs using Android's PRoot-Distro."""

    name = "proot-ubuntu"
    _environment_locks: Dict[str, threading.Lock] = {}
    _environment_locks_guard = threading.Lock()
    _apt_index_marker = Path("/var/lib/ethos/apt-index-v1")
    _binary_for_package = {
        "python3": "/usr/bin/python3",
        "python3-pip": "/usr/bin/pip3",
        "python3-venv": "/usr/bin/pyvenv",
        "nodejs": "/usr/bin/node",
        "npm": "/usr/bin/npm",
        "git": "/usr/bin/git",
        "curl": "/usr/bin/curl",
        "wget": "/usr/bin/wget",
    }

    def __init__(self, workspace_dir: Path, tenant_id: str, conversation_id: str) -> None:
        super().__init__(
            workspace_dir,
            resource_limited=True,
            max_file_bytes=1024 * 1024 * 1024,
        )
        distro_cli = shutil.which("proot-distro")
        proot = shutil.which("proot")
        if not distro_cli or not proot:
            raise RuntimeError("Per-conversation Ubuntu needs proot and proot-distro on the Android host.")
        self.distro_cli = distro_cli
        self.proot = proot
        digest = hashlib.sha256(f"{tenant_id}/{conversation_id}".encode()).hexdigest()[:20]
        self.environment_name = f"ethos-{digest}"
        self.proot_data_dir = Path(distro_cli).resolve().parents[1] / "var/lib/proot-distro"
        self.rootfs_dir = self.proot_data_dir / "containers" / self.environment_name / "rootfs"
        self.on_environment_status: Optional[Callable[[str], None]] = None
        with self._environment_locks_guard:
            self._environment_lock = self._environment_locks.setdefault(self.environment_name, threading.Lock())

    def _run_distro(self, args: List[str], timeout: int = 180) -> subprocess.CompletedProcess:
        return run_cancellable(
            [self.distro_cli, *args],
            cwd=str(self.workspace_dir),
            env=build_safe_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def _login_argv(self, command: List[str]) -> List[str]:
        return [
            self.distro_cli, "login", "--minimal",
            "--bind", f"{self.workspace_dir}:/workspace",
            "--work-dir", "/workspace",
            self.environment_name, "--", *command,
        ]

    def _ensure_environment(self) -> None:
        with self._environment_lock:
            if not self.rootfs_dir.is_dir():
                if self.on_environment_status:
                    self.on_environment_status("Creating this conversation's Ubuntu environment…")
                installed = self._run_distro(["install", "--name", self.environment_name, "ubuntu:24.04"])
                if installed.returncode != 0:
                    raise RuntimeError((installed.stderr or installed.stdout or "Ubuntu installation failed")[-3000:])

    def _ensure_command_packages(self, command: str) -> None:
        requested = []
        has = lambda pattern: re.search(pattern, command) is not None
        if has(r"(?<![\w./-])(?:python3|python|pip3|pip)(?![\w.-])"):
            requested.append("python3")
        if has(r"(?<![\w./-])(?:pip3|pip)(?![\w.-])"):
            requested.append("python3-pip")
        if has(r"(?:-m\s+venv|\bvenv\b)"):
            requested.append("python3-venv")
        if has(r"(?<![\w./-])(?:node|nodejs|npm|npx)(?![\w.-])"):
            requested.append("nodejs")
        if has(r"(?<![\w./-])(?:npm|npx)(?![\w.-])"):
            requested.append("npm")
        for package, binary in (("git", "git"), ("curl", "curl"), ("wget", "wget")):
            if has(rf"(?<![\w./-]){package}(?![\w.-])"):
                requested.append(package)
        requested = [
            package for package in dict.fromkeys(requested)
            if not (self.rootfs_dir / self._binary_for_package[package].lstrip("/")).is_file()
        ]
        if not requested:
            return
        with self._environment_lock:
            if self.on_environment_status:
                self.on_environment_status(
                    "Installing only the tools this command needs: " + ", ".join(requested) + ". First install may take several minutes…"
                )
            index_marker = self.rootfs_dir / self._apt_index_marker.relative_to("/")
            setup = "export DEBIAN_FRONTEND=noninteractive; mkdir -p /var/lib/ethos; "
            if not index_marker.is_file():
                setup += (
                    "apt-get -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 "
                    "-o Acquire::Retries=2 update && touch /var/lib/ethos/apt-index-v1 && "
                )
            setup += (
                "apt-get -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 "
                "-o Acquire::Retries=2 install -y --no-install-recommends "
                + " ".join(requested)
            )
            provisioned = self._run_distro(
                ["login", "--minimal", self.environment_name, "--", "/bin/bash", "--noprofile", "--norc", "-c", setup],
                timeout=600,
            )
            if provisioned.returncode != 0:
                raise RuntimeError((provisioned.stderr or provisioned.stdout or "Ubuntu tool installation failed")[-4000:])
            if self.on_environment_status:
                self.on_environment_status("Required tools are ready; continuing the command…")

    def build_argv(self, command: str) -> List[str]:
        self._ensure_environment()
        self._ensure_command_packages(command)
        guest = self._login_argv(["/bin/bash", "--noprofile", "--norc", "-c", command])
        if not self._taskset or not self._cpus:
            raise RuntimeError("Per-conversation CPU affinity limits are unavailable on this host.")
        file_size_blocks = self.max_file_bytes // 1024
        limit_script = f"ulimit -f {file_size_blocks} || exit $?; exec \"$@\""
        return [
            self._taskset, "-c", ",".join(str(cpu) for cpu in self._cpus),
            "bash", "--noprofile", "--norc", "-c", limit_script,
            "ethos-conversation-limits", *guest,
        ]

    def execute(self, command: str, timeout: Optional[int] = None) -> Dict[str, object]:
        if is_blocked_command(command):
            return {"error": "Blocked potentially destructive Linux command."}
        try:
            proc = run_cancellable(
                self.build_argv(command),
                cwd=str(self.workspace_dir),
                env=build_safe_env(),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except Exception as exc:
            return {"backend": self.name, "error": str(exc)}
        return {
            "backend": self.name,
            "returncode": proc.returncode,
            "stdout": proc.stdout[:10000],
            "stderr": proc.stderr[:4000],
        }

    def remove_environment(self) -> None:
        if self.rootfs_dir.is_dir():
            self._run_distro(["remove", self.environment_name])

    def environment_info(self) -> Dict[str, Any]:
        return {
            "runtime": "proot-ubuntu-24.04",
            "isolated_rootfs": True,
            "security_boundary": "PRoot filesystem virtualization; not a kernel container or hostile-code security boundary",
            "host_proc_visible": True,
            "rootfs_persistent": True,
            "rootfs_ready": self.rootfs_dir.is_dir(),
            "rootfs_path": str(self.rootfs_dir),
            "workspace_path": str(self.workspace_dir),
            "host_bindings": ["/dev", "/proc", "/sys", str(self.workspace_dir)],
            "network_isolation": False,
            "cpu_affinity": list(self._cpus),
            "cpu_affinity_reserved": False,
            "cpu_seconds_per_process": None,
            "max_file_bytes_per_process": self.max_file_bytes,
            "memory_limit_bytes": None,
            "workspace_quota_bytes": None,
            "toolchain": {
                "python3": (self.rootfs_dir / "usr/bin/python3").is_file(),
                "node": (self.rootfs_dir / "usr/bin/node").is_file(),
                "git": (self.rootfs_dir / "usr/bin/git").is_file(),
                "curl": (self.rootfs_dir / "usr/bin/curl").is_file(),
                "wget": (self.rootfs_dir / "usr/bin/wget").is_file(),
            },
        }


class DockerBackend(ExecutionBackend):
    name = "docker"

    def __init__(self, container_name: str, workdir: str = "/workspace") -> None:
        self.container_name = container_name.strip()
        self.workdir = workdir

    def build_argv(self, command: str) -> list[str]:
        return [
            "docker",
            "exec",
            "-w",
            self.workdir,
            self.container_name,
            "bash",
            "--noprofile",
            "--norc",
            "-c",
            command,
        ]

    def execute(self, command: str, timeout: int = 30) -> Dict[str, object]:
        if is_blocked_command(command):
            return {"error": "Blocked potentially destructive Linux command."}
        proc = subprocess.run(
            self.build_argv(command),
            env=build_safe_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "backend": f"docker:{self.container_name}",
            "returncode": proc.returncode,
            "stdout": proc.stdout[:10000],
            "stderr": proc.stderr[:4000],
        }


class DockerSandboxBackend(ExecutionBackend):
    """Ephemeral, network-isolated, resource-capped Docker sandbox per command."""

    name = "docker-sandbox"

    def __init__(
        self,
        workspace_dir: Path,
        image: str = "python:3.11-slim-bookworm",
        network: str = "",
        memory_limit: str = "512m",
        cpus: str = "1.0",
        pids_limit: int = 128,
    ) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.image = image.strip() or "python:3.11-slim-bookworm"
        net = (network or os.getenv("AGENT_DOCKER_NETWORK", "none")).strip().lower()
        self.network = net if net in ("none", "bridge", "host") else "none"
        self.memory_limit = memory_limit
        self.cpus = cpus
        self.pids_limit = pids_limit

    def build_argv(self, command: str) -> list[str]:
        return [
            "docker",
            "run",
            "--rm",
            f"--network={self.network}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--memory={self.memory_limit}",
            f"--cpus={self.cpus}",
            f"--pids-limit={self.pids_limit}",
            "-v",
            f"{self.workspace_dir}:/workspace:rw",
            "-w",
            "/workspace",
            self.image,
            "bash",
            "--noprofile",
            "--norc",
            "-c",
            command,
        ]

    def execute(self, command: str, timeout: int = 30) -> Dict[str, object]:
        if is_blocked_command(command):
            return {"error": "Blocked potentially destructive Linux command."}
        proc = subprocess.run(
            self.build_argv(command),
            env=build_safe_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "backend": f"docker-sandbox:{self.image}",
            "returncode": proc.returncode,
            "stdout": proc.stdout[:10000],
            "stderr": proc.stderr[:4000],
        }


class SSHBackend(ExecutionBackend):
    name = "ssh"

    def __init__(self, target: str, port: int = 22) -> None:
        self.target = target.strip()
        self.port = port

    def build_argv(self, command: str) -> list[str]:
        return [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=10",
            "-p",
            str(self.port),
            self.target,
            command,
        ]

    def execute(self, command: str, timeout: int = 30) -> Dict[str, object]:
        if is_blocked_command(command):
            return {"error": "Blocked potentially destructive Linux command."}
        proc = subprocess.run(
            self.build_argv(command),
            env=build_safe_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "backend": f"ssh:{self.target}",
            "returncode": proc.returncode,
            "stdout": proc.stdout[:10000],
            "stderr": proc.stderr[:4000],
        }


def create_execution_backend(
    backend_type: str,
    workspace_dir: Path,
    target: str = "",
    require_sandbox: bool = False,
) -> ExecutionBackend:
    kind = backend_type.lower().strip()
    if require_sandbox and kind == "local":
        raise ValueError(
            "Local execution backend is disabled when require_sandbox=True. Use 'docker-sandbox' or 'docker'."
        )
    if kind == "docker-sandbox":
        return DockerSandboxBackend(workspace_dir=workspace_dir, image=target or os.getenv("AGENT_DOCKER_IMAGE", "python:3.11-slim-bookworm"))
    if kind == "docker":
        if not target:
            raise ValueError("Docker container name is required for DockerBackend.")
        return DockerBackend(container_name=target)
    if kind == "ssh":
        if not target:
            raise ValueError("SSH target (user@host) is required for SSHBackend.")
        return SSHBackend(target=target)
    return LocalLinuxBackend(workspace_dir=workspace_dir)


def is_docker_available(timeout: float = 2.0) -> bool:
    """Returns True if docker CLI is installed and the Docker daemon responds."""
    if not shutil.which("docker"):
        return False
    try:
        proc = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode == 0
    except Exception:
        return False


def resolve_execution_backend(
    backend_type: str,
    workspace_dir: Path,
    target: str = "",
    require_sandbox: bool = False,
    auto_docker: bool = False,
) -> ExecutionBackend:
    """Resolves execution backend, automatically selecting DockerSandboxBackend when available."""
    kind = (backend_type or "").lower().strip()
    if kind in ("", "auto") and auto_docker:
        if is_docker_available():
            return DockerSandboxBackend(
                workspace_dir=workspace_dir,
                image=target or os.getenv("AGENT_DOCKER_IMAGE", "python:3.11-slim-bookworm"),
            )
        if require_sandbox:
            raise ValueError(
                "Docker daemon is required when require_sandbox=True, but Docker is not available."
            )
        return LocalLinuxBackend(workspace_dir=workspace_dir)
    if kind in ("", "auto"):
        kind = "local"
    return create_execution_backend(
        backend_type=kind,
        workspace_dir=workspace_dir,
        target=target,
        require_sandbox=require_sandbox,
    )


import platform
import secrets
import shutil


class SystemDeviceManager:
    """Real host telemetry, Docker/SSH pairing, and ADB device inspection."""

    @staticmethod
    def get_host_telemetry(backend: Optional[ExecutionBackend] = None) -> Dict[str, Any]:
        disk = shutil.disk_usage(Path.cwd())
        mem_total_mb = 0
        mem_avail_mb = 0
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            try:
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("MemTotal:"):
                        mem_total_mb = int(line.split()[1]) // 1024
                    elif line.startswith("MemAvailable:"):
                        mem_avail_mb = int(line.split()[1]) // 1024
            except Exception:
                pass
        return {
            "os": f"{platform.system()} {platform.release()}",
            "arch": platform.machine(),
            "cpu_cores": os.cpu_count() or 1,
            "mem_total_mb": mem_total_mb,
            "mem_avail_mb": mem_avail_mb,
            "disk_free_gb": round(disk.free / (1024 ** 3), 2),
            "disk_total_gb": round(disk.total / (1024 ** 3), 2),
            "docker_available": is_docker_available(timeout=1.0),
            "active_backend": type(backend).__name__ if backend else "LocalLinuxBackend",
        }

    @staticmethod
    def issue_pairing_token() -> str:
        return "ethos_pair_" + secrets.token_urlsafe(16)

    @staticmethod
    def inspect_adb_devices() -> Dict[str, Any]:
        adb_bin = shutil.which("adb")
        if not adb_bin:
            return {
                "adb_installed": False,
                "devices": [],
                "message": "ADB binary not installed on host (install android-tools-adb to connect a physical or emulated Android device).",
            }
        try:
            proc = subprocess.run([adb_bin, "devices", "-l"], capture_output=True, text=True, timeout=4)
            devices = []
            for line in proc.stdout.splitlines()[1:]:
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                devices.append({"serial": parts[0], "state": parts[1] if len(parts) > 1 else "unknown", "raw": line})
            return {"adb_installed": True, "devices": devices, "message": f"Found {len(devices)} device(s)."}
        except Exception as exc:
            return {"adb_installed": True, "devices": [], "message": str(exc)}

    @staticmethod
    def run_adb_shell(serial: str, command: str) -> Dict[str, Any]:
        if is_blocked_command(command):
            return {"ok": False, "error": "Blocked command for security."}
        adb_bin = shutil.which("adb")
        if not adb_bin:
            return {"ok": False, "error": "ADB is not installed on this host."}
        if not serial:
            return {"ok": False, "error": "Device serial is required."}
        try:
            proc = subprocess.run([adb_bin, "-s", serial, "shell", command], capture_output=True, text=True, timeout=10)
            return {"ok": proc.returncode == 0, "stdout": proc.stdout, "stderr": proc.stderr}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
