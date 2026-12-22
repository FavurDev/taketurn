"""Hermetic E2E TDD tests for GR-ace8aea2.3.2 and GR-ace8aea2.3.3.

Wires real ClosedLoopPlayer -> GameCapture -> audit_games over FakeTurn/FakeGame.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from autoplayer.audit import audit_games
from autoplayer.capture import GameCapture
from autoplayer.player import HALT_SETTLE_TIMEOUT, ClosedLoopPlayer
from tests.autoplayer.fake_turn import FakeGame, FakeTurn, ScriptedPolicy


def _make_board_with_moves() -> list[list[int]]:
    """Return a 4x4 board where left/up/left are all legal moves."""
    return [
        [2, 2, 0, 0],
        [4, 0, 2, 0],
        [0, 2, 0, 2],
        [0, 0, 0, 0],
    ]


def test_player_closes_capture_on_injected_midgame_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Injected mid-game exception closes _frames_handle and writes halt.json."""
    game = FakeGame(initial_board=_make_board_with_moves(), spawn_script=[(0, 3, 2), (1, 3, 2)])
    turn = FakeTurn(game)
    capture = GameCapture(tmp_path / "g-exc")
    policy = ScriptedPolicy(["left", "up"])
    player = ClosedLoopPlayer(
        turn=turn,
        session_id=turn.session_id,
        policy=policy,
        capture=capture,
        seed=7,
        max_moves=5,
    )

    calls = [0]
    orig_choose = policy.choose

    def _flaky_choose(state: tuple[int, ...], spec: object) -> str:
        calls[0] += 1
        if calls[0] == 2:
            raise RuntimeError("boom")
        return orig_choose(state, spec)

    monkeypatch.setattr(policy, "choose", _flaky_choose)

    outcome = player.play()

    assert outcome.status == "halted"
    assert capture._frames_handle is None
    frames_path = tmp_path / "g-exc" / "frames.jsonl"
    assert frames_path.exists()
    content = frames_path.read_text(encoding="utf-8")
    assert content.endswith("\n")
    assert (tmp_path / "g-exc" / "halt.json").exists()


