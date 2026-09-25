"""Red-phase unit tests for the CaptureGuard nested-capture refusal (Task 5, AC-5.4)."""

from __future__ import annotations

import threading

import pytest

from taketurn.errors import NestedCaptureError
from taketurn.models import SessionId
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.capture_guard import CaptureGuard


class TestCaptureGuard:
    """CaptureGuard TT-122 refusal and guaranteed cleanup on every exit path."""

    def test_acquire_release_cycle(self) -> None:
        guard = CaptureGuard()
        sid = SessionId("sess_guard")
        guard.acquire(sid)
        assert guard.is_active(sid) is True
        guard.release(sid)
        assert guard.is_active(sid) is False
        # Release is idempotent.
        guard.release(sid)
        assert guard.is_active(sid) is False

    def test_second_acquire_raises_tt122(self) -> None:
        guard = CaptureGuard()
        sid = SessionId("sess_guard2")
        guard.acquire(sid)
        with pytest.raises(NestedCaptureError) as exc_info:
            guard.acquire(sid)
        assert exc_info.value.code == "TT-122"
        assert exc_info.value.session_id == sid
        # The existing entry is unaffected.
        assert guard.is_active(sid) is True

    def test_independent_sessions_do_not_conflict(self) -> None:
        guard = CaptureGuard()
        sid_a = SessionId("sess_a")
        sid_b = SessionId("sess_b")
        guard.acquire(sid_a)
        guard.acquire(sid_b)
        guard.release(sid_a)
        assert guard.is_active(sid_b) is True

    def test_thread_safety_under_concurrent_acquire(self) -> None:
        guard = CaptureGuard()
        sid = SessionId("sess_threaded")
        guard.acquire(sid)
        failures: list[Exception] = []

        def try_acquire() -> None:
            try:
                guard.acquire(sid)
            except NestedCaptureError:
                return
            failures.append(AssertionError("second acquire unexpectedly succeeded"))

        threads = [threading.Thread(target=try_acquire) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5)
        assert failures == []
        assert guard.is_active(sid) is True


class TestBuilderGuardIntegration:
    """Guard entry lifecycle across builder run/discard/exception exits (AC-5.4)."""

    def test_run_releases_guard_entry(self) -> None:
        guard = CaptureGuard()
        sid = SessionId("sess_run")
        builder = InteractionBuilder(session_id=sid, guard=guard)
        builder.wait(1)
        builder.run()
        assert guard.is_active(sid) is False
        # A new builder opens successfully afterwards.
        InteractionBuilder(session_id=sid, guard=guard).run()

    def test_discard_releases_guard_entry(self) -> None:
        guard = CaptureGuard()
        sid = SessionId("sess_discard")
        builder = InteractionBuilder(session_id=sid, guard=guard)
        builder.wait(1)
        builder.discard()
        assert guard.is_active(sid) is False

    def test_exceptional_context_exit_releases_guard_entry(self) -> None:
        guard = CaptureGuard()
        sid = SessionId("sess_exc")
        with pytest.raises(RuntimeError, match="boom"):
            with InteractionBuilder(session_id=sid, guard=guard) as ix:
                ix.wait(1)
                raise RuntimeError("boom")
        assert guard.is_active(sid) is False
        # A new builder opens successfully after the exceptional exit.
        InteractionBuilder(session_id=sid, guard=guard).run()

    def test_nested_builder_refused_existing_unaffected(self) -> None:
        guard = CaptureGuard()
        sid = SessionId("sess_nested")
        first = InteractionBuilder(session_id=sid, guard=guard)
        first.wait(1)
        with pytest.raises(NestedCaptureError):
            InteractionBuilder(session_id=sid, guard=guard)
        # The existing builder is unaffected and still records.
        ack = first.wait(2)
        assert ack.position == 2
        first.run()
        assert guard.is_active(sid) is False

    def test_discard_is_idempotent(self) -> None:
        guard = CaptureGuard()
        sid = SessionId("sess_discard2")
        builder = InteractionBuilder(session_id=sid, guard=guard)
        builder.discard()
        builder.discard()
        assert guard.is_active(sid) is False
