"""Red-phase wiring tests for SessionRegistry timing/gating/snapshot (Task 5)."""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Mapping
from pathlib import Path

import pytest

from taketurn import TakeTurn
from taketurn.capabilities import (
    Capability,
    CapabilityGate,
    default_phase1_snapshot_provider,
)
from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.errors import CapabilityUnavailableError, TargetOperationError
from taketurn.models import SecretToken
from taketurn.session import SessionRegistry
from taketurn.timing import OperationTiming
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.manual_clock import ManualClock


class GatedTarget(FakeTarget):
    """FakeTarget requiring an unavailable capability."""

    def __init__(self, target_key: str = "test_target_ac1") -> None:
        super().__init__(target_key=target_key)

    def required_capabilities(self) -> frozenset[str]:
        return frozenset({Capability.CAPTURE_ACCELERATED.value})


class FailingTarget(FakeTarget):
    """FakeTarget whose execute always raises."""

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        self.call_log.append((op, dict(payload)))
        raise TargetOperationError(op=op, target_key=self.target_id, message="op_failed")


class IntervalTarget(FakeTarget):
    """FakeTarget recording execution intervals for overlap checks."""

    intervals: list[tuple[int, int]]
    _shared_counter: list[int] = [0]
    _shared_lock: threading.Lock = threading.Lock()

    def __init__(self, target_key: str = "shared_target_serial", delay_s: float = 0.0) -> None:
        super().__init__(target_key=target_key, delay_s=delay_s)
        self.intervals = []

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        with IntervalTarget._shared_lock:
            IntervalTarget._shared_counter[0] += 1
            start = IntervalTarget._shared_counter[0]
        result = await super().execute(op, payload)
        with IntervalTarget._shared_lock:
            IntervalTarget._shared_counter[0] += 1
            end = IntervalTarget._shared_counter[0]
        self.intervals.append((start, end))
        return result


def test_create_gating_raises_before_ledger_or_token() -> None:
    # Arrange
    gate = CapabilityGate()
    target = GatedTarget()
    id_calls: list[str] = []
    token_calls: list[str] = []

    def mock_id_source() -> str:
        id_calls.append("id")
        return "ses_test00000000000000000000000001"

    def mock_token_source() -> SecretToken:
        token_calls.append("token")
        return SecretToken("tok_test")

    registry = SessionRegistry(
        id_source=mock_id_source, token_source=mock_token_source, capability_gate=gate
    )
    # Act
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        registry.create(target)
    # Assert
    assert exc_info.value.capability == Capability.CAPTURE_ACCELERATED
    # On Linux without DISPLAY or WAYLAND_DISPLAY, capabilities._select_phase1_snapshot
    # selects backend="headless" with an empty evidence table, so the honest verdict
    # is "BLOCKED", and so it is on macOS, which has no adapter; on Windows and display-backed Linux, Phase 1 evidence records
    # CAPTURE_ACCELERATED as "NEGATIVE_RESULT".
    is_linux_headless = sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    )
    no_backend = is_linux_headless or sys.platform == "darwin"
    expected_verdict = "BLOCKED" if no_backend else "NEGATIVE_RESULT"
    assert exc_info.value.verdict == expected_verdict
    assert id_calls == []
    assert token_calls == []
    assert registry.list_active() == []
    assert registry._ledgers == {}
    assert registry._sessions == {}


def test_create_snapshot_persisted_and_stable_for_lifetime() -> None:
    # Arrange
    gate = CapabilityGate()
    expected_snap = gate.snapshot()
    target = FakeTarget(target_key="fake_target_snapshot")
    registry = SessionRegistry(capability_gate=gate)
    # Act
    session_id = registry.create(target)
    record_initial = registry.get(session_id)
    gate.snapshot()
    record_later = registry.get(session_id)
    # Assert
    assert record_initial.capabilities is not None
    assert record_initial.capabilities["platform"] == expected_snap.platform
    assert record_initial.capabilities["backend"] == expected_snap.backend
    assert record_initial.capabilities == record_later.capabilities
    assert record_initial.to_dict()["capabilities"] is not None


def test_execute_timing_validation_ordering_zero_sleeps() -> None:
    # Arrange
    clock = ManualClock()
    target = FakeTarget(target_key="fake_target_timing_invalid")
    registry = SessionRegistry(clock=clock)
    session_id = registry.create(target)
    # Act
    with pytest.raises(ValueError, match="before_ms"):
        registry.execute(session_id, "op_test", {}, timing=OperationTiming(before_ms=-100))
    # Assert
    assert clock.sleeps == []
    assert len(target.call_log) == 0


