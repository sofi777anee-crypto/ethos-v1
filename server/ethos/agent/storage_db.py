"""Centralized SQLite WAL storage engine and atomic Backup/Restore manager (00.22.0 v)."""

from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
from typing import Any, Dict, List, Optional
import zipfile


class CentralStorageDB:
    """High-concurrency SQLite WAL store for agent state, audit logs, and atomic backups."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with closing(self._connect()) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS kv_store (
                        namespace TEXT NOT NULL,
                        key TEXT NOT NULL,
                        value_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (namespace, key)
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS audit_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        tenant_id TEXT NOT NULL,
                        action TEXT NOT NULL,
                        detail_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()

    def put(self, namespace: str, key: str, value: Any) -> None:
        now = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(value, ensure_ascii=False)
        with self._lock:
            with closing(self._connect()) as conn:
                conn.execute(
                    """
                    INSERT INTO kv_store (namespace, key, value_json, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(namespace, key) DO UPDATE SET
                        value_json = excluded.value_json,
                        updated_at = excluded.updated_at
                    """,
                    (namespace.strip(), key.strip(), payload, now),
                )
                conn.commit()

    def get(self, namespace: str, key: str, default: Any = None) -> Any:
        with self._lock:
            with closing(self._connect()) as conn:
                row = conn.execute(
                    "SELECT value_json FROM kv_store WHERE namespace = ? AND key = ?",
                    (namespace.strip(), key.strip()),
                ).fetchone()
                if not row:
                    return default
                return json.loads(row["value_json"])

    def delete(self, namespace: str, key: str) -> bool:
        with self._lock:
            with closing(self._connect()) as conn:
                cur = conn.execute(
                    "DELETE FROM kv_store WHERE namespace = ? AND key = ?",
                    (namespace.strip(), key.strip()),
                )
                conn.commit()
                return cur.rowcount > 0

    def list_namespace(self, namespace: str) -> Dict[str, Any]:
        with self._lock:
            with closing(self._connect()) as conn:
                rows = conn.execute(
                    "SELECT key, value_json FROM kv_store WHERE namespace = ? ORDER BY key ASC",
                    (namespace.strip(),),
                ).fetchall()
                return {r["key"]: json.loads(r["value_json"]) for r in rows}

    def log_audit(self, tenant_id: str, action: str, detail: Optional[Dict[str, Any]] = None) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with closing(self._connect()) as conn:
                conn.execute(
                    "INSERT INTO audit_log (tenant_id, action, detail_json, created_at) VALUES (?, ?, ?, ?)",
                    (tenant_id or "default", action, json.dumps(detail or {}, ensure_ascii=False), now),
                )
                conn.commit()

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            with closing(self._connect()) as conn:
                jm = conn.execute("PRAGMA journal_mode;").fetchone()[0]
                kv_count = conn.execute("SELECT COUNT(*) FROM kv_store").fetchone()[0]
                audit_count = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
            size_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
            return {
                "journal_mode": str(jm),
                "db_size_bytes": size_bytes,
                "kv_records": int(kv_count),
                "audit_records": int(audit_count),
            }

    def create_backup(self, data_dir: Path, dest_zip: Path) -> Dict[str, Any]:
        """Creates an atomic SQLite snapshot + JSON/DB data backup archive."""
        data_dir = data_dir.resolve()
        dest_zip = dest_zip.resolve()
        dest_zip.parent.mkdir(parents=True, exist_ok=True)
        archive_fd, archive_tmp_name = tempfile.mkstemp(
            prefix=f".{dest_zip.name}.", suffix=".tmp", dir=dest_zip.parent
        )
        os.close(archive_fd)
        archive_tmp = Path(archive_tmp_name)
        files_added = 0
        try:
            with tempfile.TemporaryDirectory(prefix=".backup-snapshots-", dir=dest_zip.parent) as stage_name:
                stage_dir = Path(stage_name)

                # Preserve the central database's historical db/<filename> entry.
                central_snapshot = stage_dir / "central.sqlite"
                with self._lock:
                    with closing(self._connect()) as src_conn:
                        with closing(sqlite3.connect(str(central_snapshot))) as dst_conn:
                            src_conn.backup(dst_conn)

                included_data: List[tuple[Path, Path]] = []
                if data_dir.exists():
                    for p in sorted(data_dir.rglob("*")):
                        if p.is_symlink() or not p.is_file() or p.resolve() == dest_zip or p.resolve() == self.db_path:
                            continue
                        relative_path = p.relative_to(data_dir)
                        if any(part.startswith(".") or part == "backups" for part in relative_path.parts):
                            continue
                        if p.suffix not in {".json", ".db", ".sqlite", ".md", ".txt"}:
                            continue
                        if p.suffix in {".db", ".sqlite"}:
                            # The online backup API captures committed WAL data
                            # in a consistent snapshot without copying sidecars.
                            snapshot_path = stage_dir / f"data-{len(included_data)}.sqlite"
                            source_uri = p.resolve().as_uri() + "?mode=ro"
                            with closing(sqlite3.connect(source_uri, uri=True, timeout=30.0)) as src_conn:
                                with closing(sqlite3.connect(str(snapshot_path))) as dst_conn:
                                    src_conn.backup(dst_conn)
                            included_data.append((snapshot_path, relative_path))
                        else:
                            included_data.append((p, relative_path))

                with zipfile.ZipFile(archive_tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.write(central_snapshot, arcname=f"db/{self.db_path.name}")
                    files_added += 1
                    for source_path, relative_path in included_data:
                        zf.write(source_path, arcname=f"data/{relative_path.as_posix()}")
                        files_added += 1

            os.replace(archive_tmp, dest_zip)
        finally:
            if archive_tmp.exists():
                archive_tmp.unlink()
        return {
            "ok": True,
            "backup_file": str(dest_zip),
            "size_bytes": dest_zip.stat().st_size if dest_zip.exists() else 0,
            "files_count": files_added,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    def restore_backup(self, src_zip: Path, target_data_dir: Path) -> Dict[str, Any]:
        """Safely restores a backup archive into target_data_dir with Zip-Slip protection."""
        src_zip = src_zip.resolve()
        target_data_dir = target_data_dir.resolve()
        if not src_zip.is_file():
            raise FileNotFoundError(f"Backup archive not found: {src_zip}")
        target_data_dir.mkdir(parents=True, exist_ok=True)
        restored = 0
        with self._lock:
            with zipfile.ZipFile(src_zip, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    norm_name = info.filename.replace("\\", "/")
                    rel = Path(norm_name)
                    if rel.is_absolute() or ".." in rel.parts:
                        raise ValueError(f"Unsafe archive entry blocked: {info.filename}")
                    if info.filename == f"db/{self.db_path.name}":
                        dest_path = self.db_path
                    elif info.filename.startswith("data/"):
                        sub = Path(info.filename[len("data/"):])
                        dest_path = (target_data_dir / sub).resolve()
                        if dest_path != target_data_dir and target_data_dir not in dest_path.parents:
                            raise ValueError(f"Path traversal blocked: {info.filename}")
                    else:
                        continue
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src_f, open(dest_path, "wb") as dst_f:
                        dst_f.write(src_f.read())
                    restored += 1
        return {"ok": True, "restored_files": restored}
