"""Headless unit tests and live GUI functional tests for Clip 10 (Phase 4 Sprint 3 Task 2)."""

from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil
import pytest

from harness import (
    LABEL_FINAL,
    LABEL_START,
    HarnessConfig,
    RunRecord,
    TeardownReport,
    label_move,
    load_config,
    require_interactive_desktop,
    write_run_record,
)

DEMO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_TIMEOUT_S = 300.0
RUN_ID_PATTERN = re.compile(r"^run_[0-9a-f]{12,32}$")
GAME_CMDLINE_MARKER = "src.game.main"
VIDEO_SUFFIXES = (".mp4", ".webm", ".gif", ".webp")
RUN_LINE_KEYS = ("RUN_ID", "RUN_PACKAGE", "RUN_STATUS")


def _make_child_record(
    *,
    run_id: str,
    status: str = "passed",
    exit_code: int = 0,
    failure: dict[str, object] | None = None,
    frame_count: int = 12,
    used: str = "frames",
    seed: int = 42,
) -> RunRecord:
    """Build a deterministic fake child RunRecord for headless tests."""
    return RunRecord(
        script="clip_10_concurrency",
        clip="10",
        platform="windows",
        run_id=run_id,
        package_path=f"C:/x/runs/{run_id}",
        status=status,
        exit_code=exit_code,
        failure=failure,
        recording={"requested": "video", "used": used, "frame_count": frame_count},
        seed=seed,
        started_utc="2026-12-17T00:00:00Z",
        finished_utc="2026-12-17T00:00:05Z",
        taketurn_version="0.1.0",
        children=None,
    )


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
    if not package_dir.is_dir():
        return False
    frames_dir = package_dir / "frames"
    if frames_dir.is_dir() and any(entry.is_file() for entry in frames_dir.iterdir()):
        return True
    return any(
        entry.is_file() and entry.suffix.lower() in VIDEO_SUFFIXES
        for entry in package_dir.iterdir()
    )


def _poll_new_game_pids(before_pids: set[int], *, timeout_s: float = 5.0) -> list[int]:
    """Poll up to ``timeout_s`` seconds for any newly spawned game PIDs to exit."""
    deadline = time.monotonic() + timeout_s
    new_pids = sorted(_game_pids() - before_pids)
    while new_pids and time.monotonic() < deadline:
        time.sleep(0.25)
        new_pids = sorted(_game_pids() - before_pids)
    return new_pids


def test_parent_record_lists_both_children_and_passes_when_both_pass() -> None:
    """Parent record lists both child run ids and passes when both children pass."""
    # Arrange
    from scripts.clip_10_concurrency import build_parent_record, parent_run_id

    child_a = _make_child_record(run_id="run_aaaaaaaaaaaaaaaa", seed=42)
    child_b = _make_child_record(run_id="run_bbbbbbbbbbbbbbbb", seed=43)
    parent_id = parent_run_id(child_a.run_id, child_b.run_id)

    # Act
    record = build_parent_record(
        [child_a, child_b],
        script="clip_10_concurrency",
        clip="10",
        platform="windows",
        parent_run_id=parent_id,
        package_path=f"C:/x/runs/{parent_id}",
        started_utc="2026-12-17T00:00:00Z",
        finished_utc="2026-12-17T00:00:05Z",
        taketurn_version="0.1.0",
        force_failure=False,
    )

    # Assert
    assert record.children == (child_a.run_id, child_b.run_id)
    assert record.status == "passed"
    assert record.exit_code == 0
    assert record.failure is None
    assert record.recording == {"requested": "video", "used": "frames", "frame_count": 24}


def test_parent_record_failed_when_child_b_failed() -> None:
    """Parent record computes status='failed' when child b failed."""
    # Arrange
    from scripts.clip_10_concurrency import build_parent_record, parent_run_id

    child_a = _make_child_record(run_id="run_aaaaaaaaaaaaaaaa", seed=42)
    child_b = _make_child_record(
        run_id="run_bbbbbbbbbbbbbbbb",
        status="failed",
        exit_code=1,
        failure={
            "step": "b/force_failure",
            "error_type": "AssertionFailure",
            "message": "forced failure (--force-failure) on instance b",
        },
        seed=43,
    )
    parent_id = parent_run_id(child_a.run_id, child_b.run_id)

    # Act
    record = build_parent_record(
        [child_a, child_b],
        script="clip_10_concurrency",
        clip="10",
        platform="windows",
        parent_run_id=parent_id,
        package_path=f"C:/x/runs/{parent_id}",
        started_utc="2026-12-17T00:00:00Z",
        finished_utc="2026-12-17T00:00:05Z",
        taketurn_version="0.1.0",
        force_failure=False,
    )

    # Assert
    assert record.status == "failed"
    assert record.exit_code == 1
    assert record.children == (child_a.run_id, child_b.run_id)
    assert record.failure is not None
    assert record.failure["error_type"] == "AssertionFailure"
    assert child_b.run_id in str(record.failure["message"])


