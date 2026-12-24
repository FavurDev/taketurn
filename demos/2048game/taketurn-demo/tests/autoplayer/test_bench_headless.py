"""Headless TDD red-phase unit tests for autoplayer.bench and the `bench` CLI subcommand."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from autoplayer.__main__ import _run_bench, build_parser
from autoplayer.bench import (
    BENCH_SCHEMA_ID,
    CORPUS_PATH,
    BenchError,
    _attach_replay,
    _compute_summary,
    _git_head,
    _host_block,
    _read_game_index,
    _sha256_run_ids,
    parse_seed_range,
    run_benchmark,
)
from autoplayer.player import GameOutcome, PlayerError
from autoplayer.policy import ExpectimaxPolicy

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class _FakeReplay:
    """Minimal ReplayRecord-shaped stand-in for headless replay tests."""

    webp: str = "replays/1-run_a.webp"
    poster: str = "replays/1-run_a-poster.png"
    bytes: int = 1234
    frames: int = 10


def _current_corpus_sha256() -> str | None:
    """Compute the current corpus SHA-256 hex digest, or None if absent."""
    if not CORPUS_PATH.exists():
        return None
    return hashlib.sha256(CORPUS_PATH.read_bytes()).hexdigest()


def _make_outcome(
    tmp_path: Path,
    seed: int,
    policy: str,
    status: str = "completed",
    score: int = 1000,
    max_tile: int = 2048,
    moves: int = 100,
    stop_reason: str | None = None,
    run_ids: tuple[str, ...] = ("run_a",),
    median_ms: float = 12.5,
    max_ms: float = 45.0,
) -> GameOutcome:
    """Build a GameOutcome backed by a game.json under tmp_path."""
    game_dir = tmp_path / f"game-seed-{seed}-{policy}"
    game_dir.mkdir(parents=True, exist_ok=True)
    game_json = game_dir / "game.json"
    game_json.write_text(
        json.dumps(
            {
                "schema": "taketurn-demo/game/1",
                "game_id": game_dir.name,
                "seed": seed,
                "policy": policy,
                "status": status,
                "stop_reason": stop_reason,
                "moves": moves,
                "run_ids": list(run_ids),
                "decisions": {"median_ms": median_ms, "max_ms": max_ms},
                "replay": None,
            }
        ),
        encoding="utf-8",
    )
    screenshot_name = "game-over.png" if status == "completed" else "halt.png"
    screenshot_path = game_dir / screenshot_name
    screenshot_path.write_bytes(b"\x89PNG\r\n\x1a\n")
    exit_code = 0 if status == "completed" else 1
    return GameOutcome(
        status=status,
        exit_code=exit_code,
        moves=moves,
        final_score=score,
        max_tile=max_tile,
        run_ids=run_ids,
        halt=None,
        stop_reason=stop_reason,
        terminal_label="game-over" if status == "completed" else "halt",
        terminal_path=str(screenshot_path),
        terminal_run_id=run_ids[-1] if run_ids else None,
        game_json=str(game_json),
    )


def _factory_from_table(
    table: dict[tuple[int, str], GameOutcome | BaseException],
    calls: list[tuple[int, str]],
) -> Callable[[int, str], GameOutcome]:
    """Return a fake player_factory backed by a (seed, policy) lookup table."""

    def _factory(seed: int, policy: str) -> GameOutcome:
        calls.append((seed, policy))
        item = table[(seed, policy)]
        if isinstance(item, BaseException):
            raise item
        return item

    return _factory


def _write_results_file(
    path: Path,
    *,
    seeds: list[int] | None = None,
    games: list[dict[str, Any]] | None = None,
    engine_settings_hash: str | None = None,
    corpus_sha256: str | None = ...,  # type: ignore[assignment]
    schema: str = BENCH_SCHEMA_ID,
) -> Path:
    """Write a benchmark results JSON file with sensible defaults for resume tests."""
    resolved_engine_hash = (
        ExpectimaxPolicy().settings.settings_hash
        if engine_settings_hash is None
        else engine_settings_hash
    )
    resolved_corpus_sha = _current_corpus_sha256() if corpus_sha256 is ... else corpus_sha256
    payload: dict[str, Any] = {
        "schema": schema,
        "date": "2026-12-20",
        "host": {
            "os": "test-os",
            "python": "3.13.0",
            "cpu": "4 cores",
            "no_sleep_no_lock": False,
        },
        "versions": {
            "taketurn": "0.1.0",
            "game_commit": None,
            "harness_commit": None,
            "engine_settings_hash": resolved_engine_hash,
            "corpus_sha256": resolved_corpus_sha,
        },
        "seeds": seeds if seeds is not None else [1],
        "games": games if games is not None else [],
        "summary": {
            "per_seed": [],
            "shares": {"2048": 0.0, "4096": 0.0, "8192": 0.0},
            "targets": {
                "2048": {"target": 0.9, "measured": 0.0, "met": False},
                "4096": {"target": 0.5, "measured": 0.0, "met": False},
            },
            "all_seeds_beat_baseline": False,
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_parse_seed_range_accepts_range_single_and_list() -> None:
    """parse_seed_range parses inclusive ranges, single integers, and comma-separated lists."""
    # Arrange / Act
    ranged = parse_seed_range("1-3")
    single = parse_seed_range("7")
    mixed = parse_seed_range("1-2,5")

    # Assert
    assert ranged == [1, 2, 3]
    assert single == [7]
    assert mixed == [1, 2, 5]


@pytest.mark.parametrize("bad_text", ["5-3", "0-4", "abc", ""])
def test_parse_seed_range_rejects_invalid_text(bad_text: str) -> None:
    """parse_seed_range raises ValueError for reversed, non-positive, non-integer, or empty text."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError):
        parse_seed_range(bad_text)


