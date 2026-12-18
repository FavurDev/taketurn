"""Headless unit tests for harness.containment and launch containment wiring (GR-166eeb33.1.5)."""

from __future__ import annotations

import ctypes
import importlib
import io
import os
import signal
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from harness.config import HarnessConfig
from harness.launch import launch_game


def _containment() -> Any:
    """Import harness.containment lazily so red-phase collection counts every test."""
    return importlib.import_module("harness.containment")


class _FakeProc:
    """Minimal Popen double with scripted poll() sequence."""

    def __init__(self, pid: int = 4242, polls: list[int | None] | None = None) -> None:
        self.pid = pid
        self._polls = list(polls) if polls is not None else [None, None, 0]
        self.stdout = io.StringIO("")
        self.stderr = io.StringIO("")
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        if self._polls:
            self.returncode = self._polls.pop(0)
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


def test_posix_containment_uses_start_new_session(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    mod = _containment()
    monkeypatch.setattr(sys, "platform", "linux")
    # Act
    containment = mod.create_containment()
    # Assert
    assert containment.kind == "group"
    assert containment.popen_kwargs() == {"start_new_session": True}


def test_posix_terminate_sends_sigterm_then_sigkill_to_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    mod = _containment()
    monkeypatch.setattr(sys, "platform", "linux")
    proc = _FakeProc(pid=4242, polls=[None, None, None, None])
    killpg_calls: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "getpgid", lambda pid: 4242, raising=False)
    monkeypatch.setattr(
        os,
        "killpg",
        lambda pgid, sig: killpg_calls.append((pgid, int(sig))),
        raising=False,
    )
    sigkill = getattr(signal, "SIGKILL", 9)
    monkeypatch.setattr(signal, "SIGKILL", sigkill, raising=False)
    containment = mod.create_containment()
    # Act
    assigned = containment.assign(proc.pid)
    containment.terminate(proc, 0.01)
    # Assert
    assert assigned is True
    assert killpg_calls[0] == (4242, int(signal.SIGTERM))
    assert killpg_calls[-1] == (4242, int(sigkill))


def test_windows_containment_sets_kill_on_job_close(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    mod = _containment()
    monkeypatch.setattr(sys, "platform", "win32")
    recorded: dict[str, Any] = {
        "set_info": [],
        "assign": [],
        "close": [],
    }

    class _FakeFunc:
        def __init__(self, fn: Any) -> None:
            self._fn = fn
            self.argtypes: Any = None
            self.restype: Any = None

        def __call__(self, *args: Any) -> Any:
            return self._fn(*args)

    def _set_info(job: Any, info_class: int, ptr: Any, size: int) -> int:
        # Read LimitFlags from JOBOBJECT_EXTENDED_LIMIT_INFORMATION if passed byref.
        limit_flags = None
        obj = getattr(ptr, "_obj", None)
        if obj is not None and hasattr(obj, "BasicLimitInformation"):
            limit_flags = int(obj.BasicLimitInformation.LimitFlags)
        recorded["set_info"].append((job, info_class, limit_flags, size))
        return 1

    fake_k32 = SimpleNamespace(
        CreateJobObjectW=_FakeFunc(lambda _sa, _name: 0xABCD),
        SetInformationJobObject=_FakeFunc(_set_info),
        OpenProcess=_FakeFunc(lambda _access, _inherit, pid: 0x1000 + pid),
        AssignProcessToJobObject=_FakeFunc(
            lambda job, proc_h: recorded["assign"].append((job, proc_h)) or 1
        ),
        TerminateJobObject=_FakeFunc(lambda _job, _code: 1),
        CloseHandle=_FakeFunc(lambda handle: recorded["close"].append(handle) or 1),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: fake_k32, raising=False)
    # Act
    containment = mod.create_containment()
    assigned = containment.assign(1234)
    containment.close()
    # Assert
    assert containment.kind == "job"
    assert assigned is True
    assert len(recorded["set_info"]) == 1
    _job, info_class, limit_flags, _size = recorded["set_info"][0]
    assert info_class == 9
    assert limit_flags == 0x2000
    assert len(recorded["assign"]) == 1
    assert 0xABCD in recorded["close"]


def test_windows_containment_degrades_when_job_creation_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    mod = _containment()
    monkeypatch.setattr(sys, "platform", "win32")

    class _FakeFunc:
        def __init__(self, fn: Any) -> None:
            self._fn = fn
            self.argtypes: Any = None
            self.restype: Any = None

        def __call__(self, *args: Any) -> Any:
            return self._fn(*args)

    fake_k32 = SimpleNamespace(
        CreateJobObjectW=_FakeFunc(lambda _sa, _name: 0),
        SetInformationJobObject=_FakeFunc(lambda *_a: 0),
        AssignProcessToJobObject=_FakeFunc(lambda *_a: 0),
        TerminateJobObject=_FakeFunc(lambda *_a: 0),
        CloseHandle=_FakeFunc(lambda *_a: 1),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: fake_k32, raising=False)
    # Act
    containment = mod.create_containment()
    # Assert
    assert containment.kind == "none"
    assert containment.popen_kwargs() == {}


def test_launch_game_passes_start_new_session_and_assigns(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Arrange
    import harness.launch as launch_mod

    fake_python = tmp_path / "python.exe"
    fake_python.write_text("", encoding="utf-8")
    game_dir = tmp_path / "game"
    game_dir.mkdir()
    config = HarnessConfig(
        game_root=game_dir,
        game_python=fake_python,
        storage_root=tmp_path / "storage",
        window_title="Favur 2048",
        launch_timeout_s=5.0,
        teardown_budget_s=2.0,
        platform="windows",
    )
    events: dict[str, Any] = {"popen_kwargs": None, "assigned": [], "closed": 0}

    class _RecordingContainment:
        kind = "group"

        def popen_kwargs(self) -> dict[str, object]:
            return {"start_new_session": True}

        def assign(self, pid: int) -> bool:
            events["assigned"].append(pid)
            return True

        def terminate(self, proc: Any, wait_timeout: float) -> None:
            return None

        def close(self) -> None:
            events["closed"] += 1

    fake_proc = _FakeProc(pid=7777, polls=[None, None, 0])

    def _fake_popen(argv: Any, **kwargs: Any) -> _FakeProc:
        events["popen_kwargs"] = kwargs
        return fake_proc

    monkeypatch.setattr(
        launch_mod, "create_containment", lambda: _RecordingContainment(), raising=True
    )
    # Act
    with launch_game(config, "plain", popen=_fake_popen, settle_s=0.0):
        pass
    # Assert
    assert events["popen_kwargs"] is not None
    assert events["popen_kwargs"].get("start_new_session") is True
    assert events["assigned"] == [7777]
    assert events["closed"] >= 1
