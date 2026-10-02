"""Red-phase unit tests for HeldInputTracker single ownership (ADR-706, TD-GP6-3).

Covers UT-7.1.11-7.1.17: tracker visibility of compensator-acquired holds,
exactly-once release on session close, no-op compensator release after tracker
release, 100-iteration randomized yield-point race test, AST statelessness scan,
release_code boundaries, and release_all error mapping.

Expected to FAIL (red) until HeldInputTracker gains release_code/active_for and
HoldCompensator becomes HoldCompensator(tracker_for, dispatcher).
"""

from __future__ import annotations

import asyncio
import ast
import random
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from taketurn.models import SessionId
from taketurn.sequence.compensate import HoldCompensator
from taketurn.sequence.dispatch import OperationDispatcher
from taketurn.sequence.model import Operation
from taketurn.session import ResourceLedger
from taketurn.window.held_input import HeldInputTracker
from taketurn.window.models import HoldKind


def _key_up_op(op_id: str, key: str) -> Operation:
    """Build a compensating key_up operation."""
    return Operation(
        operation_id=op_id, position=1, family="window", verb="key_up", args={"key": key}
    )


@pytest.mark.asyncio
async def test_tracker_visibility_of_compensator_holds() -> None:
    # Arrange
    ledger = ResourceLedger()
    tracker = HeldInputTracker(ledger=ledger)
    dispatcher = MagicMock(spec=OperationDispatcher)
    compensator = HoldCompensator(  # type: ignore[call-arg]
        tracker_for=lambda sid: tracker, dispatcher=dispatcher
    )
    session_id = SessionId("ses_test1")
    op = _key_up_op("op_0001", "ctrl")
    # Act
    record = await compensator.register(op, session_id)  # type: ignore[func-returns-value,misc]
    # Assert
    assert record is not None
    assert record in tracker.held()
    assert tracker.active_for(HoldKind.KEY, "ctrl") == record  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_exactly_once_release_on_session_close() -> None:
    # Arrange
    adapter_release_count = 0

    async def fake_releaser() -> None:
        nonlocal adapter_release_count
        adapter_release_count += 1

    async def mock_dispatch(op: Any, ctx: Any) -> Any:
        await fake_releaser()
        return {"status": "ok"}

    ledger = ResourceLedger()
    tracker = HeldInputTracker(ledger=ledger)
    dispatcher = MagicMock(spec=OperationDispatcher)
    dispatcher.dispatch = mock_dispatch
    compensator = HoldCompensator(  # type: ignore[call-arg]
        tracker_for=lambda sid: tracker, dispatcher=dispatcher
    )
    session_id = SessionId("ses_test2")
    op = _key_up_op("op_0002", "shift")
    record = await compensator.register(op, session_id)  # type: ignore[func-returns-value,misc]
    assert record is not None
    assert tracker.active_for(HoldKind.KEY, "shift") == record  # type: ignore[attr-defined]
    # Act
    await ledger.release_all()
    # Assert
    assert adapter_release_count == 1, f"Expected 1 release, got {adapter_release_count}"
    assert len(tracker.held()) == 0


@pytest.mark.asyncio
async def test_noop_compensator_release_after_tracker_release() -> None:
    # Arrange
    dispatch_count = 0

    async def mock_dispatch(op: Any, ctx: Any) -> Any:
        nonlocal dispatch_count
        dispatch_count += 1
        return {"status": "ok"}

    dispatcher = MagicMock(spec=OperationDispatcher)
    dispatcher.dispatch = mock_dispatch
    ledger = ResourceLedger()
    tracker = HeldInputTracker(ledger=ledger)
    compensator = HoldCompensator(  # type: ignore[call-arg]
        tracker_for=lambda sid: tracker, dispatcher=dispatcher
    )
    session_id = SessionId("ses_test3")
    op = _key_up_op("op_0003", "alt")
    record = await compensator.register(op, session_id)  # type: ignore[func-returns-value,misc]
    # Act
    first_release = await tracker.release_code(HoldKind.KEY, "alt")  # type: ignore[attr-defined]
    second_issues = await compensator.release_all(session_id, [record])  # type: ignore[call-arg]
    # Assert
    assert first_release is True
    assert dispatch_count == 1
    assert second_issues == ()
    assert len(tracker.held()) == 0


