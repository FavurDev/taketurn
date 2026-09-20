"""Red-phase unit tests for session close/cancel (Phase 2 Sprint 2 Task 6).

Covers M2 UT-9 (close idempotence), M2 UT-8 (releaser warning capture),
timeout exhaustion, unknown-session errors, and cancel isolation.
Expected to FAIL (red) until close/cancel exist in session.py.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from taketurn.errors import SessionNotFoundError
from taketurn.models import ResourceKind, SessionId, SessionStatus
from taketurn.session import SessionRegistry
from tests.fixtures.fake_target import FakeTarget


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


def test_session_close_idempotent_second_call() -> None:
    # Arrange
    target = FakeTarget(target_key="tgt_close_1")
    registry = SessionRegistry()
    session_id = registry.create(target)
    calls: list[str] = []
    registry._ledgers[session_id].register(
        ResourceKind.TASK, "res_1", _recorder(calls, "rel")
    )
    # Act
    report1 = registry.close(session_id)
    closed_at_first = registry._sessions[session_id].closed_at
    report2 = registry.close(session_id)
    closed_at_second = registry._sessions[session_id].closed_at
    # Assert
    assert report1.already_closed is False
    assert report1.warnings == ()
    assert report2.already_closed is True
    assert report2.released == ()
    assert report2.warnings == ()
    assert closed_at_first is not None
    assert closed_at_second == closed_at_first
    assert calls == ["rel"]
    assert target.release_count == 1


def test_session_close_captures_releaser_warnings() -> None:
    # Arrange
    registry = SessionRegistry()
    session_id = registry.create(FakeTarget(target_key="tgt_fail"))
    calls: list[str] = []
    registry._ledgers[session_id].register(
        ResourceKind.TASK,
        "res_a",
        _failing(calls, "a", RuntimeError("releaser A failed")),
    )
    registry._ledgers[session_id].register(
        ResourceKind.LOCK, "res_b", _recorder(calls, "b")
    )
    # Act
    report = registry.close(session_id)
    # Assert
    assert len(report.warnings) == 1
    assert report.warnings[0].handle == "res_a"
    assert report.warnings[0].kind == ResourceKind.TASK
    assert "releaser A failed" in report.warnings[0].message
    assert calls == ["b", "a"]
    assert registry._sessions[session_id].status == SessionStatus.CLOSED


def test_session_close_timeout_exhaustion_produces_warning() -> None:
    # Arrange
    registry = SessionRegistry(close_timeout_ms=50)
    session_id = registry.create(FakeTarget(target_key="tgt_timeout"))
    loop = asyncio.new_event_loop()
    try:
        task = loop.create_task(asyncio.sleep(500))
        registry._in_flight_tasks[session_id].add(task)
        # Act
        report = registry.close(session_id)
        # Assert
        assert len(report.warnings) >= 1
        assert any(
            "In-flight task exceeded close_timeout_ms" in w.message
            for w in report.warnings
        )
        assert registry._sessions[session_id].status == SessionStatus.CLOSED
        assert task.cancelled() or task.done()
    finally:
        loop.close()


def test_close_and_cancel_unknown_session_raises_not_found() -> None:
    # Arrange
    registry = SessionRegistry()
    unknown_id = SessionId("ses_nonexistent_1234567890abcdef")
    # Act & Assert
    with pytest.raises(SessionNotFoundError, match="ses_nonexistent_1234567890abcdef"):
        registry.close(unknown_id)
    with pytest.raises(SessionNotFoundError, match="ses_nonexistent_1234567890abcdef"):
        registry.cancel(unknown_id)


def test_session_cancel_idempotent_and_isolated() -> None:
    # Arrange
    registry = SessionRegistry()
    sid_1 = registry.create(FakeTarget(target_key="tgt_1"))
    sid_2 = registry.create(FakeTarget(target_key="tgt_2"))
    # Act
    registry.cancel(sid_1)
    registry.cancel(sid_1)
    # Assert
    assert registry._sessions[sid_1].status == SessionStatus.CANCELLING
    assert registry._sessions[sid_2].status == SessionStatus.ACTIVE


# TEST-T7-09..12 red-phase regression tests (Sprint 4 Task 7).

_CLOSE_SETTLE_SOURCE_GUARD = (
    "except (RuntimeError, asyncio.CancelledError)",
    "intentional",
)


def _assert_narrowed_settle_source() -> None:
    # Arrange
    from pathlib import Path

    source = Path("src/taketurn/session.py").read_text(encoding="utf-8")
    # Act
    narrowed = _CLOSE_SETTLE_SOURCE_GUARD[0] in source
    documented = _CLOSE_SETTLE_SOURCE_GUARD[1] in source.lower()
    # Assert
    assert narrowed, "close() settle must catch (RuntimeError, asyncio.CancelledError)"
    assert documented, "close() settle must document the intentional catch"


def _make_foreign_task(
    loop: asyncio.AbstractEventLoop, error: BaseException | None
) -> asyncio.Task[object]:
    async def _body() -> object:
        await asyncio.sleep(0)
        if error is not None:
            raise error
        return None

    task: asyncio.Task[object] = loop.create_task(_body())  # type: ignore[arg-type]
    return task


def test_t7_09_close_handles_foreign_loop_runtime_error() -> None:
    # Arrange
    from unittest.mock import patch

    registry = SessionRegistry()
    target = FakeTarget(target_key="tgt_t7_09")
    session_id = registry.create(target)
    loop = asyncio.new_event_loop()
    try:
        task = _make_foreign_task(loop, None)
        registry._in_flight_tasks[session_id].add(task)
        with patch.object(
            loop, "run_until_complete", side_effect=RuntimeError("Event loop closed")
        ):
            # Act
            report = registry.close(session_id)
        # Assert
        assert report.session_id == session_id
        assert report.already_closed is False
        assert registry.get(session_id).status == SessionStatus.CLOSED
        _assert_narrowed_settle_source()
    finally:
        loop.close()


def test_t7_10_close_handles_foreign_loop_cancelled_error() -> None:
    # Arrange
    from unittest.mock import patch

    registry = SessionRegistry()
    session_id = registry.create(FakeTarget(target_key="tgt_t7_10"))
    loop = asyncio.new_event_loop()
    try:
        task = _make_foreign_task(loop, None)
        registry._in_flight_tasks[session_id].add(task)
        with patch.object(
            loop, "run_until_complete", side_effect=asyncio.CancelledError()
        ):
            # Act
            report = registry.close(session_id)
        # Assert
        assert report.session_id == session_id
        assert registry.get(session_id).status == SessionStatus.CLOSED
        _assert_narrowed_settle_source()
    finally:
        loop.close()


def test_t7_11_close_handles_target_borne_exception() -> None:
    # Arrange
    from unittest.mock import patch

    target = FakeTarget(target_key="tgt_t7_11")
    registry = SessionRegistry()
    session_id = registry.create(target)
    loop = asyncio.new_event_loop()
    try:
        task = _make_foreign_task(loop, None)
        registry._in_flight_tasks[session_id].add(task)
        with patch.object(
            loop,
            "run_until_complete",
            side_effect=ConnectionResetError("Broken pipe"),
        ):
            # Act
            report = registry.close(session_id)
        # Assert
        assert report.session_id == session_id
        assert target.alive is True
        assert registry._ledgers[session_id].resource_count == 0
        _assert_narrowed_settle_source()
    finally:
        loop.close()


def test_t7_12_ledger_cleanup_runs_despite_settle_error() -> None:
    # Arrange
    from unittest.mock import patch

    registry = SessionRegistry()
    session_id = registry.create(FakeTarget(target_key="tgt_t7_12"))
    calls: list[str] = []
    registry._ledgers[session_id].register(
        ResourceKind.TASK, "res_1", _recorder(calls, "r1")
    )
    registry._ledgers[session_id].register(
        ResourceKind.LOCK, "res_2", _recorder(calls, "r2")
    )
    loop = asyncio.new_event_loop()
    try:
        task = _make_foreign_task(loop, None)
        registry._in_flight_tasks[session_id].add(task)
        with patch.object(loop, "run_until_complete", side_effect=RuntimeError("boom")):
            # Act
            report = registry.close(session_id)
        # Assert
        # NOTE (Sprint 4 Task 7): CloseReport.released is always () by contract
        # (_close_session_async never populates released_kinds); ledger cleanup
        # is proven by resource_count == 0 and both releasers having run.
        assert report.released == ()
        assert calls == ["r2", "r1"]
        assert registry._ledgers[session_id].resource_count == 0
        assert registry.get(session_id).status == SessionStatus.CLOSED
        _assert_narrowed_settle_source()
    finally:
        loop.close()
