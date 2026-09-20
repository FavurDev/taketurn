"""Lifecycle integration: create-execute-close against FakeTarget (M2 UT-12)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.errors import SessionClosedError
from taketurn.models import ResourceKind, SessionStatus
from taketurn.session import SessionRegistry
from tests.fixtures.fake_target import FakeTarget


def test_session_lifecycle_end_to_end_against_fake_target(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    registry = SessionRegistry(storage_manager=storage)
    target = FakeTarget(target_key="live_fake_target_1")
    cleanups: list[str] = []

    async def releaser() -> None:
        cleanups.append("hold_released")

    # Act (creation)
    sid = registry.create(target)
    assert target.alive is True
    assert target.release_count == 0
    assert len(target.call_log) == 0
    # Act (resource registration)
    registry._ledgers[sid].register(ResourceKind.INPUT_HOLD, "hold_1", releaser)
    assert registry._ledgers[sid].resource_count == 1
    # Act (execution)
    exec_res = registry.execute(sid, "test_step", {"x": 10})
    assert exec_res["status"] == "ok"
    assert exec_res["op"] == "test_step"
    assert len(target.call_log) == 1
    assert target.call_log[0] == ("test_step", {"x": 10})
    # Act (teardown)
    report = registry.close(sid)
    # Assert
    assert report.session_id == sid
    assert report.already_closed is False
    assert report.warnings == ()
    assert registry._ledgers[sid].resource_count == 0
    assert cleanups == ["hold_released"]
    assert target.release_count == 1
    assert target.alive is True


def test_target_alive_and_responsive_after_session_closed() -> None:
    # Arrange
    registry = SessionRegistry()
    target = FakeTarget(target_key="surviving_target")
    sid = registry.create(target)
    registry.close(sid)
    # Act
    post_exec = asyncio.run(target.execute("health_check", {"probe": True}))
    # Assert
    assert target.alive is True
    assert post_exec["status"] == "ok"
    assert post_exec["echo"]["probe"] is True


def test_closed_session_rejects_subsequent_execution() -> None:
    # Arrange
    registry = SessionRegistry()
    target = FakeTarget(target_key="tgt_closed_routing")
    sid = registry.create(target)
    registry.close(sid)
    # Act & Assert
    with pytest.raises(SessionClosedError) as excinfo:
        registry.execute(sid, "late_op", {})
    assert excinfo.value.code == "TT-081"


def test_registry_rejects_invalid_close_timeout() -> None:
    # Arrange / Act / Assert
    with pytest.raises(ValueError):
        SessionRegistry(close_timeout_ms=-1)
    with pytest.raises(ValueError):
        SessionRegistry(close_timeout_ms=True)  # type: ignore[arg-type]


def test_cancel_closed_session_is_noop() -> None:
    # Arrange
    registry = SessionRegistry()
    target = FakeTarget(target_key="cancel_closed_noop")
    sid = registry.create(target)
    registry.close(sid)
    # Act
    registry.cancel(sid)
    # Assert
    assert registry.get(sid).status == SessionStatus.CLOSED


def test_cancel_swallows_failing_callbacks_and_tasks() -> None:
    # Arrange
    registry = SessionRegistry()
    target = FakeTarget(target_key="cancel_swallow")
    sid = registry.create(target)

    def bad_callback() -> None:
        raise RuntimeError("boom")

    registry._cancel_callbacks[sid].append(bad_callback)
    # Act
    registry.cancel(sid)
    # Assert
    assert registry.get(sid).status == SessionStatus.CANCELLING


def test_close_captures_releaser_and_target_failures_as_warnings(
    tmp_path: Path,
) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    registry = SessionRegistry(storage_manager=storage)

    class FailingReleaseTarget(FakeTarget):
        async def release(self) -> None:
            self.release_count += 1
            raise RuntimeError("release boom")

    target = FailingReleaseTarget(target_key="warn_target")
    sid = registry.create(target)

    async def bad_releaser() -> None:
        raise RuntimeError("releaser boom")

    registry._ledgers[sid].register(
        ResourceKind.FILE_HANDLE, "bad_handle", bad_releaser
    )
    # Act
    report = registry.close(sid)
    # Assert
    assert report.already_closed is False
    assert len(report.warnings) == 2
    assert target.alive is True


def test_close_captures_persistence_failure_as_warning(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    registry = SessionRegistry(storage_manager=storage)
    target = FakeTarget(target_key="persist_fail")
    sid = registry.create(target)
    storage.write_json = lambda relative, payload: (_ for _ in ()).throw(
        OSError("disk full")
    )  # type: ignore[method-assign]
    # Act
    report = registry.close(sid)
    # Assert
    assert report.already_closed is False
    assert any("persistence failed" in w.message.lower() for w in report.warnings)


def test_execute_unknown_id_raises_not_found() -> None:
    # Arrange
    from taketurn.errors import SessionNotFoundError

    registry = SessionRegistry()
    # Act & Assert
    with pytest.raises(SessionNotFoundError):
        registry.execute("ses_deadbeefdeadbeefdeadbeefdeadbeef", "op", {})


def test_close_abandons_pending_in_flight_task_as_warning() -> None:
    # Arrange
    registry = SessionRegistry(close_timeout_ms=1)
    target = FakeTarget(target_key="inflight_warn")
    sid = registry.create(target)

    class _StubTask:
        def done(self) -> bool:
            return False

        def cancel(self) -> bool:
            return True

        def __str__(self) -> str:
            return "stub-task"

    registry._in_flight_tasks[sid].add(_StubTask())  # type: ignore[arg-type]
    # Act
    report = registry.close(sid)
    # Assert
    assert any("In-flight task" in w.message for w in report.warnings)


def test_close_captures_ledger_release_crash_as_warning(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    registry = SessionRegistry(storage_manager=storage)
    target = FakeTarget(target_key="ledger_crash")
    sid = registry.create(target)

    async def _boom() -> tuple[object, ...]:
        raise RuntimeError("ledger crash")

    registry._ledgers[sid].release_all = _boom  # type: ignore[method-assign]
    # Act
    report = registry.close(sid)
    # Assert
    assert any("ledger" in w.handle for w in report.warnings)


def test_list_active_skips_closed_sessions() -> None:
    # Arrange
    registry = SessionRegistry()
    sid_a = registry.create(FakeTarget(target_key="list_a"))
    sid_b = registry.create(FakeTarget(target_key="list_b"))
    registry.close(sid_a)
    # Act
    active = registry.list_active()
    # Assert
    assert [s.session_id for s in active] == [sid_b]
