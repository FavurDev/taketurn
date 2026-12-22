"""Headless TDD red-phase unit tests for autoplayer CLI subcommands play/replay/audit (AC-6)."""

from __future__ import annotations

import argparse
import contextlib
import json
import types
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import taketurn

import autoplayer.__main__ as cli_main
import harness
from autoplayer.__main__ import _run_audit, _run_play, build_parser, main
from autoplayer.capture import GAME_NAME
from autoplayer.player import GameOutcome, PlayerError


@dataclass(frozen=True)
class _FakeOp:
    """Minimal stand-in for PackagedOperation."""

    position: int
    family: str
    verb: str
    args: dict[str, Any]


@dataclass(frozen=True)
class _FakePackage:
    """Minimal stand-in for RunPackage."""

    run_id: str
    operations: tuple[_FakeOp, ...]


class _FakeRuns:
    """Minimal fake for turn.runs.load."""

    def __init__(self, packages: dict[str, _FakePackage]) -> None:
        self._packages = packages

    def load(self, run_id: str) -> _FakePackage:
        return self._packages[run_id]


class _FakeTurn:
    """Minimal fake TakeTurn facade for CLI audit dispatch."""

    def __init__(self, packages: dict[str, _FakePackage]) -> None:
        self.runs = _FakeRuns(packages)


