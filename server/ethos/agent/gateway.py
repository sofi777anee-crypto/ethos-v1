"""Telegram Bot Gateway with user allowlists and per-chat session isolation (zero external deps)."""

import json
import mimetypes
from pathlib import Path
import sys
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Set
import urllib.error
import urllib.request

from .config import AgentConfig
from .core import GeneralAIAgent
from .llm import BaseLLMProvider


class TelegramGateway:
    """Polls Telegram Bot API and routes messages to isolated per-chat agent sessions."""

    def __init__(
        self,
        bot_token: str,
        base_config: AgentConfig,
        allowed_user_ids: Optional[Set[int]] = None,
        llm_factory: Optional[Callable[[], BaseLLMProvider]] = None,
    ) -> None:
        if not bot_token.strip():
            raise ValueError("TELEGRAM_BOT_TOKEN is required.")
        self.bot_token = bot_token.strip()
        self.base_config = base_config
        self.allowed_user_ids = allowed_user_ids or set()
        self.llm_factory = llm_factory
        self._sessions: Dict[int, GeneralAIAgent] = {}
        self._offset = 0
        self._running = False

    def _api_call(self, method: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"https://api.telegram.org/bot{self.bot_token}/{method}"
        body = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=35) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _get_agent_for_chat(self, chat_id: int) -> GeneralAIAgent:
        if chat_id not in self._sessions:
            llm = self.llm_factory() if self.llm_factory else None
            self._sessions[chat_id] = GeneralAIAgent(config=self.base_config, llm=llm)
        return self._sessions[chat_id]


    @staticmethod
    def _build_multipart_document(
        chat_id: int,
        file_path: Path,
        caption: str = "",
    ) -> tuple[bytes, str]:
        boundary = f"----AgentBoundary{uuid.uuid4().hex}"
        mime, _ = mimetypes.guess_type(file_path.name)
        mime = mime or "application/octet-stream"
        parts: List[bytes] = []
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode("utf-8")
        )
        if caption:
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption}\r\n".encode("utf-8")
            )
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="document"; filename="{file_path.name}"\r\n'
                f"Content-Type: {mime}\r\n\r\n"
            ).encode("utf-8")
            + file_path.read_bytes()
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        return b"".join(parts), f"multipart/form-data; boundary={boundary}"

    def send_document(self, chat_id: int, file_path: Path, caption: str = "") -> Dict[str, Any]:
        body, content_type = self._build_multipart_document(chat_id, file_path, caption=caption)
        url = f"https://api.telegram.org/bot{self.bot_token}/sendDocument"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": content_type}, method="POST")
        with urllib.request.urlopen(req, timeout=35) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def process_update(self, update: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Processes a single Telegram Update object and returns the outgoing response payload."""
        msg = update.get("message") or {}
        text = (msg.get("text") or "").strip()
        chat_id = msg.get("chat", {}).get("id")
        user_id = msg.get("from", {}).get("id")
        if not text or chat_id is None:
            return None

        if self.allowed_user_ids and user_id not in self.allowed_user_ids:
            return {"chat_id": chat_id, "text": "عذراً، غير مصرح لك باستخدام هذا الوكيل."}

        agent = self._get_agent_for_chat(int(chat_id))
        if text == "/clear":
            agent.reset_conversation()
            return {"chat_id": chat_id, "text": "تم مسح سجل المحادثة وبدء جلسة جديدة."}
        if text == "/tools":
            return {"chat_id": chat_id, "text": "الأدوات: " + ", ".join(agent.list_tool_names())}
        if text == "/usage":
            return {"chat_id": chat_id, "text": json.dumps(agent.telemetry.summary(), ensure_ascii=False)}

        reply = agent.run(text)
        return {"chat_id": chat_id, "text": reply[:4000]}

    def poll_once(self) -> List[Dict[str, Any]]:
        data = self._api_call("getUpdates", {"offset": self._offset, "timeout": 20})
        sent: List[Dict[str, Any]] = []
        for upd in data.get("result", []):
            self._offset = max(self._offset, upd["update_id"] + 1)
            outgoing = self.process_update(upd)
            if outgoing:
                self._api_call("sendMessage", outgoing)
                sent.append(outgoing)
        return sent

    def run_forever(self) -> None:
        self._running = True
        backoff = 1.0
        while self._running:
            try:
                self.poll_once()
                backoff = 1.0
            except Exception as exc:
                print(f"[TelegramGateway] poll error: {exc}", file=sys.stderr)
                time.sleep(backoff)
                backoff = min(30.0, backoff * 2.0)

    def stop(self) -> None:
        self._running = False


class MessagingWebhookBridge:
    """Real webhook & outbound dispatch handler for Slack, Telegram, and Cue messaging."""

    @staticmethod
    def post_json(url: str, payload: Dict[str, Any], bearer_token: str = "") -> Dict[str, Any]:
        if not url:
            return {"ok": False, "error": "Missing target URL"}
        headers = {"Content-Type": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    return {"ok": True, "response": json.loads(raw)}
                except Exception:
                    return {"ok": True, "response": raw}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @classmethod
    def send_slack(cls, webhook_or_token: str, text: str, channel: str = "") -> Dict[str, Any]:
        val = (webhook_or_token or "").strip()
        if not val:
            return {"ok": False, "error": "Slack webhook URL or bot token is required."}
        if val.startswith("http://") or val.startswith("https://"):
            return cls.post_json(val, {"text": text})
        if not channel:
            return {"ok": False, "error": "Slack channel ID is required when using a bot token."}
        return cls.post_json("https://slack.com/api/chat.postMessage", {"channel": channel, "text": text}, bearer_token=val)

    @classmethod
    def send_telegram(cls, bot_token: str, chat_id: Any, text: str) -> Dict[str, Any]:
        tok = (bot_token or "").strip()
        if not tok or not chat_id:
            return {"ok": False, "error": "Telegram bot_token and chat_id are required."}
        return cls.post_json(f"https://api.telegram.org/bot{tok}/sendMessage", {"chat_id": chat_id, "text": text})