def test_parent_record_failed_on_force_failure_without_child_failure() -> None:
    """Parent record fails when force_failure=True even if both children passed."""
    # Arrange
    from scripts.clip_10_concurrency import build_parent_record, parent_run_id

    child_a = _make_child_record(run_id="run_aaaaaaaaaaaaaaaa", seed=42)
    child_b = _make_child_record(run_id="run_bbbbbbbbbbbbbbbb", seed=43)
    parent_id = parent_run_id(child_a.run_id, child_b.run_id)

    # Act
    record = build_parent_record(
        [child_a, child_b],
        script="clip_10_concurrency",
        clip="10",
        platform="windows",
        parent_run_id=parent_id,
        package_path=f"C:/x/runs/{parent_id}",
        started_utc="2026-12-17T00:00:00Z",
        finished_utc="2026-12-17T00:00:05Z",
        taketurn_version="0.1.0",
        force_failure=True,
    )

    # Assert
    assert record.status == "failed"
    assert record.exit_code == 1
    assert record.failure is not None


def test_parent_run_id_is_deterministic_and_well_formed() -> None:
    """parent_run_id is deterministic, order-sensitive, distinct, and matches RUN_ID_PATTERN."""
    # Arrange
    from scripts.clip_10_concurrency import parent_run_id

    run_a = "run_aaaaaaaaaaaaaaaa"
    run_b = "run_bbbbbbbbbbbbbbbb"

    # Act
    first = parent_run_id(run_a, run_b)
    second = parent_run_id(run_a, run_b)
    swapped = parent_run_id(run_b, run_a)

    # Assert
    assert first == second
    assert RUN_ID_PATTERN.match(first) is not None
    assert first not in (run_a, run_b)
    assert swapped != first


def test_prefixed_labels_use_frozen_vocabulary() -> None:
    """_prefixed formats a/ and b/ labels from the frozen vocabulary and rejects unknown tags."""
    # Arrange
    from scripts.clip_10_concurrency import _prefixed

    # Act
    a_start = _prefixed("a", LABEL_START)
    a_move = _prefixed("a", label_move(1))
    b_move = _prefixed("b", label_move(12))
    b_final = _prefixed("b", LABEL_FINAL)

    # Assert
    assert a_start == "a/start"
    assert a_move == "a/move-00001"
    assert b_move == "b/move-00012"
    assert b_final == "b/final"
    for label in (a_start, a_move, b_move, b_final):
        assert label.startswith(("a/", "b/"))
    with pytest.raises(ValueError, match="unknown instance tag"):
        _prefixed("c", LABEL_START)


def test_child_record_reflects_status_and_recording() -> None:
    """build_child_record maps _ChildOutcome fields into a RunRecord with children=None."""
    # Arrange
    from scripts.clip_10_concurrency import _ChildOutcome, build_child_record

    outcome = _ChildOutcome(
        tag="b",
        run_id="run_bbbbbbbbbbbbbbbb",
        package_path="C:/x/runs/run_bbbbbbbbbbbbbbbb",
        status="failed",
        exit_code=1,
        failure={
            "step": "b/force_failure",
            "error_type": "AssertionFailure",
            "message": "forced failure",
        },
        recording={"requested": "video", "used": "frames", "frame_count": 8},
        seed=43,
        started_utc="2026-12-17T00:00:00Z",
        finished_utc="2026-12-17T00:00:05Z",
        observation_ids=(),
    )

    # Act
    record = build_child_record(
        outcome,
        script="clip_10_concurrency",
        clip="10",
        platform="windows",
    )

    # Assert
    assert record.status == "failed"
    assert record.exit_code == 1
    assert record.children is None
    assert record.seed == 43
    assert record.recording == outcome.recording
    assert record.failure == outcome.failure
    assert record.run_id == outcome.run_id


