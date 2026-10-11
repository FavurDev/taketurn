"""TDD red-phase tests for Task 1 merged-cell diff plus fan-out (Phase 4 Sprint 1)."""

import copy
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from src.game import achievements as achievements_mod
from src.game import board as board_mod
from src.game import history as history_mod
from src.game import score as score_mod
from src.game import twist as twist_mod
from src.game.app import App

SEED = 1234

MERGE_GRID = [
    [2, 2, 0, 0, 0],
    [0, 0, 0, 0, 0],
    [0, 0, 0, 0, 0],
    [0, 0, 0, 0, 0],
    [0, 0, 0, 0, 0],
]

WEDGED_GRID = [
    [2, 4, 2, 4, 2],
    [4, 2, 4, 2, 4],
    [2, 4, 2, 4, 2],
    [4, 2, 4, 2, 4],
    [2, 4, 2, 4, 8],
]


def _make_app(tmp_path, grid):
    board = board_mod.Board(grid=copy.deepcopy(grid), rng=SEED)
    ach = achievements_mod.Achievements()
    tw = twist_mod.Twist(rng=SEED)
    sc = score_mod.Score(0)
    hist = history_mod.History()
    return App(board, ach, tw, tmp_path / "highscore.txt", score=sc, history=hist)


class _FakeRenderer:
    def __init__(self):
        self.calls = []

    def draw_frame(self, snapshot, score, best):
        self.calls.append(("draw_frame", copy.deepcopy(snapshot), score, best))

    def draw_flash(self, merged_cells, age):
        self.calls.append(("draw_flash", list(merged_cells), age))

    def draw_particles(self, merged_cells, age):
        self.calls.append(("draw_particles", list(merged_cells), age))

    def draw_hud(self, score, best, identity):
        self.calls.append(("draw_hud", score, best, identity))


def test_integration1_seeded_merge_latches_cells_and_delta(tmp_path):
    # Arrange
    app = _make_app(tmp_path, MERGE_GRID)
    app.renderer = _FakeRenderer()
    # Act
    assert app.apply_move("left") is True
    # Assert
    assert app.last_score_delta > 0
    assert app.merged_cells == [(0, 0)]
    app.render_frame()
    kinds = [c[0] for c in app.renderer.calls]
    assert kinds == ["draw_frame", "draw_flash", "draw_particles", "draw_hud"]
    live = app.board._grid
    assert app.renderer.calls[0][1] == live
    assert app.renderer.calls[0][1] is not live


def test_unit1_illegal_move_latches_empty_and_bit_identical(tmp_path):
    # Arrange
    app = _make_app(tmp_path, WEDGED_GRID)
    before = copy.deepcopy(app.board._grid)
    score_before = app.score.value
    # Act
    result = app.apply_move("left")
    # Assert
    assert result is False
    assert app.merged_cells == []
    assert app.last_score_delta == 0
    assert app.board._grid == before
    assert app.score.value == score_before
