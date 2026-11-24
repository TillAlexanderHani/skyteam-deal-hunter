"""Minimal MCP (Streamable HTTP, JSON-RPC) client — no SDK dependency."""
from __future__ import annotations

import json
import time

import requests


class MCPError(RuntimeError):
    pass


class MCPClient:
    def __init__(self, url: str, timeout: int = 90, retries: int = 3):
        self.url = url
        self.timeout = timeout
        self.retries = retries
        self._id = 0
        self._sid: str | None = None
        self._http = requests.Session()
        self._http.headers.update({
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "User-Agent": "skyteam-deal-hunter/0.1",
        })
        self._rpc("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "skyteam-deal-hunter", "version": "0.1"},
        })
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, payload: dict):
        headers = {"Mcp-Session-Id": self._sid} if self._sid else {}
        r = self._http.post(self.url, json=payload, headers=headers, timeout=self.timeout)
        self._sid = r.headers.get("Mcp-Session-Id", self._sid)
        r.raise_for_status()
        if not r.text.strip():
            return None
        if "text/event-stream" in r.headers.get("Content-Type", ""):
            msg = None
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    data = json.loads(line[5:].strip())
                    if "id" in data:
                        msg = data
            return msg
        return r.json()

    def _rpc(self, method: str, params: dict | None = None):
        last: Exception | None = None
        for attempt in range(self.retries):
            self._id += 1
            try:
                msg = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
                if msg is None:
                    raise MCPError(f"{method}: empty response")
                if "error" in msg:
                    raise MCPError(f"{method}: {msg['error']}")
                return msg["result"]
            except requests.HTTPError as e:
                last = e
                code = e.response.status_code if e.response is not None else 0
                if code == 429:  # rate limited: honour Retry-After (capped)
                    try:
                        wait = float(e.response.headers.get("Retry-After", 10))
                    except ValueError:
                        wait = 10
                    time.sleep(min(max(wait, 2), 30))
                    continue
                if 400 <= code < 500:
                    break  # blocked / bad request: retrying will not help
                time.sleep(2 * (attempt + 1))
            except (requests.RequestException, MCPError) as e:
                last = e
                time.sleep(2 * (attempt + 1))
        raise MCPError(str(last))

    def call(self, tool: str, args: dict):
        """Call a tool and return its structured payload (dict) or raw text."""
        res = self._rpc("tools/call", {"name": tool, "arguments": args})
        if res.get("isError"):
            text = " ".join(c.get("text", "") for c in res.get("content", []))
            raise MCPError(f"{tool}: {text[:500]}")
        if res.get("structuredContent") is not None:
            return res["structuredContent"]
        text = "".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
