"""Canonical loopback InstrumentProvider test doubles (Phase 10 Sprint 2 Task 5).

Pure in-memory doubles with zero network I/O. Exports LoopbackMcpProvider,
LoopbackTticProvider, and FakeInstrumentProvider (= LoopbackMcpProvider alias).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from taketurn.instrument.models import (
    ContentBlock,
    JsonValue,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    ToolDescriptor,
    ToolResult,
)

__all__ = ["FakeInstrumentProvider", "LoopbackMcpProvider", "LoopbackTticProvider"]


def _text_result(
    text: str, structured: dict[str, JsonValue] | None, is_error: bool = False
) -> ToolResult:
    """Build a ToolResult with a single text ContentBlock.

    Args:
        text: Text payload for the single content block.
        structured: Structured payload, or None for text-only results.
        is_error: Whether the result signals a tool error.

    Returns:
        ToolResult with one text block and the given structured payload.
    """
    return ToolResult(content=(ContentBlock(text=text),), structured=structured, is_error=is_error)


class LoopbackMcpProvider:
    """In-memory MCP-flavored InstrumentProvider double.

    Pure in-memory test double with zero network I/O.

    Attributes:
        provider_kind: Provider kind string ("mcp").
        connected: Whether connect has been called without close.
        closed: Whether close has been called.
        connect_calls: Number of connect calls observed.
        close_calls: Number of close calls observed.
        call_history: Ordered (name, arguments) record of call_tool calls.
    """

    provider_kind = "mcp"

    def __init__(
        self,
        initial_tools: list[ToolDescriptor] | None = None,
        initial_resources: list[ResourceDescriptor] | None = None,
        initial_contents: dict[str, ResourceContent] | None = None,
        custom_handlers: dict[str, Callable[[Mapping[str, Any]], Awaitable[ToolResult]]]
        | None = None,
        server_name: str = "loopback-mcp",
        server_version: str = "1.0.0",
        protocol_version: str = "2024-11-05",
    ) -> None:
        """Create an MCP-flavored loopback provider double.

        Args:
            initial_tools: Tool descriptors to seed; defaults to echo/add tools.
            initial_resources: Resource descriptors to seed; defaults to empty.
            initial_contents: Resource bodies keyed by URI; defaults to empty.
            custom_handlers: Tool-name to handler overrides; defaults to empty.
            server_name: Server name reported by connect; defaults to loopback-mcp.
            server_version: Server version reported by connect; defaults to 1.0.0.
            protocol_version: Protocol version reported by connect.
        """
        self.server_name = server_name
        self.server_version = server_version
        self.protocol_version = protocol_version
        self.connected = False
        self.closed = False
        self.connect_calls = 0
        self.close_calls = 0
        self.call_history: list[tuple[str, Mapping[str, Any]]] = []
        self.custom_handlers: dict[str, Callable[[Mapping[str, Any]], Awaitable[ToolResult]]] = (
            dict(custom_handlers) if custom_handlers else {}
        )
        if initial_tools is not None:
            self.tools: dict[str, ToolDescriptor] = {d.name: d for d in initial_tools}
        else:
            self.tools = {
                "echo": ToolDescriptor(
                    name="echo", input_schema={"type": "object"}, fingerprint="fp-echo"
                ),
                "add": ToolDescriptor(
                    name="add",
                    input_schema={
                        "type": "object",
                        "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                    },
                    fingerprint="fp-add",
                ),
            }
        if initial_resources is not None:
            self.resources: dict[str, ResourceDescriptor] = {d.uri: d for d in initial_resources}
        else:
            self.resources = {
                "taketurn://loopback/info": ResourceDescriptor(
                    uri="taketurn://loopback/info",
                    name="loopback-info",
                    fingerprint="fp-info",
                    mime_type="application/json",
                )
            }
        if initial_contents is not None:
            self.resource_contents: dict[str, ResourceContent] = dict(initial_contents)
        else:
            self.resource_contents = {
                "taketurn://loopback/info": ResourceContent(
                    uri="taketurn://loopback/info",
                    mime_type="application/json",
                    text='{"status": "ok", "provider": "loopback-mcp"}',
                )
            }

    async def connect(self, timeout_ms: int = 5000) -> ProviderHandshake:
        """Establish the loopback MCP connection.

        Args:
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            ProviderHandshake describing the loopback MCP server.
        """
        _ = timeout_ms
        self.connect_calls += 1
        self.connected = True
        return ProviderHandshake(
            provider_kind="mcp",
            protocol_version=self.protocol_version,
            server_name=self.server_name,
        )

    async def list_tools(self, timeout_ms: int = 5000) -> tuple[ToolDescriptor, ...]:
        """List the tools registered on this double.

        Args:
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            Tuple of ToolDescriptor records in registration order.
        """
        _ = timeout_ms
        return tuple(self.tools.values())

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, JsonValue] | None = None,
        timeout_ms: int = 10000,
    ) -> ToolResult:
        """Execute a tool by name against the in-memory registry.

        Args:
            name: Tool name to execute.
            arguments: Tool arguments, or None for an empty mapping.
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            ToolResult for echo/add/custom/unknown-name paths.
        """
        _ = timeout_ms
        normalized: Mapping[str, Any] = arguments if arguments is not None else {}
        self.call_history.append((name, normalized))
        if name in self.custom_handlers:
            return await self.custom_handlers[name](normalized)
        if name == "echo":
            return _text_result(str(dict(normalized)), dict(normalized))
        if name == "add":
            a = int(normalized.get("a", 0))
            b = int(normalized.get("b", 0))
            total = a + b
            return _text_result(str(total), {"sum": total})
        if name not in self.tools:
            return _text_result(f"Tool not found: {name}", None, is_error=True)
        return _text_result(f"Executed {name}", None)

    async def list_resources(self, timeout_ms: int = 5000) -> tuple[ResourceDescriptor, ...]:
        """List the resources registered on this double.

        Args:
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            Tuple of ResourceDescriptor records in registration order.
        """
        _ = timeout_ms
        return tuple(self.resources.values())

    async def read_resource(self, uri: str, timeout_ms: int = 10000) -> ResourceContent:
        """Read a resource body by URI.

        Args:
            uri: Resource URI to read.
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            ResourceContent for the registered URI.

        Raises:
            ValueError: If the URI is not registered on this double.
        """
        _ = timeout_ms
        if uri in self.resource_contents:
            return self.resource_contents[uri]
        raise ValueError(f"Resource not found: {uri}")

    async def close(self) -> None:
        """Close the loopback connection (idempotent)."""
        self.close_calls += 1
        self.connected = False
        self.closed = True


class LoopbackTticProvider:
    """In-memory TTIC-flavored InstrumentProvider double.

    Pure in-memory test double with zero network I/O.

    Attributes:
        provider_kind: Provider kind string ("ttic").
        connected: Whether connect has been called without close.
        closed: Whether close has been called.
        connect_calls: Number of connect calls observed.
        close_calls: Number of close calls observed.
        call_history: Ordered (name, arguments) record of call_tool calls.
    """

    provider_kind = "ttic"

    def __init__(
        self,
        initial_tools: list[ToolDescriptor] | None = None,
        initial_resources: list[ResourceDescriptor] | None = None,
        initial_contents: dict[str, ResourceContent] | None = None,
        custom_handlers: dict[str, Callable[[Mapping[str, Any]], Awaitable[ToolResult]]]
        | None = None,
        server_name: str = "loopback-ttic",
        server_version: str = "1.0.0",
        session_id: str = "loopback-ttic-session-001",
        protocol_version: str = "v1",
    ) -> None:
        """Create a TTIC-flavored loopback provider double.

        Args:
            initial_tools: Tool descriptors to seed; defaults to ttic_ping tool.
            initial_resources: Resource descriptors to seed; defaults to empty.
            initial_contents: Resource bodies keyed by URI; defaults to empty.
            custom_handlers: Tool-name to handler overrides; defaults to empty.
            server_name: Server name reported by connect; defaults to loopback-ttic.
            server_version: Server version reported by connect; defaults to 1.0.0.
            session_id: Session id reported by connect.
            protocol_version: Protocol version reported by connect; defaults to v1.
        """
        self.server_name = server_name
        self.server_version = server_version
        self.session_id = session_id
        self.protocol_version = protocol_version
        self.connected = False
        self.closed = False
        self.connect_calls = 0
        self.close_calls = 0
        self.call_history: list[tuple[str, Mapping[str, Any]]] = []
        self.custom_handlers: dict[str, Callable[[Mapping[str, Any]], Awaitable[ToolResult]]] = (
            dict(custom_handlers) if custom_handlers else {}
        )
        if initial_tools is not None:
            self.tools: dict[str, ToolDescriptor] = {d.name: d for d in initial_tools}
        else:
            self.tools = {
                "ttic_ping": ToolDescriptor(
                    name="ttic_ping", input_schema={"type": "object"}, fingerprint="fp-ping"
                ),
                "ttic_echo": ToolDescriptor(
                    name="ttic_echo", input_schema={"type": "object"}, fingerprint="fp-echo"
                ),
            }
        if initial_resources is not None:
            self.resources: dict[str, ResourceDescriptor] = {d.uri: d for d in initial_resources}
        else:
            self.resources = {
                "taketurn://ttic/state": ResourceDescriptor(
                    uri="taketurn://ttic/state",
                    name="ttic-state",
                    fingerprint="fp-state",
                    mime_type="application/json",
                )
            }
        if initial_contents is not None:
            self.resource_contents: dict[str, ResourceContent] = dict(initial_contents)
        else:
            self.resource_contents = {
                "taketurn://ttic/state": ResourceContent(
                    uri="taketurn://ttic/state",
                    mime_type="application/json",
                    text='{"session_id": "' + self.session_id + '", "status": "active"}',
                )
            }

    async def connect(self, timeout_ms: int = 5000) -> ProviderHandshake:
        """Establish the loopback TTIC connection.

        Args:
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            ProviderHandshake describing the loopback TTIC server.
        """
        _ = timeout_ms
        self.connect_calls += 1
        self.connected = True
        return ProviderHandshake(
            provider_kind="ttic",
            protocol_version=self.protocol_version,
            server_name=self.server_name,
        )

    async def list_tools(self, timeout_ms: int = 5000) -> tuple[ToolDescriptor, ...]:
        """List the tools registered on this double.

        Args:
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            Tuple of ToolDescriptor records in registration order.
        """
        _ = timeout_ms
        return tuple(self.tools.values())

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, JsonValue] | None = None,
        timeout_ms: int = 10000,
    ) -> ToolResult:
        """Execute a tool by name against the in-memory registry.

        Args:
            name: Tool name to execute.
            arguments: Tool arguments, or None for an empty mapping.
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            ToolResult for ping/echo/custom/unknown-name paths.
        """
        _ = timeout_ms
        normalized: Mapping[str, Any] = arguments if arguments is not None else {}
        self.call_history.append((name, normalized))
        if name in self.custom_handlers:
            return await self.custom_handlers[name](normalized)
        if name == "ttic_ping":
            return _text_result("pong", {"pong": True})
        if name == "ttic_echo":
            return _text_result(str(dict(normalized)), dict(normalized))
        if name not in self.tools:
            return _text_result(f"Tool not found: {name}", None, is_error=True)
        return _text_result(f"Executed {name}", None)

    async def list_resources(self, timeout_ms: int = 5000) -> tuple[ResourceDescriptor, ...]:
        """List the resources registered on this double.

        Args:
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            Tuple of ResourceDescriptor records in registration order.
        """
        _ = timeout_ms
        return tuple(self.resources.values())

    async def read_resource(self, uri: str, timeout_ms: int = 10000) -> ResourceContent:
        """Read a resource body by URI.

        Args:
            uri: Resource URI to read.
            timeout_ms: Ignored; accepted for protocol conformance.

        Returns:
            ResourceContent for the registered URI.

        Raises:
            ValueError: If the URI is not registered on this double.
        """
        _ = timeout_ms
        if uri in self.resource_contents:
            return self.resource_contents[uri]
        raise ValueError(f"Resource not found: {uri}")

    async def close(self) -> None:
        """Close the loopback connection (idempotent)."""
        self.close_calls += 1
        self.connected = False
        self.closed = True


FakeInstrumentProvider = LoopbackMcpProvider