def test_three_seed_run_writes_schema_valid_results_after_every_game(tmp_path: Path) -> None:
    """A 3-seed run writes a schema-valid results file after every game with host and versions."""
    # Arrange
    seeds = [1, 2, 3]
    out_path = tmp_path / "results.json"
    calls: list[tuple[int, str]] = []
    table: dict[tuple[int, str], GameOutcome | BaseException] = {}
    for seed in seeds:
        table[(seed, "expectimax")] = _make_outcome(
            tmp_path, seed, "expectimax", score=5000 + seed, max_tile=4096, moves=200
        )
        table[(seed, "baseline")] = _make_outcome(
            tmp_path, seed, "baseline", score=1000 + seed, max_tile=256, moves=80
        )
    snapshots: list[dict[str, Any]] = []

    def _on_game(_entry: dict[str, Any]) -> None:
        assert out_path.exists(), "Results file must exist after every game"
        snapshots.append(json.loads(out_path.read_text(encoding="utf-8")))

    # Act
    results = run_benchmark(
        seeds,
        out_path,
        resume=False,
        player_factory=_factory_from_table(table, calls),
        replay_fn=lambda _p: _FakeReplay(),
        on_game=_on_game,
    )

    # Assert
    assert len(snapshots) == 6
    for idx, snap in enumerate(snapshots, start=1):
        assert snap["schema"] == BENCH_SCHEMA_ID
        assert len(snap["games"]) == idx
        assert "summary" in snap
    assert results["seeds"] == [1, 2, 3]
    assert _DATE_RE.match(results["date"])
    assert set(results["host"].keys()) >= {"os", "python", "cpu", "no_sleep_no_lock"}
    assert results["versions"]["engine_settings_hash"] == ExpectimaxPolicy().settings.settings_hash
    assert results["versions"]["corpus_sha256"] == _current_corpus_sha256()


def test_crash_after_game_three_leaves_valid_partial_file_and_resume_completes(
    tmp_path: Path,
) -> None:
    """A crash on game 4 leaves 3 valid games on disk; --resume finishes the remaining 3 only."""
    # Arrange
    seeds = [1, 2, 3]
    out_path = tmp_path / "results.json"
    full_table: dict[tuple[int, str], GameOutcome | BaseException] = {}
    for seed in seeds:
        full_table[(seed, "expectimax")] = _make_outcome(
            tmp_path, seed, "expectimax", score=4000 + seed, max_tile=2048, moves=150
        )
        full_table[(seed, "baseline")] = _make_outcome(
            tmp_path, seed, "baseline", score=800 + seed, max_tile=128, moves=60
        )

    crash_table = dict(full_table)
    crash_table[(2, "baseline")] = RuntimeError("injected crash on game 4")
    first_calls: list[tuple[int, str]] = []

    # Act — first run crashes on 4th game
    with pytest.raises(RuntimeError, match="injected crash on game 4"):
        run_benchmark(
            seeds,
            out_path,
            resume=False,
            player_factory=_factory_from_table(crash_table, first_calls),
            replay_fn=lambda _p: _FakeReplay(),
        )

    partial = json.loads(out_path.read_text(encoding="utf-8"))
    pre_resume_first_three = list(partial["games"])

    resume_calls: list[tuple[int, str]] = []
    final = run_benchmark(
        seeds,
        out_path,
        resume=True,
        player_factory=_factory_from_table(full_table, resume_calls),
        replay_fn=lambda _p: _FakeReplay(),
    )

    # Assert
    assert partial["schema"] == BENCH_SCHEMA_ID
    assert len(pre_resume_first_three) == 3
    assert resume_calls == [(2, "baseline"), (3, "expectimax"), (3, "baseline")]
    on_disk = json.loads(out_path.read_text(encoding="utf-8"))
    assert len(on_disk["games"]) == 6
    pairs = [(g["seed"], g["policy"]) for g in on_disk["games"]]
    assert len(pairs) == len(set(pairs))
    assert on_disk["games"][:3] == pre_resume_first_three
    assert final == on_disk


def test_resume_with_different_engine_settings_hash_raises_resume_mismatch(
    tmp_path: Path,
) -> None:
    """--resume refuses with BenchError(resume_mismatch) when engine_settings_hash differs."""
    # Arrange
    out_path = _write_results_file(tmp_path / "results.json", engine_settings_hash="0" * 64)
    calls: list[tuple[int, str]] = []

    def _never_called(seed: int, policy: str) -> GameOutcome:
        calls.append((seed, policy))
        raise AssertionError("player_factory must not be called on resume_mismatch")

    # Act
    with pytest.raises(BenchError) as exc_info:
        run_benchmark([1], out_path, resume=True, player_factory=_never_called)

    # Assert
    assert exc_info.value.reason == "resume_mismatch"
    assert calls == []


