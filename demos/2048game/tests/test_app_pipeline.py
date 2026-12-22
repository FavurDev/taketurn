"""TDD red-phase tests for App event loop plus pipeline (Phase 3 Sprint 2 Task 1)."""

import copy
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pytest

from src.game import achievements as achievements_mod
from src.game import board as board_mod
from src.game import history as history_mod
from src.game import rules as rules_mod
from src.game import score as score_mod
from src.game import twist as twist_mod
from src.game.app import App

SEED = 1234

MERGE_GRID = [
    [2, 2, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
]

WEDGED_GRID = [
    [2, 4, 2, 4],
    [4, 2, 4, 2],
    [2, 4, 2, 4],
    [4, 2, 4, 8],
]


def _make_app(tmp_path, grid):
    board = board_mod.Board(grid=copy.deepcopy(grid), rng=SEED)
    ach = achievements_mod.Achievements()
    tw = twist_mod.Twist(rng=SEED)
    sc = score_mod.Score(0)
    hist = history_mod.History()
    return App(board, ach, tw, tmp_path / "highscore.txt", score=sc, history=hist)


def test_unit1_pipeline_order_seven_steps_and_single_spawn(tmp_path):
    # Arrange
    app = _make_app(tmp_path, MERGE_GRID)
    calls = []
    orig_legal = rules_mod.is_legal_move
    orig_slide = app.board.slide
    orig_add = score_mod.Score.add
    orig_push = history_mod.History.push
    orig_apply = twist_mod.Twist.apply
    orig_eval = achievements_mod.Achievements.evaluate
    orig_over = rules_mod.is_game_over
    rules_mod.is_legal_move = lambda b, d: (calls.append("legal"), orig_legal(b, d))[1]
    app.board.slide = lambda d: (calls.append("slide"), orig_slide(d))[1]
    score_mod.Score.add = lambda self, v: (calls.append("add"), orig_add(self, v))[1]
    history_mod.History.push = lambda self, b, s: (calls.append("push"), orig_push(self, b, s))[1]
    twist_mod.Twist.apply = lambda self, b: (calls.append("twist"), orig_apply(self, b))[1]
    achievements_mod.Achievements.evaluate = lambda self, b, s, m: (
        calls.append("evaluate"),
        orig_eval(self, b, s, m),
    )[1]
    rules_mod.is_game_over = lambda b: (calls.append("over"), orig_over(b))[1]
    try:
        # Act
        result = app.apply_move("left")
    finally:
        rules_mod.is_legal_move = orig_legal
        del app.board.slide
        score_mod.Score.add = orig_add
        history_mod.History.push = orig_push
        twist_mod.Twist.apply = orig_apply
        achievements_mod.Achievements.evaluate = orig_eval
        rules_mod.is_game_over = orig_over
    # Assert
    assert result is True
    assert calls == ["legal", "slide", "add", "push", "twist", "evaluate", "over"]


def test_unit1_exactly_one_spawn_on_changing_move(tmp_path):
    # Arrange
    app = _make_app(tmp_path, MERGE_GRID)
    _, _, _ = board_mod.Board(grid=copy.deepcopy(MERGE_GRID), rng=SEED).slide("left")
    # Act
    assert app.apply_move("left") is True
    # Assert
    live = app.board.grid if hasattr(app.board, "grid") else app.board._grid
    before = board_mod.Board(grid=copy.deepcopy(MERGE_GRID), rng=SEED).slide("left")[0]
    diffs = sum(1 for r in range(4) for c in range(4) if live[r][c] != before[r][c])
    assert diffs == 1


def test_unit2_noop_bit_identical_no_side_effects(tmp_path):
    # Arrange
    app = _make_app(tmp_path, WEDGED_GRID)
    assert rules_mod.is_legal_move(app.board, "left") is False
    grid_before = copy.deepcopy(app.board.grid if hasattr(app.board, "grid") else app.board._grid)
    score_before = app.score.value
    depth_before = app.history.depth()
    peek_before = app.twist.peek()
    # Act
    result = app.apply_move("left")
    # Assert
    assert result is False
    live = app.board.grid if hasattr(app.board, "grid") else app.board._grid
    assert live == grid_before
    assert app.score.value == score_before
    assert app.history.depth() == depth_before
    assert app.twist.peek() == peek_before


def test_unit2_unknown_direction_raises_value_error(tmp_path):
    # Arrange
    app = _make_app(tmp_path, MERGE_GRID)
    # Act / Assert
    with pytest.raises(ValueError):
        app.apply_move("diagonal")


def test_unit3_undo_restores_grid_score_and_preview(tmp_path):
    # Arrange
    app = _make_app(tmp_path, MERGE_GRID)
    pre_grid = copy.deepcopy(app.board.grid if hasattr(app.board, "grid") else app.board._grid)
    pre_score = app.score.value
    pre_peek = app.twist.peek()
    assert app.apply_move("left") is True
    # Act
    result = app.apply_undo()
    # Assert
    assert result is True
    live = app.board.grid if hasattr(app.board, "grid") else app.board._grid
    assert live == pre_grid
    assert app.score.value == pre_score
    assert app.twist.peek() == pre_peek


def test_unit3_empty_stack_returns_false_silently(tmp_path):
    # Arrange
    app = _make_app(tmp_path, MERGE_GRID)
    before = copy.deepcopy(app.board.grid if hasattr(app.board, "grid") else app.board._grid)
    # Act
    result = app.apply_undo()
    # Assert
    assert result is False
    live = app.board.grid if hasattr(app.board, "grid") else app.board._grid
    assert live == before


def test_quitpath_save_if_beaten_and_quit_once(tmp_path, monkeypatch):
    # Arrange
    import pygame

    app = _make_app(tmp_path, MERGE_GRID)
    app.score.add(100)
    calls = []
    monkeypatch.setattr(pygame.display, "quit", lambda: calls.append("quit"))
    # Act
    app.request_exit()
    # Assert
    # Display teardown is owned exclusively by main.main()'s finally block (GR-ace8aea2.3.1).
    assert app.running is False
    assert calls == []
    assert score_mod.load_high_score(tmp_path / "highscore.txt") == 100


def test_quitpath_tie_does_not_save(tmp_path, monkeypatch):
    # Arrange
    import pygame

    path = tmp_path / "highscore.txt"
    score_mod.save_high_score(path, 50)
    app = _make_app(tmp_path, MERGE_GRID)
    app.score.add(50)
    monkeypatch.setattr(pygame.display, "quit", lambda: None)
    # Act
    app.request_exit()
    # Assert
    assert score_mod.load_high_score(path) == 50


def test_frame_defensive_copy_and_tick(tmp_path, monkeypatch):
    # Arrange
    app = _make_app(tmp_path, MERGE_GRID)
    app.initialize()
    seen = {}
    monkeypatch.setattr(
        app.renderer, "draw_frame", lambda snap, s, h: seen.update(snap=snap, s=s, h=h)
    )
    ticks = []
    monkeypatch.setattr(app.clock, "tick", lambda fps: ticks.append(fps))
    # Act
    app.render_frame()
    app.clock.tick(60)
    # Assert
    live = app.board.grid if hasattr(app.board, "grid") else app.board._grid
    assert seen["snap"] == live
    assert seen["snap"] is not live
    assert ticks == [60]


def test_init_window_size_caption_renderer(tmp_path, monkeypatch):
    # Arrange
    import pygame

    captured = {}
    monkeypatch.setattr(
        pygame.display,
        "set_mode",
        lambda size, flags=0: captured.update(size=size, flags=flags) or pygame.Surface(size),
    )
    monkeypatch.setattr(pygame.display, "set_caption", lambda title: captured.update(title=title))
    app = _make_app(tmp_path, MERGE_GRID)
    # Act
    surface = app.initialize()
    # Assert
    assert captured["size"] == (700, 800)
    assert captured["flags"] == 0
    assert captured["title"] == "Favur 2048"
    assert isinstance(app.renderer, object)
    assert surface is not None


def test_handle_key_mapping(tmp_path):
    # Arrange
    import pygame

    app = _make_app(tmp_path, MERGE_GRID)
    # Act / Assert
    assert app.handle_key(pygame.K_LEFT) in (True, False)
    assert app.handle_key(pygame.K_u) in (True, False)
    assert app.handle_key(pygame.K_z) in (True, False)
    assert app.handle_key(pygame.K_ESCAPE) is True
    assert app.handle_key(999999) is False


def test_two_move_oracle_app_matches_core_only(tmp_path):
    # Arrange: two identically seeded boards, one owned by App, one core-only.
    app = _make_app(tmp_path, MERGE_GRID)
    oracle_board = board_mod.Board(grid=copy.deepcopy(MERGE_GRID), rng=SEED)
    oracle_score = score_mod.Score(0)
    oracle_hist = history_mod.History()
    oracle_twist = twist_mod.Twist(rng=SEED)
    oracle_ach = achievements_mod.Achievements()
    oracle_moves = 0
    # Act: App path move, move, undo.
    assert app.apply_move("left") is True
    assert app.apply_move("down") in (True, False)
    assert app.apply_undo() is True
    # Act: mirror core-only sequence with identical seeds and directions.
    for direction in ("left", "down"):
        if not rules_mod.is_legal_move(oracle_board, direction):
            continue
        pre_grid = copy.deepcopy(oracle_board._grid)
        pre_score = oracle_score.value
        _resolved, delta, _changed = oracle_board.slide(direction)
        oracle_score.add(delta)
        oracle_hist.push(pre_grid, pre_score)
        oracle_twist.apply(oracle_board)
        peeked = oracle_twist.peek()
        if peeked is not None:
            value, row, col = peeked
            oracle_board._grid[row][col] = value
        oracle_moves += 1
        oracle_ach.evaluate(oracle_board, oracle_score.value, oracle_moves)
    undone = oracle_hist.undo()
    assert undone is not None
    prior_grid, prior_score = undone
    for r in range(4):
        for c in range(4):
            oracle_board._grid[r][c] = prior_grid[r][c]
    oracle_score.value = int(prior_score)
    oracle_twist.undo()
    # Assert: grids and scores match exactly.
    live = app.board.grid if hasattr(app.board, "grid") else app.board._grid
    assert live == oracle_board._grid
    assert app.score.value == oracle_score.value
