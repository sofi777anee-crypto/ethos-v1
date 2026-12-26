"""Standalone runner for the Playwright probe inside an alternate Python environment (e.g. proot Ubuntu)."""

import json
from pathlib import Path
import sys

from .site_verifier import _run_playwright_probe


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    screenshot_dir = payload.get("screenshot_dir") or None
    result = _run_playwright_probe(
        str(payload.get("base_url") or ""),
        str(payload.get("slug") or "site"),
        screenshot_dir=Path(screenshot_dir) if screenshot_dir else None,
        page_paths=list(payload.get("page_paths") or []),
    )
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
