"""Headless unit tests for the Linux parent-death shim, argv wrapping, and fail-closed containment.

Phase 5 Sprint 1 Task 2 (ADR-502): verifies ``harness.containment.wrap_argv``,
``harness._pdeath_shim.main``, and fail-closed ``containment.assign()`` handling
in ``harness.launch.launch_game`` without real subprocesses, displays, or sleeps.
"""

from __future__ import annotations

import dataclasses
import importlib
import io
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import harness.launch as launch_mod
from harness.config import HarnessConfig, load_config
from harness.errors import LaunchError
from harness.launch import launch_game


def _containment() -> Any:
    """Import harness.containment lazily so red-phase collection counts every test."""
    return importlib.import_module("harness.containment")


def _pdeath_shim() -> Any:
    """Import harness._pdeath_shim lazily so red-phase collection counts every test."""
    return importlib.import_module("harness._pdeath_shim")


class _FakeProc:
    """Minimal Popen double recording reap calls."""

    def __init__(self, pid: int = 4242) -> None:
        self.pid: int = pid
        self.stdout: io.StringIO = io.StringIO("")
        self.stderr: io.StringIO = io.StringIO("")
        self.returncode: int | None = None
        self.calls: list[str] = []

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.calls.append("terminate")
        self.returncode = -15

    def kill(self) -> None:
        self.calls.append("kill")
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append(f"wait:{timeout}")
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


class _RecordingContainment:
    """Containment double recording assign, terminate, and close calls."""

    def __init__(self, kind: str, *, assign_result: bool = True) -> None:
        self.kind: str = kind
        self._assign_result: bool = assign_result
        self.assign_calls: list[int] = []
        self.terminate_calls: list[tuple[Any, float]] = []
        self.close_calls: int = 0

    def popen_kwargs(self) -> dict[str, object]:
        return {"start_new_session": True} if self.kind == "group" else {}

    def assign(self, pid: int) -> bool:
        self.assign_calls.append(pid)
        return self._assign_result

    def terminate(self, proc: Any, wait_timeout: float) -> None:
        self.terminate_calls.append((proc, wait_timeout))
        proc.terminate()
        proc.wait(timeout=wait_timeout)

    def close(self) -> None:
        self.close_calls += 1


class _FakeLibc:
    """Injectable libc double recording prctl calls in a shared event list."""

    def __init__(self, result: int, events: list[tuple[Any, ...]]) -> None:
        self._result: int = result
        self._events: list[tuple[Any, ...]] = events

    def prctl(self, *args: Any) -> int:
        self._events.append(("prctl", *args))
        return self._result


def make_config(tmp_path: Path) -> HarnessConfig:
    """Build a HarnessConfig backed by a dummy interpreter file in tmp_path."""
    dummy_python = tmp_path / "python.exe"
    dummy_python.write_text("", encoding="utf-8")
    base = load_config(storage_root=tmp_path)
    return dataclasses.replace(
        base,
        game_root=tmp_path,
        game_python=dummy_python,
        launch_timeout_s=5.0,
    )


def test_wrap_argv_prefixes_shim_and_preserves_original_argv(tmp_path: Path) -> None:
    # Arrange
    mod = _containment()
    original = ["/opt/py/bin/python", "-m", "src.game.main"]
    shim = tmp_path / "_pdeath_shim.py"
    shim.write_text("", encoding="utf-8")

    # Act
    wrapped = mod.wrap_argv(original, shim_path=shim)

    # Assert
    assert wrapped == [original[0], str(shim), "--", *original]
    assert wrapped[0] == original[0]
    assert wrapped[1].endswith("_pdeath_shim.py")
    assert wrapped[2] == "--"
    assert wrapped[3:] == original
    assert original == ["/opt/py/bin/python", "-m", "src.game.main"]


