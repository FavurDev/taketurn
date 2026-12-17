"""Live gui forced-failure suite for clips 01/02/03/07 (Phase 4 Sprint 2 Task 6, SOW:P4.8)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil
import pytest

from harness import load_config, require_interactive_desktop

pytestmark = pytest.mark.gui

DEMO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_MODULES = (
    "clip_01_blackbox",
    "clip_02_ttic_setup",
    "clip_03_mcp_setup",
    "clip_07_package_tour",
)
SCRIPT_TIMEOUT_S = 300.0
RUN_ID_PATTERN = re.compile(r"^run_[0-9a-f]{12,32}$")
GAME_CMDLINE_MARKER = "src.game.main"
VIDEO_SUFFIXES = (".mp4", ".webm", ".gif", ".webp")
RUN_LINE_KEYS = ("RUN_ID", "RUN_PACKAGE", "RUN_STATUS")


@dataclass(frozen=True)
class _ForcedRun:
    """Captured outcome of a single clip script subprocess run with ``--force-failure``."""

    module: str
    returncode: int
    stdout: str
    stderr: str
    run_id: str | None
    package_path: str | None
    run_status: str | None
    record_path: Path | None
    new_game_pids: list[int]


def _game_pids() -> set[int]:
    """Return PIDs of running processes whose command line contains ``src.game.main``."""
    result: set[int] = set()
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            cmdline = proc.info.get("cmdline") or []
            if GAME_CMDLINE_MARKER in " ".join(cmdline):
                pid = proc.info.get("pid")
                if isinstance(pid, int):
                    result.add(pid)
        except psutil.Error:
            continue
    return result


def _parse_run_lines(stdout: str) -> dict[str, str]:
    """Parse ``RUN_ID=``, ``RUN_PACKAGE=``, and ``RUN_STATUS=`` from the last three non-empty lines."""
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    parsed: dict[str, str] = {}
    for line in lines[-3:]:
        for key in RUN_LINE_KEYS:
            prefix = f"{key}="
            if line.startswith(prefix):
                parsed[key] = line[len(prefix) :]
                break
    return parsed


def _has_package_evidence(package_dir: Path) -> bool:
    """Return True if ``package_dir`` contains a non-empty ``frames/`` dir or a root video file."""
    frames_dir = package_dir / "frames"
    if frames_dir.is_dir() and any(entry.is_file() for entry in frames_dir.iterdir()):
        return True
    return any(
        entry.is_file() and entry.suffix.lower() in VIDEO_SUFFIXES
        for entry in package_dir.iterdir()
    )


def _run_script_subprocess(module: str, cwd: Path, timeout_s: float) -> _ForcedRun:
    """Execute ``python -m scripts.<module> --platform windows --force-failure`` and collect results."""
    before_pids = _game_pids()
    command = [
        sys.executable,
        "-m",
        f"scripts.{module}",
        "--platform",
        "windows",
        "--force-failure",
    ]
    completed = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )

    # Bounded poll (up to 5 s) to absorb OS process-table exit lag.
    deadline = time.monotonic() + 5.0
    new_pids = sorted(_game_pids() - before_pids)
    while new_pids and time.monotonic() < deadline:
        time.sleep(0.25)
        new_pids = sorted(_game_pids() - before_pids)

    lines = _parse_run_lines(completed.stdout)
    run_id = lines.get("RUN_ID")
    record_path: Path | None = None
    if run_id and RUN_ID_PATTERN.match(run_id):
        storage_root = load_config(platform="windows").storage_root
        record_path = Path(storage_root) / "harness-records" / f"{run_id}.json"

    return _ForcedRun(
        module=module,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        run_id=run_id,
        package_path=lines.get("RUN_PACKAGE"),
        run_status=lines.get("RUN_STATUS"),
        record_path=record_path,
        new_game_pids=new_pids,
    )


@pytest.fixture(scope="module", params=SCRIPT_MODULES)
def forced_run(request: pytest.FixtureRequest) -> _ForcedRun:
    """Run each Sprint 2 clip script once with ``--force-failure`` on the Windows desktop."""
    require_interactive_desktop()
    return _run_script_subprocess(str(request.param), DEMO_ROOT, SCRIPT_TIMEOUT_S)


def test_forced_failure_exits_1_with_failed_run_lines(forced_run: _ForcedRun) -> None:
    """Each script with --force-failure exits 1 and prints RUN_ID, RUN_PACKAGE, RUN_STATUS=failed."""
    # Arrange
    non_empty_lines = [line.strip() for line in forced_run.stdout.splitlines() if line.strip()]
    tail = non_empty_lines[-3:]
    diag = (
        f"module={forced_run.module} rc={forced_run.returncode}\n"
        f"stdout:\n{forced_run.stdout}\nstderr:\n{forced_run.stderr}"
    )

    # Act — subprocess already executed by module-scoped fixture

    # Assert
    assert forced_run.returncode == 1, f"Expected exit code 1.\n{diag}"
    assert forced_run.run_id is not None and RUN_ID_PATTERN.match(forced_run.run_id), (
        f"Expected valid RUN_ID matching {RUN_ID_PATTERN.pattern}, got {forced_run.run_id!r}.\n{diag}"
    )
    assert forced_run.package_path is not None and forced_run.package_path != "none", (
        f"Expected non-none RUN_PACKAGE, got {forced_run.package_path!r}.\n{diag}"
    )
    assert forced_run.run_status == "failed", (
        f"Expected RUN_STATUS=failed, got {forced_run.run_status!r}.\n{diag}"
    )
    assert len(tail) == 3, f"Expected 3 trailing run lines, got {tail!r}.\n{diag}"
    assert tail[0].startswith("RUN_ID="), f"Expected RUN_ID= first, got {tail!r}.\n{diag}"
    assert tail[1].startswith("RUN_PACKAGE="), f"Expected RUN_PACKAGE= second, got {tail!r}.\n{diag}"
    assert tail[2] == "RUN_STATUS=failed", f"Expected RUN_STATUS=failed third, got {tail!r}.\n{diag}"


def test_forced_failure_retains_failed_package_and_failed_record(forced_run: _ForcedRun) -> None:
    """Each forced-failure run retains its package with frames/video and a failed RunRecord JSON."""
    # Arrange
    diag = (
        f"module={forced_run.module} rc={forced_run.returncode} "
        f"run_id={forced_run.run_id!r} package={forced_run.package_path!r}\n"
        f"stderr:\n{forced_run.stderr}"
    )
    assert forced_run.package_path is not None and forced_run.package_path != "none", (
        f"Missing RUN_PACKAGE.\n{diag}"
    )
    package_dir = Path(forced_run.package_path)

    # Act
    record_path = forced_run.record_path
    assert record_path is not None and record_path.is_file(), (
        f"Expected RunRecord JSON at {record_path!r}.\n{diag}"
    )
    record = json.loads(record_path.read_text(encoding="utf-8"))

    # Assert
    assert package_dir.is_dir(), f"Expected retained package directory at {package_dir}.\n{diag}"
    assert _has_package_evidence(package_dir), (
        f"Expected frames/ files or video file in {package_dir}.\n{diag}"
    )
    assert record["status"] == "failed", f"Expected RunRecord status=='failed', got {record!r}"
    assert record["exit_code"] == 1, f"Expected RunRecord exit_code==1, got {record!r}"
    assert record["failure"] is not None, f"Expected non-null failure in RunRecord: {record!r}"
    assert record["failure"].get("error_type"), (
        f"Expected non-empty failure.error_type in RunRecord: {record!r}"
    )
    assert record["run_id"] == forced_run.run_id, (
        f"RunRecord run_id {record['run_id']!r} != stdout {forced_run.run_id!r}"
    )


def test_forced_failure_leaves_no_game_process(forced_run: _ForcedRun) -> None:
    """No new src.game.main process from the forced-failure run remains alive after exit."""
    # Arrange & Act — new_game_pids captured by fixture after bounded 5 s poll

    # Assert
    assert forced_run.new_game_pids == [], (
        f"Leftover game PIDs after {forced_run.module} --force-failure: {forced_run.new_game_pids}"
    )
    for pid in forced_run.new_game_pids:
        assert not psutil.pid_exists(pid), f"Game PID {pid} is still alive"