def test_parent_record_prewrite_survives_run_script_style_rewrite(tmp_path: Path) -> None:
    """A same-status rewrite with children=None preserves the pre-written children field."""
    # Arrange
    from scripts.clip_10_concurrency import build_parent_record, parent_run_id

    child_a = _make_child_record(run_id="run_aaaaaaaaaaaaaaaa", seed=42)
    child_b = _make_child_record(run_id="run_bbbbbbbbbbbbbbbb", seed=43)
    parent_id = parent_run_id(child_a.run_id, child_b.run_id)
    parent = build_parent_record(
        [child_a, child_b],
        script="clip_10_concurrency",
        clip="10",
        platform="windows",
        parent_run_id=parent_id,
        package_path=str(tmp_path / "runs" / parent_id),
        started_utc="2026-12-17T00:00:00Z",
        finished_utc="2026-12-17T00:00:05Z",
        taketurn_version="0.1.0",
        force_failure=False,
    )
    second = RunRecord(
        script=parent.script,
        clip=parent.clip,
        platform=parent.platform,
        run_id=parent.run_id,
        package_path=parent.package_path,
        status=parent.status,
        exit_code=parent.exit_code,
        failure=parent.failure,
        recording=parent.recording,
        seed=parent.seed,
        started_utc=parent.started_utc,
        finished_utc=parent.finished_utc,
        taketurn_version=parent.taketurn_version,
        children=None,
    )

    # Act
    path1 = write_run_record(parent, tmp_path)
    path2 = write_run_record(second, tmp_path)
    stored = json.loads(path1.read_text(encoding="utf-8"))

    # Assert
    assert path1 == path2
    assert stored["children"] == [child_a.run_id, child_b.run_id]


@pytest.mark.gui
def test_clip10_live_normal_run() -> None:
    """Live GUI normal run exits 0, prints parent RunLines, writes 3 records, and leaves no PIDs."""
    # Arrange
    require_interactive_desktop()
    before_pids = _game_pids()
    storage_root = Path(load_config(platform="windows").storage_root)

    # Act
    completed = subprocess.run(
        [sys.executable, "-m", "scripts.clip_10_concurrency", "--platform", "windows"],
        cwd=DEMO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=SCRIPT_TIMEOUT_S,
        check=False,
    )
    new_pids = _poll_new_game_pids(before_pids)

    # Assert
    diag = f"rc={completed.returncode}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    assert completed.returncode == 0, f"Expected exit 0.\n{diag}"
    lines = _parse_run_lines(completed.stdout)
    run_id = lines.get("RUN_ID")
    assert run_id is not None and RUN_ID_PATTERN.match(run_id), f"Invalid RUN_ID.\n{diag}"
    assert lines.get("RUN_PACKAGE") not in (None, "", "none"), f"Missing RUN_PACKAGE.\n{diag}"
    assert lines.get("RUN_STATUS") == "passed", f"Expected RUN_STATUS=passed.\n{diag}"

    parent_record_path = storage_root / "harness-records" / f"{run_id}.json"
    assert (
        parent_record_path.is_file()
    ), f"Missing parent RunRecord at {parent_record_path}.\n{diag}"
    parent_record = json.loads(parent_record_path.read_text(encoding="utf-8"))
    assert parent_record["status"] == "passed"
    assert parent_record["exit_code"] == 0
    children = parent_record.get("children")
    assert isinstance(children, list) and len(children) == 2 and children[0] != children[1]

    for tag, child_run_id in zip(("a", "b"), children, strict=True):
        child_root = storage_root / f"clip10-{tag}"
        child_record_path = child_root / "harness-records" / f"{child_run_id}.json"
        assert child_record_path.is_file(), f"Missing child {tag} record at {child_record_path}"
        child_record = json.loads(child_record_path.read_text(encoding="utf-8"))
        assert child_record["status"] == "passed", f"Child {tag} did not pass: {child_record!r}"
        package_dir = Path(child_record["package_path"])
        assert _has_package_evidence(
            package_dir
        ), f"Child {tag} package lacks evidence: {package_dir}"

    assert new_pids == [], f"Leftover game PIDs after normal run: {new_pids}"