def _make_yielding_releaser(
    rng: random.Random, counter: list[int]
) -> Callable[[], Awaitable[None]]:
    """Build a releaser double with a randomized yield point, counting invocations."""

    async def _releaser() -> None:
        if rng.choice([True, False]):
            await asyncio.sleep(0)
        counter.append(1)

    return _releaser


@pytest.mark.asyncio
async def test_concurrent_release_all_race_exactly_once() -> None:
    # Arrange + Act + Assert over 100 iterations
    for iteration in range(100):
        # Arrange
        rng = random.Random(7000 + iteration)
        physical_releases: list[int] = []
        releaser = _make_yielding_releaser(rng, physical_releases)
        ledger = ResourceLedger()
        tracker = HeldInputTracker(ledger=ledger)
        record = tracker.acquire(HoldKind.KEY, "escape", "handle_1", releaser)
        dispatcher = MagicMock(spec=OperationDispatcher)
        compensator = HoldCompensator(  # type: ignore[call-arg]
            tracker_for=lambda sid: tracker, dispatcher=dispatcher
        )
        session_id = SessionId("ses_race")
        # Act
        task1 = asyncio.create_task(ledger.release_all())
        task2 = asyncio.create_task(compensator.release_all(session_id, [record]))  # type: ignore[call-arg]
        await asyncio.gather(task1, task2)
        # Assert
        assert len(physical_releases) == 1, f"iter {iteration}: count={len(physical_releases)}"
        assert len(tracker.held()) == 0


def test_hold_compensator_is_stateless_ast() -> None:
    # Arrange
    source = Path("src/taketurn/sequence/compensate.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "HoldCompensator"
    )
    # Act
    self_attrs: set[str] = set()
    collection_attrs: set[str] = set()
    for node in ast.walk(cls):
        target: ast.expr | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        if (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
        ):
            self_attrs.add(target.attr)
            if isinstance(
                value, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
            ):
                collection_attrs.add(target.attr)
            elif (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id in ("list", "dict", "set")
            ):
                collection_attrs.add(target.attr)
    # Assert
    assert collection_attrs == set(), f"collection attrs found: {collection_attrs}"
    assert self_attrs == {"_tracker_for", "_dispatcher"}, f"attrs: {self_attrs}"


@pytest.mark.asyncio
async def test_release_code_boundary_conditions() -> None:
    # Arrange
    ledger = ResourceLedger()
    tracker = HeldInputTracker(ledger=ledger)
    # Act
    res_not_held = await tracker.release_code(HoldKind.KEY, "nonexistent")  # type: ignore[attr-defined]
    await tracker.release_all()
    res_after_release_all = await tracker.release_code(  # type: ignore[attr-defined]
        HoldKind.KEY, "nonexistent"
    )
    # Assert
    assert res_not_held is False
    assert res_after_release_all is False


@pytest.mark.asyncio
async def test_release_all_maps_releaser_error_to_cleanup_issue() -> None:
    # Arrange
    async def failing_releaser() -> None:
        raise RuntimeError("adapter bus disconnected")

    ledger = ResourceLedger()
    tracker = HeldInputTracker(ledger=ledger)
    rec1 = tracker.acquire(HoldKind.KEY, "failing_key", "win1", failing_releaser)
    compensator = HoldCompensator(  # type: ignore[call-arg]
        tracker_for=lambda sid: tracker, dispatcher=MagicMock(spec=OperationDispatcher)
    )
    # Act
    issues = await compensator.release_all(SessionId("ses_err"), [rec1])  # type: ignore[call-arg]
    # Assert
    assert len(issues) == 1
    assert issues[0].stage == "release_hold"
    assert "adapter bus disconnected" in issues[0].message
