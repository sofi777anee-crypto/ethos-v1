"""User accounts, PBKDF2 password hashing, dynamic API keys, and token quota billing (SQLite)."""

from datetime import datetime, timezone
import hashlib
import hmac
from pathlib import Path
import secrets
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple
import uuid

from .db import managed_connection


PLAN_QUOTAS: Dict[str, int] = {
    "free": 100_000,
    "pro": 2_000_000,
    "enterprise": 20_000_000,
}


class AccountManager:
    """Manages user registration, login, dynamic API keys, and token usage quotas."""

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
        return conn

    def _init_db(self) -> None:
        with managed_connection(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    plan TEXT NOT NULL DEFAULT 'free',
                    token_quota INTEGER NOT NULL DEFAULT 100000,
                    tokens_used INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS api_keys (
                    key_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    key_prefix TEXT NOT NULL,
                    key_hash TEXT UNIQUE NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS account_settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT NOT NULL
                )
                """
            )
            conn.commit()

    @staticmethod
    def _hash_password(password: str, salt: Optional[str] = None) -> str:
        s = salt or secrets.token_hex(16)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), s.encode("utf-8"), 100_000)
        return f"{s}${dk.hex()}"

    @staticmethod
    def _verify_password(password: str, stored_hash: str) -> bool:
        if "$" not in stored_hash:
            return False
        salt, _ = stored_hash.split("$", 1)
        candidate = AccountManager._hash_password(password, salt=salt)
        return hmac.compare_digest(candidate, stored_hash)

    @staticmethod
    def _normalize_email(email: str) -> str:
        clean = str(email or "").strip().lower()
        if not clean or clean.count("@") != 1 or any(ch.isspace() for ch in clean):
            raise ValueError("Valid email is required.")
        local, domain = clean.split("@", 1)
        if not local or not domain or "." not in domain or domain.startswith(".") or domain.endswith("."):
            raise ValueError("Valid email is required.")
        return clean

    @staticmethod
    def _hash_api_key(raw_key: str) -> str:
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    def _issue_key(self, conn: sqlite3.Connection, user_id: str) -> str:
        raw_key = f"gaa_{secrets.token_urlsafe(24)}"
        key_id = uuid.uuid4().hex[:12]
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO api_keys (key_id, user_id, key_prefix, key_hash, revoked, created_at) VALUES (?, ?, ?, ?, 0, ?)",
            (key_id, user_id, raw_key[:10], self._hash_api_key(raw_key), now),
        )
        return raw_key

    def register(
        self,
        email: str,
        password: str,
        plan: str = "free",
        token_quota: Optional[int] = None,
    ) -> Dict[str, Any]:
        clean_email = self._normalize_email(email)
        if len(password) < 6:
            raise ValueError("Password must be at least 6 characters.")
        clean_plan = plan.strip().lower() if plan else "free"
        if clean_plan not in PLAN_QUOTAS:
            clean_plan = "free"
        quota = token_quota if token_quota is not None else PLAN_QUOTAS[clean_plan]
        user_id = uuid.uuid4().hex[:12]
        now = datetime.now(timezone.utc).isoformat()
        pw_hash = self._hash_password(password)

        with managed_connection(self._connect()) as conn:
            try:
                conn.execute(
                    "INSERT INTO users (user_id, email, password_hash, plan, token_quota, tokens_used, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
                    (user_id, clean_email, pw_hash, clean_plan, int(quota), now),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO account_settings (setting_key, setting_value) VALUES ('auth_required', '1')"
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("Email already registered.") from exc
            raw_key = self._issue_key(conn, user_id)
            conn.commit()

        return {
            "user_id": user_id,
            "email": clean_email,
            "plan": clean_plan,
            "token_quota": int(quota),
            "tokens_used": 0,
            "api_key": raw_key,
        }

    def login(self, email: str, password: str) -> Dict[str, Any]:
        clean_email = email.strip().lower()
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT * FROM users WHERE email = ?", (clean_email,)).fetchone()
            if not row or not self._verify_password(password, row["password_hash"]):
                raise ValueError("Invalid email or password.")
            raw_key = self._issue_key(conn, row["user_id"])
            conn.commit()
            return {
                "user_id": row["user_id"],
                "email": row["email"],
                "plan": row["plan"],
                "token_quota": row["token_quota"],
                "tokens_used": row["tokens_used"],
                "api_key": raw_key,
            }

    def verify_api_key(self, raw_key: str) -> Optional[Dict[str, Any]]:
        key_hash = self._hash_api_key(raw_key.strip())
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """
                SELECT u.user_id, u.email, u.plan, u.token_quota, u.tokens_used
                FROM api_keys k
                JOIN users u ON u.user_id = k.user_id
                WHERE k.key_hash = ? AND k.revoked = 0
                """,
                (key_hash,),
            ).fetchone()
        return dict(row) if row else None

    def revoke_api_key(self, raw_key: str) -> bool:
        if not raw_key or not raw_key.strip():
            return False
        key_hash = self._hash_api_key(raw_key.strip())
        with self._lock:
            with managed_connection(self._connect()) as conn:
                cur = conn.execute("UPDATE api_keys SET revoked = 1 WHERE key_hash = ?", (key_hash,))
                conn.commit()
                return cur.rowcount > 0

    def get_account(self, user_id: str) -> Optional[Dict[str, Any]]:
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT user_id, email, plan, token_quota, tokens_used, created_at FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["remaining_tokens"] = max(0, data["token_quota"] - data["tokens_used"])
        return data

    def check_quota(self, user_id: str) -> Tuple[bool, int]:
        acct = self.get_account(user_id)
        if not acct:
            return False, 0
        rem = acct["remaining_tokens"]
        return rem > 0, rem

    def record_usage(self, user_id: str, tokens: int) -> None:
        if tokens <= 0:
            return
        with managed_connection(self._connect()) as conn:
            conn.execute(
                "UPDATE users SET tokens_used = tokens_used + ? WHERE user_id = ?",
                (int(tokens), user_id),
            )
            conn.commit()

    def list_accounts(self) -> List[Dict[str, Any]]:
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT user_id, email, plan, token_quota, tokens_used, created_at FROM users ORDER BY created_at ASC"
            ).fetchall()
        accounts: List[Dict[str, Any]] = []
        for row in rows:
            data = dict(row)
            data["remaining_tokens"] = max(0, data["token_quota"] - data["tokens_used"])
            accounts.append(data)
        return accounts

    def find_account(self, identifier: str) -> Optional[Dict[str, Any]]:
        ident = str(identifier or "").strip()
        if not ident:
            return None
        acct = self.get_account(ident)
        if acct:
            return acct
        if "@" in ident:
            with managed_connection(self._connect()) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    "SELECT user_id FROM users WHERE email = ?",
                    (ident.lower(),),
                ).fetchone()
            if row:
                return self.get_account(row["user_id"])
        return None

    def update_plan(self, user_id: str, plan: str, token_quota: Optional[int] = None) -> Dict[str, Any]:
        clean_plan = (plan or "").strip().lower()
        if clean_plan not in PLAN_QUOTAS:
            raise ValueError(f"Unknown plan '{plan}'. Choose from: {', '.join(PLAN_QUOTAS.keys())}")
        quota = token_quota if token_quota is not None else PLAN_QUOTAS[clean_plan]
        with managed_connection(self._connect()) as conn:
            cur = conn.execute(
                "UPDATE users SET plan = ?, token_quota = ? WHERE user_id = ?",
                (clean_plan, int(quota), user_id),
            )
            conn.commit()
        if cur.rowcount == 0:
            raise ValueError("Account not found.")
        return self.get_account(user_id) or {}

    def _verify_current_password(self, user_id: str, current_password: Optional[str]) -> None:
        if not current_password:
            raise ValueError("Current password is required.")
        with managed_connection(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT password_hash FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if not row:
            raise ValueError("Account not found.")
        if not self._verify_password(current_password, row["password_hash"]):
            raise ValueError("Current password is incorrect.")

    def update_account(
        self,
        user_id: str,
        email: Optional[str] = None,
        new_password: Optional[str] = None,
        current_password: Optional[str] = None,
    ) -> Dict[str, Any]:
        acct = self.get_account(user_id)
        if not acct:
            raise ValueError("Account not found.")
        updates = []
        vals = []
        require_password = False
        if email and str(email).strip():
            clean_email = self._normalize_email(email)
            if clean_email != acct["email"]:
                updates.append("email = ?")
                vals.append(clean_email)
                require_password = True
        if new_password:
            if len(new_password) < 6:
                raise ValueError("Password must be at least 6 characters.")
            updates.append("password_hash = ?")
            vals.append(self._hash_password(new_password))
            require_password = True
        if not updates:
            return acct
        if require_password:
            self._verify_current_password(user_id, current_password)
        vals.append(user_id)
        try:
            with managed_connection(self._connect()) as conn:
                conn.execute(f"UPDATE users SET {', '.join(updates)} WHERE user_id = ?", vals)
                conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError("Email already registered.") from exc
        return self.get_account(user_id) or {}

    def delete_account(self, user_id: str) -> bool:
        with managed_connection(self._connect()) as conn:
            conn.execute("DELETE FROM api_keys WHERE user_id = ?", (user_id,))
            cur = conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
            conn.commit()
            return cur.rowcount > 0

    def has_users(self) -> bool:
        with managed_connection(self._connect()) as conn:
            row = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
            return row is not None

    def auth_required(self) -> bool:
        """Whether account authentication has ever been enabled for this database."""
        with managed_connection(self._connect()) as conn:
            row = conn.execute(
                "SELECT 1 FROM account_settings WHERE setting_key = 'auth_required' AND setting_value = '1'"
            ).fetchone()
            if row is not None:
                return True
            # Existing databases may predate the persistent setting.
            return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None