@pytest.mark.parametrize(
    ("subcommand", "expected_flags"),
    [
        (
            "play",
            [
                "--seed",
                "--policy",
                "--max-moves",
                "--settle-ms",
                "--force-failure",
                "--platform",
                "--debug",
            ],
        ),
        ("replay", ["--preset"]),
        ("audit", ["--out", "--debug"]),
    ],
)
def test_cli_subcommands_help_exits_0_and_lists_expected_flags(
    subcommand: str,
    expected_flags: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Each of play, replay, and audit supports --help, exits 0, and exposes documented flags."""
    # Arrange
    parser = build_parser()

    # Act
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args([subcommand, "--help"])

    # Assert
    assert exc_info.value.code == 0
    captured = capsys.readouterr().out
    for flag in expected_flags:
        assert flag in captured, f"Expected flag {flag!r} in `{subcommand} --help` output"


def test_cli_play_maps_halted_outcome_to_exit_1(tmp_path: Path) -> None:
    """_run_play returns exit code 1 when the injected player returns a halted GameOutcome."""
    # Arrange
    halted_outcome = GameOutcome(
        status="halted",
        exit_code=1,
        moves=5,
        final_score=128,
        max_tile=64,
        run_ids=("run_aabbccddeeff",),
        halt=None,
        stop_reason="forced_failure",
        terminal_label="halt",
    )

    class _FakePlayer:
        def play(self) -> GameOutcome:
            return halted_outcome

    args = argparse.Namespace(
        seed=1,
        policy="expectimax",
        max_moves=10,
        settle_ms=100,
        force_failure=True,
        platform="windows",
        debug=False,
        out_dir=tmp_path,
    )

    # Act
    exit_code = _run_play(args, player_factory=lambda _ns: _FakePlayer())

    # Assert
    assert exit_code == 1


def test_cli_play_maps_setup_player_error_to_exit_2(tmp_path: Path) -> None:
    """_run_play returns exit code 2 when the injected player raises PlayerError(reason='launch_failed')."""

    # Arrange
    class _FailingPlayer:
        def play(self) -> GameOutcome:
            raise PlayerError("game failed to launch", reason="launch_failed")

    args = argparse.Namespace(
        seed=1,
        policy="expectimax",
        max_moves=10,
        settle_ms=100,
        force_failure=False,
        platform="windows",
        debug=False,
        out_dir=tmp_path,
    )

    # Act
    exit_code = _run_play(args, player_factory=lambda _ns: _FailingPlayer())

    # Assert
    assert exit_code == 2


def test_cli_audit_exits_1_on_violations_and_0_on_clean(tmp_path: Path) -> None:
    """_run_audit returns 1 when violations exist and 0 when the audited game is clean."""
    # Arrange
    run_id = "run_998877665544"
    game_dir = tmp_path / "game-cli-audit"
    game_dir.mkdir()
    (game_dir / "frames.jsonl").write_text(
        json.dumps({"index": 0, "label": "start"})
        + "\n"
        + json.dumps({"index": 1, "label": "game-over"})
        + "\n",
        encoding="utf-8",
    )
    game_path = game_dir / "game.json"
    game_path.write_text(
        json.dumps(
            {
                "schema": "taketurn-demo/game/1",
                "game_id": "game-cli-audit",
                "seed": 1,
                "policy": "expectimax",
                "status": "completed",
                "moves": 0,
                "run_ids": [run_id],
                "frames": "frames.jsonl",
                "replay": None,
            }
        ),
        encoding="utf-8",
    )
    dirty_pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=2, family="instrument", verb="call", args={"name": "load_board"}),
            _FakeOp(position=3, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=4, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )
    clean_pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=2, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=3, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )

    # Act
    dirty_exit = _run_audit(
        argparse.Namespace(results=[game_path], debug=False, out=tmp_path / "audit-dirty.json"),
        turn=_FakeTurn({run_id: dirty_pkg}),
    )
    clean_exit = _run_audit(
        argparse.Namespace(results=[game_path], debug=False, out=tmp_path / "audit-clean.json"),
        turn=_FakeTurn({run_id: clean_pkg}),
    )

    # Assert
    assert dirty_exit == 1
    assert clean_exit == 0


def test_cli_bench_invalid_seeds_returns_exit_2() -> None:
    """bench returns exit code 2 when given an invalid --seeds specification."""
    # Arrange / Act
    exit_code = main(["bench", "--seeds", "invalid"])

    # Assert
    assert exit_code == 2


def test_cli_play_real_path_prints_existing_game_json(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Non-factory _run_play launches, attaches, binds, prints an existing GAME= path, and tears down."""
    # Arrange
    fake_config = types.SimpleNamespace(storage_root=tmp_path / ".taketurn")
    fake_proc = object()
    launch_calls: list[tuple[Any, Any, int]] = []
    attach_calls: list[tuple[Any, Any]] = []
    bind_calls: list[tuple[Any, str, str, Any]] = []
    teardown_calls: list[tuple[Any, list[str], list[Any]]] = []

    @contextlib.contextmanager
    def _fake_launch_game(config: Any, mode: Any, *, seed: int) -> Iterator[object]:
        launch_calls.append((config, mode, seed))
        yield fake_proc

    def _fake_attach_game(turn: Any, proc: Any) -> str:
        attach_calls.append((turn, proc))
        return "sess-fake-1"

    def _fake_bind_instrument(
        turn: Any,
        session_id: str,
        *,
        instrument_id: str,
        game: Any,
    ) -> types.SimpleNamespace:
        bind_calls.append((turn, session_id, instrument_id, game))
        return types.SimpleNamespace(instrument_id=instrument_id)

    def _fake_bounded_teardown(turn: Any, sessions: list[str], games: list[Any]) -> None:
        teardown_calls.append((turn, list(sessions), list(games)))

    class _FakeFacade:
        def __init__(self, *, storage_root: Path) -> None:
            self.storage_root = storage_root

        def shutdown(self) -> None:
            pass

    class _FakeClosedLoopPlayer:
        def __init__(
            self,
            turn: Any,
            session_id: str,
            policy: Any,
            *,
            capture: Any,
            settle_ms: int,
            force_failure: str | None,
            max_moves: int | None,
            seed: int | None = None,
        ) -> None:
            self._capture = capture
            self._seed = seed

        def play(self) -> GameOutcome:
            self._capture.start()
            self._capture.record_frame("start", rules_check=True)
            outcome = GameOutcome(
                status="completed",
                exit_code=0,
                moves=0,
                final_score=0,
                max_tile=2,
                run_ids=(),
                stop_reason="max_moves",
                terminal_label="game-over",
                game_json=str(self._capture.game_dir / GAME_NAME),
            )
            self._capture.finish(outcome)
            return outcome

    monkeypatch.setattr(harness, "load_config", lambda *, platform=None: fake_config)
    monkeypatch.setattr(harness, "ensure_game_env", lambda _cfg: None)
    monkeypatch.setattr(harness, "launch_game", _fake_launch_game)
    monkeypatch.setattr(harness, "attach_game", _fake_attach_game)
    monkeypatch.setattr(harness, "bind_instrument", _fake_bind_instrument)
    monkeypatch.setattr(harness, "bounded_teardown", _fake_bounded_teardown)
    monkeypatch.setattr(taketurn, "TakeTurn", _FakeFacade)
    monkeypatch.setattr(cli_main, "ClosedLoopPlayer", _FakeClosedLoopPlayer)
    monkeypatch.setattr(cli_main, "_GAMES_DIR", tmp_path / "games")

    args = argparse.Namespace(
        seed=3,
        policy="expectimax",
        max_moves=60,
        settle_ms=60,
        force_failure=None,
        platform="windows",
        debug=False,
    )

    # Act
    exit_code = _run_play(args)

    # Assert
    assert exit_code == 0
    stdout_lines = [
        line for line in capsys.readouterr().out.splitlines() if line.startswith("GAME=")
    ]
    assert len(stdout_lines) == 1, f"Expected one GAME= line, got {stdout_lines!r}"
    game_token = stdout_lines[0].split(" ", 1)[0].removeprefix("GAME=")
    game_path = Path(game_token)
    assert game_path.exists(), f"Expected GAME= path to exist: {game_path}"
    assert game_path.name == GAME_NAME
    assert len(launch_calls) == 1
    assert launch_calls[0][1] == harness.LaunchMode.MCP
    assert launch_calls[0][2] == 3
    assert len(attach_calls) == 1
    assert len(bind_calls) == 1
    assert bind_calls[0][1] == "sess-fake-1"
    assert len(teardown_calls) == 1
    assert teardown_calls[0][1] == ["sess-fake-1"]
    assert teardown_calls[0][2] == [fake_proc]


def test_cli_play_factory_branch_prints_existing_game_json(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Factory _run_play prints the GAME= path from outcome.game_json when set."""
    # Arrange
    game_file = tmp_path / GAME_NAME
    game_file.write_text("{}", encoding="utf-8")
    expected_outcome = GameOutcome(
        status="completed",
        exit_code=0,
        moves=0,
        final_score=0,
        max_tile=2,
        run_ids=(),
        stop_reason="max_moves",
        terminal_label="game-over",
        game_json=str(game_file),
    )

    class _FakePlayer:
        def play(self) -> GameOutcome:
            return expected_outcome

    args = argparse.Namespace(
        seed=3,
        policy="expectimax",
        max_moves=10,
        settle_ms=60,
        force_failure=None,
        platform="windows",
        debug=False,
    )

    # Act
    exit_code = _run_play(args, player_factory=lambda _ns: _FakePlayer())

    # Assert
    assert exit_code == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith(f"GAME={game_file} ")
    assert "STATUS=completed" in out
    assert game_file.exists()


def test_cli_play_factory_branch_falls_back_to_capture_dir(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Factory _run_play falls back to player._capture.game_dir/game.json when outcome.game_json is empty."""
    # Arrange
    game_dir = tmp_path / "g"
    game_dir.mkdir()
    game_file = game_dir / GAME_NAME
    game_file.write_text("{}", encoding="utf-8")
    expected_outcome = GameOutcome(
        status="completed",
        exit_code=0,
        moves=0,
        final_score=0,
        max_tile=2,
        run_ids=(),
        stop_reason="max_moves",
        terminal_label="game-over",
    )

    class _FakePlayerWithCapture:
        def __init__(self) -> None:
            self._capture = types.SimpleNamespace(game_dir=game_dir)

        def play(self) -> GameOutcome:
            return expected_outcome

    args = argparse.Namespace(
        seed=3,
        policy="expectimax",
        max_moves=10,
        settle_ms=60,
        force_failure=None,
        platform="windows",
        debug=False,
    )

    # Act
    exit_code = _run_play(args, player_factory=lambda _ns: _FakePlayerWithCapture())

    # Assert
    assert exit_code == 0
    out = capsys.readouterr().out.strip()
    game_token = out.split(" ", 1)[0].removeprefix("GAME=")
    assert Path(game_token) == game_file
    assert Path(game_token).exists()


def test_format_game_line_renders_all_fields(tmp_path: Path) -> None:
    """_format_game_line renders GAME=, STATUS=, SCORE=, MAX_TILE=, and MOVES=."""
    # Arrange
    from autoplayer.__main__ import _format_game_line

    outcome = GameOutcome(
        status="halted",
        exit_code=1,
        moves=4,
        final_score=120,
        max_tile=16,
        run_ids=(),
        halt=None,
        stop_reason=None,
        terminal_label="halt",
    )
    path = tmp_path / GAME_NAME

    # Act
    line = _format_game_line(path, outcome)

    # Assert
    assert line == f"GAME={path} STATUS=halted SCORE=120 MAX_TILE=16 MOVES=4"


def test_game_outcome_game_json_defaults_empty() -> None:
    """GameOutcome.game_json defaults to an empty string and preserves positional construction."""
    # Arrange
    outcome = GameOutcome("completed", 0, 3, 64, 32)

    # Act
    actual = outcome.game_json

    # Assert
    assert actual == ""


def test_run_play_teardown_runs_when_launch_raises(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Non-factory _run_play still calls bounded_teardown with empty lists if launch_game raises."""
    # Arrange
    fake_config = types.SimpleNamespace(storage_root=tmp_path / ".taketurn")
    teardown_calls: list[tuple[Any, list[str], list[Any]]] = []

    @contextlib.contextmanager
    def _failing_launch(_cfg: Any, _mode: Any, *, seed: int) -> Iterator[object]:
        raise RuntimeError("boom")
        yield  # pragma: no cover

    class _FakeFacade:
        def __init__(self, *, storage_root: Path) -> None:
            self.storage_root = storage_root

        def shutdown(self) -> None:
            pass

    monkeypatch.setattr(harness, "load_config", lambda *, platform=None: fake_config)
    monkeypatch.setattr(harness, "ensure_game_env", lambda _cfg: None)
    monkeypatch.setattr(harness, "launch_game", _failing_launch)
    monkeypatch.setattr(
        harness,
        "bounded_teardown",
        lambda turn, sessions, games: teardown_calls.append((turn, list(sessions), list(games))),
    )
    monkeypatch.setattr(taketurn, "TakeTurn", _FakeFacade)
    monkeypatch.setattr(cli_main, "_GAMES_DIR", tmp_path / "games")

    args = argparse.Namespace(
        seed=3,
        policy="expectimax",
        max_moves=10,
        settle_ms=60,
        force_failure=None,
        platform="windows",
        debug=False,
    )

    # Act
    with pytest.raises(RuntimeError, match="boom"):
        _run_play(args)

    # Assert
    assert len(teardown_calls) == 1
    assert teardown_calls[0][1] == []
    assert teardown_calls[0][2] == []


def test_run_play_player_error_returns_exit_2(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """_run_play returns exit code 2 and prints PlayerError(reason) to stderr."""

    # Arrange
    class _FailingPlayer:
        def play(self) -> GameOutcome:
            raise PlayerError("x", reason="setup")

    args = argparse.Namespace(
        seed=1,
        policy="expectimax",
        max_moves=10,
        settle_ms=60,
        force_failure=None,
        platform="windows",
        debug=False,
    )

    # Act
    code = _run_play(args, player_factory=lambda _ns: _FailingPlayer())

    # Assert
    assert code == 2
    assert "PlayerError(setup)" in capsys.readouterr().err


@pytest.mark.parametrize("seed", [3, 0])
def test_cli_play_forwards_seed_to_closed_loop_player(
    seed: int,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """RF-015b188ed3e7b6a82136: `python -m autoplayer play --seed N` forwards N to ClosedLoopPlayer."""
    # Arrange
    fake_config = types.SimpleNamespace(storage_root=tmp_path / ".taketurn")
    fake_proc = object()
    launch_seeds: list[int] = []
    constructed_seeds: list[int | None] = []

    @contextlib.contextmanager
    def _fake_launch_game(_config: Any, _mode: Any, *, seed: int) -> Iterator[object]:
        launch_seeds.append(seed)
        yield fake_proc

    class _FakeFacade:
        def __init__(self, *, storage_root: Path) -> None:
            self.storage_root = storage_root

        def shutdown(self) -> None:
            pass

    class _RecordingClosedLoopPlayer:
        def __init__(
            self,
            turn: Any,
            session_id: str,
            policy: Any,
            *,
            capture: Any,
            settle_ms: int,
            force_failure: str | None,
            max_moves: int | None,
            seed: int | None = None,
        ) -> None:
            del turn, session_id, policy, settle_ms, force_failure, max_moves
            constructed_seeds.append(seed)
            self._capture = capture

        def play(self) -> GameOutcome:
            return GameOutcome(
                status="completed",
                exit_code=0,
                moves=0,
                final_score=0,
                max_tile=2,
                run_ids=(),
                stop_reason="max_moves",
                terminal_label="game-over",
                game_json=str(self._capture.game_dir / GAME_NAME),
            )

    monkeypatch.setattr(harness, "load_config", lambda *, platform=None: fake_config)
    monkeypatch.setattr(harness, "ensure_game_env", lambda _cfg: None)
    monkeypatch.setattr(harness, "launch_game", _fake_launch_game)
    monkeypatch.setattr(harness, "attach_game", lambda _turn, _proc: "sess-seed-test")
    monkeypatch.setattr(
        harness,
        "bind_instrument",
        lambda _turn, _sid, *, instrument_id, game: types.SimpleNamespace(
            instrument_id=instrument_id
        ),
    )
    monkeypatch.setattr(harness, "bounded_teardown", lambda _turn, _sessions, _games: None)
    monkeypatch.setattr(taketurn, "TakeTurn", _FakeFacade)
    monkeypatch.setattr(cli_main, "ClosedLoopPlayer", _RecordingClosedLoopPlayer)
    monkeypatch.setattr(cli_main, "_GAMES_DIR", tmp_path / "games")

    # Act
    exit_code = main(["play", "--seed", str(seed)])

    # Assert
    assert exit_code == 0
    assert constructed_seeds == [
        seed
    ], f"Expected ClosedLoopPlayer(seed={seed}), got {constructed_seeds!r}"
    assert launch_seeds == [seed], f"Expected launch_game(seed={seed}), got {launch_seeds!r}"
