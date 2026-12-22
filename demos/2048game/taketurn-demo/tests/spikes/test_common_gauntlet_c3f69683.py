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
        factory,
        True,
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


@pytest.mark.skipif(
    sys.platform == "win32", reason="ENVIRONMENT_LIMITED:platform - POSIX-only killpg path"
)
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


def test_job_object_buffer_size_and_limit_flags_pinned():
    # Arrange
    import ctypes as _ct

    class _BasicLimit(_ct.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", _ct.c_longlong),
            ("PerJobUserTimeLimit", _ct.c_longlong),
            ("LimitFlags", _ct.c_uint32),
            ("MinimumWorkingSetSize", _ct.c_size_t),
            ("MaximumWorkingSetSize", _ct.c_size_t),
            ("ActiveProcessLimit", _ct.c_uint32),
            ("Affinity", _ct.c_size_t),
            ("PriorityClass", _ct.c_uint32),
            ("SchedulingClass", _ct.c_uint32),
        ]

    class _IoCounters(_ct.Structure):
        _fields_ = [
            ("ReadOperationCount", _ct.c_ulonglong),
            ("WriteOperationCount", _ct.c_ulonglong),
            ("OtherOperationCount", _ct.c_ulonglong),
            ("ReadTransferCount", _ct.c_ulonglong),
            ("OtherTransferCount", _ct.c_ulonglong),
            ("WriteTransferCount", _ct.c_ulonglong),
        ]

    class _JobInfo(_ct.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimit),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", _ct.c_size_t),
            ("JobMemoryLimit", _ct.c_size_t),
            ("PeakProcessMemoryUsed", _ct.c_size_t),
            ("PeakJobMemoryUsed", _ct.c_size_t),
        ]

    captured = {}

    class _RecordingKernel32(_FakeKernel32):
        def SetInformationJobObject(self, job, info_class, buf, size):
            raw = _ct.string_at(buf, size)
            captured["job"] = job
            captured["info_class"] = info_class
            captured["size"] = size
            captured["raw"] = raw
            self.setinfo_calls.append((job, info_class, size))
            return self.setinfo_ok

    proc = _FakeProc()
    fake = _RecordingKernel32()
    # Act
    result = common._assign_job_object(proc, kernel32=fake)
    # Assert
    assert captured["size"] == _ct.sizeof(_JobInfo)
    if _ct.sizeof(_ct.c_void_p) == 8:
        assert captured["size"] == 144
        import struct as _struct

        (flags,) = _struct.unpack_from("<I", captured["raw"], 16)
        assert flags == 0x2000
    assert result == 777


def test_child_env_allowlist_retains_display_variables(monkeypatch):
    # Arrange
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("XAUTHORITY", "/tmp/xauth")
    monkeypatch.setenv("SECRET_TOKEN", "x")
    # Act
    env = common._build_child_env({}, home="/tmp/home")
    # Assert
    assert env["DISPLAY"] == ":99"
    assert env["WAYLAND_DISPLAY"] == "wayland-0"
    assert env["XAUTHORITY"] == "/tmp/xauth"
    assert "SECRET_TOKEN" not in env
    assert "DISPLAY" in common._ALLOW_ENV_EXACT
    assert "WAYLAND_DISPLAY" in common._ALLOW_ENV_EXACT
    assert "XAUTHORITY" in common._ALLOW_ENV_EXACT


def test_write_evidence_delegates_to_single_atomic_writer(tmp_path, monkeypatch):
    # Arrange
    import json as _json

    calls = []
    target = tmp_path / "ev.json"
    expected_text = _json.dumps({"a": 1}, indent=2, sort_keys=True)

    def recorder(path, text):
        calls.append((path, text))

    monkeypatch.setattr(common, "_write_atomic_text", recorder)
    # Act
    result = write_evidence(target, {"a": 1})
    # Assert
    assert len(calls) == 1
    assert calls[0][0] == target
    assert calls[0][1] == expected_text
    assert result == target
    # Act: static delegate uses the same seam
    calls.clear()
    GameProcess._write_atomic_text(target, "x")
    # Assert
    assert len(calls) == 1


def test_write_evidence_non_serialisable_still_raises_type_error(tmp_path):
    # Arrange
    target = tmp_path / "ev.json"
    target.write_text("old", encoding="utf-8")
    # Act
    with pytest.raises(TypeError, match="record value is not JSON-serialisable:"):
        write_evidence(target, {"bad": object()})
    # Assert
    assert target.read_text(encoding="utf-8") == "old"


class _RecordingProto:
    """Callable Win32 prototype double that records argtypes/restype assignment."""

    def __init__(self, return_value=1):
        self.argtypes = None
        self.restype = None
        self.return_value = return_value
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        return self.return_value


class _ProtoKernel32:
    """Kernel32 double exposing the five Job Object prototypes as recording objects."""

    def __init__(self):
        self.CreateJobObjectW = _RecordingProto(777)
        self.SetInformationJobObject = _RecordingProto(1)
        self.AssignProcessToJobObject = _RecordingProto(1)
        self.OpenProcess = _RecordingProto(999)
        self.CloseHandle = _RecordingProto(1)


def test_child_env_retains_xdg_runtime_dir_and_excludes_non_allowlisted(monkeypatch):
    # Arrange
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("XAUTHORITY", "/tmp/xauth")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    monkeypatch.setenv("SECRET_TOKEN", "x")
    # Act
    env = common._build_child_env({}, home="/tmp/home")
    # Assert
    assert env["DISPLAY"] == ":99"
    assert env["WAYLAND_DISPLAY"] == "wayland-0"
    assert env["XAUTHORITY"] == "/tmp/xauth"
    assert env["XDG_RUNTIME_DIR"] == "/run/user/1000"
    assert "SECRET_TOKEN" not in env
    assert "XDG_RUNTIME_DIR" in common._ALLOW_ENV_EXACT


def test_job_object_prototypes_declare_argtypes_and_restype():
    # Arrange
    proc = _FakeProc()
    fake = _ProtoKernel32()
    # Act
    result = common._assign_job_object(proc, kernel32=fake)
    # Assert
    assert result == 777
    for name in (
        "CreateJobObjectW",
        "SetInformationJobObject",
        "AssignProcessToJobObject",
        "OpenProcess",
        "CloseHandle",
    ):
        proto = getattr(fake, name)
        assert proto.argtypes is not None, name + " argtypes not declared"
        assert proto.restype is not None, name + " restype not declared"
    assert len(fake.CreateJobObjectW.argtypes) == 2
    assert len(fake.SetInformationJobObject.argtypes) == 4
    assert len(fake.AssignProcessToJobObject.argtypes) == 2
    assert len(fake.OpenProcess.argtypes) == 3
    assert len(fake.CloseHandle.argtypes) == 1


def test_interrupted_atomic_write_leaves_previous_content_intact(tmp_path, monkeypatch):
    # Arrange
    target = tmp_path / "ev.json"
    target.write_text("old", encoding="utf-8")

    def boom_replace(src, dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os, "replace", boom_replace)
    # Act
    with pytest.raises(OSError):
        write_evidence(target, {"a": 1})
    # Assert
    assert target.read_text(encoding="utf-8") == "old"
    assert list(tmp_path.glob("*.tmp")) == []
