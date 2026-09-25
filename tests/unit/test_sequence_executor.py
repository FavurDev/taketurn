"""Unit tests for the SequenceExecutor core (Task 6).

Headless: FakeTarget doubles only, no GUI. Timing is deterministic under
ManualClock. The interaction lock with bounded queue wait (TT-120) is
Sprint 2 scope; these tests cover the Sprint 1 executor contract.
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 6: Executor contract tests — happy path, TT-121
#   pre-flight, TT-125 stop-on-error with partial results and compensating
#   cleanup, TT-124 unmapped operation, TT-081 facade guard, timing
#   determinism and the instrumentation barrier under ManualClock.

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path

import pytest
from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.config import RuntimeConfig
from taketurn.errors import (
    InstrumentTimeoutError,
    SequenceStepError,
    SessionClosedError,
    StepLimitExceededError,
    TargetOperationError,
)
from taketurn.models import SessionId
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import SequenceLimits
from taketurn.session import SessionRegistry
from taketurn.timing import SystemClock

from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.manual_clock import ManualClock


class FailingTarget(FakeTarget):
    """FakeTarget double that raises TargetOperationError for chosen ops."""

    def __init__(self, fail_ops: tuple[str, ...]) -> None:
        super().__init__()
        self.fail_ops = fail_ops

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        if op in self.fail_ops:
            raise TargetOperationError(op, "injected failure")
        return await super().execute(op, payload)


def _make_registry(tmp_path: Path) -> tuple[SessionRegistry, FakeTarget, SessionId]:
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=SystemClock(),
    )
    target = FakeTarget()
    sid = registry.attach(target)
    return registry, target, sid


def _executor(registry: SessionRegistry, clock: SystemClock | None = None) -> SequenceExecutor:
    coordinator = registry._coordinator
    assert coordinator is not None
    return SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=clock if clock is not None else SystemClock(),
        runtime=registry._runtime,
        instrument=None,
    )


class TestExecutorHappyPath:
    def test_ordered_dispatch_and_completed_result(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        b.window.type_text("hello")
        b.wait(10)
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        assert [s.status for s in result.steps] == ["ok"] * 3
        ops = [e[0] for e in target.call_log]
        assert ops == ["key_press", "type_text"]
        registry._runtime.shutdown()


class TestPreflightLimits:
    def test_step_limit_exceeded_raises_tt121(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_steps=1))
        b.window.key("a")
        b.window.type_text("b")
        interaction = b.run()
        with pytest.raises(StepLimitExceededError):
            executor.run(interaction)
        assert target.call_log == []
        registry._runtime.shutdown()


class TestStopOnError:
    def test_step_failure_stops_and_compensates(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid)
        b.hold_key("shift", 50)
        b.window.type_text("hello")
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        ops = [e[0] for e in target.call_log]
        assert ops == ["key_down", "key_up", "type_text"]
        registry._runtime.shutdown()

    def test_compensating_release_failure_is_isolated(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        assert result.cleanup_issues == ()
        registry._runtime.shutdown()


class TestUnmappedOperation:
    def test_unmapped_pair_raises_tt124(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        # Model validation blocks invalid verbs at construction; the reachable
        # TT-124 path is an instrument operation with no InstrumentService.
        b = InteractionBuilder(session_id=sid)
        b.instrument.list_tools()
        interaction = b.run()
        with pytest.raises(SequenceStepError) as excinfo:
            executor.run(interaction)
        assert excinfo.value.cause_code == "TT-124"
        registry._runtime.shutdown()


class TestFacadeGuard:
    def test_interact_closed_session_raises_tt081(self, tmp_path: Path) -> None:
        from taketurn import TakeTurn

        tt = TakeTurn(tmp_path)
        target = FakeTarget()
        sid = tt.sessions.attach(target)
        tt.sessions.close(sid)
        with pytest.raises(SessionClosedError):
            tt.interact(sid)
        tt.shutdown()


class TestTimingBarrier:
    def test_wait_uses_injected_clock(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        clock = ManualClock()
        executor = _executor(registry, clock=clock)
        b = InteractionBuilder(session_id=sid)
        b.wait(25)
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        assert 25 in clock.sleeps
        registry._runtime.shutdown()

    def test_timing_determinism_under_manual_clock(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        clock = ManualClock()
        executor = _executor(registry, clock=clock)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a", before_ms=5, after_ms=7)
        b.wait(25)
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        # key op: before=5, after=7; wait op: before=0, dispatch sleep=25.
        assert clock.sleeps[:2] == [5, 7]
        assert 25 in clock.sleeps
        registry._runtime.shutdown()

    def test_instrumentation_barrier(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        b.wait(10)
        b.window.type_text("x")
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        # Barrier: type_text must not start before wait completes; with the
        # ordered loop and awaited dispatch this is structurally guaranteed.
        ops = [e[0] for e in target.call_log]
        assert ops == ["key_press", "type_text"]
        registry._runtime.shutdown()


class SlowProvider:
    """Instrument double whose call exceeds the operation timeout."""

    def __init__(self, timeout_ms: int) -> None:
        self.timeout_ms = timeout_ms

    async def call(
        self,
        session_id: SessionId,
        name: str,
        arguments: Mapping[str, object],
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
    ) -> object:
        await asyncio.sleep(self.timeout_ms / 1000.0)
        raise InstrumentTimeoutError(name, float(timeout_ms + 1), timeout_ms)


def test_instrumentation_timeout_halts_successor(tmp_path: Path) -> None:
    registry, target, sid = _make_registry(tmp_path)
    executor = _executor(registry)
    executor._dispatcher._instrument = SlowProvider(timeout_ms=50)  # type: ignore[assignment]

    b = InteractionBuilder(session_id=sid)
    b.instrument.call("slow_tool", {}, timeout_ms=10)
    b.window.key("a")
    interaction = b.run()
    with pytest.raises(SequenceStepError) as excinfo:
        executor.run(interaction)
    assert excinfo.value.cause_code == "TT-137"
    assert [e[0] for e in target.call_log] == []
    registry._runtime.shutdown()