def test_player_logs_broad_exceptions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Broad except Exception in ClosedLoopPlayer logs a warning via autoplayer.player."""
    game = FakeGame(initial_board=_make_board_with_moves(), spawn_script=[(0, 3, 2)])
    turn = FakeTurn(game)
    capture = GameCapture(tmp_path / "g-log")
    policy = ScriptedPolicy(["left", "up"])
    player = ClosedLoopPlayer(
        turn=turn,
        session_id=turn.session_id,
        policy=policy,
        capture=capture,
        seed=7,
        max_moves=5,
    )

    def _boom(_state: tuple[int, ...], _spec: object) -> str:
        raise RuntimeError("boom-logged")

    monkeypatch.setattr(policy, "choose", _boom)

    with caplog.at_level(logging.WARNING, logger="autoplayer.player"):
        outcome = player.play()

    assert outcome.status == "halted"
    assert any("boom-logged" in rec.getMessage() for rec in caplog.records)


def test_e2e_player_capture_audit_zero_violations(tmp_path: Path) -> None:
    """Real ClosedLoopPlayer -> GameCapture -> audit_games passes with 0 violations."""
    game = FakeGame(
        initial_board=_make_board_with_moves(),
        spawn_script=[(0, 3, 2), (1, 3, 2), (2, 3, 2), (3, 3, 2)],
    )
    turn = FakeTurn(game)
    game_dir = tmp_path / "g-e2e"
    capture = GameCapture(game_dir)
    policy = ScriptedPolicy(["left", "up", "left"])
    player = ClosedLoopPlayer(
        turn=turn,
        session_id=turn.session_id,
        policy=policy,
        capture=capture,
        seed=42,
        max_moves=3,
    )

    outcome = player.play()
    game_json_path = game_dir / "game.json"
    assert game_json_path.exists()

    report = audit_games([game_json_path], turn=turn)

    assert report.violations == 0
    assert len(report.games) == 1
    ga = report.games[0]
    assert ga.ok is True
    assert ga.moves == 3
    assert ga.screenshot_count == 3 + 2
    assert ga.frames_count == ga.screenshot_count

    index = json.loads(game_json_path.read_text(encoding="utf-8"))
    run_ids = index["run_ids"]
    first_pkg = turn.runs.load(run_ids[0])
    assert first_pkg.operations[0].family == "instrument"
    assert first_pkg.operations[0].verb == "call"
    assert first_pkg.operations[0].args.get("name") == "reset"
    assert outcome.moves == 3


def test_reset_and_key_run_ids_recorded_in_game_json(tmp_path: Path) -> None:
    """game.json['run_ids'] includes reset, key, and start/move/game-over screenshot run_ids."""
    game = FakeGame(
        initial_board=_make_board_with_moves(),
        spawn_script=[(0, 3, 2)],
    )
    turn = FakeTurn(game)
    game_dir = tmp_path / "g-ids"
    capture = GameCapture(game_dir)
    policy = ScriptedPolicy(["left"])
    player = ClosedLoopPlayer(
        turn=turn,
        session_id=turn.session_id,
        policy=policy,
        capture=capture,
        seed=11,
        max_moves=1,
    )

    player.play()
    index = json.loads((game_dir / "game.json").read_text(encoding="utf-8"))
    run_ids = index["run_ids"]

    # 1 reset + 1 key + 3 screenshots (start, move-0001, game-over) = 5
    assert len(run_ids) == 5
    first_pkg = turn.runs.load(run_ids[0])
    assert first_pkg.operations[0].args.get("name") == "reset"


def test_settle_barrier_polls_until_move_count_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_settle_barrier polls get_state + get_ready until move_count changes."""
    game = FakeGame(initial_board=_make_board_with_moves())
    turn = FakeTurn(game)
    capture = GameCapture(tmp_path / "g-settle")
    player = ClosedLoopPlayer(
        turn=turn,
        session_id=turn.session_id,
        policy=ScriptedPolicy(["left"]),
        capture=capture,
        seed=1,
        max_moves=1,
    )

    state_calls = [0]
    ready_calls = [0]

    def _fake_call_tool(name: str, arguments: dict[str, object] | None = None) -> dict[str, object]:
        del arguments
        if name == "get_state":
            state_calls[0] += 1
            mc = 0 if state_calls[0] <= 2 else 1
            return {"move_count": mc, "board": _make_board_with_moves(), "score": 4}
        if name == "get_ready":
            ready_calls[0] += 1
            return {"ready": False}
        raise AssertionError(f"unexpected tool {name}")

    monkeypatch.setattr(player, "_call_tool", _fake_call_tool)

    settled = player._settle_barrier(0)

    assert settled is not None
    assert settled["move_count"] == 1
    assert ready_calls[0] == 2


def test_settle_barrier_returns_none_when_polls_exhausted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_settle_barrier returns None after max_polls and player halts with HALT_SETTLE_TIMEOUT."""
    game = FakeGame(initial_board=_make_board_with_moves())
    turn = FakeTurn(game)
    capture = GameCapture(tmp_path / "g-timeout")
    player = ClosedLoopPlayer(
        turn=turn,
        session_id=turn.session_id,
        policy=ScriptedPolicy(["left"]),
        capture=capture,
        seed=1,
        max_moves=1,
    )

    ready_calls = [0]

    def _stale_call_tool(
        name: str, arguments: dict[str, object] | None = None
    ) -> dict[str, object]:
        del arguments
        if name == "get_state":
            return {"move_count": 0, "board": _make_board_with_moves(), "score": 0}
        if name == "get_ready":
            ready_calls[0] += 1
            return {"ready": False}
        raise AssertionError(f"unexpected tool {name}")

    monkeypatch.setattr(player, "_call_tool", _stale_call_tool)

    settled = player._settle_barrier(0, max_polls=3)

    assert settled is None
    assert ready_calls[0] == 3

    # Verify player halts with HALT_SETTLE_TIMEOUT when _settle_barrier returns None
    capture2 = GameCapture(tmp_path / "g-timeout2")
    turn2 = FakeTurn(FakeGame(initial_board=_make_board_with_moves()))
    player2 = ClosedLoopPlayer(
        turn=turn2,
        session_id=turn2.session_id,
        policy=ScriptedPolicy(["left"]),
        capture=capture2,
        seed=1,
        max_moves=1,
    )
    monkeypatch.setattr(player2, "_settle_barrier", lambda _prev, **_kw: None)

    outcome = player2.play()

    assert outcome.status == "halted"
    assert outcome.halt is not None
    assert outcome.halt.reason == HALT_SETTLE_TIMEOUT