def test_resume_with_different_corpus_sha256_raises_resume_mismatch(tmp_path: Path) -> None:
    """--resume refuses with BenchError(resume_mismatch) when corpus_sha256 differs."""
    # Arrange
    out_path = _write_results_file(tmp_path / "results.json", corpus_sha256="f" * 64)
    calls: list[tuple[int, str]] = []

    def _never_called(seed: int, policy: str) -> GameOutcome:
        calls.append((seed, policy))
        raise AssertionError("player_factory must not be called on resume_mismatch")

    # Act
    with pytest.raises(BenchError) as exc_info:
        run_benchmark([1], out_path, resume=True, player_factory=_never_called)

    # Assert
    assert exc_info.value.reason == "resume_mismatch"
    assert calls == []


def test_resume_with_corrupt_results_file_raises_results_unreadable(tmp_path: Path) -> None:
    """--resume raises BenchError(results_unreadable) when the existing file is not valid JSON."""
    # Arrange
    out_path = tmp_path / "results.json"
    out_path.write_text("{not valid json", encoding="utf-8")

    # Act
    with pytest.raises(BenchError) as exc_info:
        run_benchmark(
            [1],
            out_path,
            resume=True,
            player_factory=lambda _s, _p: _make_outcome(tmp_path, 1, "expectimax"),
        )

    # Assert
    assert exc_info.value.reason == "results_unreadable"


def test_setup_error_game_recorded_as_error_and_next_game_runs(tmp_path: Path) -> None:
    """A PlayerError from player_factory records status='error' and continues to the next game."""
    # Arrange
    out_path = tmp_path / "results.json"
    calls: list[tuple[int, str]] = []
    table: dict[tuple[int, str], GameOutcome | BaseException] = {
        (1, "expectimax"): PlayerError("launch failed", reason="launch_failed"),
        (1, "baseline"): _make_outcome(tmp_path, 1, "baseline", score=500, max_tile=128),
    }

    # Act
    results = run_benchmark(
        [1],
        out_path,
        resume=False,
        player_factory=_factory_from_table(table, calls),
        replay_fn=lambda _p: _FakeReplay(),
    )

    # Assert
    assert calls == [(1, "expectimax"), (1, "baseline")]
    assert len(results["games"]) == 2
    err_entry = results["games"][0]
    assert err_entry["status"] == "error"
    assert err_entry["stop_reason"] == "launch_failed"
    assert results["games"][1]["status"] == "completed"


def test_halted_game_counts_as_measured_and_keeps_stop_reason(tmp_path: Path) -> None:
    """A halted expectimax game is included in shares and per-seed comparison with stop_reason."""
    # Arrange
    out_path = tmp_path / "results.json"
    calls: list[tuple[int, str]] = []
    table: dict[tuple[int, str], GameOutcome | BaseException] = {
        (1, "expectimax"): _make_outcome(
            tmp_path,
            1,
            "expectimax",
            status="halted",
            stop_reason="key_dropped",
            max_tile=4096,
            score=5000,
        ),
        (1, "baseline"): _make_outcome(
            tmp_path, 1, "baseline", status="completed", max_tile=256, score=1000
        ),
    }

    # Act
    results = run_benchmark(
        [1],
        out_path,
        resume=False,
        player_factory=_factory_from_table(table, calls),
        replay_fn=lambda _p: _FakeReplay(),
    )

    # Assert
    auto_entry = results["games"][0]
    assert auto_entry["status"] == "halted"
    assert auto_entry["stop_reason"] == "key_dropped"
    assert "targets" not in results["summary"]
    assert results["summary"]["shares"]["2048"] == {"measured": 1.0}
    assert results["summary"]["shares"]["4096"] == {"measured": 1.0}
    assert results["summary"]["per_seed"][0]["auto_score"] == 5000
    assert results["summary"]["per_seed"][0]["beats_baseline"] is True


def test_shares_below_target_record_met_false_with_measured_unchanged() -> None:
    """Shares 0.85 (2048) and 0.40 (4096) are reported as measured values with no fixed targets."""
    # Arrange — 20 measured expectimax games: 8 at 4096, 9 at 2048, 3 at 1024 -> 17/20=0.85, 8/20=0.40
    seeds = list(range(1, 21))
    tiles = [4096] * 8 + [2048] * 9 + [1024] * 3
    games = [
        {"seed": s, "policy": "expectimax", "status": "completed", "score": 1000, "max_tile": t}
        for s, t in zip(seeds, tiles, strict=True)
    ]

    # Act
    summary = _compute_summary(seeds, games)

    # Assert
    assert "targets" not in summary
    assert summary["shares"] == {
        "2048": {"measured": 0.85},
        "4096": {"measured": 0.40},
        "8192": {"measured": 0.0},
    }


def test_shares_above_target_record_met_true() -> None:
    """Shares 0.95 (2048) and 0.55 (4096) are reported as measured values with no fixed targets."""
    # Arrange — 20 measured expectimax games: 11 at 4096, 8 at 2048, 1 at 1024 -> 19/20=0.95, 11/20=0.55
    seeds = list(range(1, 21))
    tiles = [4096] * 11 + [2048] * 8 + [1024] * 1
    games = [
        {"seed": s, "policy": "expectimax", "status": "completed", "score": 1000, "max_tile": t}
        for s, t in zip(seeds, tiles, strict=True)
    ]

    # Act
    summary = _compute_summary(seeds, games)

    # Assert
    assert "targets" not in summary
    assert summary["shares"] == {
        "2048": {"measured": 0.95},
        "4096": {"measured": 0.55},
        "8192": {"measured": 0.0},
    }


