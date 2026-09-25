"""Red-phase unit tests for OperationTiming, Clock, and apply() (Sprint 3 Task 2).

Covers TEST-1..TEST-7 per the pseudocode Testing Boundary. Expected to FAIL
(red) until src/taketurn/timing.py exists.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.fixtures.manual_clock import ManualClock


def test_operation_timing_defaults() -> None:
    # Arrange
    from taketurn.timing import OperationTiming

    # Act
    timing = OperationTiming()
    # Assert
    assert timing.before_ms == 0
    assert timing.after_ms == 0
    assert timing.timeout_ms is None


def test_operation_timing_negative_and_type_validation() -> None:
    # Arrange
    from taketurn.timing import OperationTiming

    cases: list[tuple[dict[str, object], str]] = [
        ({"before_ms": -1}, "before_ms"),
        ({"after_ms": -10}, "after_ms"),
        ({"timeout_ms": -5}, "timeout_ms"),
        ({"before_ms": True}, "before_ms"),
        ({"after_ms": "10"}, "after_ms"),
        ({"timeout_ms": 5.5}, "timeout_ms"),
    ]
    # Act & Assert
    for kwargs, expected_field in cases:
        with pytest.raises(ValueError, match=expected_field):
            OperationTiming(**kwargs)  # type: ignore[arg-type]
    # Verification of no side effects
    clock = ManualClock()
    invoked: list[str] = []
    with pytest.raises(ValueError, match="before_ms"):
        OperationTiming(before_ms=-5)
    assert clock.sleeps == []
    assert invoked == []


@pytest.mark.asyncio
async def test_apply_sequencing_with_manual_clock() -> None:
    # Arrange
    from taketurn.timing import OperationTiming, apply

    clock = ManualClock()
    timing = OperationTiming(before_ms=250, after_ms=100)
    events: list[str] = []

    async def op() -> str:
        clock.mark("executing_op")
        events.append("op_executed")
        return "result_ok"

    # Act
    result = await apply(timing=timing, op=op, clock=clock)
    # Assert
    assert result == "result_ok"
    assert clock.sleeps == [250, 100]
    assert clock.events == ["sleep:250", "marker:executing_op", "sleep:100"]
    assert events == ["op_executed"]


@pytest.mark.asyncio
async def test_apply_exception_skips_after_sleep() -> None:
    # Arrange
    from taketurn.timing import OperationTiming, apply

    clock = ManualClock()
    timing = OperationTiming(before_ms=150, after_ms=300)

    class CustomTargetError(Exception):
        pass

    async def failing_op() -> str:
        clock.mark("failing_op")
        raise CustomTargetError("operation crashed")

    # Act & Assert
    with pytest.raises(CustomTargetError, match="operation crashed"):
        await apply(timing=timing, op=failing_op, clock=clock)
    assert clock.sleeps == [150]
    assert clock.events == ["sleep:150", "marker:failing_op"]
    assert 300 not in clock.sleeps


@pytest.mark.asyncio
async def test_apply_carries_timeout_passively() -> None:
    # Arrange
    from taketurn.timing import OperationTiming, apply

    clock = ManualClock()
    timing = OperationTiming(before_ms=50, after_ms=50, timeout_ms=1000)

    async def op() -> int:
        clock.mark("exec_op")
        return 42

    # Act
    result = await apply(timing=timing, op=op, clock=clock)
    # Assert
    assert result == 42
    assert timing.timeout_ms == 1000
    assert clock.sleeps == [50, 50]
    assert clock.events == ["sleep:50", "marker:exec_op", "sleep:50"]


@pytest.mark.asyncio
async def test_apply_zero_sleeps() -> None:
    # Arrange
    from taketurn.timing import OperationTiming, apply

    clock = ManualClock()
    timing = OperationTiming(before_ms=0, after_ms=0)

    async def op() -> str:
        clock.mark("op")
        return "done"

    # Act
    result = await apply(timing=timing, op=op, clock=clock)
    # Assert
    assert result == "done"
    # Rationale: ManualClock mirrors SystemClock yield-only semantics for
    # non-positive sleeps (ms <= 0 yields an execution turn only: no
    # recording, no clock advance, no event). Hence zero before/after
    # delays leave sleeps empty and only the op marker is recorded.
    assert clock.sleeps == []
    assert clock.events == ["marker:op"]


@pytest.mark.asyncio
async def test_system_clock_smoke() -> None:
    # Arrange
    from taketurn.timing import OperationTiming, SystemClock, apply

    clock = SystemClock()
    timing = OperationTiming(before_ms=10, after_ms=10)

    async def op() -> str:
        return "ok"

    t0 = clock.monotonic_ms()
    # Act
    result = await apply(timing=timing, op=op, clock=clock)
    elapsed_ms = clock.monotonic_ms() - t0
    # Assert
    assert result == "ok"
    assert elapsed_ms >= 15
    assert elapsed_ms < 2000


def test_allowlists_include_timing() -> None:
    # Arrange
    root = Path(__file__).resolve().parents[2]
    files = [
        root / "tests" / "test_mcp_pin.py",
        root / "tests" / "test_mcp_support_matrix.py",
        root / "tests" / "test_ttic_v1_contract.py",
        root / "tests" / "test_ttic_v1_verification_cases.py",
    ]
    # Act & Assert
    for path in files:
        content = path.read_text(encoding="utf-8")
        assert '"timing.py"' in content, f"{path.name} missing timing.py allowlist entry"