@pytest.mark.gui
def test_clip10_live_force_failure_run() -> None:
    """Live GUI --force-failure exits 1, fails B only, retains both packages, and leaves no PIDs."""
    # Arrange
    require_interactive_desktop()
    before_pids = _game_pids()
    storage_root = Path(load_config(platform="windows").storage_root)

    # Act
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.clip_10_concurrency",
            "--platform",
            "windows",
            "--force-failure",
        ],
        cwd=DEMO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=SCRIPT_TIMEOUT_S,
        check=False,
    )
    new_pids = _poll_new_game_pids(before_pids)

    # Assert
    diag = f"rc={completed.returncode}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    assert completed.returncode == 1, f"Expected exit 1.\n{diag}"
    lines = _parse_run_lines(completed.stdout)
    run_id = lines.get("RUN_ID")
    assert run_id is not None and RUN_ID_PATTERN.match(run_id), f"Invalid RUN_ID.\n{diag}"
    assert lines.get("RUN_STATUS") == "failed", f"Expected RUN_STATUS=failed.\n{diag}"

    parent_record_path = storage_root / "harness-records" / f"{run_id}.json"
    assert (
        parent_record_path.is_file()
    ), f"Missing parent RunRecord at {parent_record_path}.\n{diag}"
    parent_record = json.loads(parent_record_path.read_text(encoding="utf-8"))
    assert parent_record["status"] == "failed"
    assert parent_record["exit_code"] == 1
    children = parent_record.get("children")
    assert isinstance(children, list) and len(children) == 2

    child_a_path = storage_root / "clip10-a" / "harness-records" / f"{children[0]}.json"
    child_b_path = storage_root / "clip10-b" / "harness-records" / f"{children[1]}.json"
    assert child_a_path.is_file() and child_b_path.is_file()
    child_a = json.loads(child_a_path.read_text(encoding="utf-8"))
    child_b = json.loads(child_b_path.read_text(encoding="utf-8"))

    assert child_a["status"] == "passed", f"Expected child a passed, got {child_a!r}"
    assert child_b["status"] == "failed", f"Expected child b failed, got {child_b!r}"
    assert child_b["failure"] is not None, f"Expected child b failure details, got {child_b!r}"
    assert _has_package_evidence(
        Path(child_a["package_path"])
    ), f"Child a package missing: {child_a!r}"
    assert _has_package_evidence(
        Path(child_b["package_path"])
    ), f"Child b package missing: {child_b!r}"
    assert new_pids == [], f"Leftover game PIDs after --force-failure run: {new_pids}"


@dataclass(frozen=True)
class _FakeClip10Result:
    """Minimal fake SequenceResult for headless clip 10 tests."""

    run_id: str
    status: str = "completed"
    frames_captured: int = 3
    video: Any = None


@dataclass(frozen=True)
class _FakeClip10Package:
    """Minimal fake RunPackage returned by ``_FakeClip10Runs.load``."""

    run_id: str
    package_path: str
    status: str = "completed"


class _FakeClip10Window:
    """Fake window namespace for headless clip 10 tests."""

    def __init__(self, *, offset_x: int = 0) -> None:
        self._offset_x = offset_x

    def bounds(self, session_id: str) -> dict[str, int]:
        """Return deterministic non-overlapping window bounds."""
        _ = session_id
        return {"left": self._offset_x, "top": 0, "width": 700, "height": 800}

    def focus(self, session_id: str) -> None:
        """No-op focus."""
        _ = session_id

    def key(self, direction: str, *, after_ms: int = 0, label: str | None = None) -> None:
        """No-op key press."""
        _ = (direction, after_ms, label)


class _FakeClip10Observe:
    """Fake observe namespace recording screenshot labels."""

    def __init__(self, recorded_labels: list[str | None]) -> None:
        self._recorded_labels = recorded_labels

    def screenshot(self, *, label: str | None = None) -> None:
        """Record a screenshot label."""
        self._recorded_labels.append(label)


class _FakeClip10Builder:
    """Fake InteractionBuilder for headless clip 10 tests."""

    def __init__(self, turn: _FakeClip10Turn) -> None:
        self._turn = turn
        self.observe = _FakeClip10Observe(turn.screenshot_labels)
        self.window = turn.window

    def wait(self, ms: int) -> None:
        """No-op wait."""
        _ = ms

    def run(self) -> dict[str, str]:
        """Return a dummy interaction token."""
        return {"interaction": self._turn.run_id}


