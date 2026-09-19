"""Red-phase unit tests for ResourceLedger (Phase 2 Sprint 2 Task 2).

Covers M2 UT-7 (reverse-order release), M2 UT-8 (failure capture),
idempotence, and edge cases per the approved pseudocode.
Expected to FAIL (red) until ResourceLedger exists in session.py.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import cast

import pytest

from taketurn.models import ResourceKind
from taketurn.session import ResourceEntry, ResourceLedger


def _recorder(log: list[str], label: str) -> Callable[[], Awaitable[None]]:
    async def _release() -> None:
        log.append(label)

    return _release


def _failing(
    log: list[str], label: str, error: BaseException
) -> Callable[[], Awaitable[None]]:
    async def _release() -> None:
        log.append(label)
        raise error

    return _release


@pytest.mark.asyncio
async def test_release_all_reverse_order_and_exact_invocation() -> None:
    # Arrange
    ledger = ResourceLedger()
    call_log: list[str] = []
    ledger.register(ResourceKind.TASK, "task_1", _recorder(call_log, "release_a"))
    ledger.register(ResourceKind.LOCK, "lock_1", _recorder(call_log, "release_b"))
    ledger.register(
        ResourceKind.FILE_HANDLE, "file_1", _recorder(call_log, "release_c")
    )
    # Act
    warnings = await ledger.release_all()
    # Assert
    assert warnings == []
    assert call_log == ["release_c", "release_b", "release_a"]
    assert ledger.resource_count == 0


@pytest.mark.asyncio
async def test_release_all_captures_exceptions_as_cleanup_warnings() -> None:
    # Arrange
    ledger = ResourceLedger()
    call_log: list[str] = []
    ledger.register(ResourceKind.TASK, "task_first", _recorder(call_log, "first"))
    ledger.register(
        ResourceKind.LOCK,
        "lock_failing",
        _failing(call_log, "failing", RuntimeError("simulated connection failure")),
    )
    ledger.register(ResourceKind.INPUT_HOLD, "hold_third", _recorder(call_log, "third"))
    # Act
    warnings = await ledger.release_all()
    # Assert
    assert call_log == ["third", "failing", "first"]
    assert len(warnings) == 1
    assert warnings[0].kind == ResourceKind.LOCK
    assert warnings[0].handle == "lock_failing"
    assert "simulated connection failure" in warnings[0].message
    assert warnings[0].schema_version == 1
    assert ledger.resource_count == 0


@pytest.mark.asyncio
async def test_release_all_idempotent_noop() -> None:
    # Arrange
    ledger = ResourceLedger()
    invocations: list[str] = []
    ledger.register(ResourceKind.TOKEN, "token_1", _recorder(invocations, "invoked"))
    first_warnings = await ledger.release_all()
    assert len(invocations) == 1
    assert first_warnings == []
    # Act
    second_warnings = await ledger.release_all()
    # Assert
    assert second_warnings == []
    assert invocations == ["invoked"]
    assert ledger.resource_count == 0


@pytest.mark.asyncio
async def test_empty_ledger_release_returns_empty_warnings() -> None:
    # Arrange
    ledger = ResourceLedger()
    assert ledger.resource_count == 0
    # Act
    warnings = await ledger.release_all()
    # Assert
    assert warnings == []
    assert ledger.resource_count == 0


@pytest.mark.asyncio
async def test_register_after_release_raises_runtime_error() -> None:
    # Arrange
    ledger = ResourceLedger()
    await ledger.release_all()

    async def dummy() -> None:
        pass

    # Act & Assert
    with pytest.raises(RuntimeError):
        ledger.register(ResourceKind.TASK, "task_late", dummy)


@pytest.mark.asyncio
async def test_register_validation_rejects_empty_handle_or_non_callable() -> None:
    # Arrange
    ledger = ResourceLedger()

    async def dummy() -> None:
        pass

    # Act & Assert
    with pytest.raises(ValueError):
        ledger.register(ResourceKind.TASK, "", dummy)
    with pytest.raises(ValueError):
        ledger.register(
            ResourceKind.TASK,
            "handle",
            cast("Callable[[], Awaitable[None]]", "not_callable"),
        )
    assert ledger.resource_count == 0


@pytest.mark.asyncio
async def test_multiple_failing_releasers_all_captured() -> None:
    # Arrange
    ledger = ResourceLedger()
    ledger.register(ResourceKind.TASK, "t1", _failing([], "t1", KeyError("err1")))
    ledger.register(ResourceKind.LOCK, "l2", _failing([], "l2", ValueError("err2")))
    # Act
    warnings = await ledger.release_all()
    # Assert
    assert len(warnings) == 2
    assert warnings[0].handle == "l2"
    assert warnings[1].handle == "t1"


def test_target_process_not_in_resource_kind() -> None:
    # Arrange & Act
    names = {member.name for member in ResourceKind}
    # Assert
    assert names == {"TASK", "LOCK", "FILE_HANDLE", "TOKEN", "INPUT_HOLD"}
    for forbidden in ("PROCESS", "TARGET", "TARGET_PROCESS", "PID"):
        assert forbidden not in names


@pytest.mark.asyncio
async def test_cancelled_error_propagates_not_captured() -> None:
    # Arrange
    ledger = ResourceLedger()
    call_log: list[str] = []
    ledger.register(
        ResourceKind.TASK, "t1", _failing([], "t1", asyncio.CancelledError())
    )
    ledger.register(ResourceKind.LOCK, "l2", _recorder(call_log, "l2"))
    # Act & Assert
    with pytest.raises(asyncio.CancelledError):
        await ledger.release_all()


def test_resource_entry_container() -> None:
    # Arrange
    async def dummy() -> None:
        pass

    # Act
    entry = ResourceEntry(kind=ResourceKind.TASK, handle="h1", releaser=dummy)
    # Assert
    assert entry.kind == ResourceKind.TASK
    assert entry.handle == "h1"
    assert entry.releaser is dummy
