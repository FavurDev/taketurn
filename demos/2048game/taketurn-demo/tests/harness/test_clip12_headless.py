"""Headless unit tests for scripts.clip_12_head_to_head (Phase 6 Sprint 3 Task 6, SOW:P6.21)."""

from __future__ import annotations

import contextlib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness import HarnessConfig, HarnessError, RunRecord, write_run_record
from scripts.clip_12_head_to_head import (
    build_parent_record,
    compare_scores,
    main,
    parent_run_id,
)

RUN_ID_PATTERN = re.compile(r"^run_[0-9a-f]{16}$")


@dataclass(frozen=True)
class _FakeStageOutcome:
    """Local stand-in for a clip 12 stage outcome (avoids private cross-module imports)."""

    stage: str
    run_id: str | None
    package_path: str | None
    status: str
    exit_code: int
    failure: dict[str, str] | None
    frame_count: int
    score: int
    max_tile: int
    moves: int
    game_json: str
    seed: int
    started_utc: str
    finished_utc: str


def _make_package_dir(tmp_path: Path, run_id: str) -> Path:
    """Create a retained run package directory with one frame file."""
    frames_dir = tmp_path / "runs" / run_id / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    (frames_dir / "frame-00001.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    return tmp_path / "runs" / run_id


def _make_stage_outcome(
    tmp_path: Path,
    stage: str,
    run_id: str,
    *,
    score: int,
    max_tile: int = 256,
    moves: int = 40,
    status: str = "passed",
    exit_code: int = 0,
    failure: dict[str, str] | None = None,
    seed: int = 7,
) -> _FakeStageOutcome:
    """Build a fake stage outcome with a retained package directory under tmp_path."""
    pkg_dir = _make_package_dir(tmp_path, run_id)
    return _FakeStageOutcome(
        stage=stage,
        run_id=run_id,
        package_path=str(pkg_dir),
        status=status,
        exit_code=exit_code,
        failure=failure,
        frame_count=12,
        score=score,
        max_tile=max_tile,
        moves=moves,
        game_json=str(tmp_path / f"{stage}_game.json"),
        seed=seed,
        started_utc="2026-12-20T00:00:00Z",
        finished_utc="2026-12-20T00:00:05Z",
    )


def _make_child_record(
    run_id: str,
    *,
    status: str = "passed",
    exit_code: int = 0,
    failure: dict[str, str] | None = None,
    frame_count: int = 12,
    seed: int = 7,
) -> RunRecord:
    """Build a valid child RunRecord for clip 12 unit tests."""
    return RunRecord(
        script="clip_12_head_to_head",
        clip="12",
        platform="windows",
        run_id=run_id,
        package_path=f"runs/{run_id}",
        status=status,
        exit_code=exit_code,
        failure=failure,
        recording={"requested": "video", "used": "frames", "frame_count": frame_count},
        seed=seed,
        started_utc="2026-12-20T00:00:00Z",
        finished_utc="2026-12-20T00:00:05Z",
        taketurn_version="0.1.0",
        children=None,
    )


def _run_main(
    tmp_path: Path,
    outcomes_by_stage: dict[str, _FakeStageOutcome],
    *,
    extra_args: list[str] | None = None,
    force_failure: bool = False,
    on_game_runner: Any = None,
) -> tuple[int, str]:
    """Invoke clip_12_head_to_head.main with an injected game_runner and return (exit_code, stdout)."""
    argv = ["--platform", "windows"]
    if extra_args:
        argv.extend(extra_args)
    if force_failure:
        argv.append("--force-failure")

    captured: list[int] = []

    def _capture_exit(code: int) -> None:
        captured.append(code)

    def _game_runner(
        stage: str,
        seed: int,
        force_value: str | None,
        max_moves: int | None,
    ) -> _FakeStageOutcome:
        if on_game_runner is not None:
            on_game_runner(stage, seed, force_value, max_moves)
        return outcomes_by_stage[stage]

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        main(
            argv,
            game_runner=_game_runner,
            exit_fn=_capture_exit,
            stdout=buf,
            storage_root=tmp_path,
        )

    assert len(captured) == 1, f"Expected exit_fn called once, got {captured!r}"
    return captured[0], buf.getvalue()


def test_auto_gt_base_exits_0_with_passed_parent_and_two_children(tmp_path: Path) -> None:
    """When autoplayer score > baseline score, clip 12 exits 0 with passed parent and two child records."""
    # Arrange
    auto_id = "run_aaaaaaaaaaaaaaaa"
    base_id = "run_bbbbbbbbbbbbbbbb"
    auto = _make_stage_outcome(tmp_path, "expectimax", auto_id, score=500, max_tile=128, moves=45)
    base = _make_stage_outcome(tmp_path, "baseline", base_id, score=120, max_tile=32, moves=22)
    expected_parent_id = parent_run_id(auto_id, base_id)

    # Act
    exit_code, out = _run_main(
        tmp_path, {"expectimax": auto, "baseline": base}, extra_args=["--seed", "7"]
    )
    parent_path = tmp_path / "harness-records" / f"{expected_parent_id}.json"
    parent = json.loads(parent_path.read_text(encoding="utf-8"))
    auto_child = json.loads(
        (tmp_path / "harness-records" / f"{auto_id}.json").read_text(encoding="utf-8")
    )
    base_child = json.loads(
        (tmp_path / "harness-records" / f"{base_id}.json").read_text(encoding="utf-8")
    )

    # Assert
    assert exit_code == 0, f"Expected exit 0, got {exit_code}.\nstdout:\n{out}"
    assert f"STAGE=expectimax RUN_ID={auto_id}" in out, f"Missing expectimax STAGE line:\n{out}"
    assert f"STAGE=baseline RUN_ID={base_id}" in out, f"Missing baseline STAGE line:\n{out}"
    assert "POLICY SCORE MAX_TILE MOVES" in out, f"Missing table header:\n{out}"
    assert "expectimax 500 128 45" in out, f"Missing expectimax row:\n{out}"
    assert "baseline 120 32 22" in out, f"Missing baseline row:\n{out}"
    assert "VERDICT=auto_wins" in out, f"Missing VERDICT=auto_wins:\n{out}"
    assert parent["status"] == "passed", f"Expected passed parent, got {parent!r}"
    assert parent["exit_code"] == 0, f"Expected exit_code 0 in parent, got {parent!r}"
    assert parent["clip"] == "12", f"Expected clip '12', got {parent.get('clip')!r}"
    assert parent["children"] == [auto_id, base_id], f"Unexpected parent children: {parent!r}"
    assert parent["seed"] == 7, f"Expected parent seed 7, got {parent.get('seed')!r}"
    assert auto_child["status"] == "passed", f"Expected passed auto child, got {auto_child!r}"
    assert base_child["status"] == "passed", f"Expected passed base child, got {base_child!r}"


def test_auto_eq_base_exits_1_with_parent_status_failed_and_two_child_records(
    tmp_path: Path,
) -> None:
    """When autoplayer score == baseline score, clip 12 exits 1 with failed parent and two child records."""
    # Arrange
    auto_id = "run_1111111111111111"
    base_id = "run_2222222222222222"
    auto = _make_stage_outcome(tmp_path, "expectimax", auto_id, score=200)
    base = _make_stage_outcome(tmp_path, "baseline", base_id, score=200)
    expected_parent_id = parent_run_id(auto_id, base_id)

    # Act
    exit_code, out = _run_main(tmp_path, {"expectimax": auto, "baseline": base})
    parent = json.loads(
        (tmp_path / "harness-records" / f"{expected_parent_id}.json").read_text(encoding="utf-8")
    )

    # Assert
    assert exit_code == 1, f"Expected exit 1 on tie, got {exit_code}.\nstdout:\n{out}"
    assert "VERDICT=tie" in out, f"Expected VERDICT=tie in stdout:\n{out}"
    assert parent["status"] == "failed", f"Expected failed parent, got {parent!r}"
    assert parent["exit_code"] == 1, f"Expected exit_code 1 in parent, got {parent!r}"
    assert (
        "not greater than" in parent["failure"]["message"]
    ), f"Expected 'not greater than' in failure message, got {parent['failure']!r}"
    assert parent["children"] == [auto_id, base_id], f"Expected 2 children, got {parent!r}"
    assert (tmp_path / "harness-records" / f"{auto_id}.json").is_file()
    assert (tmp_path / "harness-records" / f"{base_id}.json").is_file()


def test_auto_lt_base_exits_1_with_parent_status_failed(tmp_path: Path) -> None:
    """When autoplayer score < baseline score, clip 12 exits 1 with VERDICT=baseline_wins and failed parent."""
    # Arrange
    auto_id = "run_3333333333333333"
    base_id = "run_4444444444444444"
    auto = _make_stage_outcome(tmp_path, "expectimax", auto_id, score=100)
    base = _make_stage_outcome(tmp_path, "baseline", base_id, score=300)
    expected_parent_id = parent_run_id(auto_id, base_id)

    # Act
    exit_code, out = _run_main(tmp_path, {"expectimax": auto, "baseline": base})
    parent = json.loads(
        (tmp_path / "harness-records" / f"{expected_parent_id}.json").read_text(encoding="utf-8")
    )

    # Assert
    assert exit_code == 1, f"Expected exit 1, got {exit_code}.\nstdout:\n{out}"
    assert "VERDICT=baseline_wins" in out, f"Expected VERDICT=baseline_wins in stdout:\n{out}"
    assert parent["status"] == "failed", f"Expected failed parent, got {parent!r}"


def test_failed_expectimax_stage_exits_1_with_parent_failed_and_both_child_records(
    tmp_path: Path,
) -> None:
    """Failed expectimax stage under --force-failure exits 1 with failed parent and both child records."""
    # Arrange
    auto_id = "run_5555555555555555"
    base_id = "run_6666666666666666"
    auto = _make_stage_outcome(
        tmp_path,
        "expectimax",
        auto_id,
        score=0,
        status="failed",
        exit_code=1,
        failure={"step": "expectimax", "error_type": "AssertionFailure", "message": "key_dropped"},
    )
    base = _make_stage_outcome(
        tmp_path, "baseline", base_id, score=120, status="passed", exit_code=0
    )
    expected_parent_id = parent_run_id(auto_id, base_id)

    # Act
    exit_code, out = _run_main(tmp_path, {"expectimax": auto, "baseline": base}, force_failure=True)
    parent = json.loads(
        (tmp_path / "harness-records" / f"{expected_parent_id}.json").read_text(encoding="utf-8")
    )
    auto_child = json.loads(
        (tmp_path / "harness-records" / f"{auto_id}.json").read_text(encoding="utf-8")
    )
    base_child = json.loads(
        (tmp_path / "harness-records" / f"{base_id}.json").read_text(encoding="utf-8")
    )

    # Assert
    assert exit_code == 1, f"Expected exit 1, got {exit_code}.\nstdout:\n{out}"
    assert parent["status"] == "failed", f"Expected failed parent, got {parent!r}"
    assert auto_child["status"] == "failed", f"Expected failed expectimax child, got {auto_child!r}"
    assert base_child["status"] == "passed", f"Expected passed baseline child, got {base_child!r}"
    assert parent["children"] == [auto_id, base_id], f"Expected 2 children, got {parent!r}"


def test_parent_run_id_is_deterministic_order_sensitive_and_matches_pattern() -> None:
    """parent_run_id returns a deterministic, order-sensitive run_<16 hex> identifier."""
    # Arrange
    run_a = "run_aaaaaaaaaaaaaaaa"
    run_b = "run_bbbbbbbbbbbbbbbb"

    # Act
    first = parent_run_id(run_a, run_b)
    second = parent_run_id(run_a, run_b)
    swapped = parent_run_id(run_b, run_a)

    # Assert
    assert first == second, f"Expected deterministic ID, got {first!r} vs {second!r}"
    assert RUN_ID_PATTERN.match(first), f"Expected run_<16 hex>, got {first!r}"
    assert swapped != first, f"Expected order-sensitive ID, got {swapped!r} == {first!r}"


def test_compare_scores_classifies_wins_losses_and_ties() -> None:
    """compare_scores returns auto_wins, baseline_wins, or tie."""
    # Arrange & Act & Assert
    assert compare_scores(2, 1) == "auto_wins"
    assert compare_scores(1, 2) == "baseline_wins"
    assert compare_scores(1, 1) == "tie"


def test_build_parent_record_fails_when_force_failure_set_even_if_children_passed() -> None:
    """build_parent_record marks the parent failed when force_failure=True even if both children passed."""
    # Arrange
    child_a = _make_child_record("run_aaaaaaaaaaaaaaaa")
    child_b = _make_child_record("run_bbbbbbbbbbbbbbbb")
    pid = parent_run_id(child_a.run_id, child_b.run_id)

    # Act
    record = build_parent_record(
        [child_a, child_b],
        script="clip_12_head_to_head",
        clip="12",
        platform="windows",
        parent_run_id=pid,
        package_path=f"runs/{pid}",
        started_utc="2026-12-20T00:00:00Z",
        finished_utc="2026-12-20T00:00:10Z",
        taketurn_version="0.1.0",
        force_failure=True,
        auto_score=500,
        base_score=100,
    )

    # Assert
    assert record.status == "failed", f"Expected failed parent, got {record!r}"
    assert record.exit_code == 1, f"Expected exit_code 1, got {record!r}"
    assert record.children == (child_a.run_id, child_b.run_id)


def test_build_parent_record_fails_when_auto_score_not_greater_than_base_score() -> None:
    """build_parent_record marks the parent failed when auto_score <= base_score."""
    # Arrange
    child_a = _make_child_record("run_aaaaaaaaaaaaaaaa")
    child_b = _make_child_record("run_bbbbbbbbbbbbbbbb")
    pid = parent_run_id(child_a.run_id, child_b.run_id)

    # Act
    record = build_parent_record(
        [child_a, child_b],
        script="clip_12_head_to_head",
        clip="12",
        platform="windows",
        parent_run_id=pid,
        package_path=f"runs/{pid}",
        started_utc="2026-12-20T00:00:00Z",
        finished_utc="2026-12-20T00:00:10Z",
        taketurn_version="0.1.0",
        force_failure=False,
        auto_score=100,
        base_score=100,
    )

    # Assert
    assert record.status == "failed", f"Expected failed parent, got {record!r}"
    assert record.exit_code == 1, f"Expected exit_code 1, got {record!r}"
    assert record.failure is not None and "not greater than" in record.failure["message"]


def test_prewritten_parent_record_keeps_children_after_same_status_rewrite(tmp_path: Path) -> None:
    """A same-status rewrite with children=None preserves the pre-written children field."""
    # Arrange
    child_a = _make_child_record("run_aaaaaaaaaaaaaaaa")
    child_b = _make_child_record("run_bbbbbbbbbbbbbbbb")
    pid = parent_run_id(child_a.run_id, child_b.run_id)
    parent = build_parent_record(
        [child_a, child_b],
        script="clip_12_head_to_head",
        clip="12",
        platform="windows",
        parent_run_id=pid,
        package_path=str(tmp_path / "runs" / pid),
        started_utc="2026-12-20T00:00:00Z",
        finished_utc="2026-12-20T00:00:10Z",
        taketurn_version="0.1.0",
        force_failure=False,
        auto_score=500,
        base_score=100,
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


def test_seed_omitted_defaults_to_7_and_both_stages_receive_it(tmp_path: Path) -> None:
    """Omitting --seed passes default seed 7 to both expectimax and baseline stages."""
    # Arrange
    auto = _make_stage_outcome(tmp_path, "expectimax", "run_7777777777777777", score=500)
    base = _make_stage_outcome(tmp_path, "baseline", "run_8888888888888888", score=100)
    recorded: list[tuple[str, int]] = []

    # Act
    exit_code, out = _run_main(
        tmp_path,
        {"expectimax": auto, "baseline": base},
        extra_args=[],
        on_game_runner=lambda stage, seed, _ff, _mm: recorded.append((stage, seed)),
    )

    # Assert
    assert exit_code == 0, f"Expected exit 0, got {exit_code}.\nstdout:\n{out}"
    assert recorded == [
        ("expectimax", 7),
        ("baseline", 7),
    ], f"Unexpected stage/seed calls: {recorded!r}"


def test_setup_failure_exits_2_without_traceback(tmp_path: Path) -> None:
    """A HarnessError from pre-scaffold setup exits 2 and writes a diagnostic to stderr."""
    # Arrange
    captured: list[int] = []
    err_buf = io.StringIO()

    def _failing_ensure_env(_config: HarnessConfig) -> None:
        raise HarnessError("game interpreter missing", reason="missing_game_env")

    # Act
    with contextlib.redirect_stderr(err_buf):
        main(
            ["--platform", "windows"],
            ensure_env_fn=_failing_ensure_env,
            exit_fn=captured.append,
            storage_root=tmp_path,
        )

    # Assert
    assert captured == [2], f"Expected exit 2 on setup failure, got {captured!r}"
    assert (
        "game interpreter missing" in err_buf.getvalue()
    ), f"Expected diagnostic in stderr, got {err_buf.getvalue()!r}"
