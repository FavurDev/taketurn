"""M2 behavioral integration suite (Phase 10 Sprint 2 Task 6).

Proves Milestone 2 interrupt and factory-injection semantics across
component boundaries: IT-10.2.1 (KeyboardInterrupt propagates with the
partial run persisted and loadable via tt.runs), IT-10.2.2
(CancelledError re-raised after bounded cleanup with the session
HeldInputTracker empty), IT-10.2.3 (tt.instrument binds a TTIC session
through the composition-root factories with zero network I/O),
IT-10.2.4 (InstrumentService with the T5 loopback factory binds and
calls a tool end-to-end, no production double).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from concurrent.futures import CancelledError as FuturesCancelledError
from pathlib import Path
from typing import Any

import pytest

from taketurn import TakeTurn
from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.config import RuntimeConfig
from taketurn.instrument.loopback import default_ttic_provider_factory
from taketurn.instrument.models import HttpEndpoint, ProviderHandshake
from taketurn.instrument.providers.ttic import TticProvider
from taketurn.instrument.service import InstrumentService
from taketurn.models import SessionId
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.executor import SequenceExecutor
from taketurn.session import ResourceLedger, SessionRegistry
from taketurn.timing import SystemClock
from taketurn.window.held_input import HeldInputTracker
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.loopback_provider import LoopbackMcpProvider
from tests.fixtures.manual_clock import ManualClock


class _InterruptTarget(FakeTarget):
    """FakeTarget double raising KeyboardInterrupt from the nth dispatch."""

    def __init__(self, fail_from_call: int = 2) -> None:
        super().__init__()
        self._fail_from_call = fail_from_call
        self.dispatches = 0

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        self.dispatches += 1
        if self.dispatches >= self._fail_from_call:
            raise KeyboardInterrupt("simulated user interrupt")
        return {"status": "ok", "op": op}


class _CancelTarget(FakeTarget):
    """FakeTarget double raising CancelledError from the nth dispatch."""

    def __init__(self, fail_from_call: int = 2) -> None:
        super().__init__()
        self._fail_from_call = fail_from_call
        self.dispatches = 0

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        self.dispatches += 1
        if self.dispatches >= self._fail_from_call:
            raise asyncio.CancelledError()
        return {"status": "ok", "op": op}


def _make_registry(tmp_path: Path, target: FakeTarget) -> tuple[SessionRegistry, Any]:
    # Arrange helper: registry with an attached target double.
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=SystemClock(),
    )
    sid = registry.attach(target)
    return registry, sid


def test_it_10_2_1_keyboard_interrupt_propagates_with_partial_run_persisted(tmp_path: Path) -> None:
    # Arrange: facade session with a two-op interaction; op 2 interrupts.
    target = _InterruptTarget(fail_from_call=2)
    tt = TakeTurn(storage_root=tmp_path)
    handle = tt.open(target)
    try:
        builder = handle.interact()
        builder.window.key("a")
        builder.window.type_text("hello")
        interaction = builder.run()
        # Act: interrupt propagates instead of being absorbed.
        with pytest.raises(KeyboardInterrupt):
            handle.execute(interaction)
        # Assert: partial run persisted and loadable through tt.runs.
        summaries = tt.runs.list()
        assert len(summaries) >= 1
        latest = summaries[-1]
        loaded = tt.runs.load(latest.run_id)
        assert loaded.run_id == latest.run_id
        assert target.dispatches == 2
    finally:
        # KeyboardInterrupt is a BaseException: it unwinds the runtime loop
        # thread itself, so closing over the dead loop raises RuntimeError.
        # The persistence assertions above already passed; teardown is
        # best-effort here and must not mask the test outcome. Wait for the
        # thread first: work handed to a loop that is just closing is never
        # run, and close() would wait for it without end.
        loop_thread = tt._sessions._runtime._thread
        assert loop_thread is not None
        loop_thread.join(timeout=10)
        try:
            handle.close()
            tt.shutdown()
        except RuntimeError:
            pass


def test_it_10_2_2_cancelled_error_reraised_with_tracker_released(tmp_path: Path) -> None:
    # Arrange: key_down registers a hold; the next dispatch cancels.
    target = _CancelTarget(fail_from_call=2)
    registry, sid = _make_registry(tmp_path, target)
    ledger = registry.get_ledger(sid)
    tracker = HeldInputTracker(ledger if ledger is not None else ResourceLedger())
    coordinator = registry._coordinator
    assert coordinator is not None
    executor = SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=ManualClock(current_ms=1000),
        runtime=registry._runtime,
        instrument=None,
        tracker_for=lambda _sid: tracker,
    )
    builder = InteractionBuilder(session_id=sid)
    builder.window.key_down("shift")
    builder.window.key("a")
    interaction = builder.run()
    # Act / Assert: cancellation re-raised after bounded shielded cleanup.
    with pytest.raises((asyncio.CancelledError, FuturesCancelledError)):
        executor.run(interaction)
    # Two sequence dispatches plus one compensating key_up release that
    # re-dispatches through the target during shielded cleanup.
    assert target.dispatches == 3
    assert tracker.held() == frozenset()
    registry._runtime.shutdown()


def test_it_10_2_3_instrument_binds_ttic_through_composition_root_factories(tmp_path: Path) -> None:
    # Arrange: facade session with an issued loopback TTIC endpoint.
    tt = TakeTurn(storage_root=tmp_path)
    handle = tt.open(FakeTarget())
    try:
        sid = handle.session_id
        info = tt.instrument.ttic_endpoint(sid)
        assert info.session_id is not None
        service = tt.instrument._service
        assert service._providers["ttic"] is default_ttic_provider_factory
        # Act: in-process registration arrival, then bind through the factory.
        asyncio.run(service.notify_ttic_registered(sid, object()))
        handshake = tt.instrument.await_ttic(sid, timeout_ms=5000)
        # Assert: TTIC binding established via the composition-root factory.
        assert isinstance(handshake, ProviderHandshake)
        assert handshake.provider_kind == "ttic"
        assert service.bindings.has_binding(sid, "ttic")
        bound = service.bindings.get(sid, "ttic")
        assert isinstance(bound.provider, TticProvider)
    finally:
        handle.close()
        tt.shutdown()


class _RevisionAlignedMcpProvider(LoopbackMcpProvider):
    """T5 loopback double reporting the service's required MCP revision."""

    async def connect(self, timeout_ms: int = 5000) -> ProviderHandshake:
        _ = timeout_ms
        self.connect_calls += 1
        self.connected = True
        return ProviderHandshake(provider_kind="mcp", protocol_version="2026-07-28")


