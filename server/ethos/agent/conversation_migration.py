"""One-time, non-destructive snapshots of pre-isolation conversation files."""

from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".migration-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _copy_workspace(source: Path, staging: Path) -> None:
    """Copy bytes, keeping internal links local and recording external links."""
    source = source.resolve()
    shutil.copytree(source, staging, symlinks=True)
    external = []
    for root, dirs, files in os.walk(staging, followlinks=False):
        for name in dirs + files:
            link = Path(root) / name
            if not link.is_symlink():
                continue
            original = source / link.relative_to(staging)
            try:
                destination = original.resolve()
            except (OSError, RuntimeError):
                destination = None
            target = os.readlink(link)
            link.unlink()
            if destination is not None and destination.is_relative_to(source):
                local = staging / destination.relative_to(source)
                link.symlink_to(os.path.relpath(local, link.parent))
            else:
                external.append({"path": str(original.relative_to(source)), "target": target})
    if external:
        # Outside targets stay in the original workspace, never as live shared links.
        _write_json(staging.parent / "legacy-external-links.json", external)


def _copy_assets(source_data: Path, data: Path, session_id: str) -> None:
    """Copy conversation-relevant legacy state without importing account caches."""
    for dirname in ("memories", "skills"):
        source_dir = source_data / dirname
        destination_dir = data / dirname
        if source_dir.is_dir() and not destination_dir.exists():
            shutil.copytree(source_dir, destination_dir, symlinks=True)
    for filename, route in (("hosted_apps.json", "apps"), ("games.json", "games")):
        source = source_data / filename
        if not source.is_file():
            continue
        entries = json.loads(source.read_text(encoding="utf-8"))
        dest = data / filename
        current = json.loads(dest.read_text(encoding="utf-8")) if dest.exists() else []
        existing = {entry["slug"] for entry in current}
        for entry in entries:
            slug = entry["slug"]
            if slug in existing:
                continue
            entry = dict(entry)
            entry["entry_url"] = f"/{route}/{session_id}/{slug}/"
            if route == "apps":
                old_db = Path(entry["db_path"]).resolve()
                if not old_db.is_relative_to(source_data.resolve()):
                    raise ValueError("Legacy app database is outside account data")
                new_db = data / "app_dbs" / old_db.name
                new_db.parent.mkdir(parents=True, exist_ok=True)
                if not new_db.exists() and old_db.is_file():
                    fd, temporary = tempfile.mkstemp(dir=new_db.parent, prefix=".migration-db-")
                    os.close(fd)
                    try:
                        with closing(sqlite3.connect(old_db.as_uri() + "?mode=ro", uri=True)) as src:
                            with closing(sqlite3.connect(temporary)) as dst:
                                src.backup(dst)
                        os.replace(temporary, new_db)
                    finally:
                        if os.path.exists(temporary):
                            os.unlink(temporary)
                entry["db_path"] = str(new_db.resolve())
            current.append(entry)
        _write_json(dest, current)
    scores = source_data / "game_scores.json"
    if scores.exists():
        dest = data / scores.name
        old = json.loads(scores.read_text(encoding="utf-8"))
        current = json.loads(dest.read_text(encoding="utf-8")) if dest.exists() else {}
        _write_json(dest, {**old, **current})


def migrate_workspace(source: Path, source_data: Path, root: Path, session_id: str) -> Path:
    """Commit a snapshot only after successful copying; originals are never removed."""
    workspace = root / "workspace"
    if workspace.exists():
        return workspace
    with tempfile.TemporaryDirectory(prefix=".migration-", dir=root) as temporary:
        staging = Path(temporary) / "workspace"
        _copy_workspace(source, staging)
        _copy_assets(source_data, root / "data", session_id)
        external = Path(temporary) / "legacy-external-links.json"
        if external.exists():
            os.replace(external, root / external.name)
        os.replace(staging, workspace)
    return workspace
