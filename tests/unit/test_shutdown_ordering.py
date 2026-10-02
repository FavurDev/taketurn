"""TD-GP6-1 shutdown ordering regression suite (TDD RED phase).

Expected to FAIL (red) until ShutdownReport + TakeTurn.shutdown rework lands.
"""

from __future__ import annotations

import ast
import pathlib
import time
from typing import Any
from unittest.mock import patch

from taketurn import ShutdownReport, TakeTurn
from tests.fixtures.fake_target import FakeTarget


def _make_tt(tmp_path: pathlib.Path) -> TakeTurn:
    return TakeTurn(storage_root=tmp_path)


def test_shutdown_closes_active_sessions_before_runtime_stops(tmp_path: pathlib.Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    events: list[tuple[str, Any]] = []
    h1 = tt.open(FakeTarget(target_key="tgt_ord_1"))
    h2 = tt.open(FakeTarget(target_key="tgt_ord_2"))
    sid1 = h1.session_id
    sid2 = h2.session_id
    orig_close = tt._sessions.close
    orig_stop = tt._runtime.shutdown

    def close_spy(session_id: Any) -> Any:
        events.append(("session_close_start", session_id))
        report = orig_close(session_id)
        events.append(("session_close_end", session_id))
        return report

    def stop_spy(*args: Any, **kwargs: Any) -> Any:
        events.append(("runtime_stop", None))
        return orig_stop(*args, **kwargs)

    # Act
    with patch.object(tt._sessions, "close", side_effect=close_spy):
        with patch.object(tt._runtime, "shutdown", side_effect=stop_spy):
            report = tt.shutdown(timeout_s=2.0)
    # Assert
    assert set(report.closed) == {sid1, sid2}
    assert report.runtime_stopped is True
    stop_idx = next(i for i, e in enumerate(events) if e[0] == "runtime_stop")
    for sid in (sid1, sid2):
        end_idx = next(i for i, e in enumerate(events) if e == ("session_close_end", sid))
        assert end_idx < stop_idx


def test_shutdown_zero_active_sessions_stops_runtime_empty_report(tmp_path: pathlib.Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    # Act
    report = tt.shutdown(timeout_s=2.0)
    # Assert
    assert report.closed == ()
    assert report.failures == ()
    assert report.timed_out == ()
    assert report.runtime_stopped is True
    assert tt._runtime.is_running is False


def test_shutdown_idempotent_cached_report(tmp_path: pathlib.Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    target = FakeTarget(target_key="tgt_idem_1")
    tt.open(target)
    report_1 = tt.shutdown(timeout_s=2.0)
    releases_after_first = target.release_count
    # Act
    report_2 = tt.shutdown(timeout_s=2.0)
    # Assert
    assert report_2 is report_1
    assert target.release_count == releases_after_first


def test_shutdown_raising_close_recorded_as_cleanup_warning(tmp_path: pathlib.Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    h1 = tt.open(FakeTarget(target_key="tgt_raise_1"))
    h2 = tt.open(FakeTarget(target_key="tgt_raise_2"))
    sid1 = h1.session_id
    sid2 = h2.session_id
    orig = tt._sessions._close_session_async

    async def failing_close(sid: Any, record: Any, ledger: Any, tgt: Any) -> Any:
        if sid == sid1:
            raise RuntimeError("Simulated ledger failure")
        return await orig(sid, record, ledger, tgt)

    # Act
    with patch.object(tt._sessions, "_close_session_async", side_effect=failing_close):
        report = tt.shutdown(timeout_s=2.0)
    # Assert
    assert sid2 in report.closed
    assert any(
        "Simulated ledger failure" in w.message and w.handle == str(sid1) for w in report.failures
    )
    assert report.runtime_stopped is True


def test_shutdown_hanging_close_recorded_as_timed_out(tmp_path: pathlib.Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    h_ok = tt.open(FakeTarget(target_key="tgt_hang_ok"))
    h_hang = tt.open(FakeTarget(target_key="tgt_hang_slow"))
    sid_hang = h_hang.session_id
    orig = tt._sessions._close_session_async
    import asyncio as _asyncio

    async def slow_close(sid: Any, record: Any, ledger: Any, tgt: Any) -> Any:
        if sid == sid_hang:
            await _asyncio.sleep(10.0)
        return await orig(sid, record, ledger, tgt)

    t0 = time.monotonic()
    # Act
    with patch.object(tt._sessions, "_close_session_async", side_effect=slow_close):
        report = tt.shutdown(timeout_s=0.5)
    elapsed = time.monotonic() - t0
    # Assert
    assert elapsed < 3.0
    assert h_ok.session_id in report.closed
    assert sid_hang in report.timed_out
    assert report.runtime_stopped is True


def test_shutdown_never_terminates_sut(tmp_path: pathlib.Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    target = FakeTarget(target_key="tgt_sut_1")
    assert target.alive is True
    assert target.release_count == 0
    assert not hasattr(target, "kill")
    assert not hasattr(target, "terminate")
    tt.open(target)
    # Act
    report = tt.shutdown(timeout_s=2.0)
    # Assert
    assert target.release_count == 1
    assert target.alive is True
    assert not hasattr(target, "kill")
    assert not hasattr(target, "terminate")
    assert report.runtime_stopped is True


def test_shutdown_regression_td_gp6_1_active_sessions_closed(tmp_path: pathlib.Path) -> None:
    # Arrange
    from taketurn.models import SessionStatus

    tt = _make_tt(tmp_path)
    h = tt.open(FakeTarget(target_key="tgt_reg_1"))
    sid = h.session_id
    assert tt._sessions.get(sid).status == SessionStatus.ACTIVE
    # Act
    report = tt.shutdown()
    # Assert
    assert tt._sessions.get(sid).status == SessionStatus.CLOSED
    assert sid in report.closed


def test_shutdown_report_exported_and_frozen(tmp_path: pathlib.Path) -> None:
    # Arrange
    import taketurn

    # Act
    assert "ShutdownReport" in taketurn.__all__
    report = ShutdownReport()
    # Assert
    assert report.closed == ()
    assert report.failures == ()
    assert report.timed_out == ()
    assert report.elapsed_ms == 0
    assert report.runtime_stopped is False
    import dataclasses as _dc

    try:
        report.elapsed_ms = 5  # type: ignore[misc]
    except _dc.FrozenInstanceError:
        pass
    else:
        raise AssertionError("ShutdownReport must be frozen")


def test_shutdown_budget_allocation_and_elapsed_ms(tmp_path: pathlib.Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    tt.open(FakeTarget(target_key="tgt_bud_1"))
    # Act
    report = tt.shutdown(timeout_s=2.0)
    # Assert
    assert isinstance(report.elapsed_ms, int)
    assert report.elapsed_ms >= 0
    assert report.elapsed_ms < 10000
    assert report.runtime_stopped is True


def test_shutdown_on_loop_thread_raises_runtime_conflict_error(tmp_path: pathlib.Path) -> None:
    # Arrange
    from taketurn.errors import RuntimeConflictError

    tt = _make_tt(tmp_path)
    # Act / Assert
    with patch.object(
        type(tt._runtime), "is_running", new_callable=lambda: property(lambda self: True)
    ):
        with patch.object(tt._runtime, "_thread", None):

            async def _probe() -> bool:
                try:
                    tt.shutdown(timeout_s=1.0)
                except RuntimeConflictError:
                    return True
                return False

            assert tt._runtime.run(_probe()) is True


def test_shutdown_ordering_suite_headless_and_no_nested_pytest() -> None:
    # Arrange
    path = pathlib.Path("tests/unit/test_shutdown_ordering.py")
    # Act
    src = path.read_text(encoding="utf-8")
    code = src.split("def test_shutdown_ordering_suite_headless")[0]
    tree = ast.parse(code)
    # Assert
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
            )
            assert not any(
                "pytest" == n or n.startswith("pytest.") for n in names
            ), "forbidden child-runner import"
    assert "subprocess" not in code
    assert "Popen" not in code
    assert "pytest.main" not in code
    assert "elapsed >=" not in code and "elapsed>" not in code.replace(" ", "")