class _FakeClip10Runs:
    """Fake runs namespace that resolves the recorded fake run ID."""

    def __init__(self, package: _FakeClip10Package) -> None:
        self._package = package
        self.loaded_ids: list[str] = []

    def load(self, run_id: str) -> _FakeClip10Package:
        """Resolve ``run_id`` or raise KeyError for unknown IDs."""
        self.loaded_ids.append(run_id)
        if run_id != self._package.run_id:
            raise KeyError(f"unknown fake run_id: {run_id}")
        return self._package

    def list(self) -> list[_FakeClip10Package]:
        """Return the single known fake package."""
        return [self._package]


class _FakeClip10Turn:
    """Fake TakeTurn facade for one headless clip 10 instance."""

    def __init__(self, *, run_id: str, package_dir: Path, offset_x: int = 0) -> None:
        self.run_id = run_id
        self.screenshot_labels: list[str | None] = []
        self.window = _FakeClip10Window(offset_x=offset_x)
        self.runs = _FakeClip10Runs(
            _FakeClip10Package(run_id=run_id, package_path=str(package_dir))
        )

    def interact(self, session_id: str, **kwargs: Any) -> _FakeClip10Builder:
        """Return a fake interaction builder."""
        _ = (session_id, kwargs)
        return _FakeClip10Builder(self)

    def execute(self, interaction: Any) -> _FakeClip10Result:
        """Return a fake SequenceResult carrying ``self.run_id``."""
        _ = interaction
        return _FakeClip10Result(run_id=self.run_id)

    def shutdown(self, timeout_s: float = 5.0) -> None:
        """No-op shutdown."""
        _ = timeout_s


class _FakeGameProcess:
    """Fake context-managed GameProcess that reports exited after teardown."""

    def __enter__(self) -> _FakeGameProcess:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        _ = (exc_type, exc, tb)

    def alive(self) -> bool:
        """Report that the fake game process is no longer alive."""
        return False

    def reap(self) -> None:
        """No-op reap."""


