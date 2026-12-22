"""Headless unit tests for scripts.clip_08_regression (Phase 5 Sprint 3 Task 2, SOW:P5.5).

Covers decide_verdict, format_stage_line, build_child_record, build_parent_record,
parent_run_id, load_generated_module, end-to-end main() with fake StageCollaborators,
--force-failure, shipped-tree guard exit 2, and AST import/no-pytest scan.
No gui marker, no live game launch, no git subprocess.
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from harness import HarnessConfig, HarnessError, StageResult
import scripts.clip_08_regression as clip08

DEMO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = DEMO_ROOT / "scripts" / "clip_08_regression.py"
PATCH_SHA = "a" * 64


@dataclass(frozen=True)
class _FakeBuildContext:
    build_id: str
    config: HarnessConfig
    root: Path
    patch_path: Path | None
    patch_sha256: str | None
    kept: bool


class _FakeGame:
    def __init__(self, pid: int = 1) -> None:
        self.pid = pid
        self.port: int | None = None

    def alive(self) -> bool:
        return True

    def reap(self) -> None:
        return None


@dataclass(frozen=True)
class _FakeResult:
    run_id: str


class _FakeTurn:
    def get_library_version(self) -> str:
        return "0.0.0-test"

    def shutdown(self) -> None:
        return None


class _FakeModule:
    def __init__(self, run_id: str, verdict: str) -> None:
        self._run_id = run_id
        self._verdict = verdict

    def run_regression(self, turn: Any, session_id: str) -> _FakeResult:
        return _FakeResult(run_id=self._run_id)

    def check_expectations(self, result: Any) -> None:
        if self._verdict == "red":
            raise AssertionError("Expectation failed at step 4: board[0] != [8,0,0,0]")


def _make_config(tmp_path: Path) -> HarnessConfig:
    (tmp_path / ".git").mkdir(exist_ok=True)
    game_root = tmp_path / "demos" / "2048game"
    game_root.mkdir(parents=True, exist_ok=True)
    storage_root = tmp_path / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    return HarnessConfig(
        game_root=game_root,
        game_python=sys.executable,
        storage_root=storage_root,
        window_title="Favur 2048",
        launch_timeout_s=5.0,
        teardown_budget_s=5.0,
        platform="windows",
    )


def _make_collaborators(
    stage_verdicts: Sequence[str],
    *,
    load_error: Exception | None = None,
) -> tuple[clip08.StageCollaborators, dict[str, Any]]:
    records: dict[str, Any] = {"builds": [], "teardowns": []}
    verdict_iter = iter(stage_verdicts)
    run_ids = iter(["run_0000000000000001", "run_0000000000000002"])
    tick = iter(f"2026-01-01T00:00:{i:02d}Z" for i in range(60))

    @contextlib.contextmanager
    def _prepare_build(
        config: HarnessConfig,
        build_id: str,
        *,
        keep: bool = False,
    ) -> Iterator[_FakeBuildContext]:
        records["builds"].append((build_id, keep))
        sha = None if build_id == "shipped" else PATCH_SHA
        yield _FakeBuildContext(
            build_id=build_id,
            config=config,
            root=config.game_root,
            patch_path=None,
            patch_sha256=sha,
            kept=keep,
        )

    @contextlib.contextmanager
    def _launch_game(
        config: HarnessConfig,
        mode: Any,
        *,
        seed: int | None = None,
    ) -> Iterator[_FakeGame]:
        yield _FakeGame()

    def _attach_game(turn: Any, game: Any, *, title: str = "Favur 2048") -> str:
        return "sid-1"

    def _bind_instrument(
        turn: Any,
        session_id: str,
        *,
        instrument_id: str,
        game: Any,
    ) -> object:
        return object()

    def _load_module(path: Path) -> _FakeModule:
        if load_error is not None:
            raise load_error
        return _FakeModule(next(run_ids), next(verdict_iter))

    def _teardown(turn: Any, sessions: Sequence[Any], games: Sequence[Any]) -> object:
        records["teardowns"].append((list(sessions), list(games)))
        return object()

    collaborators = clip08.StageCollaborators(
        prepare_build=_prepare_build,
        launch_game=_launch_game,
        attach_game=_attach_game,
        bind_instrument=_bind_instrument,
        load_module=_load_module,
        teardown=_teardown,
        now=lambda: next(tick),
    )
    return collaborators, records


def _clean_git(argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
    return (0, "", "")


def _stage(stage: str, verdict: str, run_id: str | None = "run_a") -> StageResult:
    pkg = f"/p/{run_id}" if run_id else None
    detail = "Expectation failed at step 4" if verdict == "red" else ""
    return StageResult(stage=stage, run_id=run_id, package_path=pkg, verdict=verdict, detail=detail)


# ---------------------------------------------------------------------------
# TEST 1..3 — decide_verdict
# ---------------------------------------------------------------------------


def test_decide_verdict_green_then_red_returns_zero() -> None:
    """TEST 1: decide_verdict returns ('green-then-red', 0) for green followed by red."""
    # Arrange
    s1 = _stage("shipped", "green", "run_a")
    s2 = _stage("patch-1", "red", "run_b")

    # Act
    verdict, code = clip08.decide_verdict([s1, s2])

    # Assert
    assert verdict == "green-then-red"
    assert code == 0


@pytest.mark.parametrize(
    ("v1", "v2"),
    [
        ("red", "red"),
        ("green", "green"),
        ("red", "green"),
        ("green", "error"),
        ("error", "red"),
        ("error", "error"),
    ],
)
def test_decide_verdict_other_combinations_return_one(v1: str, v2: str) -> None:
    """TEST 2: decide_verdict returns exit 1 and the observed combination for all non-green-then-red pairs."""
    # Arrange
    s1 = _stage("shipped", v1, "run_a")
    s2 = _stage("patch-1", v2, "run_b")

    # Act
    verdict, code = clip08.decide_verdict([s1, s2])

    # Assert
    assert code == 1
    assert verdict == f"{v1}-then-{v2}"


@pytest.mark.parametrize(
    "bad_input",
    [
        [],
        [_stage("shipped", "green", "run_a")],
        [
            _stage("shipped", "green", "run_a"),
            _stage("patch-1", "red", "run_b"),
            _stage("extra", "green", "run_c"),
        ],
        None,
    ],
)
def test_decide_verdict_malformed_input_returns_setup_error(bad_input: Any) -> None:
    """TEST 3: decide_verdict returns ('error', 2) for malformed or wrong-length inputs."""
    # Arrange / Act
    verdict, code = clip08.decide_verdict(bad_input)

    # Assert
    assert (verdict, code) == ("error", 2)


# ---------------------------------------------------------------------------
# TEST 4 — format_stage_line
# ---------------------------------------------------------------------------


def test_format_stage_line_populates_fields() -> None:
    """TEST 4: format_stage_line formats populated and None run_id/package_path fields."""
    # Arrange
    populated = StageResult(
        stage="shipped",
        run_id="run_ab",
        package_path="/tmp/pkg",
        verdict="green",
        detail="",
    )
    missing = StageResult(
        stage="patch-1",
        run_id=None,
        package_path=None,
        verdict="error",
        detail="TT-125",
    )

    # Act
    line_populated = clip08.format_stage_line(populated)
    line_missing = clip08.format_stage_line(missing)

    # Assert
    assert line_populated == "STAGE=shipped RUN_ID=run_ab RUN_PACKAGE=/tmp/pkg VERDICT=green"
    assert line_missing == "STAGE=patch-1 RUN_ID=none RUN_PACKAGE=none VERDICT=error"


# ---------------------------------------------------------------------------
# TEST 5..10 — build_child_record, build_parent_record, parent_run_id
# ---------------------------------------------------------------------------


def test_build_child_record_green_is_passed_with_build() -> None:
    """TEST 5: green stage produces a passed child RunRecord carrying build metadata."""
    # Arrange
    sr = StageResult(
        stage="shipped", run_id="run_a", package_path="/p/a", verdict="green", detail=""
    )

    # Act
    record = clip08.build_child_record(
        sr,
        build_id="shipped",
        patch_sha256=None,
        script=clip08.SCRIPT_NAME,
        clip=clip08.CLIP_ID,
        platform="windows",
        environment="windows-host",
        seed=42,
        started_utc="2026-01-01T00:00:00Z",
        finished_utc="2026-01-01T00:00:01Z",
        taketurn_version="0.0.0-test",
    )

    # Assert
    assert record.status == "passed"
    assert record.exit_code == 0
    assert record.failure is None
    assert record.build == {"build_id": "shipped", "patch_sha256": None}
    assert record.children is None
    assert record.stages is None
    assert record.verdict is None
    assert record.recording == {"requested": "frames", "used": "frames", "frame_count": 0}


def test_build_child_record_red_is_failed_with_assertion_message() -> None:
    """TEST 6: red stage produces a failed child RunRecord with AssertionFailure and patch sha."""
    # Arrange
    detail = "Expectation failed at step 4: board[0] != [8,0,0,0]"
    sr = StageResult(
        stage="patch-1", run_id="run_b", package_path="/p/b", verdict="red", detail=detail
    )

    # Act
    record = clip08.build_child_record(
        sr,
        build_id="patch-1",
        patch_sha256=PATCH_SHA,
        script=clip08.SCRIPT_NAME,
        clip=clip08.CLIP_ID,
        platform="windows",
        environment="windows-host",
        seed=42,
        started_utc="2026-01-01T00:00:01Z",
        finished_utc="2026-01-01T00:00:02Z",
        taketurn_version="0.0.0-test",
    )

    # Assert
    assert record.status == "failed"
    assert record.exit_code == 1
    assert record.failure is not None
    assert record.failure["message"] == detail
    assert record.failure["error_type"] == "AssertionFailure"
    assert record.build == {"build_id": "patch-1", "patch_sha256": PATCH_SHA}


def test_build_child_record_requires_run_id() -> None:
    """TEST 7: build_child_record raises ValueError when StageResult.run_id is None."""
    # Arrange
    sr = StageResult(
        stage="shipped",
        run_id=None,
        package_path=None,
        verdict="error",
        detail="TT-125 step failed",
    )

    # Act / Assert
    with pytest.raises(ValueError, match="run id"):
        clip08.build_child_record(
            sr,
            build_id="shipped",
            patch_sha256=None,
            script=clip08.SCRIPT_NAME,
            clip=clip08.CLIP_ID,
            platform="windows",
            environment="windows-host",
            seed=42,
            started_utc="2026-01-01T00:00:00Z",
            finished_utc="2026-01-01T00:00:01Z",
            taketurn_version="0.0.0-test",
        )


def test_build_parent_record_carries_stages_children_verdict() -> None:
    """TEST 8: passed parent RunRecord carries stages, children, and verdict=green-then-red."""
    # Arrange
    s1 = _stage("shipped", "green", "run_a")
    s2 = _stage("patch-1", "red", "run_b")
    c1 = clip08.build_child_record(
        s1,
        build_id="shipped",
        patch_sha256=None,
        script=clip08.SCRIPT_NAME,
        clip=clip08.CLIP_ID,
        platform="windows",
        environment="windows-host",
        seed=42,
        started_utc="2026-01-01T00:00:00Z",
        finished_utc="2026-01-01T00:00:01Z",
        taketurn_version="0.0.0-test",
    )
    c2 = clip08.build_child_record(
        s2,
        build_id="patch-1",
        patch_sha256=PATCH_SHA,
        script=clip08.SCRIPT_NAME,
        clip=clip08.CLIP_ID,
        platform="windows",
        environment="windows-host",
        seed=42,
        started_utc="2026-01-01T00:00:01Z",
        finished_utc="2026-01-01T00:00:02Z",
        taketurn_version="0.0.0-test",
    )

    # Act
    parent = clip08.build_parent_record(
        [s1, s2],
        [c1, c2],
        verdict="green-then-red",
        exit_code=0,
        script=clip08.SCRIPT_NAME,
        clip=clip08.CLIP_ID,
        platform="windows",
        environment="windows-host",
        seed=42,
        parent_run_id="run_parent00000001",
        package_path="/tmp/runs/run_parent00000001",
        started_utc="2026-01-01T00:00:00Z",
        finished_utc="2026-01-01T00:00:02Z",
        taketurn_version="0.0.0-test",
    )

    # Assert
    assert parent.status == "passed"
    assert parent.exit_code == 0
    assert parent.children == ("run_a", "run_b")
    assert parent.stages is not None and len(parent.stages) == 2
    assert parent.stages[0].stage == "shipped"
    assert parent.stages[1].stage == "patch-1"
    assert parent.verdict == "green-then-red"
    assert parent.failure is None
    assert parent.build is None


def test_build_parent_record_failed_carries_observed_verdict() -> None:
    """TEST 9: failed parent RunRecord carries status='failed' and the observed verdict."""
    # Arrange
    s1 = _stage("shipped", "green", "run_a")
    s2 = _stage("patch-1", "green", "run_b")
    c1 = clip08.build_child_record(
        s1,
        build_id="shipped",
        patch_sha256=None,
        script=clip08.SCRIPT_NAME,
        clip=clip08.CLIP_ID,
        platform="windows",
        environment="windows-host",
        seed=42,
        started_utc="2026-01-01T00:00:00Z",
        finished_utc="2026-01-01T00:00:01Z",
        taketurn_version="0.0.0-test",
    )
    c2 = clip08.build_child_record(
        s2,
        build_id="patch-1",
        patch_sha256=PATCH_SHA,
        script=clip08.SCRIPT_NAME,
        clip=clip08.CLIP_ID,
        platform="windows",
        environment="windows-host",
        seed=42,
        started_utc="2026-01-01T00:00:01Z",
        finished_utc="2026-01-01T00:00:02Z",
        taketurn_version="0.0.0-test",
    )

    # Act
    parent = clip08.build_parent_record(
        [s1, s2],
        [c1, c2],
        verdict="green-then-green",
        exit_code=1,
        script=clip08.SCRIPT_NAME,
        clip=clip08.CLIP_ID,
        platform="windows",
        environment="windows-host",
        seed=42,
        parent_run_id="run_parent00000002",
        package_path="/tmp/runs/run_parent00000002",
        started_utc="2026-01-01T00:00:00Z",
        finished_utc="2026-01-01T00:00:02Z",
        taketurn_version="0.0.0-test",
    )

    # Assert
    assert parent.status == "failed"
    assert parent.exit_code == 1
    assert parent.verdict == "green-then-green"
    assert parent.failure is not None
    assert "green-then-green" in parent.failure["message"]


def test_parent_run_id_is_deterministic_and_rejects_empty() -> None:
    """TEST 10: parent_run_id is deterministic ('run_' + 16 hex) and rejects empty input."""
    # Arrange / Act
    first = clip08.parent_run_id(["run_a", "run_b"])
    second = clip08.parent_run_id(["run_a", "run_b"])

    # Assert
    assert first == second
    assert first.startswith("run_")
    assert len(first) == 4 + 16
    with pytest.raises(ValueError):
        clip08.parent_run_id([])


# ---------------------------------------------------------------------------
# TEST 11..16 — main() end-to-end with fake collaborators
# ---------------------------------------------------------------------------


def test_main_green_then_red_exits_zero_and_prints_two_stage_lines(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST 11: main() exits 0 for green-then-red, prints STAGE lines, and writes parent record."""
    # Arrange
    config = _make_config(tmp_path)
    monkeypatch.setattr(clip08, "load_config", lambda **kw: config)
    collaborators, records = _make_collaborators(["green", "red"])
    codes: list[int] = []
    stdout = io.StringIO()

    # Act
    clip08.main(
        ["--platform", "windows", "--seed", "42"],
        collaborators=collaborators,
        run_git=_clean_git,
        turn_factory=lambda *, storage_root: _FakeTurn(),
        exit_fn=codes.append,
        stdout=stdout,
    )

    # Assert
    assert codes == [0]
    lines = [line for line in stdout.getvalue().splitlines() if line.strip()]
    stage_lines = [line for line in lines if line.startswith("STAGE=")]
    assert len(stage_lines) == 2
    assert stage_lines[0].startswith("STAGE=shipped ") and stage_lines[0].endswith("VERDICT=green")
    assert stage_lines[1].startswith("STAGE=patch-1 ") and stage_lines[1].endswith("VERDICT=red")
    assert any(
        line.startswith("STAGE_ASSERTION=") and "Expectation failed" in line for line in lines
    )
    assert lines[-3].startswith("RUN_ID=")
    assert lines[-2].startswith("RUN_PACKAGE=")
    assert lines[-1] == "RUN_STATUS=passed"
    assert records["builds"] == [("shipped", False), ("patch-1", True)]

    parent_id = lines[-3].split("=", 1)[1]
    parent_json = json.loads(
        (Path(config.storage_root) / "harness-records" / f"{parent_id}.json").read_text(
            encoding="utf-8"
        )
    )
    assert parent_json["verdict"] == "green-then-red"
    assert len(parent_json["stages"]) == 2
    assert len(parent_json["children"]) == 2
    assert parent_json["status"] == "passed"


