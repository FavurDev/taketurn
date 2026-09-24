"""Unit suite for TticProvider (Phase 5 Sprint 3 Task 4, green phase).

Drives taketurn.instrument.providers.ttic.TticProvider via fake
TticConnection doubles; no network. AAA-structured.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from taketurn.errors import CapabilityNotAdvertisedError, ToolCallFailedError
from taketurn.instrument.fingerprints import fingerprint
from taketurn.instrument.models import ToolDescriptor
from taketurn.instrument.providers.ttic import TticProvider
from tests.fixtures.manual_clock import ManualClock


class _FakeConnection:
    """Scripted TticConnection double recording request frames."""

    def __init__(self, script: dict[tuple[str, str], Any]) -> None:
        self._script = script
        self.sent: list[dict[str, Any]] = []

    async def request(
        self, method: str, params: dict[str, Any], timeout_ms: int = 5000
    ) -> dict[str, Any]:
        # Arrange/Act record
        self.sent.append({"method": method, "params": params, "timeout_ms": timeout_ms})
        key = (method, str(params.get("sessionId", "")))
        if key in self._script:
            result = self._script[key]
            if isinstance(result, BaseException):
                raise result
            return result
        generic = (method, "")
        if generic in self._script:
            result = self._script[generic]
            if isinstance(result, BaseException):
                raise result
            return result
        raise AssertionError(f"unexpected request {method} {params!r}")


def _tool_payload() -> dict[str, Any]:
    # Arrange: TTIC tools/list shape
    return {
        "tools": [
            {"name": "ping", "inputSchema": {"type": "object"}, "description": "ping tool"},
        ]
    }


@pytest.mark.asyncio
async def test_ttic_provider_normalizes_four_operations_with_v1_fingerprints() -> None:
    # Arrange
    script = {
        ("tools/list", ""): _tool_payload(),
        ("tools/call", ""): {"content": [{"type": "text", "text": "pong"}], "isError": False},
        ("resources/list", ""): {
            "resources": [{"uri": "res://a", "name": "a", "mimeType": "text/plain"}]
        },
        ("resources/read", ""): {
            "contents": [{"uri": "res://a", "mimeType": "text/plain", "text": "hello"}]
        },
    }
    conn = _FakeConnection(script)
    provider = TticProvider(connection=conn, session_id="sess-001", clock=ManualClock())  # type: ignore[arg-type]
    # Act
    tools = await provider.list_tools(timeout_ms=1000)
    result = await provider.call_tool("ping", {}, timeout_ms=1000)
    resources = await provider.list_resources(timeout_ms=1000)
    content = await provider.read_resource("res://a", timeout_ms=1000)
    # Assert
    assert tools[0].name == "ping"
    assert tools[0].fingerprint == fingerprint(
        ToolDescriptor(name="ping", input_schema={"type": "object"}, fingerprint="")
    )
    assert result.content[0].text == "pong"
    assert result.is_error is False
    assert resources[0].uri == "res://a"
    assert resources[0].fingerprint.startswith("sha256:")
    assert content.text == "hello"
    await provider.close()


@pytest.mark.asyncio
async def test_ttic_provider_refuses_unadvertised_resource_pre_send_zero_frames() -> None:
    # Arrange
    conn = _FakeConnection({("resources/list", ""): {"resources": []}})
    provider = TticProvider(connection=conn, session_id="sess-001", clock=ManualClock())  # type: ignore[arg-type]
    await provider.list_resources(timeout_ms=1000)
    frames_before = len(conn.sent)
    # Act
    with pytest.raises(CapabilityNotAdvertisedError):
        await provider.read_resource("res://nope", timeout_ms=1000)
    # Assert: ZERO new frames sent for the refused read
    assert len(conn.sent) == frames_before


@pytest.mark.asyncio
async def test_ttic_provider_is_error_as_data_and_raise_on_error() -> None:
    # Arrange
    script = {
        ("tools/call", ""): {"content": [{"type": "text", "text": "boom"}], "isError": True},
    }
    conn = _FakeConnection(script)
    provider = TticProvider(connection=conn, session_id="sess-001", clock=ManualClock())  # type: ignore[arg-type]
    # Act: isError surfaced as data by default
    result = await provider.call_tool("ping", {}, timeout_ms=1000)
    # Assert
    assert result.is_error is True
    assert result.content[0].text == "boom"
    # Act/Assert: raise_on_error maps to TT-138
    with pytest.raises(ToolCallFailedError):
        await provider.call_tool("ping", {}, timeout_ms=1000, raise_on_error=True)
    await provider.close()


@pytest.mark.asyncio
async def test_instrument_service_dual_binding_ambiguity() -> None:
    # Arrange
    from taketurn.instrument.service import InstrumentService

    service = InstrumentService()
    # Act/Assert: ambiguous default routing raises ValueError; explicit ttic succeeds
    with pytest.raises(ValueError):
        await service.call("sess-001", "ping", {})
    tools = await service.list_tools("sess-001", instrument="ttic")
    # Assert
    assert tools is not None


class _ContendedFakeConnection:
    """Fake connection tracking in-flight concurrency with interleaving delay."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.active = 0
        self.max_active = 0

    async def request(
        self, method: str, params: dict[str, Any], timeout_ms: int = 5000
    ) -> dict[str, Any]:
        self.sent.append({"method": method, "params": params, "timeout_ms": timeout_ms})
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0.02)
        finally:
            self.active -= 1
        return {"content": [{"type": "text", "text": "x"}], "isError": False}


@pytest.mark.asyncio
async def test_ttic_provider_per_binding_fifo_serialization() -> None:
    # Arrange
    clock = ManualClock()
    conn = _ContendedFakeConnection()
    provider = TticProvider(connection=conn, session_id="sess-001", clock=clock)  # type: ignore[arg-type]
    # Act: concurrent provider.call_tool invocations through the contended fake
    results = await asyncio.gather(
        *[provider.call_tool("ping", {}, timeout_ms=1000) for _ in range(5)]
    )
    # Assert: provider lock serialized them — max in-flight == 1, all ok
    assert conn.max_active == 1, f"expected no overlap, max_active={conn.max_active}"
    assert len(conn.sent) == 5
    assert all(r.content[0].text == "x" and r.is_error is False for r in results)
    await provider.close()
