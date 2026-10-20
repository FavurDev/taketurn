"""Task-scoped TDD red-phase tests for Task 2 latches plus reset_run."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import copy

from src.game import rules as rules_mod
from src.game.achievements import Achievements
from src.game.app import App
from src.game.board import Board
from src.game.history import History
from src.game.score import Score
from src.game.twist import Twist


def _make_app(tmp_path, grid=None, seed=7):
    board = Board(grid=grid, rng=seed) if grid is not None else Board(rng=seed)
    achievements = Achievements()
    twist = Twist(rng=seed)
    score = Score(0)
    history = History()
    path = tmp_path / "highscore.txt"
    path.write_text("0")
    return App(board, achievements, twist, path, score=score, history=history)


def _mergeable_grid():
    grid = [[0] * 4 for _ in range(4)]
    grid[0][0] = 2
    grid[0][1] = 2
    return grid


class _StubRenderer:
    def __init__(self):
        self.draw_game_over_called = False
        self.toast_args = None
        self.ghost_args = "unset"

    def draw_frame(self, *a):
        return None

    def draw_flash(self, *a):
        return None

    def draw_particles(self, *a):
        return None

    def draw_hud(self, *a):
        return None

    def draw_toast(self, names, elapsed):
        self.toast_args = (list(names), elapsed)

    def draw_game_over(self, flag):
        self.draw_game_over_called = bool(flag)

    def draw_ghost(self, peek):
        self.ghost_args = peek


class _StubClock:
    def __init__(self):
        self.args = []

    def tick(self, fps):
        self.args.append(fps)
        return 0


def test_seeded_unlock_latches_names_with_clock(tmp_path):
    # Arrange
    app = _make_app(tmp_path, grid=_mergeable_grid())
    # Act
    app.apply_move("left")
    # Assert
    assert app.toast_names == ["First Merge"]
    assert app.toast_elapsed_s == 0.0


def test_dead_board_latches_game_over(tmp_path):
    # Arrange
    app = _make_app(tmp_path, grid=_mergeable_grid())
    app.renderer = _StubRenderer()
    orig = rules_mod.is_game_over
    rules_mod.is_game_over = lambda b: True
    try:
        # Act
        app.apply_move("left")
        app.render_frame()
    finally:
        rules_mod.is_game_over = orig
    # Assert
    assert app.game_over is True
    assert getattr(app.renderer, "draw_game_over_called", False) is True


def test_newest_only_no_rereport(tmp_path):
    # Arrange
    grid = [[0] * 4 for _ in range(4)]
    grid[0][0] = 2
    grid[0][1] = 2
    grid[1][0] = 4
    grid[1][1] = 8
    app = _make_app(tmp_path, grid=grid)
    app.apply_move("left")
    before = list(app.toast_names)
    assert before != []
    # Act
    app.apply_move("right")
    # Assert
    assert app.toast_names == before
    assert app.toast_elapsed_s == 0.0


def test_r_on_dead_board_rebuilds(tmp_path):
    # Arrange
    app = _make_app(tmp_path, grid=_mergeable_grid())
    app.apply_move("left")
    app.game_over = True
    # Act
    import pygame

    assert app.handle_key(pygame.K_r) is True
    # Assert
    assert callable(app.reset_run)
    assert app.score.value == 0
    assert app.move_count == 0
    assert app.toast_names == []
    assert app.game_over is False
    assert len(app.history._entries) == 0
    assert app.twist.peek() is not None


def test_r_on_live_board_noop(tmp_path):
    # Arrange
    app = _make_app(tmp_path, grid=_mergeable_grid())
    before_grid = copy.deepcopy(app.board._grid)
    before_score = app.score.value
    # Act
    import pygame

    result = app.handle_key(pygame.K_r)
    # Assert
    assert result is False
    assert app.board._grid == before_grid
    assert app.score.value == before_score
    assert app.move_count == 0
    assert app.toast_elapsed_s == 0.0
    assert app.peek_hold is None
    assert callable(app.reset_run)


def test_seven_step_order_with_tick(tmp_path):
    # Arrange
    app = _make_app(tmp_path, grid=_mergeable_grid())
    calls: list[str] = []
    orig_legal = rules_mod.is_legal_move
    orig_over = rules_mod.is_game_over
    rules_mod.is_legal_move = lambda b, d: (calls.append("is_legal_move"), orig_legal(b, d))[1]
    orig_slide = app.board.slide
    app.board.slide = lambda d: (calls.append("slide"), orig_slide(d))[1]
    orig_add = app.score.add
    app.score.add = lambda v: (calls.append("score.add"), orig_add(v))[1]
    orig_push = app.history.push
    app.history.push = lambda g, s: (calls.append("history.push"), orig_push(g, s))[1]
    orig_apply = app.twist.apply
    app.twist.apply = lambda b: (calls.append("twist.apply"), orig_apply(b))[1]
    orig_eval = app.achievements.evaluate
    app.achievements.evaluate = lambda *a: (calls.append("evaluate"), orig_eval(*a))[1]
    rules_mod.is_game_over = lambda b: (calls.append("is_game_over"), orig_over(b))[1]
    app.clock = _StubClock()
    try:
        # Act
        app.apply_move("left")
        app.clock.tick(60)
    finally:
        rules_mod.is_legal_move = orig_legal
        rules_mod.is_game_over = orig_over
    # Assert
    assert calls == [
        "is_legal_move",
        "slide",
        "score.add",
        "history.push",
        "twist.apply",
        "evaluate",
        "is_game_over",
    ]
    assert app.clock.args == [60]


def test_illegal_move_short_circuits(tmp_path):
    # Arrange
    app = _make_app(tmp_path)
    app.board._grid = [[2 ** (r * 4 + c + 1) for c in range(4)] for r in range(4)]
    before_grid = copy.deepcopy(app.board._grid)
    before_toast = list(getattr(app, "toast_names", []))
    before_flag = app.game_over
    # Act
    result = app.apply_move("left")
    # Assert
    assert result is False
    assert app.board._grid == before_grid
    assert getattr(app, "toast_names", []) == before_toast
    assert app.game_over == before_flag
    assert app.merged_cells == []
    assert app.toast_elapsed_s == 0.0
    assert app.peek_hold is None