def test_main_green_then_green_exits_one_with_failed_parent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST 12: main() exits 1 with a failed parent record when both stages are green."""
    # Arrange
    config = _make_config(tmp_path)
    monkeypatch.setattr(clip08, "load_config", lambda **kw: config)
    collaborators, _ = _make_collaborators(["green", "green"])
    codes: list[int] = []
    stdout = io.StringIO()

    # Act
    clip08.main(
        ["--platform", "windows"],
        collaborators=collaborators,
        run_git=_clean_git,
        turn_factory=lambda *, storage_root: _FakeTurn(),
        exit_fn=codes.append,
        stdout=stdout,
    )

    # Assert
    assert codes == [1]
    lines = [line for line in stdout.getvalue().splitlines() if line.strip()]
    assert lines[-1] == "RUN_STATUS=failed"
    parent_id = lines[-3].split("=", 1)[1]
    parent_json = json.loads(
        (Path(config.storage_root) / "harness-records" / f"{parent_id}.json").read_text(
            encoding="utf-8"
        )
    )
    assert parent_json["status"] == "failed"
    assert parent_json["verdict"] == "green-then-green"
    assert parent_json["exit_code"] == 1


def test_main_force_failure_forces_stage_one_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST 13: --force-failure forces stage 1 to red while leaving stage 2 green."""
    # Arrange
    config = _make_config(tmp_path)
    monkeypatch.setattr(clip08, "load_config", lambda **kw: config)
    collaborators, _ = _make_collaborators(["green", "green"])
    codes: list[int] = []
    stdout = io.StringIO()

    # Act
    clip08.main(
        ["--platform", "windows", "--force-failure"],
        collaborators=collaborators,
        run_git=_clean_git,
        turn_factory=lambda *, storage_root: _FakeTurn(),
        exit_fn=codes.append,
        stdout=stdout,
    )

    # Assert
    assert codes == [1]
    lines = [line for line in stdout.getvalue().splitlines() if line.strip()]
    stage_lines = [line for line in lines if line.startswith("STAGE=")]
    assert len(stage_lines) == 2
    assert stage_lines[0].startswith("STAGE=shipped ") and stage_lines[0].endswith("VERDICT=red")
    assert stage_lines[1].startswith("STAGE=patch-1 ") and stage_lines[1].endswith("VERDICT=green")
    assert "STAGE_ASSERTION=forced failure (--force-failure)" in lines

    parent_id = lines[-3].split("=", 1)[1]
    records_dir = Path(config.storage_root) / "harness-records"
    parent_json = json.loads((records_dir / f"{parent_id}.json").read_text(encoding="utf-8"))
    assert parent_json["status"] == "failed"
    assert parent_json["verdict"] == "red-then-green"
    shipped_child_id = parent_json["children"][0]
    shipped_child = json.loads(
        (records_dir / f"{shipped_child_id}.json").read_text(encoding="utf-8")
    )
    assert shipped_child["status"] == "failed"


