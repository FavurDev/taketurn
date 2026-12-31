"""Self-tests for the conformance launcher (Phase 3 Sprint 3 Task 2).

Launches stub child scripts only (never the game). Headless, AAA-structured.
"""

from __future__ import annotations

import ctypes
import io
import os
import re
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path

import pytest

from tests.conformance import _launch
from tests.conformance._launch import (
    EVIDENCE_ROOT,
    GAME_ROOT,
    GameHandle,
    LaunchError,
    _allocate_run_dir,
    _read_stream,
    _reap,
    _write_evidence,
    launch_game,
)


def _stub_root(tmp_path: Path, body_lines: list[str]) -> Path:
    """Create a stub package root with src/game/main.py under tmp_path."""
    game_dir = tmp_path / "src" / "game"
    game_dir.mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (game_dir / "__init__.py").write_text("", encoding="utf-8")
    (game_dir / "main.py").write_text("\n".join(body_lines) + "\n", encoding="utf-8")
    return tmp_path


def _pid_alive(pid: int) -> bool:
    """Check PID liveness without psutil."""
    if os.name == "nt":
        # IMPLEMENTATION DECISION: OpenProcess alone is not a liveness check on
        # Windows — the kernel process object (and its PID) survives while any
        # handle is open (e.g. our Popen handle), so OpenProcess succeeds for
        # terminated children. Query the exit code and compare to STILL_ACTIVE.
        # Rationale: correct dead/alive answer with stdlib ctypes only.
        # Alternatives: os.kill(pid, 0) (unreliable on Windows); psutil (banned).
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_pid_dead(pid: int, deadline_s: float = 5.0) -> bool:
    """Poll until a PID is dead or the deadline passes."""
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.05)
    return not _pid_alive(pid)


def _extract_pid(message: str) -> int | None:
    """Extract pid=<n> from an error message."""
    match = re.search(r"pid=([0-9]+)", message)
    return int(match.group(1)) if match else None


def test_port_line_parsed_and_child_reaped(tmp_path: Path) -> None:
    # Arrange
    stub_root = _stub_root(
        tmp_path,
        ["import sys, time", "print('MCP_PORT=54321', flush=True)", "time.sleep(30)"],
    )
    evidence = tmp_path / "evidence"
    # Act
    with launch_game(
        {}, interpreter=sys.executable, timeout_s=10.0, cwd=stub_root, evidence_dir=evidence
    ) as handle:
        port = handle.port
        pid = handle.pid
        proc = handle.proc
    # Assert
    assert port == 54321, f"Expected 54321, got {port}"
    assert isinstance(port, int)
    assert proc.poll() is not None
    assert _wait_pid_dead(pid) is True
    assert handle.evidence_dir.parent == evidence


@pytest.mark.flaky(reruns=3)
def test_timeout_raises_and_kills_child(tmp_path: Path) -> None:
    # Arrange
    stub_root = _stub_root(tmp_path, ["import time", "time.sleep(30)"])
    # Act
    start = time.monotonic()
    with pytest.raises(LaunchError) as excinfo:  # noqa: SIM117
        with launch_game(
            {},
            interpreter=sys.executable,
            timeout_s=1.0,
            cwd=stub_root,
            evidence_dir=tmp_path / "evidence",
        ):
            pass
    elapsed = time.monotonic() - start
    # Assert
    assert excinfo.value.reason == "port_timeout"
    assert elapsed >= 1.0, f"Expected >= 1.0s, got {elapsed}"
    assert elapsed < 30.0, f"Expected < 30.0s, got {elapsed}"
    pid = _extract_pid(str(excinfo.value))
    assert pid is not None
    assert _wait_pid_dead(pid) is True


def test_early_exit_surfaces_stderr(tmp_path: Path) -> None:
    # Arrange
    stub_root = _stub_root(
        tmp_path,
        [
            "import sys",
            "sys.stderr.write('stub failure: boom\\n')",
            "sys.stderr.flush()",
            "sys.exit(3)",
        ],
    )
    # Act
    with pytest.raises(LaunchError) as excinfo:  # noqa: SIM117
        with launch_game(
            {},
            interpreter=sys.executable,
            timeout_s=10.0,
            cwd=stub_root,
            evidence_dir=tmp_path / "evidence",
        ):
            pass
    # Assert
    assert excinfo.value.reason == "early_exit"
    assert "stub failure: boom" in str(excinfo.value)
    assert "3" in str(excinfo.value)
    pid = _extract_pid(str(excinfo.value))
    assert pid is not None
    assert _pid_alive(pid) is False


def test_missing_interpreter_raises_launch_error(tmp_path: Path) -> None:
    # Arrange
    interpreter = tmp_path / "nope" / "python"
    # Act
    with pytest.raises(LaunchError) as excinfo:  # noqa: SIM117
        with launch_game(
            {},
            interpreter=interpreter,
            timeout_s=1.0,
            cwd=tmp_path,
            evidence_dir=tmp_path / "evidence",
        ):
            pass
    # Assert
    assert excinfo.value.reason == "missing_interpreter"
    assert str(interpreter) in str(excinfo.value)
    assert isinstance(excinfo.value, LaunchError)
    assert not (tmp_path / "evidence").exists() or not list((tmp_path / "evidence").glob("run-*"))


