"""Run the bundled site's server with isolated, disposable preview data."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server_args", nargs=argparse.REMAINDER)
    args = parser.parse_args().server_args
    if args[:1] == ["--"]:
        args = args[1:]
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="ethos-site-") as directory:
        runtime = Path(directory)
        shutil.copytree(root / "server" / "ethos", runtime, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copytree(root / "website" / "ethos" / "web", runtime / "web")
        return subprocess.call([sys.executable, "main.py", "--serve", *args], cwd=runtime)


if __name__ == "__main__":
    raise SystemExit(main())