def _setup_clip10_headless_fakes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[dict[str, _FakeClip10Turn], list[TeardownReport]]:
    """Patch clip 10 collaborators with deterministic headless fakes."""
    import scripts.clip_10_concurrency as clip10

    pkg_a = tmp_path / "clip10-a" / "runs" / "run_aaaaaaaaaaaaaaaa"
    pkg_b = tmp_path / "clip10-b" / "runs" / "run_bbbbbbbbbbbbbbbb"
    for pkg_dir in (pkg_a, pkg_b):
        frames_dir = pkg_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        (frames_dir / "frame_0001.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    turn_a = _FakeClip10Turn(run_id="run_aaaaaaaaaaaaaaaa", package_dir=pkg_a, offset_x=0)
    turn_b = _FakeClip10Turn(run_id="run_bbbbbbbbbbbbbbbb", package_dir=pkg_b, offset_x=800)
    turn_parent = _FakeClip10Turn(run_id="run_cccccccccccccccc", package_dir=tmp_path)
    turns = {"a": turn_a, "b": turn_b, "parent": turn_parent}

    def _fake_load_config(
        *, platform: str = "windows", storage_root: Path | str | None = None
    ) -> HarnessConfig:
        root = Path(storage_root) if storage_root is not None else tmp_path
        return HarnessConfig(
            platform=platform,
            game_root=tmp_path,
            game_python=Path(sys.executable),
            storage_root=root,
            window_title="Favur 2048",
            launch_timeout_s=15.0,
            teardown_budget_s=10.0,
        )

    def _fake_turn_factory(*, storage_root: Path | str) -> _FakeClip10Turn:
        name = Path(storage_root).name
        if name == "clip10-a":
            return turn_a
        if name == "clip10-b":
            return turn_b
        return turn_parent

    attach_ids = iter(("sid-a", "sid-b"))
    teardown_reports: list[TeardownReport] = []

    def _fake_bounded_teardown(turn: Any, sessions: Any, games: Any) -> TeardownReport:
        _ = (turn, games)
        report = TeardownReport(
            closed_sessions=tuple(sessions),
            leftover_sessions=(),
            leftover_pids=(),
            elapsed_s=0.01,
        )
        teardown_reports.append(report)
        return report

    monkeypatch.setattr(clip10, "load_config", _fake_load_config)
    monkeypatch.setattr(clip10, "ensure_game_env", lambda _cfg: None)
    monkeypatch.setattr(
        clip10,
        "launch_game",
        lambda _cfg, _mode, *, seed=None, extra_env=None: _FakeGameProcess(),
    )
    monkeypatch.setattr(clip10, "attach_game", lambda _turn, _game: next(attach_ids))
    monkeypatch.setattr(clip10, "_default_turn_factory", _fake_turn_factory)
    monkeypatch.setattr(clip10, "bounded_teardown", _fake_bounded_teardown)
    monkeypatch.setattr(clip10, "write_run_record", lambda _rec, _root: tmp_path / "record.json")

    return turns, teardown_reports


def test_clip10_headless_records_two_packages(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """T11: Headless clip 10 records two packages, calls set_run, and prints a resolvable RUN_ID."""
    # Arrange
    import scripts.clip_10_concurrency as clip10

    turns, _ = _setup_clip10_headless_fakes(monkeypatch, tmp_path)
    buf = io.StringIO()

    # Act
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit) as exc_info:
        clip10.main(["--platform", "windows"])

    # Assert
    stdout = buf.getvalue()
    assert (
        exc_info.value.code == 0
    ), f"Expected exit 0, got {exc_info.value.code}.\nstdout:\n{stdout}"
    recorded_lines = [
        line for line in stdout.splitlines() if line.startswith("PACKAGE_RECORDED RUN_ID=")
    ]
    assert len(recorded_lines) == 2, f"Expected 2 PACKAGE_RECORDED lines, got:\n{stdout}"

    run_lines = _parse_run_lines(stdout)
    assert (
        run_lines.get("RUN_STATUS") == "passed"
    ), f"Expected RUN_STATUS=passed.\nstdout:\n{stdout}"
    registered_id = run_lines.get("RUN_ID")
    assert registered_id is not None, f"Missing RUN_ID line.\nstdout:\n{stdout}"
    resolved = turns["a"].runs.load(registered_id)
    assert resolved.run_id == registered_id


def test_clip10_existing_cleanup_assertions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """T12: Headless clip 10 runs bounded teardown for both instances with zero leftovers."""
    # Arrange
    import scripts.clip_10_concurrency as clip10

    _, teardown_reports = _setup_clip10_headless_fakes(monkeypatch, tmp_path)
    buf = io.StringIO()

    # Act
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit) as exc_info:
        clip10.main(["--platform", "windows"])

    # Assert
    stdout = buf.getvalue()
    assert (
        exc_info.value.code == 0
    ), f"Expected exit 0, got {exc_info.value.code}.\nstdout:\n{stdout}"
    assert len(teardown_reports) == 2
    for report in teardown_reports:
        assert report.leftover_pids == ()
        assert report.leftover_sessions == ()
    assert "leftover" not in stdout.lower()


def test_clip10_missing_run_id_reports_instance_failure_detail(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """When an instance produces no run id and has a failure dict, problem names error_type and message."""
    # Arrange
    import scripts.clip_10_concurrency as clip10

    turns, _ = _setup_clip10_headless_fakes(monkeypatch, tmp_path)

    def _fail_focus(_session_id: str) -> None:
        raise RuntimeError("XGetImage returned black frame")

    monkeypatch.setattr(turns["b"].window, "focus", _fail_focus)

    recorded_failures: list[str] = []
    orig_run_script = clip10.run_script

    @contextlib.contextmanager
    def _spying_run_script(*args: Any, **kwargs: Any) -> Any:
        with orig_run_script(*args, **kwargs) as ctx:
            orig_fail = ctx.fail

            def _record_fail(message: str) -> None:
                recorded_failures.append(message)
                orig_fail(message)

            monkeypatch.setattr(ctx, "fail", _record_fail)
            yield ctx

    monkeypatch.setattr(clip10, "run_script", _spying_run_script)
    buf = io.StringIO()

    # Act
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit) as exc_info:
        clip10.main(["--platform", "linux"])

    # Assert
    stdout = buf.getvalue()
    assert (
        exc_info.value.code == 1
    ), f"Expected exit 1, got {exc_info.value.code}.\nstdout:\n{stdout}"
    assert recorded_failures, f"Expected ctx.fail to be called.\nstdout:\n{stdout}"
    problem_msg = recorded_failures[-1]
    assert (
        "instance b produced no run id (RuntimeError: XGetImage returned black frame)"
        in problem_msg
    ), f"Expected failure detail in problem message, got: {problem_msg!r}"


