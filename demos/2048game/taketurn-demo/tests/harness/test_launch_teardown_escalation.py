"""Headless TDD tests for GR-ace8aea2.3.5: GameProcess locking, bounded streams, escalation."""

from __future__ import annotations

import io
import logging
import subprocess
import threading
import types
from collections import deque
from pathlib import Path
from typing import Any

import pytest

from harness import launch as launch_mod
from harness.errors import LaunchError
from harness.launch import GameProcess, LaunchMode, _read_stdout
from harness.teardown import bounded_teardown


class _NonExitingPopen:
    """Mock Popen that never exits even after kill()."""

    def __init__(self, pid: int = 4242) -> None:
        self.pid = pid
        self.killed = False
        self.terminated = False
        self.stdout = io.StringIO("")
        self.stderr = io.StringIO("")

    def poll(self) -> int | None:
        return None

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True

    def wait(self, timeout: float | None = None) -> int:
        raise subprocess.TimeoutExpired(cmd=["fake"], timeout=timeout or 0.1)


class _SpyLock:
    """Lock wrapper recording acquire/release counts and whether lock is currently held."""

    def __init__(self) -> None:
        self._inner = threading.Lock()
        self.acquires = 0
        self.held = False

    def __enter__(self) -> _SpyLock:
        self._inner.acquire()
        self.acquires += 1
        self.held = True
        return self

    def __exit__(self, *_args: object) -> None:
        self.held = False
        self._inner.release()


def test_bounded_teardown_escalates_to_force_kill_and_reports_leftover(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real GameProcess + non-exiting Popen: failed reap -> alive() True -> force_kill -> leftover_pids."""
    fake_popen = _NonExitingPopen(pid=4242)
    proc = GameProcess(
        pid=4242,
        mode=LaunchMode.MCP,
        seed=None,
        port=None,
        evidence_dir=tmp_path,
        _proc=fake_popen,  # type: ignore[arg-type]
    )

    def _failing_reap(self: GameProcess) -> None:
        raise RuntimeError("reap failed")

    alive_observations: list[bool] = []
    orig_alive = GameProcess.alive

    def _spy_alive(self: GameProcess) -> bool:
        val = orig_alive(self)
        alive_observations.append(val)
        return val

    monkeypatch.setattr(GameProcess, "reap", _failing_reap)
    monkeypatch.setattr(GameProcess, "alive", _spy_alive)

    fake_turn = types.SimpleNamespace(
        sessions=types.SimpleNamespace(close=lambda _sid: None),
        shutdown=lambda timeout_s=10.0: None,
    )

    report = bounded_teardown(fake_turn, [], [proc], shutdown=False)

    assert fake_popen.killed is True
    assert report.leftover_pids == (4242,)
    assert any("reap(4242)" in err for err in report.errors)
    assert True in alive_observations


def test_force_kill_does_not_mark_reaped_when_proc_still_alive(tmp_path: Path) -> None:
    """force_kill() must not mark _reaped True when poll() still returns None."""
    fake_popen = _NonExitingPopen(pid=5151)
    proc = GameProcess(
        pid=5151,
        mode=LaunchMode.PLAIN,
        seed=None,
        port=None,
        evidence_dir=tmp_path,
        _proc=fake_popen,  # type: ignore[arg-type]
    )

    proc.force_kill()

    assert fake_popen.killed is True
    assert proc.alive() is True
    assert proc._reaped is False


def test_stream_storage_is_bounded() -> None:
    """_read_stdout keeps at most STREAM_LINE_CAP lines in a ring buffer."""
    cap = launch_mod.STREAM_LINE_CAP
    sink: deque[str] = deque(maxlen=cap)
    lock = threading.Lock()
    port_event = threading.Event()
    failure_event = threading.Event()
    state: dict[str, Any] = {"port": None, "failure": None}
    lines = "".join(f"line-{i}\n" for i in range(1, cap + 51))
    stream = io.StringIO(lines)

    _read_stdout(stream, sink, lock, LaunchMode.PLAIN, port_event, failure_event, state, ())

    assert len(sink) == cap
    assert sink[0] == "line-51"
    assert sink[-1] == f"line-{cap + 50}"


def test_reaped_accesses_are_locked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """alive(), reap(), and force_kill() all acquire self._lock when accessing _reaped."""
    fake_popen = _NonExitingPopen(pid=6161)
    proc = GameProcess(
        pid=6161,
        mode=LaunchMode.PLAIN,
        seed=None,
        port=None,
        evidence_dir=tmp_path,
        _proc=fake_popen,  # type: ignore[arg-type]
    )
    spy_lock = _SpyLock()
    proc._lock = spy_lock  # type: ignore[assignment]
    monkeypatch.setattr(launch_mod, "_reap_proc", lambda *_a, **_kw: None)

    before_alive = spy_lock.acquires
    proc.alive()
    assert spy_lock.acquires > before_alive

    before_reap = spy_lock.acquires
    proc.reap()
    assert spy_lock.acquires > before_reap

    # Reset _reaped and make poll() return 0 so force_kill updates _reaped under lock
    proc._reaped = False
    monkeypatch.setattr(fake_popen, "poll", lambda: 0)
    before_fk = spy_lock.acquires
    proc.force_kill()
    assert spy_lock.acquires > before_fk
    assert proc._reaped is True


def test_containment_assign_failure_is_logged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """launch_game logs a warning with pid when containment.assign raises."""
    fake_popen = _NonExitingPopen(pid=7272)

    class _FailingContainment:
        kind = "fake-job"

        def popen_kwargs(self) -> dict[str, Any]:
            return {}

        def assign(self, pid: int) -> bool:
            raise OSError(f"cannot assign pid {pid}")

        def terminate(self) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr(launch_mod, "create_containment", lambda **_kw: _FailingContainment())
    monkeypatch.setattr(launch_mod, "_reap_proc", lambda *_a, **_kw: None)

    from harness.config import load_config

    cfg = load_config(storage_root=tmp_path)
    with caplog.at_level(logging.WARNING), pytest.raises(LaunchError) as exc_info:
        with launch_mod.launch_game(
            cfg, LaunchMode.PLAIN, popen=lambda *_a, **_kw: fake_popen
        ):
            pass

    assert exc_info.value.reason == "containment_failed"
    assert any("7272" in rec.getMessage() for rec in caplog.records)