def test_evidence_retained_under_evidence_root(tmp_path: Path) -> None:
    # Arrange
    stub_root = _stub_root(
        tmp_path,
        ["import sys, time", "print('MCP_PORT=54321', flush=True)", "time.sleep(30)"],
    )
    evidence = tmp_path / "evidence"
    # Act
    with launch_game(
        {}, interpreter=sys.executable, timeout_s=10.0, cwd=stub_root, evidence_dir=evidence
    ) as handle:
        pass
    stdout_text = (handle.evidence_dir / "stdout.txt").read_text(encoding="utf-8")
    stderr_path = handle.evidence_dir / "stderr.txt"
    # Assert
    assert handle.evidence_dir.exists()
    assert handle.evidence_dir.parent == evidence
    assert "MCP_PORT=54321" in stdout_text
    assert stderr_path.exists()
    assert EVIDENCE_ROOT.parts[-2:] == (".taketurn", "conformance")
    assert "tmp" not in EVIDENCE_ROOT.parts


def test_markers_registered_and_addopts_unchanged() -> None:
    # Arrange
    root = Path(__file__).resolve().parents[2]
    # Act
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    ini = data["tool"]["pytest"]["ini_options"]
    marker_names = [m.split(":", 1)[0].strip() for m in ini["markers"]]
    # Assert
    assert "contract_live" in marker_names
    assert "gui" in marker_names
    assert ini["addopts"] == '--strict-markers -m "not linux and not gui and not contract_live"'
    assert ini["testpaths"] == ["tests"]


def test_new_tests_are_not_deselected() -> None:
    # Arrange
    source = Path(__file__).read_text(encoding="utf-8")
    # Act / Assert (split literals so this check does not match itself)
    assert ("pytest.mark." + "gui") not in source
    assert ("pytest.mark." + "contract_live") not in source
    assert ("pytest.mark." + "linux") not in source


def test_reap_is_noop_for_exited_process() -> None:
    # Arrange
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    # Act
    _reap(proc, wait_timeout=1.0)
    # Assert
    assert proc.poll() == 0


def test_reap_terminates_and_kills_live_process() -> None:
    # Arrange
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    # Act
    _reap(proc, wait_timeout=1.0)
    # Assert
    assert proc.poll() is not None
    assert _wait_pid_dead(proc.pid) is True


def test_reap_handles_none() -> None:
    # Arrange / Act
    _reap(None)
    # Assert: returns without raising (implicit)


def test_read_stream_detects_port_line_with_crlf_and_whitespace() -> None:
    # Arrange
    stream = io.StringIO("noise\r\n  MCP_PORT=4321  \r\nMCP_PORT=9999\n")
    sink: list[str] = []
    lock = threading.Lock()
    event = threading.Event()
    box: dict[str, int] = {}
    # Act
    _read_stream(stream, sink, lock, event, box)
    # Assert
    assert event.is_set() is True
    assert box["port"] == 4321
    assert sink == ["noise", "  MCP_PORT=4321  ", "MCP_PORT=9999"]


def test_read_stream_ignores_malformed_port_lines() -> None:
    # Arrange
    stream = io.StringIO("MCP_PORT=abc\nMCP_PORT=\n")
    sink: list[str] = []
    lock = threading.Lock()
    event = threading.Event()
    box: dict[str, int] = {}
    # Act
    _read_stream(stream, sink, lock, event, box)
    # Assert
    assert event.is_set() is False
    assert "port" not in box
    assert len(sink) == 2


def test_allocate_run_dir_returns_unique_directories(tmp_path: Path) -> None:
    # Arrange
    parent = tmp_path / "evidence"
    # Act
    first = _allocate_run_dir(parent)
    second = _allocate_run_dir(parent)
    # Assert
    assert first != second
    assert first.is_dir() and second.is_dir()
    assert first.parent == parent and second.parent == parent
    assert first.name.startswith("run-") and second.name.startswith("run-")


def test_write_evidence_writes_stdout_and_stderr_files(tmp_path: Path) -> None:
    # Arrange
    run_dir = tmp_path / "run-1"
    run_dir.mkdir()
    # Act
    _write_evidence(run_dir, ["MCP_PORT=54321"], ["warn"])
    # Assert
    assert "MCP_PORT=54321" in (run_dir / "stdout.txt").read_text(encoding="utf-8")
    assert "warn" in (run_dir / "stderr.txt").read_text(encoding="utf-8")


def test_launch_error_carries_reason() -> None:
    # Arrange / Act
    error = LaunchError("boom", reason="port_timeout")
    # Assert
    assert isinstance(error, RuntimeError)
    assert error.reason == "port_timeout"
    assert str(error) == "boom"


def test_module_constants_point_at_game_and_evidence_roots() -> None:
    # Arrange / Act
    _ = _launch
    # Assert
    assert GAME_ROOT.name == "2048game"
    assert EVIDENCE_ROOT.parts[-2:] == (".taketurn", "conformance")
    assert EVIDENCE_ROOT.is_absolute()