def test_wrap_argv_default_shim_path_is_next_to_containment_module() -> None:
    # Arrange
    mod = _containment()

    # Act
    wrapped = mod.wrap_argv(["/opt/py/bin/python", "-m", "src.game.main"])

    # Assert
    assert Path(wrapped[1]).name == "_pdeath_shim.py"
    assert Path(wrapped[1]).is_file() is True
    assert Path(wrapped[1]).parent == Path(mod.__file__).resolve().parent
    assert wrapped[2] == "--"


def test_wrap_argv_empty_argv_returns_empty_list() -> None:
    # Arrange
    mod = _containment()

    # Act
    result = mod.wrap_argv([])

    # Assert
    assert result == []


def test_wrap_argv_raises_when_shim_missing(tmp_path: Path) -> None:
    # Arrange
    mod = _containment()
    missing = tmp_path / "absent_shim.py"

    # Act
    with pytest.raises(FileNotFoundError) as ei:
        mod.wrap_argv(["py"], shim_path=missing)

    # Assert
    assert str(missing) in str(ei.value)


def test_launch_game_linux_argv_is_shim_wrapped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    config = make_config(tmp_path)
    containment = _RecordingContainment(kind="group", assign_result=True)
    fake = _FakeProc()
    recorded: list[tuple[list[str], dict[str, Any]]] = []

    def _popen(argv: list[str], **kw: Any) -> _FakeProc:
        recorded.append((list(argv), dict(kw)))
        return fake

    monkeypatch.setattr(launch_mod, "create_containment", lambda: containment)

    # Act
    with launch_game(config, "plain", popen=_popen, settle_s=0.0):
        pass

    # Assert
    assert len(recorded) == 1
    argv = recorded[0][0]
    assert argv[0] == str(config.game_python)
    assert Path(argv[1]).name == "_pdeath_shim.py"
    assert argv[2] == "--"
    assert argv[3:] == [str(config.game_python), "-m", "src.game.main"]
    assert recorded[0][1]["start_new_session"] is True


def test_shim_calls_prctl_before_execv_with_original_argv() -> None:
    # Arrange
    shim = _pdeath_shim()
    events: list[tuple[Any, ...]] = []
    libc = _FakeLibc(result=0, events=events)

    def _fake_execv(path: str, args: list[str]) -> None:
        events.append(("execv", path, list(args)))

    sink = io.StringIO()
    command = ["/opt/py/bin/python", "-m", "src.game.main"]

    # Act
    shim.main(["--", *command], libc=libc, execv=_fake_execv, stderr=sink)

    # Assert
    assert events[0][0] == "prctl"
    assert events[0][1] == 1
    assert events[0][2] == 9
    assert events[1] == ("execv", command[0], command)
    prctl_idx = next(i for i, ev in enumerate(events) if ev[0] == "prctl")
    execv_idx = next(i for i, ev in enumerate(events) if ev[0] == "execv")
    assert prctl_idx < execv_idx
    assert sink.getvalue() == ""


def test_shim_nonzero_prctl_exits_70_without_exec() -> None:
    # Arrange
    shim = _pdeath_shim()
    events: list[tuple[Any, ...]] = []
    libc = _FakeLibc(result=1, events=events)

    def _fake_execv(path: str, args: list[str]) -> None:
        events.append(("execv", path, list(args)))

    sink = io.StringIO()

    # Act
    rc = shim.main(
        ["--", "/opt/py/bin/python", "-m", "src.game.main"],
        libc=libc,
        execv=_fake_execv,
        stderr=sink,
    )

    # Assert
    assert rc == 70
    assert not any(ev[0] == "execv" for ev in events)
    assert events[0][0] == "prctl"
    assert events[0][1] == 1
    assert events[0][2] == 9
    assert "prctl failed" in sink.getvalue()


def test_shim_missing_separator_exits_70_without_exec() -> None:
    # Arrange
    shim = _pdeath_shim()
    events: list[tuple[Any, ...]] = []
    libc = _FakeLibc(result=0, events=events)

    def _fake_execv(path: str, args: list[str]) -> None:
        events.append(("execv", path, list(args)))

    sink = io.StringIO()

    # Act
    rc = shim.main(
        ["/opt/py/bin/python", "-m", "src.game.main"],
        libc=libc,
        execv=_fake_execv,
        stderr=sink,
    )

    # Assert
    assert rc == 70
    assert events == []
    assert sink.getvalue() != ""