def _loopback_mcp_factory(**kwargs: Any) -> Any:
    _ = kwargs
    return _RevisionAlignedMcpProvider()


def test_it_10_2_4_loopback_factory_binds_and_calls_tool_end_to_end(tmp_path: Path) -> None:
    # Arrange: service wired with the T5 loopback factory (no production double).
    target = FakeTarget()
    registry, sid = _make_registry(tmp_path, target)
    coordinator = registry._coordinator
    assert coordinator is not None
    runtime = AsyncRuntime()
    service = InstrumentService(
        sessions=registry,
        coordinator=coordinator,
        runtime=runtime,
        providers={"mcp": _loopback_mcp_factory},
    )
    try:
        # Act: bind through the injected factory, then call a tool.
        handshake = runtime.run(
            service.attach_mcp(
                sid,
                endpoint=HttpEndpoint(url="http://127.0.0.1:9/mcp"),
            )
        )
        result = runtime.run(service.call(SessionId(str(sid)), "add", {"a": 1, "b": 2}))
        # Assert: handshake negotiated and tool result computed in-process.
        assert handshake.provider_kind == "mcp"
        assert service.bindings.has_binding(sid, "mcp")
        assert result.is_error is False
        assert result.structured == {"sum": 3}
    finally:
        runtime.shutdown()
        registry._runtime.shutdown()