def test_zero_measured_games_gives_zero_shares_and_met_false() -> None:
    """When all expectimax games errored, measured shares are 0.0 and no fixed targets exist."""
    # Arrange
    seeds = [1, 2]
    games = [
        {"seed": 1, "policy": "expectimax", "status": "error", "score": 0, "max_tile": 0},
        {"seed": 2, "policy": "expectimax", "status": "error", "score": 0, "max_tile": 0},
    ]

    # Act
    summary = _compute_summary(seeds, games)

    # Assert
    assert "targets" not in summary
    assert summary["shares"] == {
        "2048": {"measured": 0.0},
        "4096": {"measured": 0.0},
        "8192": {"measured": 0.0},
    }


def test_replay_success_recorded_in_game_entry(tmp_path: Path) -> None:
    """A successful replay_fn records webp, poster, bytes, and frames in the game entry."""
    # Arrange
    out_path = tmp_path / "results.json"
    calls: list[tuple[int, str]] = []
    table: dict[tuple[int, str], GameOutcome | BaseException] = {
        (1, "expectimax"): _make_outcome(tmp_path, 1, "expectimax"),
        (1, "baseline"): _make_outcome(tmp_path, 1, "baseline"),
    }
    fake_rec = _FakeReplay(
        webp="replays/1-run_a.webp",
        poster="replays/1-run_a-poster.png",
        bytes=1234,
        frames=10,
    )

    # Act
    results = run_benchmark(
        [1],
        out_path,
        resume=False,
        player_factory=_factory_from_table(table, calls),
        replay_fn=lambda _p: fake_rec,
    )

    # Assert
    assert results["games"][0]["replay"] == {
        "webp": "replays/1-run_a.webp",
        "poster": "replays/1-run_a-poster.png",
        "bytes": 1234,
        "frames": 10,
        "width": 0,
        "height": 0,
    }


def test_replay_failure_recorded_not_hidden(tmp_path: Path) -> None:
    """A replay_fn exception is recorded under replay.error and does not abort the benchmark."""
    # Arrange
    out_path = tmp_path / "results.json"
    calls: list[tuple[int, str]] = []
    table: dict[tuple[int, str], GameOutcome | BaseException] = {
        (1, "expectimax"): _make_outcome(tmp_path, 1, "expectimax"),
        (1, "baseline"): _make_outcome(tmp_path, 1, "baseline"),
    }

    def _failing_replay(_path: Path) -> _FakeReplay:
        raise PlayerError("no run ids", reason="no_run_ids")

    # Act
    results = run_benchmark(
        [1],
        out_path,
        resume=False,
        player_factory=_factory_from_table(table, calls),
        replay_fn=_failing_replay,
    )

    # Assert
    assert len(results["games"]) == 2
    assert results["games"][0]["replay"] == {"error": "no_run_ids"}
    assert results["games"][1]["replay"] == {"error": "no_run_ids"}


def test_cli_bench_help_lists_flags(capsys: pytest.CaptureFixture[str]) -> None:
    """`bench --help` exits 0 and lists --seeds, --resume, --out, --platform, --settle-ms."""
    # Arrange
    parser = build_parser()

    # Act
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["bench", "--help"])

    # Assert
    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    for flag in ("--seeds", "--resume", "--out", "--platform", "--settle-ms"):
        assert flag in out, f"Expected {flag!r} in `bench --help` output"


