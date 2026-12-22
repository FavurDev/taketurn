"""Headless unit tests for scripts.clip_11_autoplayer (Phase 6 Sprint 3 Task 6, SOW:P6.21)."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
from typing import Any

from autoplayer.player import GameOutcome, HaltDiagnostic
from autoplayer.replay import ReplayRecord
from harness import HarnessConfig, HarnessError
from scripts.clip_11_autoplayer import _format_game_line, evaluate_outcome, main


class _FakePlayer:
    """Minimal fake player returning a pre-built GameOutcome."""

    def __init__(self, outcome: GameOutcome) -> None:
        self._outcome = outcome

    def play(self) -> GameOutcome:
        """Return the configured outcome."""
        return self._outcome


def _make_package_dir(tmp_path: Path, run_id: str) -> Path:
    """Create a retained run package directory with one frame file."""
    frames_dir = tmp_path / "runs" / run_id / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    (frames_dir / "frame-00001.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    return tmp_path / "runs" / run_id


def _make_replay(tmp_path: Path, *, create_file: bool = True) -> ReplayRecord:
    """Create a ReplayRecord pointing under tmp_path, optionally writing the WebP file."""
    webp_path = tmp_path / "replay.webp"
    poster_path = tmp_path / "poster.png"
    if create_file:
        webp_path.write_bytes(b"RIFF\x00\x00\x00\x00WEBP")
        poster_path.write_bytes(b"\x89PNG\r\n\x1a\n")
    return ReplayRecord(
        webp=str(webp_path),
        poster=str(poster_path),
        bytes=12 if create_file else 0,
        frames=3,
    )


def _make_outcome(
    *,
    status: str = "completed",
    exit_code: int = 0,
    moves: int = 825,
    final_score: int = 13704,
    max_tile: int = 1024,
    run_ids: tuple[str, ...] = ("run_aaaaaaaaaaaaaaaa",),
    halt: HaltDiagnostic | None = None,
    stop_reason: str | None = "game_over",
    terminal_label: str = "terminal",
    terminal_path: str | None = None,
    terminal_run_id: str | None = "run_aaaaaaaaaaaaaaaa",
    game_json: str = "game.json",
) -> GameOutcome:
    """Build a GameOutcome with sensible defaults for headless clip 11 tests."""
    return GameOutcome(
        status=status,
        exit_code=exit_code,
        moves=moves,
        final_score=final_score,
        max_tile=max_tile,
        run_ids=run_ids,
        halt=halt,
        stop_reason=stop_reason,
        terminal_label=terminal_label,
        terminal_path=terminal_path,
        terminal_run_id=terminal_run_id,
        game_json=game_json,
    )


def _run_main(
    tmp_path: Path,
    player: _FakePlayer,
    replay: ReplayRecord | None,
    *,
    extra_args: list[str] | None = None,
    force_failure: bool = False,
    on_player_factory: Any = None,
) -> tuple[int, str]:
    """Invoke clip_11_autoplayer.main with injected fakes and return (exit_code, stdout)."""
    argv = ["--platform", "windows"]
    if extra_args:
        argv.extend(extra_args)
    if force_failure:
        argv.append("--force-failure")

    captured: list[int] = []

    def _capture_exit(code: int) -> None:
        captured.append(code)

    def _player_factory(seed: int, settle_ms: int, force_value: str | None) -> _FakePlayer:
        if on_player_factory is not None:
            on_player_factory(seed, settle_ms, force_value)
        return player

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        main(
            argv,
            player_factory=_player_factory,
            replay_fn=lambda _game_json, _turn: replay,
            exit_fn=_capture_exit,
            stdout=buf,
            storage_root=tmp_path,
        )

    assert len(captured) == 1, f"Expected exit_fn called once, got {captured!r}"
    return captured[0], buf.getvalue()


def test_completed_game_with_game_over_and_replay_exits_0_and_prints_game_export_runlines(
    tmp_path: Path,
) -> None:
    """Completed game with game_over and replay exits 0, prints GAME=/EXPORT=/RunLines, writes passed record."""
    # Arrange
    run_id = "run_aaaaaaaaaaaaaaaa"
    _make_package_dir(tmp_path, run_id)
    game_json = str(tmp_path / "game.json")
    outcome = _make_outcome(
        status="completed",
        exit_code=0,
        stop_reason="game_over",
        run_ids=(run_id,),
        terminal_run_id=run_id,
        game_json=game_json,
        final_score=13704,
        max_tile=1024,
        moves=825,
    )
    replay = _make_replay(tmp_path, create_file=True)
    player = _FakePlayer(outcome)

    # Act
    exit_code, out = _run_main(tmp_path, player, replay, extra_args=["--seed", "7"])
    record_path = tmp_path / "harness-records" / f"{run_id}.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))

    # Assert
    assert exit_code == 0, f"Expected exit 0, got {exit_code}.\nstdout:\n{out}"
    assert (
        f"GAME={game_json} STATUS=completed SCORE=13704 MAX_TILE=1024 MOVES=825" in out
    ), f"Expected formatted GAME= line in stdout:\n{out}"
    assert f"EXPORT={replay.webp}" in out, f"Expected EXPORT= line in stdout:\n{out}"
    assert f"RUN_ID={run_id}" in out, f"Expected RUN_ID={run_id} in stdout:\n{out}"
    assert "RUN_STATUS=passed" in out, f"Expected RUN_STATUS=passed in stdout:\n{out}"
    assert record["status"] == "passed", f"Expected passed record, got {record!r}"
    assert record["exit_code"] == 0, f"Expected exit_code 0 in record, got {record!r}"
    assert record["failure"] is None, f"Expected failure None in record, got {record!r}"
    assert record["clip"] == "11", f"Expected clip '11', got {record.get('clip')!r}"


def test_halted_game_exits_1_and_writes_failed_runrecord_with_failure_reason(
    tmp_path: Path,
) -> None:
    """Halted game (key_dropped) exits 1, writes failed RunRecord with failure reason, and prints failed RunLines."""
    # Arrange
    run_id = "run_bbbbbbbbbbbbbbbb"
    _make_package_dir(tmp_path, run_id)
    halt = HaltDiagnostic(
        reason="key_dropped",
        exit_code=1,
        message="move_count stayed 0 after key left",
        move_index=1,
        gate=None,
        direction="left",
        expected=None,
        actual=None,
    )
    outcome = _make_outcome(
        status="halted",
        exit_code=1,
        moves=0,
        final_score=0,
        max_tile=2,
        run_ids=(run_id,),
        halt=halt,
        stop_reason=None,
        terminal_run_id=run_id,
        game_json=str(tmp_path / "game.json"),
    )
    replay = _make_replay(tmp_path, create_file=True)
    player = _FakePlayer(outcome)

    # Act
    exit_code, out = _run_main(tmp_path, player, replay, force_failure=True)
    record_path = tmp_path / "harness-records" / f"{run_id}.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    tail = [line.strip() for line in out.splitlines() if line.strip()][-3:]

    # Assert
    assert exit_code == 1, f"Expected exit 1, got {exit_code}.\nstdout:\n{out}"
    assert record["status"] == "failed", f"Expected failed record, got {record!r}"
    assert record["exit_code"] == 1, f"Expected exit_code 1 in record, got {record!r}"
    assert record["failure"] is not None, f"Expected failure payload in record, got {record!r}"
    assert (
        record["failure"]["error_type"] == "AssertionFailure"
    ), f"Expected AssertionFailure, got {record['failure']!r}"
    assert (
        "key_dropped" in record["failure"]["message"]
    ), f"Expected 'key_dropped' in failure message, got {record['failure']!r}"
    assert len(tail) == 3, f"Expected 3 trailing RunLines, got {tail!r}"
    assert tail[0] == f"RUN_ID={run_id}", f"Unexpected RUN_ID line: {tail!r}"
    assert tail[1].startswith("RUN_PACKAGE="), f"Unexpected RUN_PACKAGE line: {tail!r}"
    assert tail[2] == "RUN_STATUS=failed", f"Unexpected RUN_STATUS line: {tail!r}"


def test_completed_game_with_missing_replay_webp_exits_1(tmp_path: Path) -> None:
    """Completed game whose replay WebP file does not exist exits 1 with a failed RunRecord."""
    # Arrange
    run_id = "run_cccccccccccccccc"
    _make_package_dir(tmp_path, run_id)
    outcome = _make_outcome(
        status="completed",
        exit_code=0,
        stop_reason="game_over",
        run_ids=(run_id,),
        terminal_run_id=run_id,
        game_json=str(tmp_path / "game.json"),
    )
    replay = _make_replay(tmp_path, create_file=False)
    player = _FakePlayer(outcome)

    # Act
    exit_code, out = _run_main(tmp_path, player, replay)
    record_path = tmp_path / "harness-records" / f"{run_id}.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))

    # Assert
    assert exit_code == 1, f"Expected exit 1, got {exit_code}.\nstdout:\n{out}"
    assert record["status"] == "failed", f"Expected failed record, got {record!r}"
    assert (
        "replay webp missing" in record["failure"]["message"]
    ), f"Expected 'replay webp missing' in failure message, got {record['failure']!r}"


def test_completed_game_with_stop_reason_max_moves_exits_0_only_when_max_moves_supplied(
    tmp_path: Path,
) -> None:
    """stop_reason='max_moves' exits 0 with STOP_REASON=max_moves only when --max-moves was supplied."""
    # Arrange
    run_id_bounded = "run_dddddddddddddddd"
    run_id_unbounded = "run_eeeeeeeeeeeeeeee"
    _make_package_dir(tmp_path, run_id_bounded)
    _make_package_dir(tmp_path, run_id_unbounded)
    replay = _make_replay(tmp_path, create_file=True)

    outcome_bounded = _make_outcome(
        status="completed",
        exit_code=0,
        stop_reason="max_moves",
        run_ids=(run_id_bounded,),
        terminal_run_id=run_id_bounded,
        game_json=str(tmp_path / "game_bounded.json"),
    )
    outcome_unbounded = _make_outcome(
        status="completed",
        exit_code=0,
        stop_reason="max_moves",
        run_ids=(run_id_unbounded,),
        terminal_run_id=run_id_unbounded,
        game_json=str(tmp_path / "game_unbounded.json"),
    )

    # Act
    exit_bounded, out_bounded = _run_main(
        tmp_path,
        _FakePlayer(outcome_bounded),
        replay,
        extra_args=["--max-moves", "5"],
    )
    exit_unbounded, out_unbounded = _run_main(
        tmp_path,
        _FakePlayer(outcome_unbounded),
        replay,
        extra_args=[],
    )

    # Assert
    assert (
        exit_bounded == 0
    ), f"Expected exit 0 with --max-moves, got {exit_bounded}.\n{out_bounded}"
    assert (
        "STOP_REASON=max_moves" in out_bounded
    ), f"Expected STOP_REASON=max_moves in stdout:\n{out_bounded}"
    assert (
        exit_unbounded == 1
    ), f"Expected exit 1 without --max-moves, got {exit_unbounded}.\n{out_unbounded}"


def test_evaluate_outcome_reports_every_problem_for_halted_outcome_without_replay() -> None:
    """evaluate_outcome reports problems for status, exit_code, stop_reason, halt, and missing replay."""
    # Arrange
    halt = HaltDiagnostic(
        reason="key_dropped",
        exit_code=1,
        message="key dropped",
        move_index=1,
        gate="post_move",
        direction="left",
        expected=None,
        actual=None,
    )
    outcome = _make_outcome(
        status="halted",
        exit_code=1,
        stop_reason=None,
        run_ids=(),
        terminal_run_id=None,
        halt=halt,
    )

    # Act
    problems = evaluate_outcome(outcome, None, max_moves=None)
    joined = "\n".join(problems)

    # Assert
    assert len(problems) >= 5, f"Expected >=5 problems, got {problems!r}"
    assert "status=" in joined, f"Expected status problem in {problems!r}"
    assert "exit_code=" in joined, f"Expected exit_code problem in {problems!r}"
    assert "stop_reason=" in joined, f"Expected stop_reason problem in {problems!r}"
    assert "key_dropped" in joined, f"Expected halt problem in {problems!r}"
    assert "replay" in joined.lower(), f"Expected replay problem in {problems!r}"


def test_game_with_no_run_ids_exits_1(tmp_path: Path) -> None:
    """Completed game with empty run_ids exits 1 and reports RUN_STATUS=failed."""
    # Arrange
    outcome = _make_outcome(
        status="completed",
        exit_code=0,
        stop_reason="game_over",
        run_ids=(),
        terminal_run_id=None,
        game_json=str(tmp_path / "game.json"),
    )
    replay = _make_replay(tmp_path, create_file=True)
    player = _FakePlayer(outcome)

    # Act
    exit_code, out = _run_main(tmp_path, player, replay)

    # Assert
    assert exit_code == 1, f"Expected exit 1, got {exit_code}.\nstdout:\n{out}"
    assert "RUN_STATUS=failed" in out, f"Expected RUN_STATUS=failed in stdout:\n{out}"


def test_seed_omitted_defaults_to_7(tmp_path: Path) -> None:
    """Omitting --seed passes default seed 7 to the player factory."""
    # Arrange
    run_id = "run_ffffffffffffffff"
    _make_package_dir(tmp_path, run_id)
    outcome = _make_outcome(
        status="completed",
        exit_code=0,
        stop_reason="game_over",
        run_ids=(run_id,),
        terminal_run_id=run_id,
        game_json=str(tmp_path / "game.json"),
    )
    replay = _make_replay(tmp_path, create_file=True)
    seen_seeds: list[int] = []

    # Act
    exit_code, out = _run_main(
        tmp_path,
        _FakePlayer(outcome),
        replay,
        extra_args=[],
        on_player_factory=lambda seed, _settle, _ff: seen_seeds.append(seed),
    )

    # Assert
    assert exit_code == 0, f"Expected exit 0, got {exit_code}.\nstdout:\n{out}"
    assert seen_seeds == [7], f"Expected default seed 7, got {seen_seeds!r}"


def test_format_game_line_renders_game_status_score_max_tile_and_moves() -> None:
    """_format_game_line formats GAME=, STATUS=, SCORE=, MAX_TILE=, and MOVES=."""
    # Arrange
    outcome = _make_outcome(
        status="completed",
        final_score=2048,
        max_tile=256,
        moves=150,
    )

    # Act
    line = _format_game_line("games/seed-7/game.json", outcome)

    # Assert
    assert line == "GAME=games/seed-7/game.json STATUS=completed SCORE=2048 MAX_TILE=256 MOVES=150"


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
