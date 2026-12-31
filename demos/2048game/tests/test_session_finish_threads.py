"""Regression tests for the demo session-finish non-daemon thread guard (Phase 4 Sprint 2 Task 10)."""

from __future__ import annotations

import importlib.util
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from _pytest.warning_types import PytestWarning


def _load_guard_module() -> ModuleType:
    """Load demos/2048game/conftest.py by file path without registering pytest hooks."""
    path = Path(__file__).resolve().parents[1] / "conftest.py"
    spec = importlib.util.spec_from_file_location("favur2048_demo_conftest_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed_thread(name: str, *, daemon: bool) -> tuple[threading.Thread, threading.Event]:
    """Start a real thread blocked on an Event so tests can deterministically release it."""
    gate = threading.Event()
    thread = threading.Thread(target=gate.wait, name=name, daemon=daemon)
    thread.start()
    return (thread, gate)


def _release(thread: threading.Thread, gate: threading.Event) -> None:
    """Unblock and join a seeded thread, asserting clean termination."""
    gate.set()
    thread.join(2.0)
    assert not thread.is_alive()


def test_find_lingering_non_daemon_names_seeded_thread() -> None:
    """TEST 1 (AC-2): Seeded non-daemon thread is enumerated and named in the report; main thread excluded."""
    # Arrange
    guard = _load_guard_module()
    thread, gate = _seed_thread("favur2048-ttic-seeded", daemon=False)

    try:
        # Act
        lingering = guard.find_lingering_non_daemon()
        report = guard.format_lingering_report(lingering)

        # Assert
        assert thread in lingering
        assert "favur2048-ttic-seeded" in report
        assert threading.main_thread() not in lingering
    finally:
        _release(thread, gate)


def test_find_lingering_non_daemon_excludes_daemon_thread() -> None:
    """TEST 2 (AC-2 boundary): Daemon threads are excluded from the lingering non-daemon list."""
    # Arrange
    guard = _load_guard_module()
    thread, gate = _seed_thread("favur2048-mcp-seeded", daemon=True)

    try:
        # Act
        lingering = guard.find_lingering_non_daemon()

        # Assert
        assert thread not in lingering
    finally:
        _release(thread, gate)


@pytest.mark.flaky(reruns=3)
def test_bounded_join_returns_still_alive_thread_within_budget() -> None:
    """TEST 3 (AC-1 bound): A blocked thread is returned after the total budget without hanging."""
    # Arrange
    guard = _load_guard_module()
    thread, gate = _seed_thread("favur2048-ttic-blocked", daemon=False)

    try:
        start = time.monotonic()

        # Act
        still = guard.bounded_join_lingering([thread], per_thread_s=0.05, total_s=0.1)
        elapsed = time.monotonic() - start

        # Assert
        assert still == [thread]
        assert elapsed < 0.1 + 1.5
    finally:
        _release(thread, gate)


def test_bounded_join_returns_empty_for_thread_that_exits() -> None:
    """TEST 4 (AC-1 bound): A thread that has already exited is not returned as still alive."""
    # Arrange
    guard = _load_guard_module()
    thread, gate = _seed_thread("favur2048-ttic-finishing", daemon=False)

    try:
        gate.set()
        thread.join(2.0)

        # Act
        still = guard.bounded_join_lingering([thread], per_thread_s=0.05, total_s=0.1)

        # Assert
        assert still == []
    finally:
        _release(thread, gate)


def test_enforce_process_exit_calls_seam_only_when_lingering() -> None:
    """TEST 5 (AC-1 bound): enforce_process_exit invokes the exit seam only when threads linger."""
    # Arrange
    guard = _load_guard_module()
    calls: list[int] = []

    def exit_fn(status: int) -> None:
        calls.append(status)

    # Act 1
    result_empty = guard.enforce_process_exit(0, [], exit_fn=exit_fn)

    # Assert 1
    assert result_empty is False
    assert calls == []

    # Act 2
    result_nonempty = guard.enforce_process_exit(0, [object()], exit_fn=exit_fn)

    # Assert 2
    assert result_nonempty is True
    assert calls == [0]


def test_pytest_sessionfinish_names_seeded_thread_on_stderr(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """TEST 6 (AC-2): pytest_sessionfinish names the seeded thread on stderr, warns, and dumps stacks."""
    # Arrange
    guard = _load_guard_module()
    thread, gate = _seed_thread("favur2048-ttic-seeded", daemon=False)

    try:
        dumps: list[bool] = []
        monkeypatch.setattr(guard, "_dump_thread_stacks", lambda: dumps.append(True))
        session = SimpleNamespace()

        # Act
        with pytest.warns(PytestWarning):
            guard.pytest_sessionfinish(session=session, exitstatus=0)

        # Assert
        assert "favur2048-ttic-seeded" in capsys.readouterr().err
        assert dumps == [True]
        assert guard._SESSION_EXITSTATUS == 0
    finally:
        _release(thread, gate)


def test_pytest_unconfigure_forces_exit_when_thread_survives(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """TEST 7 (AC-1 bound): pytest_unconfigure forces exit with preserved status when a thread survives."""
    # Arrange
    guard = _load_guard_module()
    thread, gate = _seed_thread("favur2048-ttic-stuck", daemon=False)

    try:
        calls: list[int] = []
        monkeypatch.setattr(guard, "_PROCESS_EXIT", lambda status: calls.append(status))
        monkeypatch.setattr(guard, "find_lingering_non_daemon", lambda threads=None: [thread])
        monkeypatch.setattr(guard, "LINGERING_JOIN_PER_THREAD_S", 0.01)
        monkeypatch.setattr(guard, "LINGERING_JOIN_TOTAL_S", 0.02)
        guard._SESSION_EXITSTATUS = 0

        # Act
        guard.pytest_unconfigure(config=SimpleNamespace())

        # Assert
        assert calls == [0]
        assert "favur2048-ttic-stuck" in capsys.readouterr().err
    finally:
        _release(thread, gate)


def test_pytest_unconfigure_does_not_exit_when_no_thread_lingers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST 8 (AC-1): pytest_unconfigure does not force exit when no non-daemon thread lingers."""
    # Arrange
    guard = _load_guard_module()
    calls: list[int] = []
    monkeypatch.setattr(guard, "_PROCESS_EXIT", lambda status: calls.append(status))
    monkeypatch.setattr(guard, "find_lingering_non_daemon", lambda threads=None: [])

    # Act
    guard.pytest_unconfigure(config=SimpleNamespace())

    # Assert
    assert calls == []


def test_pytest_unconfigure_does_not_exit_when_thread_exits_within_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST 9 (AC-1): pytest_unconfigure does not force exit when the thread exits within the join budget."""
    # Arrange
    guard = _load_guard_module()
    thread, gate = _seed_thread("favur2048-ttic-finishing", daemon=False)

    try:
        gate.set()
        thread.join(2.0)
        calls: list[int] = []
        monkeypatch.setattr(guard, "_PROCESS_EXIT", lambda status: calls.append(status))
        monkeypatch.setattr(guard, "find_lingering_non_daemon", lambda threads=None: [thread])

        # Act
        guard.pytest_unconfigure(config=SimpleNamespace())

        # Assert
        assert calls == []
    finally:
        _release(thread, gate)


def test_guard_never_raises_when_probe_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """TEST 10 (AC-2 robustness): Failing probes are reported on stderr and swallowed without raising."""
    # Arrange
    guard = _load_guard_module()

    def _raise_boom(threads: object = None) -> list[threading.Thread]:
        raise RuntimeError("boom")

    monkeypatch.setattr(guard, "find_lingering_non_daemon", _raise_boom)

    # Act
    guard.pytest_sessionfinish(session=SimpleNamespace(), exitstatus=1)
    guard.pytest_unconfigure(config=SimpleNamespace())

    # Assert
    err = capsys.readouterr().err
    assert "probe failed" in err
    assert "teardown failed" in err
