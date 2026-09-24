"""Dual MCP/TTIC loopback fixture with identical echo/add tools (Phase 5 Sprint 3 Task 6).

Headless and in-process: the MCP side is an injected fake SDK session and the
TTIC side is an injected fake connection. Both expose byte-identical tool
schemas and the same ``fixture://info`` resource so McpProvider and
TticProvider normalize to equal descriptors, fingerprints, and results.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any


ECHO_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
}

ADD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
    "required": ["a", "b"],
}

INFO_PAYLOAD: dict[str, Any] = {"name": "dual-fixture", "version": "1"}
INFO_TEXT: str = json.dumps(INFO_PAYLOAD, sort_keys=True)
INFO_URI: str = "fixture://info"
INFO_MIME: str = "application/json"


class _FakeMcpSession:
    """Minimal fake of the MCP ClientSession surface McpProvider touches."""

    tools: bool = True
    resources: bool = True
    capabilities: Any = SimpleNamespace(tools=True, resources=True)

    async def discover(self) -> Any:
        """Return the required revision probe result."""
        return SimpleNamespace(supported_versions=["2026-07-28"])

    async def list_tools(self) -> Any:
        """Return echo/add tool entries."""
        return SimpleNamespace(
            tools=[
                SimpleNamespace(
                    name="echo",
                    description="Echo text back in text content only",
                    inputSchema=dict(ECHO_SCHEMA),
                ),
                SimpleNamespace(
                    name="add",
                    description="Add two numbers",
                    inputSchema=dict(ADD_SCHEMA),
                ),
            ]
        )

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        """Execute echo/add and return SDK-shaped results."""
        if name == "echo":
            text = str(arguments.get("text", ""))
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text=text)],
                structuredContent=None,
                isError=False,
            )
        if name == "add":
            total = float(arguments.get("a", 0)) + float(arguments.get("b", 0))
            if total.is_integer():
                total = int(total)
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text=str(total))],
                structuredContent={"sum": total},
                isError=False,
            )
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="unknown tool")],
            structuredContent=None,
            isError=True,
        )

    async def list_resources(self) -> Any:
        """Return the single fixture://info resource entry."""
        return SimpleNamespace(
            resources=[
                SimpleNamespace(uri=INFO_URI, name="info", mimeType=INFO_MIME),
            ]
        )

    async def read_resource(self, uri: str) -> Any:
        """Return the fixture://info content."""
        return SimpleNamespace(
            contents=[SimpleNamespace(uri=uri, mimeType=INFO_MIME, text=INFO_TEXT)],
        )


class _FakeTticConnection:
    """Minimal fake of the TticConnection.request surface TticProvider touches."""

    async def request(self, method: str, params: dict[str, Any], timeout_ms: int) -> Any:
        """Answer tools/* and resources/* requests with dual-fixture data."""
        if method == "tools/list":
            return {
                "tools": [
                    {
                        "name": "echo",
                        "description": "Echo text back in text content only",
                        "inputSchema": dict(ECHO_SCHEMA),
                    },
                    {
                        "name": "add",
                        "description": "Add two numbers",
                        "inputSchema": dict(ADD_SCHEMA),
                    },
                ]
            }
        if method == "tools/call":
            name = params.get("name", "")
            arguments = params.get("arguments", {})
            if name == "echo":
                text = str(arguments.get("text", ""))
                return {"content": [{"type": "text", "text": text}]}
            if name == "add":
                total = float(arguments.get("a", 0)) + float(arguments.get("b", 0))
                if total.is_integer():
                    total = int(total)
                return {
                    "content": [{"type": "text", "text": str(total)}],
                    "structured": {"sum": total},
                }
            raise RuntimeError("unknown tool: " + str(name))
        if method == "resources/list":
            return {
                "resources": [
                    {"uri": INFO_URI, "name": "info", "mimeType": INFO_MIME},
                ]
            }
        if method == "resources/read":
            return {
                "contents": [
                    {"uri": INFO_URI, "mimeType": INFO_MIME, "text": INFO_TEXT},
                ]
            }
        raise RuntimeError("unknown method: " + str(method))

    async def close(self) -> None:
        """No-op close for the in-process connection."""
        return None


class DualFixtureServer:
    """In-process dual fixture serving identical tools over MCP and TTIC."""

    def __init__(self) -> None:
        """Create the fake MCP session and fake TTIC connection."""
        self._session = _FakeMcpSession()
        self._connection = _FakeTticConnection()

    async def start(self) -> DualFixtureServer:
        """Start the fixture (in-process; nothing to bind)."""
        return self

    async def stop(self) -> None:
        """Stop the fixture (in-process; nothing to tear down)."""
        return None

    def mcp_session_factory(self, endpoint: Any) -> Any:
        """Return an async context manager yielding (session, None)."""
        session = self._session

        @asynccontextmanager
        async def _ctx() -> Any:
            yield (session, None)

        return _ctx()

    @property
    def ttic_connection(self) -> _FakeTticConnection:
        """Return the in-process TTIC connection."""
        return self._connection
