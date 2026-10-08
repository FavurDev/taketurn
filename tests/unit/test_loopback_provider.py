"""Red-phase protocol-conformance suite for loopback provider doubles.

Headless, deterministic; imports tests.fixtures.loopback_provider (absent
until Step 3, so this suite must FAIL in the red phase).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from taketurn.instrument.models import (
    ResourceContent,
    ToolDescriptor,
    ToolResult,
)
from taketurn.instrument.providers.base import InstrumentProvider
from tests.fixtures.loopback_provider import (
    FakeInstrumentProvider,
    LoopbackMcpProvider,
    LoopbackTticProvider,
)


class TestLoopbackMcpProvider:
    """MCP loopback double protocol conformance and behavior."""

    def test_isinstance_instrument_provider(self) -> None:
        # Arrange
        provider = LoopbackMcpProvider()
        # Act
        conforming = isinstance(provider, InstrumentProvider)
        # Assert
        assert conforming is True

    @pytest.mark.asyncio
    async def test_connect_returns_handshake(self) -> None:
        # Arrange
        provider = LoopbackMcpProvider(server_name="custom-mcp", server_version="2.1.0")
        # Act
        handshake = await provider.connect(timeout_ms=1000)
        # Assert
        assert handshake.provider_kind == "mcp"
        assert handshake.server_name == "custom-mcp"
        assert handshake.protocol_version == "2024-11-05"
        assert provider.connected is True
        assert provider.connect_calls == 1

    @pytest.mark.asyncio
    async def test_list_tools_returns_default_descriptors(self) -> None:
        # Arrange
        provider = LoopbackMcpProvider()
        # Act
        tools = await provider.list_tools()
        # Assert
        assert len(tools) == 2
        assert {t.name for t in tools} == {"echo", "add"}
        assert all(isinstance(t, ToolDescriptor) for t in tools)

    @pytest.mark.asyncio
    async def test_call_tool_echo(self) -> None:
        # Arrange
        provider = LoopbackMcpProvider()
        payload = {"message": "hello loopback", "count": 42}
        # Act
        result = await provider.call_tool(name="echo", arguments=payload)
        # Assert
        assert isinstance(result, ToolResult)
        assert result.is_error is False
        assert result.structured == payload
        assert ("echo", payload) in provider.call_history

    @pytest.mark.asyncio
    async def test_call_tool_add(self) -> None:
        # Arrange
        provider = LoopbackMcpProvider()
        payload = {"a": 15, "b": 27}
        # Act
        result = await provider.call_tool(name="add", arguments=payload)
        # Assert
        assert result.is_error is False
        assert result.structured == {"sum": 42}
        assert result.content[0].text == "42"

    @pytest.mark.asyncio
    async def test_call_tool_echo_none_arguments(self) -> None:
        # Arrange
        provider = LoopbackMcpProvider()
        # Act
        result = await provider.call_tool(name="echo", arguments=None)
        # Assert
        assert result.is_error is False
        assert result.structured == {}

    @pytest.mark.asyncio
    async def test_call_tool_unknown_returns_error(self) -> None:
        # Arrange
        provider = LoopbackMcpProvider()
        # Act
        result = await provider.call_tool(name="non_existent_tool")
        # Assert
        assert result.is_error is True
        assert "Tool not found" in result.content[0].text

    @pytest.mark.asyncio
    async def test_custom_handlers(self) -> None:
        # Arrange
        custom_result = ToolResult(content=(), is_error=False)
        seen: list[object] = []

        async def _handler(args: object) -> ToolResult:
            seen.append(args)
            return custom_result

        async def _boom(args: object) -> ToolResult:
            _ = args
            raise RuntimeError("boom")

        provider = LoopbackMcpProvider(custom_handlers={"my_tool": _handler, "bad_tool": _boom})
        # Act
        result = await provider.call_tool(name="my_tool", arguments={"key": "val"})
        # Assert
        assert result is custom_result
        assert seen == [{"key": "val"}]
        with pytest.raises(RuntimeError, match="boom"):
            await provider.call_tool(name="bad_tool")

    @pytest.mark.asyncio
    async def test_list_and_read_resources(self) -> None:
        # Arrange
        provider = LoopbackMcpProvider()
        # Act
        resources = await provider.list_resources()
        content = await provider.read_resource("taketurn://loopback/info")
        # Assert
        assert len(resources) == 1
        assert resources[0].uri == "taketurn://loopback/info"
        assert isinstance(content, ResourceContent)
        assert content.mime_type == "application/json"
        assert "loopback-mcp" in content.text

    @pytest.mark.asyncio
    async def test_read_resource_unknown_and_close_idempotent(self) -> None:
        # Arrange
        provider = LoopbackMcpProvider()
        await provider.connect()
        # Act & Assert: unknown URI raises
        with pytest.raises(ValueError, match="Resource not found"):
            await provider.read_resource("unknown://uri")
        # Act: idempotent close
        await provider.close()
        await provider.close()
        # Assert
        assert provider.closed is True
        assert provider.connected is False
        assert provider.close_calls == 2


class TestLoopbackTticProvider:
    """TTIC loopback double protocol conformance and behavior."""

    def test_isinstance_instrument_provider(self) -> None:
        # Arrange
        provider = LoopbackTticProvider()
        # Act
        conforming = isinstance(provider, InstrumentProvider)
        # Assert
        assert conforming is True

    @pytest.mark.asyncio
    async def test_connect_returns_ttic_handshake(self) -> None:
        # Arrange
        provider = LoopbackTticProvider(server_name="ttic-node", session_id="sess-999")
        # Act
        handshake = await provider.connect(timeout_ms=1000)
        # Assert
        assert handshake.provider_kind == "ttic"
        assert handshake.server_name == "ttic-node"
        assert handshake.protocol_version == "v1"
        assert provider.connected is True
        assert provider.connect_calls == 1

    @pytest.mark.asyncio
    async def test_list_and_call_ping_and_echo_tools(self) -> None:
        # Arrange
        provider = LoopbackTticProvider()
        # Act
        tools = await provider.list_tools()
        ping_result = await provider.call_tool(name="ttic_ping")
        echo_result = await provider.call_tool(name="ttic_echo", arguments={"ping": "pong"})
        # Assert
        assert len(tools) == 2
        assert ping_result.is_error is False
        assert ping_result.structured == {"pong": True}
        assert echo_result.is_error is False
        assert echo_result.structured == {"ping": "pong"}

    @pytest.mark.asyncio
    async def test_list_and_read_state_resource(self) -> None:
        # Arrange
        provider = LoopbackTticProvider(session_id="test-session-xyz")
        # Act
        resources = await provider.list_resources()
        content = await provider.read_resource("taketurn://ttic/state")
        # Assert
        assert len(resources) == 1
        assert resources[0].uri == "taketurn://ttic/state"
        assert "test-session-xyz" in content.text

    @pytest.mark.asyncio
    async def test_close_is_idempotent(self) -> None:
        # Arrange
        provider = LoopbackTticProvider()
        await provider.connect()
        # Act
        await provider.close()
        await provider.close()
        # Assert
        assert provider.closed is True
        assert provider.connected is False
        assert provider.close_calls == 2


class TestLoopbackProviderZeroNetwork:
    """Zero-network-I/O proof and backward-compatibility alias."""

    def test_module_imports_no_network_or_subprocess(self) -> None:
        # Arrange
        fixture_path = Path("tests/fixtures/loopback_provider.py")
        source = fixture_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        banned = {"socket", "websockets", "subprocess", "http", "urllib", "requests", "aiohttp"}
        # Act
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        # Assert
        assert imported.isdisjoint(banned), f"Banned imports found: {imported & banned}"

    def test_fake_instrument_provider_alias(self) -> None:
        # Arrange
        # Act
        is_alias = FakeInstrumentProvider is LoopbackMcpProvider
        # Assert
        assert is_alias is True