def test_main_dirty_shipped_tree_after_patched_stage_exits_two_naming_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST 14: dirty shipped tree after stage 2 exits 2 and names the modified files."""
    # Arrange
    config = _make_config(tmp_path)
    monkeypatch.setattr(clip08, "load_config", lambda **kw: config)
    collaborators, _ = _make_collaborators(["green", "red"])
    git_calls = iter([(0, "", ""), (0, " M demos/2048game/src/game/board.py\n", "")])
    codes: list[int] = []
    stdout = io.StringIO()

    # Act
    clip08.main(
        ["--platform", "windows"],
        collaborators=collaborators,
        run_git=lambda argv, cwd: next(git_calls),
        turn_factory=lambda *, storage_root: _FakeTurn(),
        exit_fn=codes.append,
        stdout=stdout,
    )

    # Assert
    assert codes == [2]
    text = stdout.getvalue()
    assert "TREE_GUARD=dirty FILES=demos/2048game/src/game/board.py" in text


def test_main_missing_generated_module_is_setup_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST 15: missing generated regression module exits 2 (setup error)."""
    # Arrange
    config = _make_config(tmp_path)
    monkeypatch.setattr(clip08, "load_config", lambda **kw: config)
    collaborators, _ = _make_collaborators(
        ["green", "red"],
        load_error=HarnessError("missing module", reason="generated_module_missing"),
    )
    codes: list[int] = []
    stdout = io.StringIO()

    # Act
    clip08.main(
        ["--platform", "windows"],
        collaborators=collaborators,
        run_git=_clean_git,
        turn_factory=lambda *, storage_root: _FakeTurn(),
        exit_fn=codes.append,
        stdout=stdout,
    )

    # Assert
    assert codes == [2]


