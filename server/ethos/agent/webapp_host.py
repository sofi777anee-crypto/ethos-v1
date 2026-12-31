"""Web App Hosting & Per-App Local SQLite DB Manager (Phase 5)."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import html as _html
import json
import threading
import mimetypes
from pathlib import Path
import re
import shutil
from contextlib import closing
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
import uuid


@dataclass
class HostedApp:
    app_id: str
    slug: str
    title: str
    entry_url: str
    root_dir: str
    db_path: str
    published: bool = True
    created_at: str = ""
    updated_at: str = ""


class WebAppHostManager:
    """Hosts static/SPA web apps under workspace/hosted_apps/<slug> with isolated SQLite DBs."""

    def __init__(self, workspace_dir: Path, data_dir: Path, route_prefix: str = "/apps/") -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.data_dir = data_dir.resolve()
        self.route_prefix = route_prefix if route_prefix.endswith("/") else route_prefix + "/"
        self.apps_root = (self.workspace_dir / "hosted_apps").resolve()
        self.dbs_root = (self.data_dir / "app_dbs").resolve()
        self.registry_file = (self.data_dir / "hosted_apps.json").resolve()
        self.apps_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.dbs_root.mkdir(parents=True, exist_ok=True)
        self.registry_file.parent.mkdir(parents=True, exist_ok=True)
        if not self.registry_file.exists():
            self.registry_file.write_text("[]", encoding="utf-8")

    @staticmethod
    def _sanitize_slug(slug: str) -> str:
        clean = re.sub(r"[^a-z0-9_-]", "-", (slug or "").strip().lower()).strip("-_")
        if not clean or len(clean) > 64:
            raise ValueError("Invalid app slug. Use 1-64 lowercase alphanumeric, '-' or '_' characters.")
        return clean

    @staticmethod
    def _sanitize_ident(name: str) -> str:
        raw = (name or "").strip()
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}", raw):
            raise ValueError(f"Invalid SQL identifier: {name}")
        return raw

    def _load(self) -> List[HostedApp]:
        raw = json.loads(self.registry_file.read_text(encoding="utf-8"))
        return [HostedApp(**item) for item in raw]

    def _save(self, apps: List[HostedApp]) -> None:
        self.registry_file.write_text(
            json.dumps([asdict(a) for a in apps], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _connect_sqlite(self, db_path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect_sqlite(db_path)) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_kv (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_analytics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    referrer TEXT NOT NULL DEFAULT '',
                    user_agent TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL DEFAULT '',
                    email TEXT NOT NULL DEFAULT '',
                    phone TEXT NOT NULL DEFAULT '',
                    message TEXT NOT NULL DEFAULT '',
                    extra_json TEXT NOT NULL DEFAULT '{}',
                    source_path TEXT NOT NULL DEFAULT '/',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def publish_app(
        self,
        slug: str,
        title: str = "",
        files: Optional[Dict[str, str]] = None,
        source_dir: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            app_dir = (self.apps_root / clean_slug).resolve()
            if not app_dir.is_relative_to(self.apps_root):
                raise PermissionError("Invalid app directory.")
            app_dir.mkdir(parents=True, exist_ok=True)

            if source_dir and source_dir.strip():
                src_path = (self.workspace_dir / source_dir.strip()).resolve()
                if not src_path.is_relative_to(self.workspace_dir) or not src_path.is_dir():
                    raise ValueError("source_dir must be an existing directory inside workspace.")
                for item in src_path.rglob("*"):
                    if item.is_file():
                        rel = item.relative_to(src_path)
                        dest = (app_dir / rel).resolve()
                        if not dest.is_relative_to(app_dir):
                            raise PermissionError("Path traversal detected in source_dir.")
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(item, dest)

            if files:
                for rel_path, content in files.items():
                    dest = (app_dir / rel_path.lstrip("/")).resolve()
                    if not dest.is_relative_to(app_dir):
                        raise PermissionError(f"Path traversal in file: {rel_path}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(content, encoding="utf-8")

            index_file = app_dir / "index.html"
            if not index_file.exists():
                index_file.write_text(
                    f"<!doctype html><html><head><meta charset='utf-8'><title>{_html.escape(title or clean_slug)}</title></head>"
                    f"<body><h1>{_html.escape(title or clean_slug)}</h1><p>Hosted by Ethos Web App Host.</p></body></html>",
                    encoding="utf-8",
                )

            db_path = (self.dbs_root / f"{clean_slug}.db").resolve()
            self._init_db(db_path)

            now_iso = datetime.now(timezone.utc).isoformat()
            apps = self._load()
            existing = next((a for a in apps if a.slug == clean_slug), None)
            if existing:
                existing.title = (title or existing.title or clean_slug).strip()
                existing.published = True
                existing.updated_at = now_iso
                record = existing
            else:
                record = HostedApp(
                    app_id=uuid.uuid4().hex[:8],
                    slug=clean_slug,
                    title=(title or clean_slug).strip(),
                    entry_url=f"{self.route_prefix}{clean_slug}/",
                    root_dir=str(app_dir.relative_to(self.workspace_dir)),
                    db_path=str(db_path),
                    published=True,
                    created_at=now_iso,
                    updated_at=now_iso,
                )
                apps.append(record)
            self._save(apps)
            published_files = sorted(
                str(p.relative_to(app_dir)) for p in app_dir.rglob("*") if p.is_file()
            )
            result = asdict(record)
            result["files"] = published_files
            result["file_count"] = len(published_files)
            result["multi_file"] = len(published_files) > 1
            return result

    def list_apps(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(a) for a in self._load()]

    def get_app(self, slug: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            for a in self._load():
                if a.slug == clean_slug:
                    return asdict(a)
            return None

    def set_published(self, slug: str, published: bool) -> Optional[Dict[str, Any]]:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            apps = self._load()
            for a in apps:
                if a.slug == clean_slug:
                    a.published = bool(published)
                    a.updated_at = datetime.now(timezone.utc).isoformat()
                    self._save(apps)
                    return asdict(a)
            return None

    def delete_app(self, slug: str) -> bool:
        with self._lock:
            clean_slug = self._sanitize_slug(slug)
            apps = self._load()
            remaining = [a for a in apps if a.slug != clean_slug]
            if len(remaining) == len(apps):
                return False
            self._save(remaining)
            app_dir = (self.apps_root / clean_slug).resolve()
            if app_dir.exists() and app_dir.is_relative_to(self.apps_root):
                shutil.rmtree(app_dir, ignore_errors=True)
            db_file = (self.dbs_root / f"{clean_slug}.db").resolve()
            if db_file.exists() and db_file.is_relative_to(self.dbs_root):
                db_file.unlink(missing_ok=True)
            return True

    def resolve_app_file(self, slug: str, rel_path: str = "") -> Optional[Tuple[Path, str]]:
        app = self.get_app(slug)
        if not app or not app.get("published"):
            return None
        app_dir = (self.apps_root / app["slug"]).resolve()
        clean_rel = (rel_path or "").lstrip("/") or "index.html"
        if clean_rel.endswith("/"):
            clean_rel += "index.html"
        target = (app_dir / clean_rel).resolve()
        if not target.is_relative_to(app_dir) or not target.is_file():
            return None
        mime, _ = mimetypes.guess_type(str(target))
        return target, (mime or "application/octet-stream")

    _ALLOWED_SQL_FIRST_WORDS = frozenset({
        "SELECT", "WITH", "INSERT", "UPDATE", "DELETE", "REPLACE",
        "CREATE", "DROP", "ALTER",
    })
    _DENIED_SQLITE_ACTIONS = frozenset(
        getattr(sqlite3, name)
        for name in ("SQLITE_ATTACH", "SQLITE_DETACH", "SQLITE_PRAGMA")
        if hasattr(sqlite3, name)
    )
    _READ_ONLY_SQLITE_ACTIONS = frozenset(
        getattr(sqlite3, name)
        for name in ("SQLITE_INSERT", "SQLITE_UPDATE", "SQLITE_DELETE")
        if hasattr(sqlite3, name)
    )
    _DENIED_SQLITE_FUNCTIONS = frozenset({
        "load_extension", "readfile", "writefile", "edit", "fts3_tokenizer",
    })

    def db_exec(self, slug: str, sql: str, params: Optional[List[Any]] = None) -> Dict[str, Any]:
        app = self.get_app(slug)
        if not app:
            raise ValueError(f"App '{slug}' not found.")
        db_path = Path(app["db_path"]).resolve()
        if not db_path.is_relative_to(self.dbs_root):
            raise PermissionError("Hosted app database path escapes the app DB directory.")
        self._init_db(db_path)
        stmt = (sql or "").strip()
        if not stmt:
            raise ValueError("SQL query cannot be empty.")
        if "\x00" in stmt:
            raise ValueError("SQL query contains invalid control characters.")
        if stmt.endswith(";"):
            stmt = stmt[:-1].rstrip()
        if ";" in stmt:
            raise ValueError("Only a single SQL statement is allowed.")
        if "--" in stmt or "/*" in stmt or "*/" in stmt:
            raise ValueError("SQL comments are not allowed in app DB queries.")
        first_match = re.match(r"([A-Za-z]+)", stmt)
        if not first_match:
            raise ValueError("SQL query must start with an allowed statement keyword.")
        first_word = first_match.group(1).upper()
        if first_word not in self._ALLOWED_SQL_FIRST_WORDS:
            raise ValueError(f"SQL statement type '{first_word}' is not allowed for app DB queries.")
        read_only = first_word in ("SELECT", "WITH")
        sqlite_function_action = getattr(sqlite3, "SQLITE_FUNCTION", -999)

        def _authorizer(action: int, arg1: Any, arg2: Any, dbname: Any, source: Any) -> int:
            if action in self._DENIED_SQLITE_ACTIONS:
                return sqlite3.SQLITE_DENY
            if action == sqlite_function_action and str(arg2 or "").lower() in self._DENIED_SQLITE_FUNCTIONS:
                return sqlite3.SQLITE_DENY
            if dbname and str(dbname) != "main":
                return sqlite3.SQLITE_DENY
            if read_only and action in self._READ_ONLY_SQLITE_ACTIONS:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        with closing(self._connect_sqlite(db_path)) as conn:
            conn.row_factory = sqlite3.Row
            if not hasattr(conn, "set_authorizer"):
                raise ValueError("SQL authorizer is unavailable; refusing unrestricted SQL execution.")
            conn.set_authorizer(_authorizer)
            try:
                cur = conn.execute(stmt, list(params or []))
                if read_only:
                    rows = [dict(r) for r in cur.fetchall()]
                    return {"rows": rows, "count": len(rows)}
                conn.commit()
                return {"rowcount": cur.rowcount, "lastrowid": cur.lastrowid}
            except sqlite3.DatabaseError as exc:
                raise ValueError(f"SQL statement rejected by database policy: {exc}") from exc

    def db_insert(self, slug: str, table: str, record: Dict[str, Any]) -> Dict[str, Any]:
        tbl = self._sanitize_ident(table)
        if not isinstance(record, dict) or not record:
            raise ValueError("record must be a non-empty JSON object.")
        cols = [self._sanitize_ident(k) for k in record.keys()]
        vals = [
            json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
            for v in record.values()
        ]
        app = self.get_app(slug)
        if not app:
            raise ValueError(f"App '{slug}' not found.")
        db_path = Path(app["db_path"])
        self._init_db(db_path)
        col_defs = ", ".join(f'"{c}" TEXT' for c in cols)
        placeholders = ", ".join("?" for _ in cols)
        col_names = ", ".join(f'"{c}"' for c in cols)
        with closing(self._connect_sqlite(db_path)) as conn:
            conn.execute(f'CREATE TABLE IF NOT EXISTS "{tbl}" (id INTEGER PRIMARY KEY AUTOINCREMENT, {col_defs})')
            cur = conn.execute(f'INSERT INTO "{tbl}" ({col_names}) VALUES ({placeholders})', vals)
            conn.commit()
            return {"table": tbl, "inserted_id": cur.lastrowid}

    def db_query(self, slug: str, table: str, limit: int = 100) -> Dict[str, Any]:
        tbl = self._sanitize_ident(table)
        lim = max(1, min(int(limit or 100), 500))
        app = self.get_app(slug)
        if not app:
            raise ValueError(f"App '{slug}' not found.")
        db_path = Path(app["db_path"])
        if not db_path.exists():
            return {"table": tbl, "rows": [], "count": 0}
        with closing(self._connect_sqlite(db_path)) as conn:
            conn.row_factory = sqlite3.Row
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
            ).fetchone()
            if not exists:
                return {"table": tbl, "rows": [], "count": 0}
            rows = [dict(r) for r in conn.execute(f'SELECT * FROM "{tbl}" ORDER BY id DESC LIMIT ?', (lim,)).fetchall()]
            return {"table": tbl, "rows": rows, "count": len(rows)}

    def record_event(
        self,
        slug: str,
        event_type: str = "pageview",
        path: str = "/",
        referrer: str = "",
        user_agent: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            app = self.get_app(slug)
            if not app:
                raise ValueError(f"App '{slug}' not found.")
            db_path = Path(app["db_path"])
            self._init_db(db_path)
            now_iso = datetime.now(timezone.utc).isoformat()
            ev = (event_type or "pageview").strip()[:64]
            p = (path or "/").strip()[:240]
            with closing(self._connect_sqlite(db_path)) as conn:
                cur = conn.execute(
                    "INSERT INTO app_analytics (path, event_type, referrer, user_agent, created_at) VALUES (?, ?, ?, ?, ?)",
                    (p, ev, (referrer or "")[:300], (user_agent or "")[:300], now_iso),
                )
                conn.commit()
                return {"event_id": cur.lastrowid, "slug": app["slug"], "event_type": ev, "path": p}

    def collect_lead(self, slug: str, data: Dict[str, Any], source_path: str = "/") -> Dict[str, Any]:
        with self._lock:
            app = self.get_app(slug)
            if not app:
                raise ValueError(f"App '{slug}' not found.")
            if not app.get("published"):
                raise ValueError("Lead submissions are disabled for unpublished apps.")
            if not isinstance(data, dict):
                raise ValueError("Lead payload must be a JSON object.")
            if len(data) > 50 or any(len(str(key)) > 128 for key in data):
                raise ValueError("Lead payload has too many fields or an oversized field name.")
            if len(json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")) > 32 * 1024:
                raise ValueError("Lead payload exceeds the 32 KiB limit.")
            name = str(data.get("name") or "").strip()
            email = str(data.get("email") or "").strip()
            phone = str(data.get("phone") or "").strip()
            message = str(data.get("message") or "").strip()
            known = {"name", "email", "phone", "message", "source_path"}
            extra = {k: v for k, v in data.items() if k not in known}
            if not (name or email or phone or message or extra):
                raise ValueError("Lead submission cannot be empty.")
            db_path = Path(app["db_path"])
            self._init_db(db_path)
            now_iso = datetime.now(timezone.utc).isoformat()
            with closing(self._connect_sqlite(db_path)) as conn:
                cur = conn.execute(
                    "INSERT INTO app_leads (name, email, phone, message, extra_json, source_path, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        name[:200],
                        email[:200],
                        phone[:64],
                        message[:2000],
                        json.dumps(extra, ensure_ascii=False, default=str),
                        (source_path or "/")[:240],
                        now_iso,
                    ),
                )
                conn.commit()
                return {
                    "lead_id": cur.lastrowid,
                    "slug": app["slug"],
                    "name": name,
                    "email": email,
                    "created_at": now_iso,
                }

    def list_leads(self, slug: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            app = self.get_app(slug)
            if not app:
                raise ValueError(f"App '{slug}' not found.")
            db_path = Path(app["db_path"])
            self._init_db(db_path)
            lim = max(1, min(int(limit or 100), 500))
            with closing(self._connect_sqlite(db_path)) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute("SELECT * FROM app_leads ORDER BY id DESC LIMIT ?", (lim,)).fetchall()
                return [dict(r) for r in rows]

    def export_leads_csv(self, slug: str) -> str:
        import csv as _csv
        import io as _io
        leads = self.list_leads(slug, limit=500)
        buf = _io.StringIO()
        writer = _csv.writer(buf)
        writer.writerow(["id", "name", "email", "phone", "message", "extra_json", "source_path", "created_at"])
        for ld in leads:
            writer.writerow([
                ld.get("id", ""),
                ld.get("name", ""),
                ld.get("email", ""),
                ld.get("phone", ""),
                ld.get("message", ""),
                ld.get("extra_json", "{}"),
                ld.get("source_path", "/"),
                ld.get("created_at", ""),
            ])
        return buf.getvalue()

    def get_analytics(self, slug: str) -> Dict[str, Any]:
        with self._lock:
            app = self.get_app(slug)
            if not app:
                raise ValueError(f"App '{slug}' not found.")
            db_path = Path(app["db_path"])
            self._init_db(db_path)
            with closing(self._connect_sqlite(db_path)) as conn:
                conn.row_factory = sqlite3.Row
                total_events = conn.execute("SELECT COUNT(*) FROM app_analytics").fetchone()[0]
                pageviews = conn.execute("SELECT COUNT(*) FROM app_analytics WHERE event_type = 'pageview'").fetchone()[0]
                total_leads = conn.execute("SELECT COUNT(*) FROM app_leads").fetchone()[0]
                top_paths = [
                    {"path": r[0], "hits": r[1]}
                    for r in conn.execute(
                        "SELECT path, COUNT(*) AS c FROM app_analytics GROUP BY path ORDER BY c DESC LIMIT 10"
                    ).fetchall()
                ]
                events_by_type = {
                    r[0]: r[1]
                    for r in conn.execute(
                        "SELECT event_type, COUNT(*) FROM app_analytics GROUP BY event_type"
                    ).fetchall()
                }
                recent_leads = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM app_leads ORDER BY id DESC LIMIT 10").fetchall()
                ]
            conversion_pct = round((total_leads / pageviews) * 100.0, 2) if pageviews > 0 else 0.0
            return {
                "slug": app["slug"],
                "title": app["title"],
                "total_pageviews": pageviews,
                "total_events": total_events,
                "total_leads": total_leads,
                "conversion_rate_pct": conversion_pct,
                "top_paths": top_paths,
                "events_by_type": events_by_type,
                "recent_leads": recent_leads,
            }
