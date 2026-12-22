"""Full Google Workspace integration (OAuth 2.0 + Gmail, Drive, Docs, Sheets, Calendar, Tasks)."""

import base64
from email.message import EmailMessage
import json
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request


DEFAULT_GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/tasks",
]


class GoogleWorkspaceClient:
    """Per-tenant OAuth 2.0 client & tool adapter for Google Workspace REST APIs."""

    def __init__(
        self,
        data_dir: Path,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        redirect_uri: Optional[str] = None,
        api_base_overrides: Optional[Dict[str, str]] = None,
    ) -> None:
        self.data_dir = data_dir.resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.token_file = self.data_dir / "google_oauth.json"
        self.client_id = (client_id if client_id is not None else os.getenv("GOOGLE_CLIENT_ID", "")).strip()
        self.client_secret = (client_secret if client_secret is not None else os.getenv("GOOGLE_CLIENT_SECRET", "")).strip()
        self.redirect_uri = (
            redirect_uri if redirect_uri is not None else os.getenv("GOOGLE_REDIRECT_URI", "http://127.0.0.1:8080/api/google/callback")
        ).strip()
        self.bases = {
            "oauth": "https://oauth2.googleapis.com",
            "auth": "https://accounts.google.com/o/oauth2/v2/auth",
            "gmail": "https://gmail.googleapis.com/gmail/v1",
            "drive": "https://www.googleapis.com/drive/v3",
            "docs": "https://docs.googleapis.com/v1",
            "sheets": "https://sheets.googleapis.com/v4",
            "calendar": "https://www.googleapis.com/calendar/v3",
            "tasks": "https://tasks.googleapis.com/tasks/v1",
        }
        if api_base_overrides:
            self.bases.update(api_base_overrides)

    def _load_tokens(self) -> Dict[str, Any]:
        if not self.token_file.is_file():
            return {}
        try:
            return json.loads(self.token_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_tokens(self, data: Dict[str, Any]) -> None:
        self.token_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def set_tokens(self, access_token: str, refresh_token: str = "", expires_in: int = 3600) -> Dict[str, Any]:
        payload = {
            "access_token": access_token.strip(),
            "refresh_token": refresh_token.strip(),
            "expires_at": time.time() + max(60, int(expires_in)),
            "scopes": DEFAULT_GOOGLE_SCOPES,
        }
        self._save_tokens(payload)
        return self.status()

    def disconnect(self) -> Dict[str, Any]:
        if self.token_file.exists():
            self.token_file.unlink()
        return {"connected": False}

    def status(self) -> Dict[str, Any]:
        tok = self._load_tokens()
        return {
            "connected": bool(tok.get("access_token")),
            "has_refresh_token": bool(tok.get("refresh_token")),
            "oauth_configured": bool(self.client_id and self.client_secret),
            "scopes": tok.get("scopes", []),
        }

    def get_auth_url(self, state: str = "default") -> str:
        if not self.client_id:
            raise ValueError("GOOGLE_CLIENT_ID is not configured.")
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": " ".join(DEFAULT_GOOGLE_SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
        return f"{self.bases['auth']}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str) -> Dict[str, Any]:
        if not self.client_id or not self.client_secret:
            raise ValueError("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are required.")
        body = urllib.parse.urlencode(
            {
                "code": code.strip(),
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": self.redirect_uri,
                "grant_type": "authorization_code",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self.bases['oauth']}/token",
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return self.set_tokens(
            access_token=data["access_token"],
            refresh_token=data.get("refresh_token", ""),
            expires_in=int(data.get("expires_in", 3600)),
        )

    def _refresh_if_needed(self) -> str:
        tok = self._load_tokens()
        access = tok.get("access_token", "")
        if not access:
            raise RuntimeError("حساب Google غير مربوط. اربطه أولاً عبر الإعدادات أو /api/google/auth-url.")
        expires_at = float(tok.get("expires_at", 0))
        if time.time() < expires_at - 30:
            return access
        refresh = tok.get("refresh_token", "")
        if not refresh or not self.client_id or not self.client_secret:
            return access
        body = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": refresh,
                "grant_type": "refresh_token",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self.bases['oauth']}/token",
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.set_tokens(
            access_token=data["access_token"],
            refresh_token=refresh,
            expires_in=int(data.get("expires_in", 3600)),
        )
        return data["access_token"]

    def _request(self, url: str, method: str = "GET", payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        token = self._refresh_if_needed()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        data_bytes = None
        if payload is not None:
            data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {"ok": True}
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            return {"error": f"Google API HTTP {exc.code}: {err_body[:1500]}"}

    # --- Gmail ---
    def gmail_list(self, query: str = "", max_results: int = 10) -> Dict[str, Any]:
        params = {"maxResults": max(1, min(max_results, 50))}
        if query.strip():
            params["q"] = query.strip()
        url = f"{self.bases['gmail']}/users/me/messages?{urllib.parse.urlencode(params)}"
        return self._request(url)

    def gmail_send(self, to: str, subject: str, body: str) -> Dict[str, Any]:
        msg = EmailMessage()
        msg["To"] = to.strip()
        msg["Subject"] = subject.strip()
        msg.set_content(body)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
        return self._request(f"{self.bases['gmail']}/users/me/messages/send", method="POST", payload={"raw": raw})

    # --- Google Drive ---
    def drive_list(self, query: str = "", page_size: int = 15) -> Dict[str, Any]:
        params: Dict[str, Any] = {
            "pageSize": max(1, min(page_size, 50)),
            "fields": "files(id, name, mimeType, webViewLink, modifiedTime)",
        }
        if query.strip():
            params["q"] = query.strip()
        return self._request(f"{self.bases['drive']}/files?{urllib.parse.urlencode(params)}")

    # --- Google Docs ---
    def docs_create(self, title: str, content: str = "") -> Dict[str, Any]:
        doc = self._request(f"{self.bases['docs']}/documents", method="POST", payload={"title": title.strip()})
        doc_id = doc.get("documentId")
        if doc_id and content:
            self._request(
                f"{self.bases['docs']}/documents/{doc_id}:batchUpdate",
                method="POST",
                payload={"requests": [{"insertText": {"location": {"index": 1}, "text": content}}]},
            )
        return doc

    def docs_read(self, document_id: str) -> Dict[str, Any]:
        return self._request(f"{self.bases['docs']}/documents/{document_id.strip()}")

    # --- Google Sheets ---
    def sheets_read(self, spreadsheet_id: str, range_name: str = "A1:Z50") -> Dict[str, Any]:
        rng = urllib.parse.quote(range_name.strip(), safe="")
        return self._request(f"{self.bases['sheets']}/spreadsheets/{spreadsheet_id.strip()}/values/{rng}")

    def sheets_append(self, spreadsheet_id: str, range_name: str, values: List[List[Any]]) -> Dict[str, Any]:
        rng = urllib.parse.quote(range_name.strip(), safe="")
        url = f"{self.bases['sheets']}/spreadsheets/{spreadsheet_id.strip()}/values/{rng}:append?valueInputOption=USER_ENTERED"
        return self._request(url, method="POST", payload={"values": values})

    # --- Google Calendar ---
    def calendar_list_events(self, time_min: str = "", max_results: int = 10) -> Dict[str, Any]:
        params: Dict[str, Any] = {"maxResults": max(1, min(max_results, 50)), "singleEvents": "true", "orderBy": "startTime"}
        if time_min.strip():
            params["timeMin"] = time_min.strip()
        return self._request(f"{self.bases['calendar']}/calendars/primary/events?{urllib.parse.urlencode(params)}")

    def calendar_create_event(self, summary: str, start_iso: str, end_iso: str, description: str = "") -> Dict[str, Any]:
        payload = {
            "summary": summary.strip(),
            "description": description.strip(),
            "start": {"dateTime": start_iso.strip()},
            "end": {"dateTime": end_iso.strip()},
        }
        return self._request(f"{self.bases['calendar']}/calendars/primary/events", method="POST", payload=payload)

    # --- Google Tasks ---
    def tasks_list(self, max_results: int = 20) -> Dict[str, Any]:
        params = {"maxResults": max(1, min(max_results, 100))}
        return self._request(f"{self.bases['tasks']}/lists/@default/tasks?{urllib.parse.urlencode(params)}")

    def tasks_create(self, title: str, notes: str = "", due_iso: str = "") -> Dict[str, Any]:
        payload: Dict[str, Any] = {"title": title.strip()}
        if notes.strip():
            payload["notes"] = notes.strip()
        if due_iso.strip():
            payload["due"] = due_iso.strip()
        return self._request(f"{self.bases['tasks']}/lists/@default/tasks", method="POST", payload=payload)
