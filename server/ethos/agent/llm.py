"""Unified LLM Provider abstraction (Gemini, OpenAI-compatible, Ollama, and Mock)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import json
import random
import time
from typing import Any, Callable, Dict, List, Optional
import urllib.error
import urllib.request

from .config import AgentConfig
from .profiles import CredentialPool
from .memory import Message
from .tools import ToolRegistry
from .latency import StreamTiming
from .cancellation import cancellable_urlopen, check_cancelled


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None


class BaseLLMProvider(ABC):
    def _resolve_system_prompt(self, system_prompt: str) -> str:
        sp = (system_prompt or "").strip()
        if sp:
            return sp
        cfg_sp = getattr(getattr(self, "config", None), "system_prompt", "")
        return (cfg_sp or "").strip()

    @abstractmethod
    def generate(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
    ) -> LLMResponse:
        pass

    def stream_generate(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
        on_token: Optional[Callable[[str], None]] = None,
    ) -> LLMResponse:
        resp = self.generate(messages=messages, system_prompt=system_prompt, tools=tools)
        if on_token and resp.content and not resp.tool_calls:
            for ch in resp.content:
                on_token(ch)
        return resp


class ProviderHTTPError(RuntimeError):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = status_code


def _provider_http_error(exc: urllib.error.HTTPError, source: str) -> ProviderHTTPError:
    """Wraps an HTTPError with the provider's error envelope when available."""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
    except Exception:
        raw = ""
    detail = ""
    code = ""
    try:
        data = json.loads(raw)
    except Exception:
        data = None
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            code = str(err.get("code") or err.get("type") or "").strip()
            detail = str(err.get("message") or "").strip()
        elif err is not None:
            detail = str(err).strip()
        if not detail:
            detail = str(data.get("message") or "").strip()
        if not code:
            code = str(data.get("code") or "").strip()
    elif raw.strip():
        detail = raw.strip()
    message = f"HTTP {exc.code}"
    if code:
        message += f" [{code}]"
    if detail:
        message += f": {detail[:500]}"
    message += f" ({source})"
    return ProviderHTTPError(exc.code, message)

_TRANSIENT_HTTP_CODES = {500, 502, 503, 504}


def _post_json(
    url: str,
    payload: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
    max_retries: int = 2,
    base_delay: float = 0.2,
) -> Dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)

    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
        try:
            with cancellable_urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            if exc.code in _TRANSIENT_HTTP_CODES and attempt < max_retries:
                time.sleep(base_delay * (2 ** attempt) + random.uniform(0.0, 0.05))
                continue
            raise ProviderHTTPError(exc.code, f"HTTP {exc.code} from {url}: {err_body}") from exc
        except (urllib.error.URLError, TimeoutError, ConnectionResetError):
            if attempt < max_retries:
                time.sleep(base_delay * (2 ** attempt) + random.uniform(0.0, 0.05))
                continue
            raise
    raise RuntimeError(f"Unreachable retry state for {url}")


