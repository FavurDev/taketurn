"""Headless TDD red-phase unit tests for autoplayer CLI subcommands play/replay/audit (AC-6)."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from autoplayer.__main__ import _run_audit, _run_play, build_parser, main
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
        ("play", ["--seed", "--policy", "--max-moves", "--settle-ms", "--force-failure", "--platform", "--debug"]),
        ("replay", ["--preset"]),
        ("audit", ["--debug"]),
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
        json.dumps({"index": 0, "label": "start"}) + "\n"
        + json.dumps({"index": 1, "label": "game-over"}) + "\n",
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
    dirty_exit = _run_audit(argparse.Namespace(results=[game_path], debug=False), turn=_FakeTurn({run_id: dirty_pkg}))
    clean_exit = _run_audit(argparse.Namespace(results=[game_path], debug=False), turn=_FakeTurn({run_id: clean_pkg}))

    # Assert
    assert dirty_exit == 1
    assert clean_exit == 0


def test_cli_bench_subcommand_not_wired_yet_raises_system_exit_2() -> None:
    """bench is deferred to Sprint 3 and raises SystemExit(2) when invoked."""
    # Arrange / Act / Assert
    with pytest.raises(SystemExit) as exc_info:
        main(["bench"])

    assert exc_info.value.code == 2
