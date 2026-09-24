"""AC-4 provider equivalence suite (Phase 5 Sprint 3 Task 6).

Asserts McpProvider and TticProvider produce identical descriptors,
fingerprints, echo results, and resource reads against the dual fixture.
"""

from __future__ import annotations

import json

import pytest

from taketurn.instrument.fingerprints import fingerprint
from taketurn.instrument.models import HttpEndpoint
from taketurn.instrument.providers.mcp import McpProvider
from taketurn.instrument.providers.ttic import TticProvider
from tests.fixtures.mcp_dual_fixture import DualFixtureServer

pytestmark = [pytest.mark.contract, pytest.mark.asyncio]

_TIMEOUT_MS = 5000


async def _connected_pair() -> tuple[DualFixtureServer, McpProvider, TticProvider]:
    """Start the dual fixture and connect both providers."""
    dual = DualFixtureServer()
    await dual.start()
    mcp_provider = McpProvider(
        endpoint=HttpEndpoint(url="http://127.0.0.1:9/mcp"),
        session_factory=dual.mcp_session_factory,
    )
    await mcp_provider.connect(timeout_ms=_TIMEOUT_MS)
    ttic_provider = TticProvider(connection=dual.ttic_connection, session_id="dual-fixture")
    await ttic_provider.connect(timeout_ms=_TIMEOUT_MS)
    return dual, mcp_provider, ttic_provider


async def test_dual_fixture_tool_descriptors_and_fingerprints_equal() -> None:
    """MCP and TTIC providers expose identical tool descriptors and fingerprints."""
    # Arrange
    dual, mcp_provider, ttic_provider = await _connected_pair()
    try:
        # Act
        mcp_tools = await mcp_provider.list_tools(timeout_ms=_TIMEOUT_MS)
        ttic_tools = await ttic_provider.list_tools(timeout_ms=_TIMEOUT_MS)
        # Assert
        assert [t.name for t in mcp_tools] == [t.name for t in ttic_tools] == ["echo", "add"]
        assert [t.to_dict() for t in mcp_tools] == [t.to_dict() for t in ttic_tools]
        assert [fingerprint(t) for t in mcp_tools] == [fingerprint(t) for t in ttic_tools]
    finally:
        await mcp_provider.close()
        await ttic_provider.close()
        await dual.stop()


async def test_dual_fixture_echo_tool_call_equal() -> None:
    """Echo calls return identical ToolResults on both providers."""
    # Arrange
    dual, mcp_provider, ttic_provider = await _connected_pair()
    try:
        # Act
        mcp_result = await mcp_provider.call_tool(
            name="echo", arguments={"text": "hello"}, timeout_ms=_TIMEOUT_MS
        )
        ttic_result = await ttic_provider.call_tool(
            name="echo", arguments={"text": "hello"}, timeout_ms=_TIMEOUT_MS
        )
        # Assert
        assert mcp_result.to_dict() == ttic_result.to_dict()
        assert (
            [b.text for b in mcp_result.content]
            == [b.text for b in ttic_result.content]
            == ["hello"]
        )
    finally:
        await mcp_provider.close()
        await ttic_provider.close()
        await dual.stop()


async def test_dual_fixture_resource_read_equal() -> None:
    """Resource reads return identical ResourceContent on both providers."""
    # Arrange
    dual, mcp_provider, ttic_provider = await _connected_pair()
    try:
        # Act
        mcp_content = await mcp_provider.read_resource(uri="fixture://info", timeout_ms=_TIMEOUT_MS)
        ttic_content = await ttic_provider.read_resource(
            uri="fixture://info", timeout_ms=_TIMEOUT_MS
        )
        # Assert
        assert mcp_content.uri == ttic_content.uri == "fixture://info"
        assert mcp_content.mime_type == ttic_content.mime_type == "application/json"
        assert json.loads(mcp_content.text) == json.loads(ttic_content.text)
    finally:
        await mcp_provider.close()
        await ttic_provider.close()
        await dual.stop()