class GeminiProvider(BaseLLMProvider):
    """Google Gemini REST API provider with native function calling."""

    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        keys = [k.strip() for k in (config.api_key or "").split(",") if k.strip()]
        if not keys:
            raise ValueError("GEMINI_API_KEY is required for GeminiProvider.")
        self.pool = CredentialPool(keys)

    @staticmethod
    def _build_contents(messages: List[Message]) -> List[Dict[str, Any]]:
        contents: List[Dict[str, Any]] = []
        for msg in messages:
            if msg.role == "user":
                parts: List[Dict[str, Any]] = [{"text": msg.content}]
                for img in msg.images or []:
                    if img.get("data"):
                        parts.append(
                            {
                                "inlineData": {
                                    "mimeType": img.get("mime_type", "image/png"),
                                    "data": img["data"],
                                }
                            }
                        )
                contents.append({"role": "user", "parts": parts})
            elif msg.role == "assistant":
                parts: List[Dict[str, Any]] = []
                if msg.content:
                    parts.append({"text": msg.content})
                if msg.tool_calls:
                    for tc in msg.tool_calls:
                        parts.append(
                            {
                                "functionCall": {
                                    "name": tc["function"]["name"],
                                    "args": json.loads(tc["function"]["arguments"]),
                                }
                            }
                        )
                contents.append({"role": "model", "parts": parts})
            elif msg.role == "tool":
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": msg.name or "tool",
                                    "response": {"result": msg.content},
                                }
                            }
                        ],
                    }
                )
        return contents

    def generate(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
    ) -> LLMResponse:
        contents = self._build_contents(messages)

        payload: Dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": self._resolve_system_prompt(system_prompt)}]},
            "contents": contents,
            "generationConfig": {"temperature": self.config.temperature},
        }
        gemini_tools = tools.to_gemini_schemas()
        if gemini_tools:
            payload["tools"] = gemini_tools

        base = (self.config.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        data = None
        last_err = None
        for _ in range(max(1, self.pool.size())):
            key = self.pool.get_active_key()
            url = f"{base}/models/{self.config.model}:generateContent?key={key}"
            try:
                data = _post_json(url, payload)
                break
            except ProviderHTTPError as exc:
                last_err = exc
                if exc.status_code in (401, 403, 429):
                    self.pool.report_failure(key, is_rate_limit=(exc.status_code == 429))
                    continue
                raise
        if data is None:
            raise last_err or RuntimeError("All Gemini API keys failed.")

        candidates = data.get("candidates", [])
        if not candidates:
            return LLMResponse(content="لم يتم استلام استجابة من النموذج.")

        parts = candidates[0].get("content", {}).get("parts", [])
        text_chunks: List[str] = []
        tool_calls: List[ToolCall] = []
        for idx, part in enumerate(parts):
            if "text" in part:
                text_chunks.append(part["text"])
            elif "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append(
                    ToolCall(
                        id=f"call_{idx}_{fc['name']}",
                        name=fc["name"],
                        arguments=fc.get("args", {}),
                    )
                )
        usage = data.get("usageMetadata") or {}
        return LLMResponse(
            content="\n".join(text_chunks).strip(),
            tool_calls=tool_calls,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
        )



    def stream_generate(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
        on_token: Optional[Callable[[str], None]] = None,
    ) -> LLMResponse:
        # If tools are present or no callback, use non-streamed tool-calling endpoint for reliable functionCall parsing
        if not on_token:
            return self.generate(messages=messages, system_prompt=system_prompt, tools=tools)
        base = (self.config.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        payload: Dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": self._resolve_system_prompt(system_prompt)}]},
            "contents": self._build_contents(messages),
            "generationConfig": {"temperature": self.config.temperature},
        }
        gemini_tools = tools.to_gemini_schemas()
        if gemini_tools:
            payload["tools"] = gemini_tools
        raw_body = json.dumps(payload).encode("utf-8")

        last_err = None
        for _ in range(max(1, self.pool.size())):
            key = self.pool.get_active_key()
            url = f"{base}/models/{self.config.model}:streamGenerateContent?alt=sse&key={key}"
            req = urllib.request.Request(
                url, data=raw_body, headers={"Content-Type": "application/json"}, method="POST"
            )
            chunks: List[str] = []
            tool_calls: List[ToolCall] = []
            in_toks: Optional[int] = None
            out_toks: Optional[int] = None
            try:
                with cancellable_urlopen(req, timeout=60) as resp:
                    ctype = (resp.headers.get("Content-Type") or "").lower()
                    if "application/json" in ctype and "text/event-stream" not in ctype:
                        raw_json = resp.read().decode("utf-8", errors="replace")
                        if "streaming is not supported" in raw_json.lower() or '"error"' in raw_json.lower():
                            fallback_res = self.generate(messages=messages, system_prompt=system_prompt, tools=tools)
                            if fallback_res.content:
                                on_token(fallback_res.content)
                            return fallback_res
                        parsed_non_stream = json.loads(raw_json)
                        msg = (parsed_non_stream.get("choices") or [{}])[0].get("message") or {}
                        txt = msg.get("content") or ""
                        if txt:
                            on_token(txt)
                        tcs = [
                            ToolCall(
                                id=tc.get("id", f"tc_{idx}"),
                                name=(tc.get("function") or {}).get("name", ""),
                                arguments=json.loads((tc.get("function") or {}).get("arguments") or "{}"),
                            )
                            for idx, tc in enumerate(msg.get("tool_calls") or [])
                        ]
                        return LLMResponse(content=txt, tool_calls=tcs)
                    for raw_line in resp:
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line.startswith("data: "):
                            continue
                        data_str = line[6:].strip()
                        if not data_str or data_str == "[DONE]":
                            continue
                        event = json.loads(data_str)
                        um = event.get("usageMetadata") or {}
                        if "promptTokenCount" in um:
                            in_toks = um["promptTokenCount"]
                        if "candidatesTokenCount" in um:
                            out_toks = um["candidatesTokenCount"]
                        for idx, part in enumerate(
                            event.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                        ):
                            if "text" in part:
                                chunks.append(part["text"])
                                on_token(part["text"])
                            elif "functionCall" in part:
                                fc = part["functionCall"]
                                tool_calls.append(
                                    ToolCall(id=f"call_{idx}_{fc['name']}", name=fc["name"], arguments=fc.get("args", {}))
                                )
                return LLMResponse(
                    content="".join(chunks),
                    tool_calls=tool_calls,
                    input_tokens=in_toks,
                    output_tokens=out_toks,
                )
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                last_err = ProviderHTTPError(exc.code, f"HTTP {exc.code} from {url}: {err_body}")
                if exc.code in (401, 403, 429) and self.pool.size() > 1:
                    self.pool.report_failure(key, is_rate_limit=(exc.code == 429))
                    continue
                raise last_err from exc
        raise last_err or RuntimeError("All Gemini API keys failed.")


