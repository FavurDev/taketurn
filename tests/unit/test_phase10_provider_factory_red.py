"""Red-phase TDD suite for Phase 10 Sprint 2 Task 4 ProviderFactory port.

UT-10.2.8 / UT-10.2.9 — target the post-port contract and must FAIL
against the current unremediated InstrumentService.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.loopback_provider import LoopbackMcpProvider, LoopbackTticProvider


def test_ut_10_2_8_attach_mcp_invokes_injected_mcp_factory(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.instrument.models import HttpEndpoint
    from taketurn.instrument.service import InstrumentService

    tt = TakeTurn(storage_root=tmp_path)
    sid = tt._sessions.create(FakeTarget())
    endpoint = HttpEndpoint(url="http://127.0.0.1:8000/mcp")
    mock_provider = LoopbackMcpProvider(protocol_version="2026-07-28")
    calls: list[dict[str, Any]] = []

    def spy_mcp_factory(endpoint: Any = None, **kwargs: Any) -> LoopbackMcpProvider:
        calls.append({"endpoint": endpoint, "kwargs": kwargs})
        return mock_provider

    service = InstrumentService(
        sessions=tt._sessions,
        coordinator=tt._coordinator,
        runtime=tt._runtime,
        providers={"mcp": spy_mcp_factory},  # type: ignore[dict-item]
    )
    # Act
    tt._runtime.run(service.attach_mcp(sid, endpoint=endpoint))
    # Assert
    assert len(calls) == 1
    assert calls[0]["endpoint"] is endpoint
    assert service.bindings.get(sid, "mcp").provider is mock_provider


def test_ut_10_2_9_build_ttic_binding_invokes_injected_ttic_factory(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.instrument.service import InstrumentService
    from taketurn.models import SessionId

    tt = TakeTurn(storage_root=tmp_path)
    sid = tt._sessions.create(FakeTarget())
    mock_provider = LoopbackTticProvider()
    calls: list[dict[str, Any]] = []
    fake_conn = object()

    def spy_ttic_factory(
        connection: Any = None, session_id: Any = None, **kwargs: Any
    ) -> LoopbackTticProvider:
        calls.append({"connection": connection, "session_id": session_id, "kwargs": kwargs})
        return mock_provider

    service = InstrumentService(
        sessions=tt._sessions,
        coordinator=tt._coordinator,
        runtime=tt._runtime,
        providers={"ttic": spy_ttic_factory},  # type: ignore[dict-item]
    )
    # Act
    service._build_ttic_binding(SessionId(str(sid)), fake_conn)
    # Assert
    assert len(calls) == 1
    assert calls[0]["connection"] is fake_conn
    assert service.bindings.get(sid, "ttic").provider is mock_provider
