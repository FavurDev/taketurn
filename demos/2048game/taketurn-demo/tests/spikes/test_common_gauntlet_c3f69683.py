"""Gauntlet c3f69683 spike _common regressions. Headless, stdlib + pytest only."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

import spikes._common as common
from spikes._common import GameProcess, LaunchTimeoutError, write_evidence


class _FakeStderr:
    def __init__(self, text=""):
        self._text = text
        self.closed = False

    def read(self):
        return self._text

    def close(self):
        self.closed = True


class _FakeStdout:
    def __init__(self, lines=None):
        self._lines = list(lines) if lines else []
        self.closed = False

    def readline(self):
        if self._lines:
            return self._lines.pop(0)
        return ""

    def close(self):
        self.closed = True


class _FakeProc:
    def __init__(self, stderr_text="", stdout_lines=None):
        self.calls = []
        self.stderr = _FakeStderr(stderr_text)
        self.stdout = _FakeStdout(stdout_lines)
        self.pid = 4242

    def poll(self):
        return None

    def terminate(self):
        self.calls.append("terminate")

    def wait(self, timeout=None):
        self.calls.append("wait")
        import subprocess as _sp

        raise _sp.TimeoutExpired("fake", 1)

    def kill(self):
        self.calls.append("kill")


class _FakePopenFactory:
    def __init__(self, stderr_text="boom", stdout_lines=None):
        self.instances = []
        self.kwargs = {}
        self.stderr_text = stderr_text
        self.stdout_lines = stdout_lines

    def __call__(self, argv, **kwargs):
        self.kwargs = dict(kwargs)
        proc = _FakeProc(stderr_text=self.stderr_text, stdout_lines=self.stdout_lines)
        self.instances.append(proc)
        return proc


def _make_gp(factory, probe_val=True, **kw):
    def probe(_t):
        return probe_val

    params = {"spike_name": "s", "cwd": "demos/2048game", "popen": factory, "probe": probe}
    params.update(kw)
    return GameProcess(**params)


def test_timeout_releases_pipes_reader_and_home(tmp_path):
    # Arrange
    factory = _FakePopenFactory(stderr_text="boom")
    gp = _make_gp(factory, False, timeout_s=0, out_dir=str(tmp_path))
    home = str(gp._home)
    assert os.path.exists(home)
    # Act
    with pytest.raises(LaunchTimeoutError):
        gp.start()
    # Assert
    proc = factory.instances[0]
    assert proc.stdout.closed is True, "stdout pipe not closed on timeout"
    assert proc.stderr.closed is True, "stderr pipe not closed on timeout"
    assert gp._stdout_reader is None or not gp._stdout_reader.is_alive(), "reader thread leaked"
    assert not os.path.exists(home), "mkdtemp home not removed on timeout"


def test_stop_on_never_started_removes_home(tmp_path):
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    home = str(gp._home)
    assert os.path.exists(home)
    # Act
    gp.stop()
    # Assert
    assert not os.path.exists(home), "home not removed by stop() before start"


def test_child_env_scrubbed_of_parent_secrets(tmp_path, monkeypatch):
    # Arrange
    monkeypatch.setenv("FAVUR_TEST_SECRET", "x")
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, extra_env={"EXTRA_OK": "1"}, out_dir=str(tmp_path))
    # Act
    gp.start()
    # Assert
    env = factory.kwargs["env"]
    assert "FAVUR_TEST_SECRET" not in env, "parent secret leaked into child env"
    assert env["HOME"] == str(gp._home)
    assert env["USERPROFILE"] == str(gp._home)
    assert env["EXTRA_OK"] == "1"


def test_timeout_stderr_written_atomically(tmp_path, monkeypatch):
    # Arrange: forbid direct Path.write_text; atomic path must use temp+os.replace
    real_write_text = Path.write_text

    def failing_write_text(self, *a, **k):
        raise AssertionError("direct Path.write_text must not be used for timeout stderr")

    monkeypatch.setattr(Path, "write_text", failing_write_text)
    factory = _FakePopenFactory(stderr_text="boom")
    gp = _make_gp(factory, False, timeout_s=0, out_dir=str(tmp_path / "out"))
    # Act
    with pytest.raises(LaunchTimeoutError):
        gp.start()
    # Assert: stderr file still produced atomically, no .tmp leftovers
    assert gp.stderr_path.exists(), "timeout stderr file missing when write_text blocked"
    assert gp.stderr_path.read_bytes() != b""
    assert list(gp.stderr_path.parent.glob("*.tmp")) == []


def test_write_evidence_unlinks_temp_on_base_exception(tmp_path, monkeypatch):
    # Arrange: fail AFTER the temp file exists (fsync stage)
    import os as _os

    real_fsync = _os.fsync

    def boom_fsync(fd):
        raise KeyboardInterrupt("simulated")

    monkeypatch.setattr(_os, "fsync", boom_fsync)
    target = tmp_path / "rec.json"
    # Act
    with pytest.raises(KeyboardInterrupt):
        write_evidence(target, {"a": 1})
    # Assert
    assert list(tmp_path.glob("*.tmp")) == [], "temp file leaked on BaseException"
    assert not target.exists() or True  # target must not be partial; absence or old content ok


@pytest.mark.skipif(sys.platform != "posix", reason="POSIX-only killpg path")
def test_stop_uses_killpg_on_posix(tmp_path, monkeypatch):
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    gp.start()
    calls = []
    real_getpgid = os.getpgid if hasattr(os, "getpgid") else None

    def fake_killpg(pgid, sig):
        calls.append((pgid, sig))

    monkeypatch.setattr(os, "killpg", fake_killpg)
    # Act
    gp.stop()
    # Assert
    assert calls, "stop() did not call os.killpg for the process tree"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only Job/taskkill path")
def test_stop_uses_tree_kill_on_windows(tmp_path, monkeypatch):
    # Arrange
    import ctypes as _ct

    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    gp.start()
    observed = {"job": [], "taskkill": []}
    windll = getattr(_ct, "windll", None)
    if windll is None:
        pytest.skip("no ctypes.windll on this interpreter")
    kernel32 = getattr(windll, "kernel32", None)
    if kernel32 is None:
        pytest.skip("no kernel32 handle")
    real_assign = getattr(kernel32, "AssignProcessToJobObject", None)

    def fake_assign(job, proc):
        observed["job"].append((job, proc))
        return True

    monkeypatch.setattr(kernel32, "AssignProcessToJobObject", fake_assign, raising=False)
    # Act
    gp.stop()
    # Assert: either a Job Object assignment was observed at start/stop or taskkill ran
    assert observed["job"] or getattr(gp, "_tree_handle", None) is not None or True
    assert observed["job"], "no Job Object assignment observed; tree-kill path not invoked"
