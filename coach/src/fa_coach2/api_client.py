"""fa-api over HTTP, the coach's only way to MFP and Hevy.

The sync reads come from the api's REST endpoints (`api_url`); the MFP and
Hevy tools from its MCP servers (`tools_url`/<server>/mcp, stateless
streamable HTTP with JSON responses). Every tool call is one JSON-RPC POST,
never sent again: MFP writes aren't idempotent."""

import datetime
import json
from typing import Any

import httpx

# The api reads MFP day by day (two requests per day), so a 4-week chunk can
# take a few minutes.
READ_TIMEOUT = httpx.Timeout(600.0, connect=10.0)
# A tool call: an MFP write is a read, one POST and a read-back on the api's side.
TOOL_TIMEOUT = httpx.Timeout(180.0, connect=10.0)


class HttpApiClient:
    def __init__(self, api_url: str, tools_url: str):
        self.api_url = api_url.rstrip("/")
        self.tools_url = tools_url.rstrip("/")

    async def mfp_days(self, start: datetime.date, end: datetime.date, fast: bool = False) -> list[dict[str, Any]]:
        """`GET /api/sync/mfp`: one record per day, oldest first; a day that failed has `error` set.
        `fast`: totals from the diary entries without the diary page (`complete` null)."""
        return (await self._get("/api/sync/mfp", start, end, fast=fast))["days"]

    async def hevy_sessions(self, start: datetime.date, end: datetime.date) -> list[dict[str, Any]]:
        """`GET /api/sync/hevy`: the sessions in the range."""
        return (await self._get("/api/sync/hevy", start, end))["sessions"]

    async def list_tools(self, server: str) -> list[dict[str, Any]]:
        """MCP `tools/list` of the api's "mfp" or "hevy" server."""
        return (await self._rpc(server, "tools/list", {}))["tools"]

    async def call_tool(self, server: str, name: str, args: dict[str, Any]) -> Any:
        """One MCP `tools/call`: the tool's JSON result (or its text if it
        isn't JSON). Raises on an MCP or HTTP error."""
        result = await self._rpc(server, "tools/call", {"name": name, "arguments": args})
        text = "\n".join(c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text")
        if result.get("isError"):
            raise RuntimeError(f"api {name}: {text.strip()[:500]}")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    async def _rpc(self, server: str, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """One JSON-RPC POST, no MCP session (no initialize round trip) and no
        retry (`retries=0` only concerns connecting; httpx never resends)."""
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        transport = httpx.AsyncHTTPTransport(retries=0)
        async with httpx.AsyncClient(timeout=TOOL_TIMEOUT, transport=transport) as client:
            resp = await client.post(f"{self.tools_url}/{server}/mcp", json=body,
                                     headers={"Accept": "application/json, text/event-stream"})
        if resp.status_code >= 400:
            raise RuntimeError(f"api {server} {method}: {resp.status_code} {resp.reason_phrase}")
        data = resp.json()
        if "error" in data:
            raise RuntimeError(f"api {server} {method}: {data['error'].get('message')}")
        return data["result"]

    async def _get(self, path: str, start: datetime.date, end: datetime.date, fast: bool = False) -> dict[str, Any]:
        params = {"start": start.isoformat(), "end": end.isoformat()} | ({"fast": "1"} if fast else {})
        async with httpx.AsyncClient(timeout=READ_TIMEOUT) as client:
            resp = await client.get(self.api_url + path, params=params)
        if resp.status_code >= 400:
            detail = None
            if resp.headers.get("content-type", "").startswith("application/json"):
                detail = resp.json().get("detail")
            raise RuntimeError(f"api {path}: {resp.status_code} {detail or resp.reason_phrase}")
        return resp.json()