def test_main_git_missing_is_setup_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST 16: missing git executable raises git_missing and exits 2."""
    # Arrange
    config = _make_config(tmp_path)
    monkeypatch.setattr(clip08, "load_config", lambda **kw: config)
    collaborators, _ = _make_collaborators(["green", "red"])
    codes: list[int] = []
    stdout = io.StringIO()

    def _missing_git(argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
        raise OSError("git not found")

    # Act
    clip08.main(
        ["--platform", "windows"],
        collaborators=collaborators,
        run_git=_missing_git,
        turn_factory=lambda *, storage_root: _FakeTurn(),
        exit_fn=codes.append,
        stdout=stdout,
    )

    # Assert
    assert codes == [2]


# ---------------------------------------------------------------------------
# TEST 17..18 — AST scan & load_generated_module
# ---------------------------------------------------------------------------


def test_script_has_no_pytest_and_imports_only_public_surface() -> None:
    """TEST 17: AST scan confirms no pytest import/subprocess, no private taketurn import, no static tests.generated."""
    # Arrange
    source = SCRIPT_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(SCRIPT_PATH))

    # Act
    imported_modules: list[str] = []
    subprocess_pytest_calls: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.append(node.module)
        elif isinstance(node, ast.Call):
            for arg in node.args:
                if isinstance(arg, (ast.List, ast.Tuple)):
                    for elt in arg.elts:
                        if (
                            isinstance(elt, ast.Constant)
                            and isinstance(elt.value, str)
                            and "pytest" in elt.value
                        ):
                            subprocess_pytest_calls.append(node.lineno)

    # Assert
    assert not any(
        mod == "pytest" or mod.startswith("pytest.") for mod in imported_modules
    ), f"Forbidden pytest import in {SCRIPT_PATH}: {imported_modules}"
    assert (
        not subprocess_pytest_calls
    ), f"Forbidden pytest subprocess argv in {SCRIPT_PATH} at lines {subprocess_pytest_calls}"
    assert not any(
        mod.startswith("taketurn._") for mod in imported_modules
    ), f"Forbidden private taketurn import in {SCRIPT_PATH}: {imported_modules}"
    assert not any(
        mod == "tests.generated" or mod.startswith("tests.generated.") for mod in imported_modules
    ), f"Forbidden static tests.generated import in {SCRIPT_PATH}: {imported_modules}"


def test_load_generated_module_raises_for_missing_file(tmp_path: Path) -> None:
    """TEST 18: load_generated_module raises HarnessError(reason='generated_module_missing') for absent path."""
    # Arrange
    missing = tmp_path / "absent.py"

    # Act / Assert
    with pytest.raises(HarnessError) as exc_info:
        clip08.load_generated_module(missing)
    assert exc_info.value.reason == "generated_module_missing"


def test_main_dirty_tree_writes_failed_parent_record_and_exits_nonzero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T8 (AC-3): dirty-tree exit writes parent RunRecord with status='failed' and failure_reason before exiting 2."""
    # Arrange
    config = _make_config(tmp_path)
    monkeypatch.setattr(clip08, "load_config", lambda **kw: config)
    collaborators, _ = _make_collaborators(["green", "red"])
    codes: list[int] = []
    stdout = io.StringIO()

    def _dirty_git(argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
        del argv, cwd
        return (0, " M demos/2048game/src/game/app.py\n", "")

    # Act
    clip08.main(
        ["--platform", "windows"],
        collaborators=collaborators,
        run_git=_dirty_git,
        turn_factory=lambda *, storage_root: _FakeTurn(),
        exit_fn=codes.append,
        stdout=stdout,
    )

    # Assert
    assert codes == [2]
    assert "TREE_GUARD=dirty" in stdout.getvalue()
    records_dir = config.storage_root / "harness-records"
    parent_records = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(records_dir.glob("run_*.json"))
        if json.loads(p.read_text(encoding="utf-8")).get("children")
    ]
    assert len(parent_records) == 1, f"Expected 1 parent RunRecord, found {len(parent_records)}"
    parent = parent_records[0]
    assert parent["status"] == "failed"
    assert parent["exit_code"] == 2
    assert parent["failure"] is not None
    assert "shipped_tree_dirty" in parent["failure"].get("message", "")


def test_clip08_stage_teardown_logs_warning_and_skips_shutdown(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T9 (AC-6): clip 08 _stage_teardown logs teardown failures at WARNING and does not call shutdown."""
    # Arrange
    import logging

    class _FailingInstrument:
        def detach(self, sid: str) -> None:
            raise RuntimeError(f"boom-{sid}")

    class _NoopSessions:
        def close(self, sid: str) -> None:
            del sid

        def list(self) -> list[object]:
            return []

    class _SpyTurn:
        def __init__(self) -> None:
            self.instrument = _FailingInstrument()
            self.sessions = _NoopSessions()
            self.shutdown_calls = 0

        def shutdown(self, **_kwargs: Any) -> None:
            self.shutdown_calls += 1

    fake_turn = _SpyTurn()

    # Act
    with caplog.at_level(logging.WARNING, logger="scripts.clip_08_regression"):
        clip08._stage_teardown(fake_turn, ["sid-1"], [])

    # Assert
    assert fake_turn.shutdown_calls == 0
    assert any("instrument.detach(sid-1)" in rec.getMessage() for rec in caplog.records)
