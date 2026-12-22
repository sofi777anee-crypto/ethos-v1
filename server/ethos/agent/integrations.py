"""Secure Git (GitHub/GitLab/any Git host) & Generic Authenticated REST API integration."""

import base64
import json
import os
from pathlib import Path
import subprocess
from typing import Any, Dict, Optional
import urllib.error
import urllib.parse
import urllib.request

from .backends import build_safe_env
from .policy import redact_secrets


class IntegrationClient:
    """Executes Git and REST API operations using server-side env tokens without exposing secrets."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

    def _safe_dir(self, rel_path: str) -> Path:
        target = (self.workspace_dir / rel_path).resolve()
        if not target.is_relative_to(self.workspace_dir):
            raise PermissionError("Access outside workspace directory is not allowed.")
        return target

    @staticmethod
    def _scrub(text: str, secret: str = "") -> str:
        out = redact_secrets(text)
        if secret and len(secret) >= 6:
            out = out.replace(secret, "[REDACTED]")
        return out

    @staticmethod
    def _git_auth_args(token: str) -> list[str]:
        if not token:
            return []
        basic = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
        return ["-c", f"http.extraHeader=Authorization: Basic {basic}"]

    def _run_git(self, args: list[str], cwd: Path, token: str = "") -> Dict[str, Any]:
        cmd = ["git"] + self._git_auth_args(token) + args
        env = build_safe_env({"GIT_TERMINAL_PROMPT": "0"})
        proc = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True, timeout=60)
        return {
            "returncode": proc.returncode,
            "stdout": self._scrub(proc.stdout[:6000], token),
            "stderr": self._scrub(proc.stderr[:4000], token),
        }

    def git_clone(
        self,
        repo_url: str,
        target_dir: str = "",
        branch: str = "",
        token_env: str = "GITHUB_TOKEN",
    ) -> Dict[str, Any]:
        url = repo_url.strip()
        if not url:
            return {"error": "repo_url is required."}
        folder_name = target_dir.strip() or Path(urllib.parse.urlparse(url).path).stem or "repo"
        dest = self._safe_dir(folder_name)
        token = os.getenv(token_env.strip(), "").strip() if token_env.strip() else ""
        args = ["clone"]
        if branch.strip():
            args += ["-b", branch.strip()]
        args += [url, str(dest)]
        res = self._run_git(args, cwd=self.workspace_dir, token=token)
        res["path"] = str(dest.relative_to(self.workspace_dir))
        return res

    def git_commit_and_push(
        self,
        repo_dir: str,
        message: str,
        branch: str = "",
        token_env: str = "GITHUB_TOKEN",
    ) -> Dict[str, Any]:
        dest = self._safe_dir(repo_dir)
        if not dest.is_dir():
            return {"error": f"Repository directory not found: {repo_dir}"}
        token = os.getenv(token_env.strip(), "").strip() if token_env.strip() else ""
        self._run_git(["config", "user.name", "General AI Agent"], cwd=dest)
        self._run_git(["config", "user.email", "agent@local.dev"], cwd=dest)

        if branch.strip():
            chk = self._run_git(["checkout", "-B", branch.strip()], cwd=dest)
            if chk["returncode"] != 0:
                return chk

        add_res = self._run_git(["add", "-A"], cwd=dest)
        if add_res["returncode"] != 0:
            return add_res

        commit_res = self._run_git(["commit", "-m", message.strip() or "Agent update"], cwd=dest)
        target_branch = branch.strip() or "HEAD"
        push_res = self._run_git(["push", "-u", "origin", target_branch], cwd=dest, token=token)
        return {
            "commit": commit_res,
            "push": push_res,
        }

    def http_api_request(
        self,
        url: str,
        method: str = "GET",
        token_env: str = "",
        auth_scheme: str = "Bearer",
        body_json: str = "",
        headers_json: str = "",
    ) -> Dict[str, Any]:
        if not url.startswith(("http://", "https://")):
            return {"error": "URL must start with http:// or https://"}
        token = os.getenv(token_env.strip(), "").strip() if token_env.strip() else ""
        headers: Dict[str, str] = {"User-Agent": "GeneralAIAgent/2.0", "Accept": "application/json"}
        if headers_json.strip():
            extra = json.loads(headers_json)
            if isinstance(extra, dict):
                headers.update({str(k): str(v) for k, v in extra.items()})
        if token:
            headers["Authorization"] = f"{auth_scheme.strip()} {token}".strip()

        data_bytes = body_json.encode("utf-8") if body_json.strip() else None
        if data_bytes is not None and "Content-Type" not in headers:
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method.upper().strip())
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read(200_000).decode("utf-8", errors="replace")
                return {"status": resp.status, "body": self._scrub(raw[:10000], token)}
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            return {"status": exc.code, "error": self._scrub(err_body[:4000], token)}
        except Exception as exc:
            return {"error": self._scrub(str(exc), token)}

    def github_create_pr(
        self,
        repo: str,
        title: str,
        head: str,
        base: str = "main",
        body: str = "",
        token_env: str = "GITHUB_TOKEN",
    ) -> Dict[str, Any]:
        clean_repo = repo.strip().strip("/")
        if "/" not in clean_repo:
            return {"error": "repo must be in 'owner/name' format."}
        payload = json.dumps({"title": title, "head": head, "base": base, "body": body})
        return self.http_api_request(
            url=f"https://api.github.com/repos/{clean_repo}/pulls",
            method="POST",
            token_env=token_env,
            auth_scheme="Bearer",
            body_json=payload,
            headers_json=json.dumps({"Accept": "application/vnd.github+json"}),
        )


import email
from email.header import decode_header
from email.message import EmailMessage
import imaplib
import smtplib
from typing import List


class EmailGateway:
    """Real SMTP/IMAP email client for Ethos Agent Email & Mail Ethos."""

    @staticmethod
    def _decode_hdr(val: str) -> str:
        if not val:
            return ""
        parts = decode_header(val)
        out = []
        for chunk, enc in parts:
            if isinstance(chunk, bytes):
                out.append(chunk.decode(enc or "utf-8", errors="replace"))
            else:
                out.append(str(chunk))
        return "".join(out)

    @staticmethod
    def send_email(
        address: str,
        password: str,
        smtp_host: str,
        smtp_port: int,
        to_addr: str,
        subject: str,
        body: str,
    ) -> Dict[str, Any]:
        if not (address and password and smtp_host and to_addr):
            return {"ok": False, "error": "Missing required SMTP configuration (address, password, smtp_host, to)."}
        msg = EmailMessage()
        msg["From"] = address
        msg["To"] = to_addr
        msg["Subject"] = subject or "(No Subject)"
        msg.set_content(body or "")
        try:
            port = int(smtp_port or 465)
            if port == 465:
                with smtplib.SMTP_SSL(smtp_host, port, timeout=15) as server:
                    server.login(address, password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(smtp_host, port, timeout=15) as server:
                    server.starttls()
                    server.login(address, password)
                    server.send_message(msg)
            return {"ok": True, "to": to_addr, "subject": subject}
        except Exception as exc:
            return {"ok": False, "error": redact_secrets(str(exc)).replace(password, "[REDACTED]")}

    @classmethod
    def fetch_inbox(
        cls,
        address: str,
        password: str,
        imap_host: str,
        imap_port: int = 993,
        limit: int = 10,
    ) -> Dict[str, Any]:
        if not (address and password and imap_host):
            return {"ok": False, "error": "Missing required IMAP configuration (address, password, imap_host).", "messages": []}
        try:
            with imaplib.IMAP4_SSL(imap_host, int(imap_port or 993)) as mail:
                mail.login(address, password)
                mail.select("INBOX")
                status, data = mail.search(None, "ALL")
                if status != "OK" or not data or not data[0]:
                    return {"ok": True, "messages": []}
                ids = data[0].split()[-limit:]
                messages: List[Dict[str, str]] = []
                for msg_id in reversed(ids):
                    st, msg_data = mail.fetch(msg_id, "(RFC822)")
                    if st != "OK" or not msg_data or not msg_data[0]:
                        continue
                    raw_bytes = msg_data[0][1] if isinstance(msg_data[0], tuple) else b""
                    parsed = email.message_from_bytes(raw_bytes)
                    body_text = ""
                    if parsed.is_multipart():
                        for part in parsed.walk():
                            if part.get_content_type() == "text/plain":
                                payload = part.get_payload(decode=True) or b""
                                body_text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                                break
                    else:
                        payload = parsed.get_payload(decode=True) or b""
                        body_text = payload.decode(parsed.get_content_charset() or "utf-8", errors="replace")
                    messages.append({
                        "id": msg_id.decode("ascii", errors="ignore"),
                        "sender": cls._decode_hdr(parsed.get("From", "")),
                        "subject": cls._decode_hdr(parsed.get("Subject", "")),
                        "date": parsed.get("Date", ""),
                        "body": body_text.strip()[:500],
                    })
                return {"ok": True, "messages": messages}
        except Exception as exc:
            return {"ok": False, "error": redact_secrets(str(exc)).replace(password, "[REDACTED]"), "messages": []}