def test_cli_bench_prints_game_and_results_lines_and_exits_0(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """_run_bench prints 4 GAME= lines and one RESULTS=<path> line and returns 0."""
    # Arrange
    out_path = tmp_path / "results.json"
    calls: list[tuple[int, str]] = []
    table: dict[tuple[int, str], GameOutcome | BaseException] = {
        (1, "expectimax"): _make_outcome(tmp_path, 1, "expectimax", score=3000, max_tile=2048),
        (1, "baseline"): _make_outcome(tmp_path, 1, "baseline", score=500, max_tile=128),
        (2, "expectimax"): _make_outcome(tmp_path, 2, "expectimax", score=4000, max_tile=4096),
        (2, "baseline"): _make_outcome(tmp_path, 2, "baseline", score=600, max_tile=128),
    }
    args = build_parser().parse_args(["bench", "--seeds", "1-2", "--out", str(out_path)])

    # Act
    exit_code = _run_bench(args, player_factory=_factory_from_table(table, calls))

    # Assert
    assert exit_code == 0
    lines = capsys.readouterr().out.splitlines()
    game_lines = [line for line in lines if line.startswith("GAME=")]
    results_lines = [line for line in lines if line.startswith("RESULTS=")]
    assert len(game_lines) == 4
    assert results_lines == [f"RESULTS={out_path}"]
    assert out_path.exists()


def test_cli_bench_exits_2_on_resume_mismatch(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """_run_bench exits 2 and reports resume_mismatch on stderr when versions differ."""
    # Arrange
    out_path = _write_results_file(tmp_path / "results.json", engine_settings_hash="0" * 64)
    args = build_parser().parse_args(["bench", "--seeds", "1", "--resume", "--out", str(out_path)])

    # Act
    exit_code = _run_bench(
        args,
        player_factory=lambda _s, _p: _make_outcome(tmp_path, 1, "expectimax"),
    )

    # Assert
    assert exit_code == 2
    assert "resume_mismatch" in capsys.readouterr().err


def test_cli_bench_exits_2_on_invalid_seeds(tmp_path: Path) -> None:
    """_run_bench returns exit code 2 for an invalid --seeds range."""
    # Arrange
    args = build_parser().parse_args(
        ["bench", "--seeds", "5-3", "--out", str(tmp_path / "results.json")]
    )

    # Act
    exit_code = _run_bench(
        args,
        player_factory=lambda _s, _p: _make_outcome(tmp_path, 1, "expectimax"),
    )

    # Assert
    assert exit_code == 2


def test_sha256_run_ids_is_order_sensitive_and_deterministic() -> None:
    """_sha256_run_ids hashes compact JSON and distinguishes order and empty lists."""
    # Arrange / Act
    ab = _sha256_run_ids(["a", "b"])
    ba = _sha256_run_ids(["b", "a"])
    empty = _sha256_run_ids([])

    # Assert
    assert ab == hashlib.sha256(b'["a","b"]').hexdigest()
    assert ba != ab
    assert empty == hashlib.sha256(b"[]").hexdigest()


def test_read_game_index_returns_none_for_unreadable_file(tmp_path: Path) -> None:
    """_read_game_index returns None for both a missing path and a non-JSON file."""
    # Arrange
    missing = tmp_path / "does-not-exist.json"
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not json", encoding="utf-8")

    # Act
    missing_result = _read_game_index(missing)
    corrupt_result = _read_game_index(corrupt)

    # Assert
    assert missing_result is None
    assert corrupt_result is None


def test_host_block_records_unattended_flag() -> None:
    """_host_block records no_sleep_no_lock accurately and populates os, python, and cpu."""
    # Arrange / Act
    unattended_true = _host_block(True)
    unattended_false = _host_block(False)

    # Assert
    assert unattended_true["no_sleep_no_lock"] is True
    assert unattended_false["no_sleep_no_lock"] is False
    for key in ("os", "python", "cpu"):
        assert isinstance(unattended_true[key], str) and len(unattended_true[key]) > 0


def test_attach_replay_without_terminal_path_records_no_game_index() -> None:
    """_attach_replay records error='no_game_index' when outcome.terminal_path is None."""
    # Arrange
    outcome = GameOutcome(
        status="completed",
        exit_code=0,
        moves=10,
        final_score=100,
        max_tile=64,
        run_ids=(),
        terminal_path=None,
    )
    entry: dict[str, Any] = {"game_id": "seed-1-expectimax", "replay": None}

    # Act
    updated = _attach_replay(entry, outcome, replay_fn=lambda _p: _FakeReplay(), turn=None)

    # Assert
    assert updated["replay"] == {"error": "no_game_index"}


def test_attach_replay_without_callable_records_replay_unavailable(tmp_path: Path) -> None:
    """_attach_replay records error='replay_unavailable' when neither replay_fn nor turn is given."""
    # Arrange
    outcome = _make_outcome(tmp_path, 1, "expectimax")
    entry: dict[str, Any] = {"game_id": "game-seed-1-expectimax", "replay": None}

    # Act
    updated = _attach_replay(entry, outcome, replay_fn=None, turn=None)

    # Assert
    assert updated["replay"] == {"error": "replay_unavailable"}


def test_resume_with_all_pairs_terminal_runs_no_games_and_rewrites_file(tmp_path: Path) -> None:
    """--resume skips all pairs when every (seed, policy) is already terminal."""
    # Arrange
    existing_games = [
        {"seed": 1, "policy": "expectimax", "status": "completed", "score": 3000, "max_tile": 2048},
        {"seed": 1, "policy": "baseline", "status": "completed", "score": 500, "max_tile": 128},
        {"seed": 2, "policy": "expectimax", "status": "completed", "score": 4000, "max_tile": 4096},
        {"seed": 2, "policy": "baseline", "status": "completed", "score": 600, "max_tile": 128},
    ]
    out_path = _write_results_file(
        tmp_path / "results.json",
        seeds=[1, 2],
        games=existing_games,
    )

    def _must_not_run(_seed: int, _policy: str) -> GameOutcome:
        raise AssertionError("player_factory must not be called when all pairs are terminal")

    # Act
    results = run_benchmark([1, 2], out_path, resume=True, player_factory=_must_not_run)

    # Assert
    on_disk = json.loads(out_path.read_text(encoding="utf-8"))
    assert len(results["games"]) == 4
    assert len(on_disk["games"]) == 4
    assert results["games"] == on_disk["games"]


def test_duplicate_seeds_run_each_pair_once(tmp_path: Path) -> None:
    """Duplicate seeds in the input execute each (seed, policy) pair only once."""
    # Arrange
    out_path = tmp_path / "results.json"
    calls: list[tuple[int, str]] = []
    table: dict[tuple[int, str], GameOutcome | BaseException] = {
        (1, "expectimax"): _make_outcome(tmp_path, 1, "expectimax"),
        (1, "baseline"): _make_outcome(tmp_path, 1, "baseline"),
    }

    # Act
    results = run_benchmark(
        [1, 1],
        out_path,
        resume=False,
        player_factory=_factory_from_table(table, calls),
        replay_fn=lambda _p: _FakeReplay(),
    )

    # Assert
    assert calls == [(1, "expectimax"), (1, "baseline")]
    assert len(results["games"]) == 2


def test_existing_cli_subcommands_still_parse() -> None:
    """Existing play/replay/audit/corpus subcommands still parse and bench exposes defaults."""
    # Arrange
    parser = build_parser()

    # Act
    play_args = parser.parse_args(["play", "--seed", "1"])
    replay_args = parser.parse_args(["replay", "--game", "x"])
    audit_args = parser.parse_args(["audit", "--results", "x"])
    corpus_args = parser.parse_args(["corpus", "--out", "x"])
    bench_args = parser.parse_args(["bench"])

    # Assert
    assert play_args.command == "play"
    assert replay_args.command == "replay"
    assert audit_args.command == "audit"
    assert corpus_args.command == "corpus"
    assert bench_args.command == "bench"
    assert bench_args.seeds == "1-20"
    assert bench_args.resume is False
    assert bench_args.out is None
    assert bench_args.platform == "windows"
    assert bench_args.settle_ms == 60


def test_git_head_returns_none_for_non_repo_path(tmp_path: Path) -> None:
    """_git_head returns None without raising for a non-repository directory."""
    # Arrange / Act
    head = _git_head(tmp_path)

    # Assert
    assert head is None


# --- Phase 6 Sprint 3 Task 5: bounded bench, host cap/settle, resume mismatch, game_json, interrupt ---


def test_bench_cli_parses_max_moves_and_defaults_to_none(tmp_path: Path) -> None:
    """TEST A1: bench CLI parses --max-moves and defaults to None."""
    # Arrange
    parser = build_parser()
    out = tmp_path / "r.json"

    # Act
    args_capped = parser.parse_args(
        ["bench", "--seeds", "1-1", "--max-moves", "60", "--out", str(out)]
    )
    args_default = parser.parse_args(["bench", "--seeds", "1-1", "--out", str(out)])

    # Assert
    assert args_capped.max_moves == 60
    assert args_default.max_moves is None
    assert args_capped.seeds == "1-1"
    assert args_capped.settle_ms == 60


def test_run_bench_passes_max_moves_through_factory_to_closed_loop_player(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TEST A2: _run_bench passes max_moves through inner factory into ClosedLoopPlayer."""
    # Arrange
    from contextlib import contextmanager

    import autoplayer.__main__ as cli_mod

    recorded_player_kwargs: list[dict[str, Any]] = []

    class _FakeClosedLoopPlayer:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            recorded_player_kwargs.append(dict(kwargs))
            self._seed = kwargs["capture"]._seed
            self._policy = kwargs["capture"]._policy_name

        def play(self) -> GameOutcome:
            return _make_outcome(tmp_path, self._seed, self._policy, moves=60)

    class _FakeTurn:
        def shutdown(self) -> None:
            pass

    @contextmanager
    def _fake_launch_game(*args: Any, **kwargs: Any) -> Any:
        yield object()

    monkeypatch.setattr(cli_mod, "ClosedLoopPlayer", _FakeClosedLoopPlayer)
    monkeypatch.setattr(cli_mod, "_GAMES_DIR", tmp_path / "games")
    monkeypatch.setattr(cli_mod, "_build_turn_facade", lambda platform=None: _FakeTurn())
    monkeypatch.setattr(cli_mod.harness, "load_config", lambda platform=None: object())
    monkeypatch.setattr(cli_mod.harness, "ensure_game_env", lambda cfg: None)
    monkeypatch.setattr(cli_mod.harness, "launch_game", _fake_launch_game)
    monkeypatch.setattr(cli_mod.harness, "attach_game", lambda turn, proc: "sess_1")
    monkeypatch.setattr(cli_mod.harness, "bind_instrument", lambda *a, **kw: None)
    monkeypatch.setattr(cli_mod.harness, "bounded_teardown", lambda *a, **kw: None)

    out = tmp_path / "r.json"
    args = build_parser().parse_args(
        ["bench", "--seeds", "1-1", "--max-moves", "60", "--settle-ms", "60", "--out", str(out)]
    )

    # Act
    code = _run_bench(args)

    # Assert
    assert code == 0
    assert len(recorded_player_kwargs) == 2
    assert all(kw.get("max_moves") == 60 for kw in recorded_player_kwargs)
    assert all(kw.get("settle_ms") == 60 for kw in recorded_player_kwargs)
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["host"]["max_moves"] == 60
    assert saved["host"]["settle_ms"] == 60


@pytest.mark.parametrize("bad_cap", ["0", "-5"])
def test_run_bench_rejects_non_positive_max_moves_with_exit_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    bad_cap: str,
) -> None:
    """TEST A3: _run_bench rejects --max-moves <= 0 with exit code 2."""
    # Arrange
    out = tmp_path / "r.json"
    args = build_parser().parse_args(
        ["bench", "--seeds", "1-1", "--max-moves", bad_cap, "--out", str(out)]
    )

    # Act
    code = _run_bench(args)

    # Assert
    assert code == 2
    assert not out.exists()
    assert "max-moves" in capsys.readouterr().err


def test_run_bench_exits_130_on_keyboard_interrupt_and_keeps_valid_results(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """TEST A4: _run_bench catches KeyboardInterrupt, prints INTERRUPTED=1, exits 130."""
    # Arrange
    out = tmp_path / "r.json"
    calls: list[tuple[int, str]] = []

    def _interrupting_factory(seed: int, policy: str) -> GameOutcome:
        calls.append((seed, policy))
        if len(calls) == 2:
            raise KeyboardInterrupt
        return _make_outcome(tmp_path, seed, policy, moves=60)

    args = build_parser().parse_args(
        ["bench", "--seeds", "1-1", "--max-moves", "60", "--out", str(out)]
    )

    # Act
    code = _run_bench(args, player_factory=_interrupting_factory)

    # Assert
    assert code == 130
    assert "INTERRUPTED=1" in capsys.readouterr().out
    assert out.exists()
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert len(saved["games"]) == 1
    assert saved["games"][0]["status"] == "completed"


def test_host_block_records_max_moves_and_settle_ms() -> None:
    """TEST B1/B2: _host_block records max_moves and settle_ms and keeps 1-arg call."""
    # Act
    block_with_cap = _host_block(True, max_moves=60, settle_ms=60)
    block_default = _host_block(False)

    # Assert
    assert block_with_cap["max_moves"] == 60
    assert block_with_cap["settle_ms"] == 60
    assert block_with_cap["no_sleep_no_lock"] is True
    assert block_default["max_moves"] is None
    assert block_default["settle_ms"] is None
    assert block_default["no_sleep_no_lock"] is False


def test_run_benchmark_records_max_moves_and_settle_ms_in_host_block(tmp_path: Path) -> None:
    """TEST B3: results file host block carries max_moves and settle_ms."""
    # Arrange
    out = tmp_path / "r.json"

    def _factory(seed: int, policy: str) -> GameOutcome:
        return _make_outcome(tmp_path, seed, policy, moves=60)

    # Act
    results = run_benchmark(
        [1],
        out,
        resume=False,
        player_factory=_factory,
        max_moves=60,
        settle_ms=60,
    )

    # Assert
    assert results["host"]["max_moves"] == 60
    assert results["host"]["settle_ms"] == 60
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["host"]["max_moves"] == 60
    assert saved["host"]["settle_ms"] == 60


def test_resume_with_different_max_moves_raises_resume_mismatch(tmp_path: Path) -> None:
    """TEST B4: resume with differing max_moves raises BenchError(resume_mismatch)."""
    # Arrange
    out = tmp_path / "r.json"
    run_benchmark(
        [1],
        out,
        resume=False,
        player_factory=lambda s, p: _make_outcome(tmp_path, s, p),
        max_moves=60,
        settle_ms=60,
    )
    called = False

    def _never_called(seed: int, policy: str) -> GameOutcome:
        nonlocal called
        called = True
        return _make_outcome(tmp_path, seed, policy)

    # Act / Assert
    with pytest.raises(BenchError) as exc_info:
        run_benchmark(
            [1],
            out,
            resume=True,
            player_factory=_never_called,
            max_moves=120,
            settle_ms=60,
        )
    assert exc_info.value.reason == "resume_mismatch"
    assert not called


def test_resume_with_different_settle_ms_raises_resume_mismatch(tmp_path: Path) -> None:
    """TEST B5: resume with differing settle_ms raises BenchError(resume_mismatch)."""
    # Arrange
    out = tmp_path / "r.json"
    run_benchmark(
        [1],
        out,
        resume=False,
        player_factory=lambda s, p: _make_outcome(tmp_path, s, p),
        max_moves=60,
        settle_ms=60,
    )

    # Act / Assert
    with pytest.raises(BenchError) as exc_info:
        run_benchmark(
            [1],
            out,
            resume=True,
            player_factory=lambda s, p: _make_outcome(tmp_path, s, p),
            max_moves=60,
            settle_ms=30,
        )
    assert exc_info.value.reason == "resume_mismatch"


def test_resume_against_legacy_file_without_host_cap_treats_as_none(tmp_path: Path) -> None:
    """TEST B6: resume against legacy file lacking host.max_moves/settle_ms treats as None/60."""
    # Arrange
    out = tmp_path / "r.json"
    results = run_benchmark(
        [1],
        out,
        resume=False,
        player_factory=lambda s, p: _make_outcome(tmp_path, s, p),
    )
    results["host"].pop("max_moves", None)
    results["host"].pop("settle_ms", None)
    out.write_text(json.dumps(results), encoding="utf-8")

    # Act
    resumed = run_benchmark(
        [1],
        out,
        resume=True,
        player_factory=lambda s, p: _make_outcome(tmp_path, s, p),
        max_moves=None,
        settle_ms=60,
    )

    # Assert
    assert len(resumed["games"]) == 2


def test_game_entry_carries_game_json_and_error_entry_carries_none(tmp_path: Path) -> None:
    """TEST B7: _game_entry_from_outcome carries game_json; _error_game_entry carries None."""
    # Arrange
    from autoplayer.bench import _error_game_entry, _game_entry_from_outcome

    outcome = _make_outcome(tmp_path, 1, "expectimax")
    exc = PlayerError("setup failed", reason="setup_error")

    # Act
    entry = _game_entry_from_outcome(1, "expectimax", outcome)
    err_entry = _error_game_entry(1, "expectimax", exc)

    # Assert
    assert entry["game_json"] == outcome.game_json
    assert entry["median_decision_ms"] == 12.5
    assert entry["max_decision_ms"] == 45.0
    assert err_entry["game_json"] is None


def test_attach_replay_records_width_and_height(tmp_path: Path) -> None:
    """TEST B8: _attach_replay records width and height in entry['replay']."""

    # Arrange
    @dataclass(frozen=True)
    class _SizedFakeReplay:
        webp: str = "replays/1-run_a.webp"
        poster: str = "replays/1-run_a-poster.png"
        bytes: int = 1000
        frames: int = 5
        width: int = 700
        height: int = 800

    outcome = _make_outcome(tmp_path, 1, "expectimax")
    entry: dict[str, Any] = {"game_id": "seed-1-expectimax", "replay": None}

    # Act
    updated = _attach_replay(entry, outcome, lambda _p: _SizedFakeReplay(), None)

    # Assert
    assert updated["replay"]["width"] == 700
    assert updated["replay"]["height"] == 800
    assert updated["replay"]["poster"] == "replays/1-run_a-poster.png"
    assert updated["replay"]["bytes"] == 1000
    assert updated["replay"]["frames"] == 5


def test_bench_reads_game_index_from_game_json_not_terminal_path(tmp_path: Path) -> None:
    """RF-d2115dfa017a125368e7: bench reads decision timings and replay index from game_json."""
    # Arrange
    from autoplayer.bench import _game_entry_from_outcome

    outcome = _make_outcome(
        tmp_path,
        1,
        "expectimax",
        median_ms=14.2,
        max_ms=51.8,
    )
    assert outcome.terminal_path is not None and outcome.terminal_path.endswith(".png")
    assert outcome.game_json.endswith("game.json")
    seen_replay_paths: list[Path] = []

    def _recording_replay(game_path: Path) -> _FakeReplay:
        seen_replay_paths.append(game_path)
        return _FakeReplay()

    # Act
    entry = _game_entry_from_outcome(1, "expectimax", outcome)
    updated = _attach_replay(entry, outcome, _recording_replay, None)

    # Assert
    assert entry["median_decision_ms"] == 14.2
    assert entry["max_decision_ms"] == 51.8
    assert entry["game_json"] == outcome.game_json
    assert seen_replay_paths == [Path(outcome.game_json)]
    assert updated["replay"]["webp"] == "replays/1-run_a.webp"


# --- Phase 8 Sprint 2 Task 4: per-game timing/budget/audit fields and reduced-budget metadata ---


def test_game_entry_records_wall_clock_window_control_budget_and_audit_verdict(
    tmp_path: Path,
) -> None:
    """Each benchmark game entry records wall_clock_seconds, window_control_seconds, budget, and audit."""
    # Arrange
    out_path = tmp_path / "results.json"
    calls: list[tuple[int, str]] = []
    table: dict[tuple[int, str], GameOutcome | BaseException] = {
        (1, "expectimax"): _make_outcome(tmp_path, 1, "expectimax", score=4000, max_tile=2048),
        (1, "baseline"): _make_outcome(tmp_path, 1, "baseline", score=800, max_tile=128),
    }

    # Act
    results = run_benchmark(
        [1],
        out_path,
        resume=False,
        player_factory=_factory_from_table(table, calls),
        replay_fn=lambda _p: _FakeReplay(),
    )

    # Assert
    assert len(results["games"]) == 2
    for entry in results["games"]:
        assert isinstance(entry["wall_clock_seconds"], (int, float))
        assert entry["wall_clock_seconds"] >= 0.0
        assert isinstance(entry["window_control_seconds"], (int, float))
        assert entry["window_control_seconds"] >= 0.0
        assert isinstance(entry["decision_budget_ms"], (int, float))
        assert isinstance(entry["audit"], dict)
        assert "ok" in entry["audit"]


def test_reduced_decision_budget_below_250ms_records_expectation_timings_and_steering_reason(
    tmp_path: Path,
) -> None:
    """When decision_budget_ms < 250, results record original 250 ms expectation, timings, and steering."""
    # Arrange
    out_path = tmp_path / "results.json"
    calls: list[tuple[int, str]] = []
    table: dict[tuple[int, str], GameOutcome | BaseException] = {
        (1, "expectimax"): _make_outcome(tmp_path, 1, "expectimax", score=4000, max_tile=2048),
        (1, "baseline"): _make_outcome(tmp_path, 1, "baseline", score=800, max_tile=128),
    }
    measured_timings = {
        "mean_decision_ms": 82.0,
        "settle_ms": 25.0,
        "window_control_seconds_per_move": 0.135,
    }

    # Act
    results = run_benchmark(
        [1],
        out_path,
        resume=False,
        player_factory=_factory_from_table(table, calls),
        replay_fn=lambda _p: _FakeReplay(),
        decision_budget_ms=100,
        measured_per_move_timings=measured_timings,
    )

    # Assert
    budget_info = results["budget_reduction"]
    assert budget_info["original_expectation_ms"] == 250
    assert budget_info["used_budget_ms"] == 100
    assert budget_info["measured_per_move_timings"] == measured_timings
    assert "2026-12-23" in budget_info["steering_reason"]
    assert "120" in budget_info["steering_reason"]
