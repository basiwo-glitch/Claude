"""Minimal, read-only MCP server logic (JSON-RPC 2.0, Streamable HTTP, JSON responses).

Used by LIFE//OS: the user adds the URL ``https://<domain>/mcp/<LIFEOS_MCP_TOKEN>`` as a custom
connector in claude.ai, and the LIFE//OS page reads the live status through it.

Pure Python without third-party imports, so the protocol part can be tested anywhere.
Only read tools are offered; there is no tool that changes anything in the trading system.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable

log = logging.getLogger("lifeos-mcp")

SUPPORTED_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "lifeos-live", "title": "LIFE OS Live", "version": "1.0.0"}
INSTRUCTIONS = ("Read-only live status of the user's own AI paper-trading system (virtual money, no real "
                "orders). Values come straight from the trading database at the time of the call. "
                "LIFE//OS tools (if present) give access to the user's own life dashboard: lifeos_overview for current data, "
                "lifeos_notes + lifeos_note_pages for photographed class notes (e.g. exam prep), lifeos_add_project / lifeos_project_log / lifeos_add_milestone for his projects, and lifeos_add_* / "
                "lifeos_complete_task to create entries the user asked for (exams, homework, events, grades, flashcards). "
                "Only write what the user asked for; dates as YYYY-MM-DD, school year in Germany (NRW), points 0–15.")


class Tool:
    def __init__(self, name: str, title: str, description: str, fn: Callable[[dict], Any],
                 input_schema: dict | None = None, writes: bool = False):
        self.name, self.title, self.description, self.fn, self.writes = name, title, description, fn, writes
        self.input_schema = input_schema or {"type": "object", "properties": {}, "additionalProperties": False}

    def spec(self) -> dict:
        return {"name": self.name, "title": self.title, "description": self.description,
                "inputSchema": self.input_schema,
                "annotations": {"readOnlyHint": not self.writes, "destructiveHint": False, "idempotentHint": not self.writes,
                                "openWorldHint": False}}


def _err(mid, code: int, msg: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": msg}}


def handle(msg: Any, tools: list[Tool]) -> dict | None:
    """Handle one JSON-RPC message. Returns the response, or None for notifications/responses."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _err(None, -32600, "Invalid Request")
    mid, method = msg.get("id"), msg.get("method")
    if method is None:          # a response from the client (we never send requests) -> ignore
        return None
    if "id" not in msg:         # notification (e.g. notifications/initialized) -> no answer
        return None
    params = msg.get("params") or {}
    if method == "initialize":
        want = params.get("protocolVersion")
        ver = want if want in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[1]
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": ver, "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [t.spec() for t in tools]}}
    if method == "tools/call":
        name = params.get("name")
        tool = next((t for t in tools if t.name == name), None)
        if tool is None:
            return _err(mid, -32602, f"Unknown tool: {name}")
        try:
            data = tool.fn(params.get("arguments") or {})
        except Exception as e:  # report as tool error, never crash the endpoint
            log.exception("tool %s failed", name)
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": f"Fehler: {type(e).__name__}: {e}"}], "isError": True}}
        extra = []
        if isinstance(data, dict) and "_content" in data:   # tools may attach extra MCP content (e.g. images)
            data = dict(data)
            extra = data.pop("_content") or []
        text = json.dumps(data, ensure_ascii=False, default=str)
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "content": [{"type": "text", "text": text}] + extra, "structuredContent": data, "isError": False}}
    if method in ("resources/list", "prompts/list"):
        key = method.split("/")[0]
        return {"jsonrpc": "2.0", "id": mid, "result": {key: []}}
    return _err(mid, -32601, f"Method not found: {method}")


def handle_body(body: Any, tools: list[Tool]) -> tuple[int, Any]:
    """Handle a POST body (single message or batch). Returns (http_status, json_or_None)."""
    if isinstance(body, list):
        out = [r for r in (handle(m, tools) for m in body) if r is not None]
        return (200, out) if out else (202, None)
    r = handle(body, tools)
    return (200, r) if r is not None else (202, None)
