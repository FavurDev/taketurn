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

    def test_nested_builder_refused_names_session_id(self) -> None:
        # Arrange: one open builder on the session.
        guard = CaptureGuard()
        sid = SessionId("sess_nested_name")
        first = InteractionBuilder(session_id=sid, guard=guard)
        first.wait(1)
        # Act: second open attempt.
        with pytest.raises(NestedCaptureError) as exc_info:
            InteractionBuilder(session_id=sid, guard=guard)
        # Assert: TT-122 names the session; existing builder unaffected.
        assert exc_info.value.code == "TT-122"
        assert exc_info.value.session_id == sid
        ack = first.wait(2)
        assert ack.position == 2
        first.run()
        assert guard.is_active(sid) is False

    def test_run_exception_releases_guard_entry(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Arrange: builder with a failing Interaction construction.
        import taketurn.sequence.builder as builder_mod

        guard = CaptureGuard()
        sid = SessionId("sess_run_exc")
        builder = InteractionBuilder(session_id=sid, guard=guard)
        builder.wait(1)

        def _boom(**kwargs: object) -> object:
            raise RuntimeError("run fail")

        monkeypatch.setattr(builder_mod, "Interaction", _boom)
        # Act: run raises.
        with pytest.raises(RuntimeError, match="run fail"):
            builder.run()
        # Assert: guard cleared and session reusable.
        assert guard.is_active(sid) is False
        monkeypatch.undo()
        InteractionBuilder(session_id=sid, guard=guard).run()
        assert guard.is_active(sid) is False

    def test_cross_session_independence(self) -> None:
        # Arrange: guard with two session ids.
        guard = CaptureGuard()
        sid_a = SessionId("sess_a2")
        sid_b = SessionId("sess_b2")
        # Act: open builders on both sessions.
        builder_a = InteractionBuilder(session_id=sid_a, guard=guard)
        builder_b = InteractionBuilder(session_id=sid_b, guard=guard)
        # Assert: independent lifecycle.
        assert guard.is_active(sid_a) is True
        assert guard.is_active(sid_b) is True
        builder_a.run()
        assert guard.is_active(sid_a) is False
        assert guard.is_active(sid_b) is True
        builder_b.run()
        assert guard.is_active(sid_b) is False

    def test_run_raising_mid_finalization_clears_guard(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Arrange: builder with recorded operations.
        import taketurn.sequence.builder as builder_mod

        guard = CaptureGuard()
        sid = SessionId("sess_mid_fin")
        builder = InteractionBuilder(session_id=sid, guard=guard)
        builder.wait(1)

        def _boom(**kwargs: object) -> object:
            raise TypeError("simulated error during Interaction construction")

        monkeypatch.setattr(builder_mod, "Interaction", _boom)
        # Act: run raises mid-finalization.
        with pytest.raises(TypeError, match="simulated error"):
            builder.run()
        # Assert: closed, guard cleared, session reusable.
        assert builder._closed is True
        assert guard.is_active(sid) is False
        monkeypatch.undo()
        InteractionBuilder(session_id=sid, guard=guard).run()
        assert guard.is_active(sid) is False

    def test_double_run_raises_guard_stays_cleared(self) -> None:
        # Arrange: builder already run once.
        guard = CaptureGuard()
        sid = SessionId("sess_double_run")
        builder = InteractionBuilder(session_id=sid, guard=guard)
        builder.wait(1)
        builder.run()
        # Act: second run attempt.
        with pytest.raises(RuntimeError, match="already closed"):
            builder.run()
        # Assert: guard stays cleared.
        assert guard.is_active(sid) is False

    def test_failed_init_does_not_leak_guard(self) -> None:
        # Arrange: guard and session id.
        from taketurn.sequence.model import SequenceLimits

        guard = CaptureGuard()
        sid = SessionId("sess_init_fail")
        # Act: invalid limits fail construction before acquire.
        with pytest.raises(ValueError):
            InteractionBuilder(session_id=sid, guard=guard, limits=SequenceLimits(max_steps=0))
        # Assert: guard untouched.
        assert guard.is_active(sid) is False

    def test_run_release_retry_clears_guard(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Arrange: release fails once then succeeds.
        guard = CaptureGuard()
        sid = SessionId("sess_release_retry")
        builder = InteractionBuilder(session_id=sid, guard=guard)
        builder.wait(1)
        calls: list[str] = []
        orig_release = guard.release

        def _flaky_release(target: SessionId) -> None:
            calls.append(str(target))
            if len(calls) == 1:
                raise RuntimeError("transient release failure")
            orig_release(target)

        monkeypatch.setattr(guard, "release", _flaky_release)
        # Act: run with flaky release.
        with pytest.raises(RuntimeError, match="transient release failure"):
            builder.run()
        # Assert: finally retried release so guard is cleared.
        assert guard.is_active(sid) is False

    def test_exit_backstop_clears_when_run_raises_pre_release(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Arrange: run patched to raise before releasing the guard.
        guard = CaptureGuard()
        sid = SessionId("sess_exit_backstop")
        builder = InteractionBuilder(session_id=sid, guard=guard)
        builder.wait(1)
        assert guard.is_active(sid) is True

        def _run_no_release() -> object:
            raise RuntimeError("run blew up pre-release")

        monkeypatch.setattr(builder, "run", _run_no_release)
        # Act: context exit dispatches to run which raises.
        with pytest.raises(RuntimeError, match="run blew up"):
            builder.__exit__(None, None, None)
        # Assert: __exit__ finally backstop cleared the guard.
        assert guard.is_active(sid) is False
