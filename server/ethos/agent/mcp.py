"""Lightweight Model Context Protocol (MCP) stdio JSON-RPC 2.0 client (zero external deps)."""

import json
import subprocess
from typing import Any, Dict, List, Optional

from .backends import build_safe_env
from .tools import ToolRegistry


class MCPStdioClient:
    """Connects to an MCP server over stdio, discovers tools, and executes them."""

    def __init__(self, command: List[str], cwd: Optional[str] = None) -> None:
        self.command = command
        self.cwd = cwd
        self._proc: Optional[subprocess.Popen[str]] = None
        self._req_id = 0

    def start(self) -> Dict[str, Any]:
        self._proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=self.cwd,
            env=build_safe_env(),
        )
        return self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "general-ai-agent", "version": "2.0"},
            },
        )

    def _request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self._proc or not self._proc.stdin or not self._proc.stdout:
            raise RuntimeError("MCP process is not started.")
        self._req_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._req_id,
            "method": method,
            "params": params or {},
        }
        self._proc.stdin.write(json.dumps(payload) + "\n")
        self._proc.stdin.flush()
        line = self._proc.stdout.readline()
        if not line:
            err = self._proc.stderr.read() if self._proc.stderr else ""
            raise RuntimeError(f"MCP server closed unexpectedly: {err}")
        resp = json.loads(line)
        if "error" in resp:
            raise RuntimeError(f"MCP error: {resp['error']}")
        return resp.get("result", {})

    def list_tools(self) -> List[Dict[str, Any]]:
        result = self._request("tools/list")
        return result.get("tools", [])

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        content = result.get("content", [])
        texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        if texts:
            return "\n".join(texts)
        return json.dumps(result, ensure_ascii=False)

    def register_into(self, registry: ToolRegistry, prefix: str = "mcp") -> List[str]:
        registered: List[str] = []
        for tool_meta in self.list_tools():
            remote_name = tool_meta["name"]
            local_name = f"{prefix}_{remote_name}"
            desc = tool_meta.get("description", f"MCP tool {remote_name}")

            def _make_runner(r_name: str):
                def _runner(**kwargs: Any) -> str:
                    return self.call_tool(r_name, kwargs)
                return _runner

            fn = _make_runner(remote_name)
            fn.__name__ = local_name
            registry.register(fn, name=local_name, description=desc)
            # Preserve exact MCP inputSchema if provided
            if "inputSchema" in tool_meta:
                registry._tools[local_name].parameters = tool_meta["inputSchema"]
            registered.append(local_name)
        return registered

    def close(self) -> None:
        if self._proc:
            for stream in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if stream:
                    stream.close()
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None