def test_stdout_snapshot_concurrent_with_reader_thread_returns_consistent_prefixes() -> None:
    # Arrange
    lock = threading.Lock()
    handle = GameHandle(proc=None, port=0, _stdout_lines=[], _stderr_lines=[], _lock=lock)
    line_count = 200
    first_line_emitted = threading.Event()
    release_writer = threading.Event()

    def _stream():
        for i in range(line_count):
            yield f"line-{i}\n"
            if i == 0:
                first_line_emitted.set()
                release_writer.wait(timeout=5.0)

    writer = threading.Thread(
        target=_read_stream,
        args=(_stream(), handle._stdout_lines, lock, None, None),
        daemon=True,
    )
    reader_count = 3
    max_reads_per_reader = 5000
    snapshots_by_reader: list[list[list[str]]] = [[] for _ in range(reader_count)]
    errors: list[BaseException] = []

    def _reader(idx: int) -> None:
        try:
            reads = 0
            while writer.is_alive() and reads < max_reads_per_reader:
                snapshots_by_reader[idx].append(handle.stdout_snapshot())
                reads += 1
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    readers = [
        threading.Thread(target=_reader, args=(i,), daemon=True) for i in range(reader_count)
    ]

    # Act
    writer.start()
    try:
        assert first_line_emitted.wait(timeout=5.0), "writer did not emit first line in time"
        for reader in readers:
            reader.start()
        release_writer.set()
        writer.join(timeout=5.0)
        for reader in readers:
            reader.join(timeout=5.0)
    finally:
        release_writer.set()
        writer.join(timeout=5.0)
    final = handle.stdout_snapshot()

    # Assert
    assert not writer.is_alive(), "writer thread did not finish within timeout"
    assert all(not r.is_alive() for r in readers), "reader thread did not finish within timeout"
    assert errors == [], f"concurrent snapshot readers raised: {errors!r}"
    expected = [f"line-{i}" for i in range(line_count)]
    assert final == expected
    for reader_snapshots in snapshots_by_reader:
        for snap in reader_snapshots:
            assert isinstance(snap, list)
            assert all(isinstance(item, str) for item in snap)
            assert snap == final[: len(snap)], f"inconsistent prefix snapshot: {snap!r}"


def test_snapshot_returns_a_copy_and_ignores_later_mutation() -> None:
    # Arrange
    handle = GameHandle(proc=None, port=0, _stdout_lines=["a"], _stderr_lines=["b"])
    # Act
    out = handle.stdout_snapshot()
    out.append("mutated")
    err = handle.stderr_snapshot()
    err.clear()
    # Assert
    assert handle.stdout_snapshot() == ["a"]
    assert handle.stderr_snapshot() == ["b"]


def test_resolve_game_interpreter_honours_env_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    from tests.conformance._launch import resolve_game_interpreter

    override = tmp_path / "python.exe"
    override.write_text("", encoding="utf-8")
    expected_default = (
        GAME_ROOT / ".venv-spike" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    # Act
    monkeypatch.setenv("FAVUR2048_GAME_PYTHON", str(override))
    resolved_override = resolve_game_interpreter()
    monkeypatch.setenv("FAVUR2048_GAME_PYTHON", str(tmp_path / "missing-python"))
    resolved_missing = resolve_game_interpreter()
    monkeypatch.delenv("FAVUR2048_GAME_PYTHON", raising=False)
    resolved_unset = resolve_game_interpreter()
    # Assert
    assert resolved_override == override
    assert resolved_missing == expected_default
    assert resolved_unset == expected_default


def test_launch_fails_closed_when_containment_assign_returns_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TEST C1 (RF-7e4f0747): _launch.py fails closed when containment.assign() returns False."""
    # Arrange
    stub_root = _stub_root(
        tmp_path,
        ["import time", "print('MCP_PORT=54321', flush=True)", "time.sleep(30)"],
    )
    assigned_pids: list[int] = []
    closed_calls: list[bool] = []

    class _FailingContainment:
        kind: str = "job"

        def popen_kwargs(self) -> dict[str, object]:
            return {}

        def assign(self, pid: int) -> bool:
            assigned_pids.append(pid)
            return False

        def terminate(self, proc: subprocess.Popen[str], wait_timeout: float) -> None:
            proc.terminate()
            try:
                proc.wait(timeout=wait_timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)

        def close(self) -> None:
            closed_calls.append(True)

    monkeypatch.setattr(_launch, "create_containment", _FailingContainment)

    # Act
    with pytest.raises(LaunchError) as excinfo:  # noqa: SIM117
        with launch_game(
            {},
            interpreter=sys.executable,
            timeout_s=5.0,
            cwd=stub_root,
            evidence_dir=tmp_path / "evidence",
        ):
            pass

    # Assert
    assert excinfo.value.reason == "containment_failed"
    assert len(assigned_pids) == 1
    assert _wait_pid_dead(assigned_pids[0]) is True
    assert closed_calls == [True]