class OpenAICompatibleProvider(BaseLLMProvider):
    """OpenAI / OpenRouter / vLLM / Ollama-OpenAI compatible provider."""

    def __init__(self, config: AgentConfig, require_key: bool = True) -> None:
        self.config = config
        self.api_mode = (getattr(config, "api_mode", "auto") or "auto").strip().lower()
        if self.api_mode not in {"auto", "chat_completions", "responses"}:
            self.api_mode = "auto"
        if "jarvisai.to" in (config.base_url or "").lower():
            self.api_mode = "responses"
        keys = [k.strip() for k in (config.api_key or "").split(",") if k.strip()]
        if require_key and not keys:
            raise ValueError("OPENAI_API_KEY is required for OpenAICompatibleProvider.")
        self.pool = CredentialPool(keys)

    def generate(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
    ) -> LLMResponse:
        formatted: List[Dict[str, Any]] = [{"role": "system", "content": self._resolve_system_prompt(system_prompt)}]
        for msg in messages:
            if msg.role == "user" and msg.images:
                parts: List[Dict[str, Any]] = [{"type": "text", "text": msg.content}]
                for img in msg.images:
                    if img.get("data"):
                        mime = img.get("mime_type", "image/png")
                        parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{img['data']}"}})
                formatted.append({"role": "user", "content": parts})
            else:
                d = msg.to_dict()
                d.pop("images", None)
                formatted.append(d)

        payload: Dict[str, Any] = {
            "model": self.config.model,
            "messages": formatted,
            "temperature": self.config.temperature,
            "max_completion_tokens": self.config.max_completion_tokens,
        }
        schemas = tools.to_openai_schemas()
        if schemas:
            payload["tools"] = schemas

        base = (self.config.base_url or "https://api.openai.com/v1").rstrip("/")
        if self.api_mode == "responses":
            return self._generate_responses(messages, system_prompt, tools, base)
        data = None
        last_err = None
        attempts = max(1, self.pool.size())
        for _ in range(attempts):
            key = self.pool.get_active_key()
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            try:
                for service_retry in range(3):
                    data = _post_json(f"{base}/chat/completions", payload, headers=headers)
                    if isinstance(data, dict) and data.get("choices"):
                        break
                    err_obj = data.get("error", {}) if isinstance(data, dict) else {}
                    err_text = (err_obj.get("message", "") if isinstance(err_obj, dict) else str(err_obj)).lower()
                    err_code = str(data.get("code", "")).lower() if isinstance(data, dict) else ""
                    transient = (
                        "service failed" in err_text
                        or "temporarily unavailable" in err_text
                        or err_code in ("server_error", "service_unavailable", "internal_error")
                    )
                    if not transient or service_retry == 2:
                        break
                    time.sleep(0.25 * (2 ** service_retry))
                break
            except ProviderHTTPError as exc:
                last_err = exc
                if self.api_mode == "auto" and exc.status_code in (404, 405):
                    result = self._generate_responses(messages, system_prompt, tools, base)
                    self.api_mode = "responses"
                    return result
                if exc.code in (401, 403, 429) and self.pool.size() > 1:
                    self.pool.report_failure(key, is_rate_limit=(exc.code == 429))
                    continue
                raise
        if data is None:
            raise last_err or RuntimeError("All OpenAI API keys failed.")
        if self.api_mode == "auto" and isinstance(data, dict) and not data.get("choices"):
            error = data.get("error") or {}
            error_text = str(error.get("message", "") if isinstance(error, dict) else error).lower()
            if any(term in error_text for term in ("chat/completions", "unknown endpoint", "not found", "unsupported endpoint", "use /responses")):
                try:
                    result = self._generate_responses(messages, system_prompt, tools, base)
                    self.api_mode = "responses"
                    return result
                except ProviderHTTPError:
                    pass
        if not isinstance(data, dict) or not data.get("choices"):
            err = data.get("error", {}) if isinstance(data, dict) else {}
            if isinstance(data, dict):
                if isinstance(err, dict):
                    details = data.get("details", {})
                    detail_message = details.get("message", "") if isinstance(details, dict) else ""
                    message = err.get("message") or detail_message or str(err)
                else:
                    message = str(err or data.get("message", "empty response"))
            else:
                message = str(data or "empty response")
            code = data.get("code", "") if isinstance(data, dict) else ""
            label = f" ({code})" if code else ""
            if isinstance(data, dict) and isinstance(data.get("details"), dict):
                details = data["details"]
                if details.get("required_credits") is not None and details.get("max_credits") is not None:
                    label += f" [required {details['required_credits']} of {details['max_credits']} credits]"
            raise RuntimeError(f"LLM API returned an error envelope{label}: {message[:500]}")
        choice_record = data["choices"][0]
        choice = choice_record.get("message") or {}
        content = choice.get("content") or ""
        parsed_calls: List[ToolCall] = []
        for tc in choice.get("tool_calls", []) or []:
            fn = tc.get("function", {})
            name = fn.get("name", "unknown_tool")
            raw_args = fn.get("arguments", "{}")
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except (TypeError, json.JSONDecodeError) as exc:
                finish = choice_record.get("finish_reason", "unknown")
                raise RuntimeError(
                    f"Malformed arguments for tool '{name}' (finish_reason={finish}); "
                    "raise AGENT_MAX_COMPLETION_TOKENS and retry the task."
                ) from exc
            if not isinstance(args, dict):
                raise RuntimeError(f"Arguments for tool '{name}' must be a JSON object.")
            parsed_calls.append(
                ToolCall(
                    id=tc.get("id", name),
                    name=name,
                    arguments=args,
                )
            )
        usage = data.get("usage") or {}
        return LLMResponse(
            content=content,
            tool_calls=parsed_calls,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
        )

    def _generate_responses(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
        base: str,
        on_token: Optional[Callable[[str], None]] = None,
    ) -> LLMResponse:
        try:
            return self._generate_responses_inner(
                messages, system_prompt, tools, base, on_token=on_token
            )
        except urllib.error.HTTPError as exc:
            raise _provider_http_error(exc, f"{base}/responses") from exc

    def _generate_responses_inner(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
        base: str,
        on_token: Optional[Callable[[str], None]] = None,
    ) -> LLMResponse:
        input_items: List[Dict[str, Any]] = []
        for msg in messages:
            if msg.role == "tool":
                input_items.append({"type": "function_call_output", "call_id": msg.tool_call_id or "", "output": msg.content})
            elif msg.role == "assistant" and msg.tool_calls:
                if msg.content:
                    input_items.append({"role": "assistant", "content": msg.content})
                for call in msg.tool_calls:
                    fn = call.get("function", {})
                    input_items.append({"type": "function_call", "call_id": call.get("id", ""), "name": fn.get("name", ""), "arguments": fn.get("arguments", "{}")})
            else:
                content: Any = msg.content
                if msg.role == "user" and msg.images:
                    content = [{"type": "input_text", "text": msg.content}]
                    for img in msg.images:
                        if img.get("data"):
                            mime = img.get("mime_type", "image/png")
                            content.append({"type": "input_image", "image_url": f"data:{mime};base64,{img['data']}"})
                input_items.append({"role": "assistant" if msg.role == "assistant" else "user", "content": content})

        payload: Dict[str, Any] = {
            "model": self.config.model,
            "instructions": self._resolve_system_prompt(system_prompt),
            "input": input_items,
            "max_output_tokens": self.config.max_completion_tokens,
            "stream": True,
        }
        schemas = tools.to_openai_schemas()
        if schemas:
            payload["tools"] = [
                {"type": "function", "name": s["function"]["name"], "description": s["function"].get("description", ""), "parameters": s["function"].get("parameters", {"type": "object"})}
                for s in schemas
            ]
        key = self.pool.get_active_key()
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        if "jarvisai.to" in base.lower():
            headers["X-OpenAI-Actor-Authorization"] = "local-image-extension"
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        req_headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
            "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
            **headers,
        }
        req = urllib.request.Request(f"{base}/responses", data=body, headers=req_headers, method="POST")
        chunks: List[str] = []
        final_response: Dict[str, Any] = {}
        streamed_calls: Dict[str, Dict[str, Any]] = {}
        item_call_ids: Dict[str, str] = {}
        timing = StreamTiming(len(body))
        request_timeout = float(getattr(self.config, "request_timeout", 45.0) or 45.0)
        with timing, cancellable_urlopen(req, timeout=request_timeout) as resp:
            timing.mark("headers_ms")
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "json" in content_type and "event-stream" not in content_type:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    final_response = json.loads(raw)
                    if final_response.get("error") or final_response.get("status") in ("failed", "incomplete", "cancelled"):
                        raise RuntimeError("Responses API returned an unsuccessful response.")
                    timing.completed = True
                    timing.mark("first_event_ms")
                except json.JSONDecodeError as exc:
                    raise RuntimeError("Responses API returned invalid JSON.") from exc
            else:
                for raw_line in resp:
                    check_cancelled()
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    event_data = line[5:].strip()
                    if not event_data or event_data == "[DONE]":
                        continue
                    try:
                        event = json.loads(event_data)
                    except json.JSONDecodeError:
                        continue
                    event_type = event.get("type", "")
                    timing.mark("first_event_ms")
                    if event_type == "response.output_text.delta":
                        delta = event.get("delta", "")
                        timing.mark("first_output_ms")
                        timing.text_chars += len(delta)
                        chunks.append(delta)
                        if on_token and delta:
                            on_token(delta)
                    elif event_type == "response.output_item.added":
                        item = event.get("item") or {}
                        if item.get("type") == "function_call":
                            call_id = item.get("call_id") or item.get("id") or ""
                            item_call_ids[item.get("id", call_id)] = call_id
                            streamed_calls[call_id] = {**item, "arguments": item.get("arguments", "")}
                            timing.mark("first_output_ms")
                            timing.tool(call_id, item.get("name", ""))
                    elif event_type == "response.function_call_arguments.delta":
                        call_id = event.get("call_id") or item_call_ids.get(event.get("item_id", ""), event.get("item_id", ""))
                        entry = streamed_calls.setdefault(call_id, {"type": "function_call", "call_id": call_id, "name": event.get("name", ""), "arguments": ""})
                        entry["arguments"] += event.get("delta", "")
                        timing.argument_chars += len(event.get("delta", ""))
                        timing.mark("first_arguments_ms")
                        timing.mark("first_output_ms")
                        timing.tool(call_id, entry.get("name", ""))
                    elif event_type == "response.output_item.done":
                        item = event.get("item") or {}
                        if item.get("type") == "function_call":
                            call_id = item.get("call_id") or item.get("id") or ""
                            streamed_calls[call_id] = item
                            timing.tool(call_id, item.get("name", ""))
                    elif event_type == "response.completed":
                        final_response = event.get("response") or {}
                        if final_response.get("status") in ("failed", "incomplete", "cancelled"):
                            raise RuntimeError("Responses API did not complete successfully.")
                        timing.completed = True
                        # Some Responses gateways keep the HTTP stream open after the
                        # terminal event. Stop reading here so the agent can finalize
                        # the turn and the UI receives its `done` event immediately.
                        break
                    elif event_type == "error" or event_type == "response.failed":
                        err = event.get("error") or (event.get("response") or {}).get("error") or {}
                        raise RuntimeError(str(err.get("message") if isinstance(err, dict) else err or "Responses API request failed."))
        if not timing.completed:
            raise RuntimeError("Responses API stream ended before completion; no tools were executed.")
        output_items = final_response.get("output", []) or list(streamed_calls.values())
        calls: List[ToolCall] = []
        fallback_text: List[str] = []
        for item in output_items:
            if item.get("type") == "message":
                for part in item.get("content", []) or []:
                    if part.get("type") in {"output_text", "text"}:
                        text = part.get("text", "")
                        if text:
                            fallback_text.append(text)
            elif item.get("type") == "function_call":
                raw_args = item.get("arguments", "{}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError as exc:
                    raise RuntimeError(f"Malformed arguments for tool '{item.get('name', 'unknown_tool')}'.") from exc
                if not isinstance(args, dict):
                    raise RuntimeError(f"Arguments for tool '{item.get('name', 'unknown_tool')}' must be a JSON object.")
                calls.append(ToolCall(id=item.get("call_id", item.get("id", "")), name=item.get("name", "unknown_tool"), arguments=args))
        if not chunks and fallback_text:
            chunks.extend(fallback_text)
            if on_token:
                for text in fallback_text:
                    on_token(text)
        usage = final_response.get("usage") or {}
        return LLMResponse(content="".join(chunks), tool_calls=calls, input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"))



    def stream_generate(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
        on_token: Optional[Callable[[str], None]] = None,
    ) -> LLMResponse:
        if not on_token:
            return self.generate(messages=messages, system_prompt=system_prompt, tools=tools)
        if self.api_mode == "responses":
            base = (self.config.base_url or "https://api.openai.com/v1").rstrip("/")
            return self._generate_responses(messages, system_prompt, tools, base, on_token=on_token)
        formatted: List[Dict[str, Any]] = [{"role": "system", "content": self._resolve_system_prompt(system_prompt)}]
        for msg in messages:
            formatted.append(msg.to_dict())
        payload: Dict[str, Any] = {
            "model": self.config.model,
            "messages": formatted,
            "temperature": self.config.temperature,
            "stream": True,
        }
        schemas = tools.to_openai_schemas()
        if schemas:
            payload["tools"] = schemas
        base = (self.config.base_url or "https://api.openai.com/v1").rstrip("/")
        raw_body = json.dumps(payload).encode("utf-8")
        last_err = None
        attempts = max(1, self.pool.size())
        for _ in range(attempts):
            key = self.pool.get_active_key()
            headers = {"Content-Type": "application/json"}
            if key:
                headers["Authorization"] = f"Bearer {key}"
            req = urllib.request.Request(
                f"{base}/chat/completions",
                data=raw_body,
                headers=headers,
                method="POST",
            )
            chunks: List[str] = []
            tc_acc: Dict[int, Dict[str, str]] = {}
            in_toks: Optional[int] = None
            out_toks: Optional[int] = None
            request_timeout = float(getattr(self.config, "request_timeout", 45.0) or 45.0)
            try:
                with cancellable_urlopen(req, timeout=request_timeout) as resp:
                    ctype = (resp.headers.get("Content-Type") or "").lower()
                    if "application/json" in ctype and "text/event-stream" not in ctype:
                        raw_json = resp.read().decode("utf-8", errors="replace")
                        if "streaming is not supported" in raw_json.lower() or '"error"' in raw_json.lower():
                            fallback_res = self.generate(messages=messages, system_prompt=system_prompt, tools=tools)
                            if fallback_res.content:
                                on_token(fallback_res.content)
                            return fallback_res
                        parsed_non_stream = json.loads(raw_json)
                        msg = (parsed_non_stream.get("choices") or [{}])[0].get("message") or {}
                        txt = msg.get("content") or ""
                        if txt:
                            on_token(txt)
                        tcs = [
                            ToolCall(
                                id=tc.get("id", f"tc_{idx}"),
                                name=(tc.get("function") or {}).get("name", ""),
                                arguments=json.loads((tc.get("function") or {}).get("arguments") or "{}"),
                            )
                            for idx, tc in enumerate(msg.get("tool_calls") or [])
                        ]
                        return LLMResponse(content=txt, tool_calls=tcs)
                    for raw_line in resp:
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line.startswith("data: "):
                            continue
                        data_str = line[6:].strip()
                        if data_str == "[DONE]":
                            break
                        event = json.loads(data_str)
                        usage = event.get("usage") or {}
                        if "prompt_tokens" in usage:
                            in_toks = usage["prompt_tokens"]
                        if "completion_tokens" in usage:
                            out_toks = usage["completion_tokens"]
                        choices = event.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta", {})
                        if delta.get("content"):
                            chunks.append(delta["content"])
                            on_token(delta["content"])
                        for tc in delta.get("tool_calls", []) or []:
                            idx = tc.get("index", 0)
                            entry = tc_acc.setdefault(idx, {"id": tc.get("id", f"tc_{idx}"), "name": "", "arguments": ""})
                            if tc.get("id"):
                                entry["id"] = tc["id"]
                            fn = tc.get("function", {})
                            if fn.get("name"):
                                entry["name"] += fn["name"]
                            if fn.get("arguments"):
                                entry["arguments"] += fn["arguments"]
                parsed_calls = [
                    ToolCall(id=v["id"], name=v["name"], arguments=json.loads(v["arguments"] or "{}"))
                    for _, v in sorted(tc_acc.items())
                ]
                return LLMResponse(
                    content="".join(chunks),
                    tool_calls=parsed_calls,
                    input_tokens=in_toks,
                    output_tokens=out_toks,
                )
            except urllib.error.HTTPError as exc:
                last_err = _provider_http_error(exc, f"{base}/chat/completions")
                if self.api_mode == "auto" and exc.code in (404, 405):
                    result = self._generate_responses(messages, system_prompt, tools, base)
                    self.api_mode = "responses"
                    if result.content:
                        on_token(result.content)
                    return result
                if exc.code in (401, 403, 429) and self.pool.size() > 1:
                    self.pool.report_failure(key, is_rate_limit=(exc.code == 429))
                    continue
                raise last_err from exc
        raise last_err or RuntimeError("All OpenAI API keys failed.")


class MockLLMProvider(BaseLLMProvider):
    """Deterministic mock provider for offline testing and demos."""

    def __init__(
        self,
        handler: Optional[Callable[[List[Message], str, ToolRegistry], LLMResponse]] = None,
    ) -> None:
        self.handler = handler

    def generate(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
    ) -> LLMResponse:
        if "[session_title]" in (system_prompt or ""):
            last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
            compact = " ".join(str(last_user or "").split())[:80]
            return LLMResponse(content=compact or "محادثة")
        if self.handler:
            return self.handler(messages, system_prompt, tools)
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        return LLMResponse(content=f"[Mock Response] تم استلام رسالتك: {last_user}")




class LiteLLMProvider(BaseLLMProvider):
    """Unified 100+ LLM provider via LiteLLM (Claude, DeepSeek, Groq, Mistral, etc.)."""

    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        try:
            import litellm  # noqa: F401
        except ImportError as exc:
            raise ImportError(
                "LiteLLMProvider requires litellm: pip install litellm"
            ) from exc

    def generate(
        self,
        messages: List[Message],
        system_prompt: str,
        tools: ToolRegistry,
    ) -> LLMResponse:
        import litellm

        formatted: List[Dict[str, Any]] = [{"role": "system", "content": self._resolve_system_prompt(system_prompt)}]
        for msg in messages:
            d = msg.to_dict()
            d.pop("images", None)
            formatted.append(d)

        kwargs: Dict[str, Any] = {
            "model": self.config.model,
            "messages": formatted,
            "temperature": self.config.temperature,
        }
        if self.config.api_key:
            kwargs["api_key"] = self.config.api_key
        if self.config.base_url:
            kwargs["api_base"] = self.config.base_url
        schemas = tools.to_openai_schemas()
        if schemas:
            kwargs["tools"] = schemas

        resp = litellm.completion(**kwargs)
        msg_obj = resp.choices[0].message
        content = getattr(msg_obj, "content", None) or ""
        parsed_calls: List[ToolCall] = []
        for tc in getattr(msg_obj, "tool_calls", None) or []:
            fn = tc.function
            raw_args = getattr(fn, "arguments", "{}")
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            parsed_calls.append(ToolCall(id=getattr(tc, "id", fn.name), name=fn.name, arguments=args))
        usage = getattr(resp, "usage", None)
        return LLMResponse(
            content=content,
            tool_calls=parsed_calls,
            input_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
            output_tokens=getattr(usage, "completion_tokens", None) if usage else None,
        )


def create_llm_provider(config: AgentConfig) -> BaseLLMProvider:
    provider = config.provider.lower().strip()
    if provider == "gemini":
        return GeminiProvider(config)
    if provider == "openai":
        return OpenAICompatibleProvider(config, require_key=True)
    if provider == "litellm":
        return LiteLLMProvider(config)
    if provider == "ollama":
        if not config.base_url:
            config.base_url = "http://localhost:11434/v1"
        return OpenAICompatibleProvider(config, require_key=False)
    if provider == "mock":
        return MockLLMProvider()
    raise ValueError(f"Unsupported provider: {config.provider}")
