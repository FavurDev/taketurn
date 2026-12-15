"""Gauntlet c3f69683 spike _common regressions. Headless, stdlib + pytest only."""

from __future__ import annotations

import os
import signal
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
        self._handle = 1234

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


class _FakeKernel32:
    """Recording fake kernel32 seam for Job Object tests."""

    def __init__(self, setinfo_ok=1, assign_ok=1):
        self.setinfo_ok = setinfo_ok
        self.assign_ok = assign_ok
        self.setinfo_calls = []
        self.assign_calls = []
        self.close_calls = []
        self.create_calls = 0

    def CreateJobObjectW(self, attrs, name):
        self.create_calls += 1
        return 777

    def SetInformationJobObject(self, job, info_class, buf, size):
        self.setinfo_calls.append((job, info_class, size))
        return self.setinfo_ok

    def AssignProcessToJobObject(self, job, handle):
        self.assign_calls.append((job, handle))
        return self.assign_ok

    def OpenProcess(self, access, inherit, pid):
        return 999

    def CloseHandle(self, handle):
        self.close_calls.append(handle)
        return 1


def _make_gp(factory, probe_val=True, **kw):
    def probe(_t):
        return probe_val

    params = {"spike_name": "s", "cwd": "demos/2048game", "popen": factory, "probe": probe}
    params.update(kw)
    return GameProcess(**params)


def test_timeout_releases_pipes_reader_and_home(tmp_path, monkeypatch):
    # Arrange
    created = []
    _real_mkdtemp = common.tempfile.mkdtemp

    def _recording(*a, **k):
        p = _real_mkdtemp(*a, **k)
        created.append(p)
        return p

    monkeypatch.setattr(common.tempfile, "mkdtemp", _recording)
    factory = _FakePopenFactory(stderr_text="boom")
    gp = _make_gp(factory, False, timeout_s=0, out_dir=str(tmp_path))
    assert gp._home is None
    # Act
    with pytest.raises(LaunchTimeoutError):
        gp.start()
    # Assert
    proc = factory.instances[0]
    assert proc.stdout.closed is True, "stdout pipe not closed on timeout"
    assert proc.stderr.closed is True, "stderr pipe not closed on timeout"
    assert gp._stdout_reader is None or not gp._stdout_reader.is_alive(), "reader thread leaked"
    assert created and not os.path.exists(created[0]), "mkdtemp home not removed on timeout"
    assert gp._home is None


def test_stop_on_never_started_is_noop_without_home(tmp_path, monkeypatch):
    # Arrange
    def _boom(*a, **k):
        raise AssertionError("mkdtemp must not be called")

    monkeypatch.setattr(common.tempfile, "mkdtemp", _boom)
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    assert gp._home is None
    # Act
    gp.stop()
    # Assert
    assert gp._home is None


def test_child_env_scrubbed_of_parent_secrets(tmp_path, monkeypatch):
    # Arrange
    monkeypatch.setenv("FAVUR_TEST_SECRET", "x")
    factory = _FakePopenFactory()
    gp = _make_gp(
        factory, True,
        extra_env={"EXTRA_OK": "1", "HOME": "/tmp/evil", "USERPROFILE": "/tmp/evil"},
        out_dir=str(tmp_path),
    )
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

    def boom_fsync(fd):
        raise KeyboardInterrupt("simulated")

    monkeypatch.setattr(_os, "fsync", boom_fsync)
    target = tmp_path / "rec.json"
    # Act
    with pytest.raises(KeyboardInterrupt):
        write_evidence(target, {"a": 1})
    # Assert
    assert list(tmp_path.glob("*.tmp")) == [], "temp file leaked on BaseException"
    assert not target.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX-only killpg path")
def test_stop_uses_killpg_on_posix(tmp_path, monkeypatch):
    # Arrange
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    gp.start()
    calls = []
    monkeypatch.setattr(os, "getpgid", lambda pid: 4242)

    def fake_killpg(pgid, sig):
        calls.append((pgid, sig))

    monkeypatch.setattr(os, "killpg", fake_killpg)
    # Act
    gp.stop()
    # Assert
    assert calls, "stop() did not call os.killpg for the process tree"
    assert (4242, signal.SIGTERM) in calls


def test_windows_job_object_and_taskkill(tmp_path, monkeypatch):
    # Arrange
    monkeypatch.setattr(common.sys, "platform", "win32")
    fake = _FakeKernel32()
    monkeypatch.setattr(common, "_kernel32", lambda: fake)
    runs = []

    def fake_run(argv, **kwargs):
        runs.append(list(argv))
        return None

    monkeypatch.setattr(common.subprocess, "run", fake_run)
    factory = _FakePopenFactory()
    gp = _make_gp(factory, True, out_dir=str(tmp_path))
    # Act
    gp.start()
    # Assert: job assigned once on start
    assert fake.setinfo_calls, "SetInformationJobObject not called"
    assert fake.setinfo_calls[0][1] == 9
    assert len(fake.assign_calls) == 1
    assert fake.assign_calls[0][1] == 1234
    assert isinstance(gp._job_handle, int)
    # Act: stop must not re-assign
    gp.stop()
    # Assert
    assert len(fake.assign_calls) == 1, "stop() re-assigned the Job Object"
    assert fake.close_calls, "CloseHandle not called"
    assert runs and runs[0] == ["taskkill", "/PID", "4242", "/T"]
    # Act: fatal variant
    proc = factory.instances[0]
    common._signal_process_tree(proc, fatal=True)
    # Assert
    assert runs[-1] == ["taskkill", "/PID", "4242", "/T", "/F"]


def test_assign_job_object_uses_info_class_9_and_exact_layout():
    # Arrange

    proc = _FakeProc()
    fake = _FakeKernel32()
    # Act
    result = common._assign_job_object(proc, kernel32=fake)
    # Assert
    assert fake.setinfo_calls and fake.setinfo_calls[0][1] == 9
    assert result == int(777)
    assert fake.assign_calls == [(777, 1234)]


def test_assign_job_object_closes_job_on_setinfo_failure():
    # Arrange
    proc = _FakeProc()
    fake = _FakeKernel32(setinfo_ok=0)
    # Act
    result = common._assign_job_object(proc, kernel32=fake)
    # Assert
    assert result is None
    assert fake.close_calls == [777]
    assert fake.assign_calls == []


def test_assign_job_object_closes_job_on_assign_failure():
    # Arrange
    proc = _FakeProc()
    fake = _FakeKernel32(assign_ok=0)
    # Act
    result = common._assign_job_object(proc, kernel32=fake)
    # Assert
    assert result is None
    assert fake.close_calls == [777]


def test_signal_process_tree_uses_taskkill_on_windows(tmp_path, monkeypatch):
    # Arrange
    monkeypatch.setattr(common.sys, "platform", "win32")
    runs = []

    def fake_run(argv, **kwargs):
        runs.append(list(argv))
        return None

    monkeypatch.setattr(common.subprocess, "run", fake_run)
    proc = _FakeProc()
    # Act
    common._signal_process_tree(proc)
    common._signal_process_tree(proc, fatal=True)
    # Assert
    assert runs[0] == ["taskkill", "/PID", "4242", "/T"]
    assert runs[1] == ["taskkill", "/PID", "4242", "/T", "/F"]
    # Act: OSError swallowed
    def boom(argv, **kwargs):
        raise OSError("missing")

    monkeypatch.setattr(common.subprocess, "run", boom)
    common._signal_process_tree(proc)
