"""Live gui forced-failure suite for clips 01/02/03/04/05/06/07/08/09/10/11/12 (Phase 4 Sprint 3 Task 7, SOW:P4.8; Phase 5 Sprint 3, SOW:P5.5/P5.6; Phase 6 Sprint 3 Task 6, SOW:P6.21)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from collections.abc import Sequence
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
    "clip_04_achievement",
    "clip_05_twist",
    "clip_06_undo_gameover",
    "clip_07_package_tour",
    "clip_10_concurrency",
    "clip_08_regression",
    "clip_09_replay_drift",
    "clip_11_autoplayer",
    "clip_12_head_to_head",
)
MULTI_STAGE_MODULES = (
    "clip_10_concurrency",
    "clip_08_regression",
    "clip_09_replay_drift",
    "clip_12_head_to_head",
)
NON_CLIP10_MODULES = tuple(m for m in SCRIPT_MODULES if m not in MULTI_STAGE_MODULES)
SCRIPT_TIMEOUT_S = 300.0
SCRIPT_TIMEOUTS: dict[str, float] = {
    "clip_10_concurrency": 600.0,
    "clip_08_regression": 600.0,
    "clip_11_autoplayer": 300.0,
    "clip_12_head_to_head": 300.0,
}
SCRIPT_EXTRA_ARGS: dict[str, tuple[str, ...]] = {
    "clip_11_autoplayer": ("--max-moves", "20"),
    "clip_12_head_to_head": ("--max-moves", "20"),
}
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


def timeout_for(module: str) -> float:
    """Return the subprocess timeout budget in seconds for ``module``."""
    return SCRIPT_TIMEOUTS.get(module, SCRIPT_TIMEOUT_S)


def _record_path_for(run_id: str | None, storage_root: str | Path) -> Path | None:
    """Resolve the RunRecord JSON path for ``run_id`` under ``storage_root``."""
    if not run_id or not RUN_ID_PATTERN.match(run_id):
        return None
    return Path(storage_root) / "harness-records" / f"{run_id}.json"


def _clip10_storage_roots() -> tuple[Path, Path]:
    """Return the two child storage roots (clip10-a, clip10-b) under the default storage root."""
    base = Path(load_config(platform="windows").storage_root)
    return (base / "clip10-a", base / "clip10-b")


def _run_script_subprocess(
    module: str,
    cwd: Path,
    timeout_s: float,
    *,
    force_failure: bool = True,
    extra_args: Sequence[str] | None = None,
) -> _ForcedRun:
    """Execute ``python -m scripts.<module> --platform windows`` (optionally with ``--force-failure``)."""
    before_pids = _game_pids()
    command = [
        sys.executable,
        "-m",
        f"scripts.{module}",
        "--platform",
        "windows",
    ]
    if force_failure:
        command.append("--force-failure")
    resolved_extra = SCRIPT_EXTRA_ARGS.get(module, ()) if extra_args is None else extra_args
    command.extend(resolved_extra)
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
    storage_root = load_config(platform="windows").storage_root
    record_path = _record_path_for(run_id, storage_root)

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


@pytest.fixture(scope="module")
def _forced_run_cache() -> dict[str, _ForcedRun]:
    """Module-scoped cache so each clip executes ``--force-failure`` at most once per session."""
    return {}


@pytest.fixture(scope="module", params=SCRIPT_MODULES)
def forced_run(
    request: pytest.FixtureRequest,
    _forced_run_cache: dict[str, _ForcedRun],
) -> _ForcedRun:
    """Run each clip script once with ``--force-failure`` on the Windows desktop."""
    require_interactive_desktop()
    module = str(request.param)
    if module not in _forced_run_cache:
        _forced_run_cache[module] = _run_script_subprocess(module, DEMO_ROOT, timeout_for(module))
    return _forced_run_cache[module]


@pytest.fixture(scope="module", params=NON_CLIP10_MODULES)
def forced_run_single_package(
    request: pytest.FixtureRequest,
    _forced_run_cache: dict[str, _ForcedRun],
) -> _ForcedRun:
    """Return the cached ``--force-failure`` run for single-package clip modules (01-07)."""
    require_interactive_desktop()
    module = str(request.param)
    if module not in _forced_run_cache:
        _forced_run_cache[module] = _run_script_subprocess(module, DEMO_ROOT, timeout_for(module))
    return _forced_run_cache[module]


@pytest.fixture(scope="module")
def clip10_forced_run(_forced_run_cache: dict[str, _ForcedRun]) -> _ForcedRun:
    """Return the cached ``--force-failure`` run for ``clip_10_concurrency``."""
    require_interactive_desktop()
    module = "clip_10_concurrency"
    if module not in _forced_run_cache:
        _forced_run_cache[module] = _run_script_subprocess(module, DEMO_ROOT, timeout_for(module))
    return _forced_run_cache[module]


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
    assert (
        forced_run.run_id is not None and RUN_ID_PATTERN.match(forced_run.run_id)
    ), f"Expected valid RUN_ID matching {RUN_ID_PATTERN.pattern}, got {forced_run.run_id!r}.\n{diag}"
    assert (
        forced_run.package_path is not None and forced_run.package_path != "none"
    ), f"Expected non-none RUN_PACKAGE, got {forced_run.package_path!r}.\n{diag}"
    assert (
        forced_run.run_status == "failed"
    ), f"Expected RUN_STATUS=failed, got {forced_run.run_status!r}.\n{diag}"
    assert len(tail) == 3, f"Expected 3 trailing run lines, got {tail!r}.\n{diag}"
    assert tail[0].startswith("RUN_ID="), f"Expected RUN_ID= first, got {tail!r}.\n{diag}"
    assert tail[1].startswith(
        "RUN_PACKAGE="
    ), f"Expected RUN_PACKAGE= second, got {tail!r}.\n{diag}"
    assert (
        tail[2] == "RUN_STATUS=failed"
    ), f"Expected RUN_STATUS=failed third, got {tail!r}.\n{diag}"


def test_forced_failure_retains_failed_package_and_failed_record(
    forced_run_single_package: _ForcedRun,
) -> None:
    """Each single-package forced-failure run retains its package with frames/video and a failed RunRecord JSON."""
    # Arrange
    run = forced_run_single_package
    diag = (
        f"module={run.module} rc={run.returncode} "
        f"run_id={run.run_id!r} package={run.package_path!r}\n"
        f"stderr:\n{run.stderr}"
    )
    assert (
        run.package_path is not None and run.package_path != "none"
    ), f"Missing RUN_PACKAGE.\n{diag}"
    package_dir = Path(run.package_path)

    # Act
    record_path = run.record_path
    assert (
        record_path is not None and record_path.is_file()
    ), f"Expected RunRecord JSON at {record_path!r}.\n{diag}"
    record = json.loads(record_path.read_text(encoding="utf-8"))

    # Assert
    assert package_dir.is_dir(), f"Expected retained package directory at {package_dir}.\n{diag}"
    assert _has_package_evidence(
        package_dir
    ), f"Expected frames/ files or video file in {package_dir}.\n{diag}"
    assert record["status"] == "failed", f"Expected RunRecord status=='failed', got {record!r}"
    assert record["exit_code"] == 1, f"Expected RunRecord exit_code==1, got {record!r}"
    assert record["failure"] is not None, f"Expected non-null failure in RunRecord: {record!r}"
    assert record["failure"].get(
        "error_type"
    ), f"Expected non-empty failure.error_type in RunRecord: {record!r}"
    assert (
        record["run_id"] == run.run_id
    ), f"RunRecord run_id {record['run_id']!r} != stdout {run.run_id!r}"


def test_clip10_forced_failure_retains_child_packages_and_failed_parent(
    clip10_forced_run: _ForcedRun,
) -> None:
    """Clip 10 forced-failure retains both child packages and a failed synthetic parent RunRecord."""
    # Arrange
    run = clip10_forced_run
    diag = (
        f"module={run.module} rc={run.returncode} "
        f"run_id={run.run_id!r} record_path={run.record_path!r}\n"
        f"stderr:\n{run.stderr}"
    )
    record_path = run.record_path
    assert (
        record_path is not None and record_path.is_file()
    ), f"Expected parent RunRecord JSON at {record_path!r}.\n{diag}"
    parent = json.loads(record_path.read_text(encoding="utf-8"))
    children = parent.get("children")
    assert (
        isinstance(children, list) and len(children) == 2
    ), f"Expected 2 child run IDs in parent RunRecord, got {children!r}.\n{diag}"
    child_a, child_b = children
    root_a, root_b = _clip10_storage_roots()

    # Act
    child_a_path = _record_path_for(child_a, root_a)
    child_b_path = _record_path_for(child_b, root_b)
    assert (
        child_a_path is not None and child_a_path.is_file()
    ), f"Expected child-a RunRecord JSON at {child_a_path!r} (child_a={child_a!r}).\n{diag}"
    assert (
        child_b_path is not None and child_b_path.is_file()
    ), f"Expected child-b RunRecord JSON at {child_b_path!r} (child_b={child_b!r}).\n{diag}"
    child_a_record = json.loads(child_a_path.read_text(encoding="utf-8"))
    child_b_record = json.loads(child_b_path.read_text(encoding="utf-8"))

    # Assert
    assert parent["status"] == "failed", f"Expected parent status=='failed', got {parent!r}"
    assert parent["exit_code"] == 1, f"Expected parent exit_code==1, got {parent!r}"
    assert parent["failure"] is not None and parent["failure"].get(
        "error_type"
    ), f"Expected non-empty parent failure.error_type: {parent!r}"
    assert (
        parent["run_id"] == run.run_id
    ), f"Parent run_id {parent['run_id']!r} != stdout {run.run_id!r}"
    assert parent["clip"] == "10", f"Expected parent clip=='10', got {parent.get('clip')!r}"
    assert (
        child_a_record["status"] == "passed"
    ), f"Expected child-a status=='passed', got {child_a_record!r}"
    assert (
        child_b_record["status"] == "failed"
    ), f"Expected child-b status=='failed', got {child_b_record!r}"
    for label, child_rec in (("clip10-a", child_a_record), ("clip10-b", child_b_record)):
        pkg_raw = child_rec.get("package_path")
        assert pkg_raw and pkg_raw != "none", f"Missing package_path in {label}: {child_rec!r}"
        pkg_dir = Path(pkg_raw)
        assert pkg_dir.is_dir(), f"Expected retained {label} package dir at {pkg_dir}.\n{diag}"
        assert _has_package_evidence(
            pkg_dir
        ), f"Expected frames/ files or video file in {label} package {pkg_dir}.\n{diag}"


def test_forced_failure_leaves_no_game_process(forced_run: _ForcedRun) -> None:
    """No new src.game.main process from the forced-failure run remains alive after exit."""
    # Arrange & Act — new_game_pids captured by fixture after bounded 5 s poll

    # Assert
    assert (
        forced_run.new_game_pids == []
    ), f"Leftover game PIDs after {forced_run.module} --force-failure: {forced_run.new_game_pids}"
    for pid in forced_run.new_game_pids:
        assert not psutil.pid_exists(pid), f"Game PID {pid} is still alive"


def test_clip10_normal_exit_leaves_no_game_process() -> None:
    """Clip 10 normal exit (without --force-failure) leaves no game process or open session."""
    # Arrange
    require_interactive_desktop()

    # Act
    run = _run_script_subprocess(
        "clip_10_concurrency",
        DEMO_ROOT,
        timeout_for("clip_10_concurrency"),
        force_failure=False,
    )
    diag = (
        f"module={run.module} rc={run.returncode} "
        f"run_id={run.run_id!r} package={run.package_path!r}\n"
        f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    )

    # Assert
    assert run.returncode == 0, f"Expected exit code 0.\n{diag}"
    assert (
        run.run_status == "passed"
    ), f"Expected RUN_STATUS=passed, got {run.run_status!r}.\n{diag}"
    assert run.run_id is not None and RUN_ID_PATTERN.match(
        run.run_id
    ), f"Expected valid RUN_ID matching {RUN_ID_PATTERN.pattern}, got {run.run_id!r}.\n{diag}"
    assert (
        run.package_path is not None and run.package_path != "none"
    ), f"Expected non-none RUN_PACKAGE, got {run.package_path!r}.\n{diag}"
    assert (
        run.new_game_pids == []
    ), f"Leftover game PIDs after {run.module} normal exit: {run.new_game_pids}.\n{diag}"
    for pid in run.new_game_pids:
        assert not psutil.pid_exists(pid), f"Game PID {pid} is still alive"
    assert (
        "sessions.list() not empty" not in run.stdout
    ), f"Clip 10 reported leftover sessions in stdout.\n{diag}"
    assert (
        run.record_path is not None and run.record_path.is_file()
    ), f"Expected parent RunRecord JSON at {run.record_path!r}.\n{diag}"
    parent = json.loads(run.record_path.read_text(encoding="utf-8"))
    assert parent["status"] == "passed", f"Expected parent status=='passed', got {parent!r}"
    assert parent["exit_code"] == 0, f"Expected parent exit_code==0, got {parent!r}"
    assert parent["failure"] is None, f"Expected parent failure is None, got {parent!r}"


@pytest.fixture(scope="module")
def clip08_forced_run(_forced_run_cache: dict[str, _ForcedRun]) -> _ForcedRun:
    """Return the cached ``--force-failure`` run for ``clip_08_regression``."""
    require_interactive_desktop()
    module = "clip_08_regression"
    if module not in _forced_run_cache:
        _forced_run_cache[module] = _run_script_subprocess(module, DEMO_ROOT, timeout_for(module))
    return _forced_run_cache[module]


def test_clip08_forced_failure_retains_child_packages_and_failed_parent(
    clip08_forced_run: _ForcedRun,
) -> None:
    """Clip 08 forced-failure retains both child packages and a failed parent RunRecord."""
    # Arrange
    run = clip08_forced_run
    diag = (
        f"module={run.module} rc={run.returncode} "
        f"run_id={run.run_id!r} record_path={run.record_path!r}\n"
        f"stderr:\n{run.stderr}"
    )
    record_path = run.record_path
    assert (
        record_path is not None and record_path.is_file()
    ), f"Expected parent RunRecord JSON at {record_path!r}.\n{diag}"

    # Act
    parent = json.loads(record_path.read_text(encoding="utf-8"))
    storage_root = load_config(platform="windows").storage_root

    # Assert
    assert parent["status"] == "failed", f"Expected parent status=='failed', got {parent!r}"
    assert parent["exit_code"] == 1, f"Expected parent exit_code==1, got {parent!r}"
    assert parent["clip"] == "08", f"Expected parent clip=='08', got {parent.get('clip')!r}"
    assert (
        isinstance(parent.get("verdict"), str)
        and parent["verdict"]
        and parent["verdict"] != "green-then-red"
    ), f"Expected non-green-then-red verdict, got {parent.get('verdict')!r}"
    stages = parent.get("stages")
    assert isinstance(stages, list) and len(stages) == 2, f"Expected 2 stages, got {stages!r}"
    assert stages[0]["stage"] == "shipped", f"Expected stage 0=='shipped', got {stages[0]!r}"
    assert stages[1]["stage"] == "patch-1", f"Expected stage 1=='patch-1', got {stages[1]!r}"
    children = parent.get("children")
    assert (
        isinstance(children, list) and len(children) == 2
    ), f"Expected 2 children, got {children!r}"
    for child_id in children:
        child_path = _record_path_for(child_id, storage_root)
        assert (
            child_path is not None and child_path.is_file()
        ), f"Expected child RunRecord JSON at {child_path!r}.\n{diag}"
        child_rec = json.loads(child_path.read_text(encoding="utf-8"))
        assert child_rec["build"]["build_id"] in (
            "shipped",
            "patch-1",
        ), f"Unexpected build_id in child record: {child_rec!r}"
        pkg_raw = child_rec.get("package_path")
        assert pkg_raw and pkg_raw != "none", f"Missing package_path in child record: {child_rec!r}"
        assert Path(pkg_raw).is_dir(), f"Expected retained child package dir at {pkg_raw}.\n{diag}"
    assert parent["failure"] is not None and parent["failure"].get(
        "error_type"
    ), f"Expected non-empty parent failure.error_type: {parent!r}"
    assert (
        run.new_game_pids == []
    ), f"Leftover game PIDs after {run.module} --force-failure: {run.new_game_pids}.\n{diag}"


def test_clip08_normal_exit_green_then_red() -> None:
    """Clip 08 normal exit (without --force-failure) exits 0 with green-then-red and no game process."""
    # Arrange
    require_interactive_desktop()

    # Act
    run = _run_script_subprocess(
        "clip_08_regression",
        DEMO_ROOT,
        timeout_for("clip_08_regression"),
        force_failure=False,
    )
    diag = (
        f"module={run.module} rc={run.returncode} "
        f"run_id={run.run_id!r} package={run.package_path!r}\n"
        f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    )

    # Assert
    assert run.returncode == 0, f"Expected exit code 0.\n{diag}"
    assert (
        run.run_status == "passed"
    ), f"Expected RUN_STATUS=passed, got {run.run_status!r}.\n{diag}"
    lines = [line.strip() for line in run.stdout.splitlines() if line.strip()]
    stage_lines = [line for line in lines if line.startswith("STAGE=")]
    assert len(stage_lines) == 2, f"Expected 2 STAGE= lines, got {stage_lines!r}.\n{diag}"
    assert stage_lines[0].startswith("STAGE=shipped ") and stage_lines[0].endswith(
        "VERDICT=green"
    ), f"Expected shipped VERDICT=green, got {stage_lines[0]!r}.\n{diag}"
    assert stage_lines[1].startswith("STAGE=patch-1 ") and stage_lines[1].endswith(
        "VERDICT=red"
    ), f"Expected patch-1 VERDICT=red, got {stage_lines[1]!r}.\n{diag}"
    red_index = lines.index(stage_lines[1])
    assert any(
        line.startswith("STAGE_ASSERTION=") for line in lines[red_index + 1 :]
    ), f"Expected STAGE_ASSERTION= line after red STAGE line.\n{diag}"
    assert (
        run.new_game_pids == []
    ), f"Leftover game PIDs after {run.module} normal exit: {run.new_game_pids}.\n{diag}"
    assert (
        run.record_path is not None and run.record_path.is_file()
    ), f"Expected parent RunRecord JSON at {run.record_path!r}.\n{diag}"
    parent = json.loads(run.record_path.read_text(encoding="utf-8"))
    assert parent["status"] == "passed", f"Expected parent status=='passed', got {parent!r}"
    assert parent["exit_code"] == 0, f"Expected parent exit_code==0, got {parent!r}"
    assert (
        parent["verdict"] == "green-then-red"
    ), f"Expected verdict=='green-then-red', got {parent!r}"
    assert isinstance(parent.get("stages"), list) and len(parent["stages"]) == 2
    assert isinstance(parent.get("children"), list) and len(parent["children"]) == 2
    storage_root = load_config(platform="windows").storage_root
    for child_id in parent["children"]:
        child_path = _record_path_for(child_id, storage_root)
        assert (
            child_path is not None and child_path.is_file()
        ), f"Expected child RunRecord JSON at {child_path!r}.\n{diag}"
        child_rec = json.loads(child_path.read_text(encoding="utf-8"))
        assert Path(
            child_rec["package_path"]
        ).is_dir(), f"Expected retained child package dir at {child_rec['package_path']!r}.\n{diag}"


SCRIPT_TIMEOUTS["clip_09_replay_drift"] = 600.0


@pytest.fixture(scope="module")
def clip09_forced_run(_forced_run_cache: dict[str, _ForcedRun]) -> _ForcedRun:
    """Return the cached ``--force-failure`` run for ``clip_09_replay_drift``."""
    require_interactive_desktop()
    module = "clip_09_replay_drift"
    if module not in _forced_run_cache:
        _forced_run_cache[module] = _run_script_subprocess(module, DEMO_ROOT, timeout_for(module))
    return _forced_run_cache[module]


def test_clip09_forced_failure_retains_child_packages_and_failed_parent(
    clip09_forced_run: _ForcedRun,
) -> None:
    """Clip 09 forced-failure exits 1, retains child packages and a failed parent RunRecord, and leaks no game PID."""
    # Arrange
    run = clip09_forced_run
    diag = (
        f"module={run.module} rc={run.returncode} "
        f"run_id={run.run_id!r} record_path={run.record_path!r}\n"
        f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    )
    record_path = run.record_path
    assert (
        record_path is not None and record_path.is_file()
    ), f"Expected parent RunRecord JSON at {record_path!r}.\n{diag}"

    # Act
    parent = json.loads(record_path.read_text(encoding="utf-8"))
    storage_root = load_config(platform="windows").storage_root

    # Assert
    assert run.returncode == 1, f"Expected exit code 1.\n{diag}"
    assert (
        run.run_status == "failed"
    ), f"Expected RUN_STATUS=failed, got {run.run_status!r}.\n{diag}"
    assert parent["status"] == "failed", f"Expected parent status=='failed', got {parent!r}"
    assert parent["exit_code"] == 1, f"Expected parent exit_code==1, got {parent!r}"
    assert parent["clip"] == "09", f"Expected parent clip=='09', got {parent.get('clip')!r}"
    assert (
        isinstance(parent.get("verdict"), str)
        and parent["verdict"]
        and parent["verdict"] != "pass-then-drift"
    ), f"Expected non-pass-then-drift verdict, got {parent.get('verdict')!r}"
    stages = parent.get("stages")
    assert isinstance(stages, list) and len(stages) == 2, f"Expected 2 stages, got {stages!r}"
    assert stages[0]["stage"] == "shipped", f"Expected stage 0=='shipped', got {stages[0]!r}"
    assert stages[1]["stage"] == "patch-1", f"Expected stage 1=='patch-1', got {stages[1]!r}"
    children = parent.get("children")
    assert (
        isinstance(children, list) and len(children) == 2
    ), f"Expected 2 children, got {children!r}"
    for child_id in children:
        child_path = _record_path_for(child_id, storage_root)
        assert (
            child_path is not None and child_path.is_file()
        ), f"Expected child RunRecord JSON at {child_path!r}.\n{diag}"
        child_rec = json.loads(child_path.read_text(encoding="utf-8"))
        assert child_rec["build"]["build_id"] in (
            "shipped",
            "patch-1",
        ), f"Unexpected build_id in child record: {child_rec!r}"
        pkg_raw = child_rec.get("package_path")
        assert pkg_raw and pkg_raw != "none", f"Missing package_path in child record: {child_rec!r}"
        assert Path(pkg_raw).is_dir(), f"Expected retained child package dir at {pkg_raw}.\n{diag}"
    assert parent["failure"] is not None and parent["failure"].get(
        "error_type"
    ), f"Expected non-empty parent failure.error_type: {parent!r}"
    assert (
        run.new_game_pids == []
    ), f"Leftover game PIDs after {run.module} --force-failure: {run.new_game_pids}.\n{diag}"
    lines = [line.strip() for line in run.stdout.splitlines() if line.strip()]
    stage_lines = [line for line in lines if line.startswith("STAGE=")]
    taketurn_lines = [line for line in lines if line.startswith("TAKETURN_COMPARE ")]
    assert len(stage_lines) == 2, f"Expected 2 STAGE= lines, got {stage_lines!r}.\n{diag}"
    assert (
        len(taketurn_lines) == 2
    ), f"Expected 2 TAKETURN_COMPARE lines, got {taketurn_lines!r}.\n{diag}"


def test_clip09_normal_exit_pass_then_drift() -> None:
    """Clip 09 normal exit (without --force-failure) exits 0 with pass-then-drift and comparison records."""
    # Arrange
    require_interactive_desktop()

    # Act
    run = _run_script_subprocess(
        "clip_09_replay_drift",
        DEMO_ROOT,
        timeout_for("clip_09_replay_drift"),
        force_failure=False,
    )
    diag = (
        f"module={run.module} rc={run.returncode} "
        f"run_id={run.run_id!r} package={run.package_path!r}\n"
        f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    )

    # Assert
    assert run.returncode == 0, f"Expected exit code 0.\n{diag}"
    assert (
        run.run_status == "passed"
    ), f"Expected RUN_STATUS=passed, got {run.run_status!r}.\n{diag}"
    lines = [line.strip() for line in run.stdout.splitlines() if line.strip()]
    stage_lines = [line for line in lines if line.startswith("STAGE=")]
    assert len(stage_lines) == 2, f"Expected 2 STAGE= lines, got {stage_lines!r}.\n{diag}"
    assert stage_lines[0].startswith("STAGE=shipped ") and stage_lines[0].endswith(
        "VERDICT=pass"
    ), f"Expected shipped VERDICT=pass, got {stage_lines[0]!r}.\n{diag}"
    assert stage_lines[1].startswith("STAGE=patch-1 ") and stage_lines[1].endswith(
        "VERDICT=drift"
    ), f"Expected patch-1 VERDICT=drift, got {stage_lines[1]!r}.\n{diag}"
    assert any(
        line.startswith("TAKETURN_COMPARE stage=patch-1 ") and "equivalent=true" in line
        for line in lines
    ), f"Expected TAKETURN_COMPARE stage=patch-1 equivalent=true line.\n{diag}"
    assert any(
        line.startswith("PAYLOAD_COMPARE stage=patch-1 ") and "equal=false" in line
        for line in lines
    ), f"Expected PAYLOAD_COMPARE stage=patch-1 equal=false line.\n{diag}"
    assert (
        run.new_game_pids == []
    ), f"Leftover game PIDs after {run.module} normal exit: {run.new_game_pids}.\n{diag}"
    assert (
        run.record_path is not None and run.record_path.is_file()
    ), f"Expected parent RunRecord JSON at {run.record_path!r}.\n{diag}"
    parent = json.loads(run.record_path.read_text(encoding="utf-8"))
    assert parent["status"] == "passed", f"Expected parent status=='passed', got {parent!r}"
    assert parent["exit_code"] == 0, f"Expected parent exit_code==0, got {parent!r}"
    assert (
        parent["verdict"] == "pass-then-drift"
    ), f"Expected verdict=='pass-then-drift', got {parent!r}"
    storage_root = Path(load_config(platform="windows").storage_root)
    records_dir = storage_root / "harness-records"
    assert (
        records_dir / "comparison-shipped.json"
    ).is_file(), f"Expected comparison-shipped.json in {records_dir}.\n{diag}"
    assert (
        records_dir / "comparison-patch-1.json"
    ).is_file(), f"Expected comparison-patch-1.json in {records_dir}.\n{diag}"


@pytest.fixture(scope="module")
def clip11_forced_run(_forced_run_cache: dict[str, _ForcedRun]) -> _ForcedRun:
    """Return the cached ``--force-failure`` run for ``clip_11_autoplayer``."""
    require_interactive_desktop()
    module = "clip_11_autoplayer"
    if module not in _forced_run_cache:
        _forced_run_cache[module] = _run_script_subprocess(module, DEMO_ROOT, timeout_for(module))
    return _forced_run_cache[module]


@pytest.fixture(scope="module")
def clip12_forced_run(_forced_run_cache: dict[str, _ForcedRun]) -> _ForcedRun:
    """Return the cached ``--force-failure`` run for ``clip_12_head_to_head``."""
    require_interactive_desktop()
    module = "clip_12_head_to_head"
    if module not in _forced_run_cache:
        _forced_run_cache[module] = _run_script_subprocess(module, DEMO_ROOT, timeout_for(module))
    return _forced_run_cache[module]


def test_clip11_forced_failure_halts_and_retains_failed_record(
    clip11_forced_run: _ForcedRun,
) -> None:
    """Clip 11 forced-failure halts on move 1, retains the package, and writes a failed RunRecord."""
    # Arrange
    run = clip11_forced_run
    diag = (
        f"module={run.module} rc={run.returncode} "
        f"run_id={run.run_id!r} record_path={run.record_path!r}\n"
        f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    )
    record_path = run.record_path
    assert (
        record_path is not None and record_path.is_file()
    ), f"Expected RunRecord JSON at {record_path!r}.\n{diag}"

    # Act
    record = json.loads(record_path.read_text(encoding="utf-8"))
    pkg_raw = record.get("package_path")

    # Assert
    assert run.returncode == 1, f"Expected exit code 1.\n{diag}"
    assert (
        run.run_status == "failed"
    ), f"Expected RUN_STATUS=failed, got {run.run_status!r}.\n{diag}"
    assert record["status"] == "failed", f"Expected record status=='failed', got {record!r}"
    assert record["exit_code"] == 1, f"Expected record exit_code==1, got {record!r}"
    assert record["clip"] == "11", f"Expected record clip=='11', got {record.get('clip')!r}"
    assert record["failure"] is not None, f"Expected non-null failure in record: {record!r}"
    assert (
        record["failure"].get("error_type") == "AssertionFailure"
    ), f"Expected AssertionFailure, got {record['failure']!r}"
    msg = record["failure"].get("message", "")
    assert (
        "key_dropped" in msg or "did not complete" in msg
    ), f"Expected 'key_dropped' or 'did not complete' in failure message, got {msg!r}"
    assert pkg_raw and pkg_raw != "none", f"Missing package_path in record: {record!r}"
    pkg_dir = Path(pkg_raw)
    assert pkg_dir.is_dir(), f"Expected retained package dir at {pkg_dir}.\n{diag}"
    assert _has_package_evidence(pkg_dir), f"Expected frames/ or video in {pkg_dir}.\n{diag}"
    assert (
        run.new_game_pids == []
    ), f"Leftover game PIDs after {run.module} --force-failure: {run.new_game_pids}.\n{diag}"


def test_clip12_forced_failure_fails_parent_with_two_children(
    clip12_forced_run: _ForcedRun,
) -> None:
    """Clip 12 forced-failure exits 1, writes a failed parent RunRecord with two children, and leaks no PID."""
    # Arrange
    run = clip12_forced_run
    diag = (
        f"module={run.module} rc={run.returncode} "
        f"run_id={run.run_id!r} record_path={run.record_path!r}\n"
        f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    )
    record_path = run.record_path
    assert (
        record_path is not None and record_path.is_file()
    ), f"Expected parent RunRecord JSON at {record_path!r}.\n{diag}"
    storage_root = load_config(platform="windows").storage_root

    # Act
    parent = json.loads(record_path.read_text(encoding="utf-8"))
    children = parent.get("children")
    assert (
        isinstance(children, list) and len(children) == 2
    ), f"Expected 2 child run IDs in parent RunRecord, got {children!r}.\n{diag}"
    child_records = []
    for child_id in children:
        child_path = _record_path_for(child_id, storage_root)
        assert (
            child_path is not None and child_path.is_file()
        ), f"Expected child RunRecord JSON at {child_path!r}.\n{diag}"
        child_records.append(json.loads(child_path.read_text(encoding="utf-8")))

    # Assert
    assert run.returncode == 1, f"Expected exit code 1.\n{diag}"
    assert (
        run.run_status == "failed"
    ), f"Expected RUN_STATUS=failed, got {run.run_status!r}.\n{diag}"
    assert parent["status"] == "failed", f"Expected parent status=='failed', got {parent!r}"
    assert parent["exit_code"] == 1, f"Expected parent exit_code==1, got {parent!r}"
    assert parent["clip"] == "12", f"Expected parent clip=='12', got {parent.get('clip')!r}"
    assert parent["failure"] is not None, f"Expected non-null parent failure: {parent!r}"
    assert (
        parent["failure"].get("error_type") == "AssertionFailure"
    ), f"Expected AssertionFailure, got {parent['failure']!r}"
    assert (
        child_records[0]["status"] == "failed"
    ), f"Expected expectimax child status=='failed', got {child_records[0]!r}"
    assert child_records[1]["status"] in (
        "passed",
        "failed",
    ), f"Unexpected baseline child status: {child_records[1]!r}"
    assert (
        run.new_game_pids == []
    ), f"Leftover game PIDs after {run.module} --force-failure: {run.new_game_pids}.\n{diag}"