def test_clip10_missing_run_id_without_failure_detail_keeps_plain_message(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """When an instance produces no run id and has no failure detail, plain message is kept."""
    # Arrange
    import scripts.clip_10_concurrency as clip10

    _setup_clip10_headless_fakes(monkeypatch, tmp_path)
    orig_run_child = clip10._run_child

    def _run_child_no_detail(tag: str, **kwargs: Any) -> Any:
        if tag == "b":
            return clip10._ChildOutcome(
                tag="b",
                run_id=None,
                package_path=None,
                status="failed",
                exit_code=1,
                failure=None,
                recording={"requested": "video", "used": "frames", "frame_count": 0},
                seed=kwargs["seed"],
                started_utc="2026-12-23T00:00:00Z",
                finished_utc="2026-12-23T00:00:01Z",
                observation_ids=(),
            )
        return orig_run_child(tag, **kwargs)

    monkeypatch.setattr(clip10, "_run_child", _run_child_no_detail)

    recorded_failures: list[str] = []
    orig_run_script = clip10.run_script

    @contextlib.contextmanager
    def _spying_run_script(*args: Any, **kwargs: Any) -> Any:
        with orig_run_script(*args, **kwargs) as ctx:
            orig_fail = ctx.fail

            def _record_fail(message: str) -> None:
                recorded_failures.append(message)
                orig_fail(message)

            monkeypatch.setattr(ctx, "fail", _record_fail)
            yield ctx

    monkeypatch.setattr(clip10, "run_script", _spying_run_script)
    buf = io.StringIO()

    # Act
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit) as exc_info:
        clip10.main(["--platform", "linux"])

    # Assert
    stdout = buf.getvalue()
    assert (
        exc_info.value.code == 1
    ), f"Expected exit 1, got {exc_info.value.code}.\nstdout:\n{stdout}"
    assert recorded_failures, f"Expected ctx.fail to be called.\nstdout:\n{stdout}"
    problem_msg = recorded_failures[-1]
    segments = [part.strip() for part in problem_msg.split(";")]
    assert (
        "instance b produced no run id" in segments
    ), f"Expected plain 'instance b produced no run id' segment, got: {segments!r}"


def test_clip10_launches_instances_with_non_overlapping_window_positions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Clip 10 launches instances a and b with non-overlapping SDL_VIDEO_WINDOW_POS values."""
    # Arrange
    import scripts.clip_10_concurrency as clip10

    _setup_clip10_headless_fakes(monkeypatch, tmp_path)
    launched_envs: list[dict[str, str]] = []

    def _recording_launch_game(
        _cfg: Any,
        _mode: Any,
        *,
        seed: int | None = None,
        extra_env: Any = None,
    ) -> _FakeGameProcess:
        _ = seed
        launched_envs.append(dict(extra_env or {}))
        return _FakeGameProcess()

    monkeypatch.setattr(clip10, "launch_game", _recording_launch_game)
    buf = io.StringIO()

    # Act
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit) as exc_info:
        clip10.main(["--platform", "linux"])

    # Assert
    assert (
        exc_info.value.code == 0
    ), f"Expected exit 0, got {exc_info.value.code}.\n{buf.getvalue()}"
    assert len(launched_envs) == 2, f"Expected 2 game launches, got {len(launched_envs)}"
    pos_a = launched_envs[0].get("SDL_VIDEO_WINDOW_POS")
    pos_b = launched_envs[1].get("SDL_VIDEO_WINDOW_POS")
    assert pos_a and pos_b, f"Expected SDL_VIDEO_WINDOW_POS on both launches, got {launched_envs!r}"
    ax, ay = (int(part) for part in pos_a.split(","))
    bx, by = (int(part) for part in pos_b.split(","))
    rect_a = {"left": ax, "top": ay, "width": 700, "height": 800}
    rect_b = {"left": bx, "top": by, "width": 700, "height": 800}
    assert (
        clip10._rectangles_intersect(rect_a, rect_b) is False
    ), f"Expected non-overlapping 700x800 launch positions, got a={pos_a!r}, b={pos_b!r}"
