"""Red-phase integration test for facade shutdown with live held key (IT-7.1.1).

Verifies that TakeTurn.shutdown() with a live FakeTarget session holding a key
mid-sequence releases the key exactly once and stops the runtime within the
timeout bound.

Expected to FAIL (red) until the tracker_for wiring lands in SequenceExecutor
and the TakeTurn facade (ADR-706).
"""

from __future__ import annotations

import time

import pytest
from taketurn import TakeTurn
from taketurn.models import SessionId
from taketurn.window.held_input import HeldInputTracker
from taketurn.window.models import HoldKind
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.manual_clock import ManualClock


@pytest.mark.flaky(reruns=3)
def test_shutdown_live_session_mid_sequence_releases_key_once_within_bound(
    tmp_path: object,
) -> None:
    # Arrange
    clock = ManualClock()
    target = FakeTarget()
    tt = TakeTurn(storage_root=tmp_path, clock=clock)  # type: ignore[arg-type]
    handle = tt.open(target)
    session_id: SessionId = handle.session_id
    physical_releases: list[str] = []

    async def key_releaser() -> None:
        physical_releases.append("key_up:enter")

    tracker_for = tt._sequence_executor._tracker_for  # type: ignore[attr-defined]
    tracker: HeldInputTracker = tracker_for(session_id)
    tracker.acquire(HoldKind.KEY, "enter", "win_live", key_releaser)
    assert tracker.active_for(HoldKind.KEY, "enter") is not None  # type: ignore[attr-defined]
    # Act
    started = time.monotonic()
    report = tt.shutdown(timeout_s=6.0)
    elapsed = time.monotonic() - started
    # Assert
    assert report.runtime_stopped is True
    assert session_id in report.closed
    assert physical_releases == ["key_up:enter"]
    assert tracker.active_for(HoldKind.KEY, "enter") is None  # type: ignore[attr-defined]
    assert tt._sessions.list_active() == []
    assert elapsed < 6.0, f"shutdown exceeded bound: {elapsed:.3f}s"
