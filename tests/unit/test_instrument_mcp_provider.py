"""Red-phase unit suite for McpProvider (Phase 5 Sprint 2 Task 2).

Uses an injected fake session factory; no subprocess, no sockets.
Fails until the provider module exists. AAA-structured.
"""

from __future__ import annotations

import asyncio
from contextlib import AbstractAsyncContextManager
from types import TracebackType
from typing import Any

import pytest

from taketurn.errors import (
    InstrumentTimeoutError,
    InstrumentUnavailableError,
    TakeTurnError,
)
from taketurn.instrument.models import HttpEndpoint, McpEndpointUnion
from taketurn.instrument.providers.mcp import McpProvider  # type: ignore[import-not-found]

ENDPOINT = HttpEndpoint(url="http://127.0.0.1:9/mcp", allow_remote=False)


class _FakeSession:
    revision = "2026-07-28"


class _FakeContext(AbstractAsyncContextManager[tuple[Any, Any]]):
    def __init__(self, session: Any) -> None:
        self._session = session

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


class _OkContext(_FakeContext):
    async def __aenter__(self) -> tuple[Any, Any]:
        return (_FakeSession(), None)


@pytest.mark.asyncio
async def test_injected_session_factory_avoids_subprocess() -> None:
    # Arrange
    calls: list[McpEndpointUnion] = []

    def factory(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        calls.append(ep)
        return _OkContext(_FakeSession())

    provider = McpProvider(endpoint=ENDPOINT, session_factory=factory)
    # Act
    handshake = await provider.connect(timeout_ms=1000)
    # Assert
    assert calls == [ENDPOINT]
    assert handshake.protocol_version == "2026-07-28"
    await provider.close()


class MockSDKNetworkError(Exception):
    """Stand-in SDK exception that must never escape unwrapped."""


@pytest.mark.asyncio
async def test_sdk_exception_translation_boundary() -> None:
    # Arrange
    def raising(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        raise MockSDKNetworkError("Connection refused by peer")

    provider = McpProvider(endpoint=ENDPOINT, session_factory=raising)
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.connect(timeout_ms=1000)
    # Assert
    assert exc_info.value.code == "TT-130"
    assert isinstance(exc_info.value, TakeTurnError)
    assert not isinstance(exc_info.value, MockSDKNetworkError)
    assert isinstance(exc_info.value.__cause__, MockSDKNetworkError)
    await provider.close()


@pytest.mark.asyncio
async def test_exception_cause_preservation() -> None:
    # Arrange
    boom = MockSDKNetworkError("boom")

    def raising(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        raise boom

    provider = McpProvider(endpoint=ENDPOINT, session_factory=raising)
    # Act
    with pytest.raises(InstrumentUnavailableError) as exc_info:
        await provider.connect(timeout_ms=1000)
    # Assert
    assert exc_info.value.__cause__ is boom
    await provider.close()


class _SlowContext(AbstractAsyncContextManager[tuple[Any, Any]]):
    async def __aenter__(self) -> tuple[Any, Any]:
        await asyncio.sleep(5.0)
        return (_FakeSession(), None)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


@pytest.mark.asyncio
async def test_connect_timeout_raises_tt137() -> None:
    # Arrange
    def slow(ep: McpEndpointUnion) -> AbstractAsyncContextManager[tuple[Any, Any]]:
        return _SlowContext()

    provider = McpProvider(endpoint=ENDPOINT, session_factory=slow)
    # Act
    with pytest.raises(InstrumentTimeoutError) as exc_info:
        await provider.connect(timeout_ms=50)
    # Assert
    assert exc_info.value.code == "TT-137"
    assert exc_info.value.operation == "connect"
    assert exc_info.value.timeout_ms == 50
    assert exc_info.value.elapsed_ms >= 40.0
    assert isinstance(exc_info.value.__cause__, asyncio.TimeoutError)
    await provider.close()


@pytest.mark.asyncio
async def test_idempotent_close_never_raises() -> None:
    # Arrange
    provider = McpProvider(endpoint=ENDPOINT)
    # Act & Assert
    await provider.close()
    await provider.close()