def test_shim_empty_command_after_separator_exits_70_without_exec() -> None:
    # Arrange
    shim = _pdeath_shim()
    events: list[tuple[Any, ...]] = []
    libc = _FakeLibc(result=0, events=events)

    def _fake_execv(path: str, args: list[str]) -> None:
        events.append(("execv", path, list(args)))

    sink = io.StringIO()

    # Act
    rc = shim.main(["--"], libc=libc, execv=_fake_execv, stderr=sink)

    # Assert
    assert rc == 70
    assert events == []
    assert sink.getvalue() != ""


@pytest.mark.parametrize("kind", ["job", "group"])
def test_assign_false_reaps_child_and_raises_containment_failed(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    config = make_config(tmp_path)
    containment = _RecordingContainment(kind=kind, assign_result=False)
    fake = _FakeProc(pid=4242)

    def _popen(argv: list[str], **kw: Any) -> _FakeProc:
        return fake

    monkeypatch.setattr(launch_mod, "create_containment", lambda: containment)

    # Act
    with (
        pytest.raises(LaunchError) as ei,
        launch_game(config, "plain", popen=_popen, settle_s=0.0),
    ):
        pytest.fail("launch_game must not yield when assign() returns False")

    # Assert
    assert ei.value.reason == "containment_failed"
    assert containment.assign_calls == [4242]
    assert containment.terminate_calls != []
    assert "terminate" in fake.calls
    assert "wait:5.0" in fake.calls
    assert fake.poll() is not None
    assert containment.close_calls >= 1


def test_launch_game_missing_shim_raises_containment_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    containment_mod = _containment()
    config = make_config(tmp_path)
    containment = _RecordingContainment(kind="group", assign_result=True)
    popen_calls: list[list[str]] = []

    def _popen(argv: list[str], **kw: Any) -> _FakeProc:
        popen_calls.append(list(argv))
        return _FakeProc()

    monkeypatch.setattr(launch_mod, "create_containment", lambda: containment)
    monkeypatch.setattr(
        containment_mod,
        "default_shim_path",
        lambda: tmp_path / "absent_shim.py",
        raising=False,
    )

    # Act
    with (
        pytest.raises(LaunchError) as ei,
        launch_game(config, "plain", popen=_popen, settle_s=0.0),
    ):
        pass

    # Assert
    assert ei.value.reason == "containment_failed"
    assert popen_calls == []
    assert containment.close_calls >= 1


@pytest.mark.gui
@pytest.mark.linux
def test_parent_sigkill_leaves_no_child(tmp_path: Path) -> None:
    """Marker-gated live Linux proof: SIGKILL on parent kills the shimmed child within 5.0 s."""
    # Arrange
    import psutil

    helper = tmp_path / "parent_helper.py"
    helper.write_text(
        "import time\n"
        "from harness.config import load_config\n"
        "from harness.launch import launch_game\n"
        "cfg = load_config()\n"
        "with launch_game(cfg, 'plain') as game:\n"
        "    print(game.pid, flush=True)\n"
        "    time.sleep(30.0)\n",
        encoding="utf-8",
    )
    parent = subprocess.Popen(
        [sys.executable, str(helper)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert parent.stdout is not None
    pid_line = parent.stdout.readline().strip()
    child_pid = int(pid_line)

    # Act
    os.kill(parent.pid, getattr(signal, "SIGKILL", 9))
    parent.wait(timeout=5.0)
    deadline = time.monotonic() + 5.0
    while psutil.pid_exists(child_pid) and time.monotonic() < deadline:
        time.sleep(0.05)

    # Assert
    assert not psutil.pid_exists(child_pid), f"Child pid {child_pid} survived parent SIGKILL"
