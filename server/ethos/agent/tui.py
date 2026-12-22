"""Zero-dependency ANSI Terminal UI (TUI) and system doctor diagnostics."""

import json
from pathlib import Path
import shutil
import sqlite3
import sys
from typing import Any, Dict

from .browser import find_chrome_binary


class TerminalUI:
    """Clean ANSI-styled terminal renderer with automatic non-TTY fallback."""

    def __init__(self, use_color: bool | None = None) -> None:
        self.use_color = sys.stdout.isatty() if use_color is None else use_color

    def _c(self, code: str, text: str) -> str:
        if not self.use_color:
            return text
        return f"\033[{code}m{text}\033[0m"

    def banner(self, provider: str, model: str, profile: str, session_id: str) -> str:
        title = self._c("1;36", "=== وكيل الذكاء الاصطناعي العام (Manus + Hermes Edition) ===")
        meta = self._c("90", f"المزود: {provider} | النموذج: {model} | البروفايل: {profile} | الجلسة: {session_id}")
        return f"{title}\n{meta}"

    def tool_call(self, name: str, args: Dict[str, Any]) -> str:
        preview = json.dumps(args, ensure_ascii=False)[:140]
        return self._c("33", f"⚙ [أداة] {name}({preview})")

    def tool_result(self, name: str, result: str) -> str:
        preview = result[:160] + ("..." if len(result) > 160 else "")
        return self._c("32", f"✓ [نتيجة {name}] {preview}")


def run_doctor(workspace_dir: Path, data_dir: Path) -> Dict[str, Any]:
    """Runs environment and capability diagnostics (similar to `hermes doctor`)."""
    fts5_ok = False
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        conn.close()
        fts5_ok = True
    except sqlite3.OperationalError:
        fts5_ok = False

    playwright_ok = False
    try:
        import playwright.sync_api  # noqa: F401
        playwright_ok = True
    except ImportError:
        playwright_ok = False

    return {
        "python_version": sys.version.split()[0],
        "sqlite_fts5": fts5_ok,
        "chrome_binary": find_chrome_binary(),
        "playwright_installed": playwright_ok,
        "bash_available": shutil.which("bash") is not None,
        "docker_available": shutil.which("docker") is not None,
        "ssh_available": shutil.which("ssh") is not None,
        "pdftoppm_available": shutil.which("pdftoppm") is not None,
        "libreoffice_available": (shutil.which("libreoffice") or shutil.which("soffice")) is not None,
        "export_libs": {
            "reportlab": __import__("importlib").util.find_spec("reportlab") is not None,
            "openpyxl": __import__("importlib").util.find_spec("openpyxl") is not None,
            "python_pptx": __import__("importlib").util.find_spec("pptx") is not None,
        },
        "workspace_writable": workspace_dir.exists() and workspace_dir.is_dir(),
        "data_dir_writable": data_dir.exists() and data_dir.is_dir(),
    }