def test_execute_dispatches_wait_execute_wait_with_markers() -> None:
    # Arrange
    clock = ManualClock()
    target = FakeTarget(target_key="fake_target_timed")
    registry = SessionRegistry(clock=clock)
    session_id = registry.create(target)
    timing = OperationTiming(before_ms=250, after_ms=100)
    # Act
    result = registry.execute(session_id, "click", {"x": 10, "y": 20}, timing=timing)
    # Assert
    assert result["status"] == "ok"
    assert clock.sleeps == [250, 100]
    assert len(target.call_log) == 1
    assert clock.events == ["sleep:250", "sleep:100"]
    assert "execute:click:1" in target.markers


def test_execute_same_target_key_serializes_fifo() -> None:
    # Arrange
    coordinator = ConcurrencyCoordinator()
    registry = SessionRegistry(coordinator=coordinator)
    # Supply delay_s=0.01 so target execution occupies measurable time to expose any overlap
    t1 = IntervalTarget(target_key="shared_target_serial", delay_s=0.01)
    t2 = IntervalTarget(target_key="shared_target_serial", delay_s=0.01)
    s1 = registry.create(t1)
    s2 = registry.create(t2)
    # Act
    # Submit coordinated executions via runtime rather than bypassing coordinator locks
    f1 = registry._runtime.submit(s1, registry._coordinated_execute(s1, "op1", {}))
    f2 = registry._runtime.submit(s2, registry._coordinated_execute(s2, "op2", {}))
    r1 = f1.result(timeout=10)
    r2 = f2.result(timeout=10)
    # Assert
    assert r1["status"] == "ok"
    assert r2["status"] == "ok"
    all_intervals = t1.intervals + t2.intervals
    assert len(all_intervals) == 2
    (a_start, a_end), (b_start, b_end) = sorted(all_intervals)
    # Strict interval non-overlap assertion preserved intact
    assert a_end <= b_start


def test_coordinated_execute_unknown_session_raises() -> None:
    # Arrange
    from taketurn.models import SessionId
    from taketurn.errors import SessionNotFoundError

    registry = SessionRegistry()
    bad_id = SessionId("ses_ffffffffffffffffffffffffffffffff")
    # Act & Assert
    with pytest.raises(SessionNotFoundError):
        registry._runtime.run(registry._coordinated_execute(bad_id, "op", {}))


def test_coordinated_execute_closed_session_raises() -> None:
    # Arrange
    from taketurn.errors import SessionClosedError

    registry = SessionRegistry()
    target = FakeTarget()
    s = registry.create(target)
    registry.close(s)
    # Act & Assert
    with pytest.raises(SessionClosedError):
        registry._runtime.run(registry._coordinated_execute(s, "op", {}))


def test_execute_skips_after_sleep_on_target_failure() -> None:
    # Arrange
    clock = ManualClock()
    target = FailingTarget(target_key="fake_target_failing")
    registry = SessionRegistry(clock=clock)
    session_id = registry.create(target)
    # Act
    with pytest.raises(TargetOperationError):
        registry.execute(
            session_id, "bad_op", {}, timing=OperationTiming(before_ms=50, after_ms=150)
        )
    # Assert
    assert clock.sleeps == [50]
    assert len(target.call_log) == 1


def test_facade_composition_root_exposes_capabilities(tmp_path: Path) -> None:
    # Arrange
    storage_root = tmp_path
    expected_snapshot = default_phase1_snapshot_provider()
    expected_input_basic = (
        expected_snapshot.records[Capability.INPUT_BASIC].available
        if Capability.INPUT_BASIC in expected_snapshot.records
        else False
    )
    # Act
    app = TakeTurn(storage_root=storage_root)
    try:
        # Assert
        assert isinstance(app.capabilities, CapabilityGate)
        assert app.capabilities.supports(Capability.INPUT_BASIC) is expected_input_basic
        assert app.capabilities.supports(Capability.CAPTURE_ACCELERATED) is False
        assert isinstance(app._sessions._coordinator, ConcurrencyCoordinator)
    finally:
        app.shutdown()


def test_attach_gating_parity() -> None:
    # Arrange
    target = GatedTarget(target_key="test_target_attach")
    registry = SessionRegistry()
    # Act & Assert
    with pytest.raises(CapabilityUnavailableError):
        registry.attach(target)
    assert registry.list_active() == []
