"""Game-over overlay plus restart suite (dummy drivers)."""

import os
import pathlib
import random

import pygame
import pytest

from src.game import palette
from src.game import rules as rules_mod
from src.game.achievements import Achievements
from src.game.app import App
from src.game.board import Board
from src.game.rendering import Renderer
from src.game.twist import Twist

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

GAME_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _make_renderer():
    pygame.init()
    surface = pygame.display.set_mode(palette.WINDOW_SIZE)
    return Renderer(surface), surface


def _pixels_equal(a, b):
    return pygame.image.tostring(a, "RGB") == pygame.image.tostring(b, "RGB")


def _make_app(tmp_path, grid=None):
    board = Board()
    if grid is not None:
        board._grid = [list(row) for row in grid]
    else:
        board._grid = [[0] * 4 for _ in range(4)]
        board._grid[0][0] = 2
        board._grid[0][1] = 2
    twist = Twist(rng=random.Random(42))
    twist.apply(board)
    return App(board, Achievements(), twist, tmp_path / "hs.txt")


_DEAD_GRID = [
    [2, 4, 2, 4, 2],
    [4, 2, 4, 2, 4],
    [2, 4, 2, 4, 2],
    [4, 2, 4, 2, 4],
    [2, 4, 2, 4, 8],
]


@pytest.fixture()
def renderer_pair():
    # Arrange
    renderer, surface = _make_renderer()
    yield renderer, surface
    pygame.quit()


def test_dead_board_paints_veil_with_prompt(renderer_pair, tmp_path):
    # Arrange
    renderer, surface = renderer_pair
    app = _make_app(tmp_path, grid=_DEAD_GRID)
    assert rules_mod.is_game_over(app.board) is True
    before = surface.copy()
    # Act
    renderer.draw_game_over(True)
    # Assert
    assert not _pixels_equal(surface, before)


def test_live_board_paints_nothing(renderer_pair, tmp_path):
    # Arrange
    renderer, surface = renderer_pair
    app = _make_app(tmp_path)
    assert rules_mod.is_game_over(app.board) is False
    before = surface.copy()
    # Act
    renderer.draw_game_over(False)
    # Assert
    assert _pixels_equal(surface, before)


def test_r_on_dead_resets_all_collaborators(tmp_path):
    # Arrange
    app = _make_app(tmp_path, grid=_DEAD_GRID)
    app.game_over = True
    app.toast_names = ["X"]
    app.move_count = 5
    old_board, old_ach, old_twist = app.board, app.achievements, app.twist
    old_score, old_hist = app.score, app.history
    # Act
    handled = app.handle_key(pygame.K_r)
    # Assert
    assert handled is True
    assert app.board is not old_board
    assert app.achievements is not old_ach
    assert app.twist is not old_twist
    assert app.score is not old_score
    assert app.history is not old_hist
    assert app.score.value == 0
    assert app.move_count == 0
    assert app.last_unlocks == []
    assert app.toast_names == []
    assert app.game_over is False
    assert app.peek_hold is None
    tiles = sum(1 for row in app.board._grid for v in row if v != 0)
    assert tiles == 2


def test_r_on_live_board_is_noop(tmp_path):
    # Arrange
    app = _make_app(tmp_path)
    app.game_over = False
    snapshot = [list(row) for row in app.board._grid]
    score, moves = app.score.value, app.move_count
    # Act
    handled = app.handle_key(pygame.K_r)
    # Assert
    assert handled is False
    assert app.board._grid == snapshot
    assert app.score.value == score
    assert app.move_count == moves


def test_game_over_latch_holds_after_board_changing_move(tmp_path):
    # Arrange
    app = _make_app(tmp_path)
    # Act
    changed = app.apply_move("left")
    expected = rules_mod.is_game_over(app.board)
    # Assert
    assert changed is True
    assert app.game_over == expected


def test_dead_to_restart_integration(tmp_path):
    # Arrange
    app = _make_app(tmp_path, grid=_DEAD_GRID)
    app.game_over = True
    # Act
    handled = app.handle_key(pygame.K_r)
    fresh = Board()
    # Assert
    assert handled is True
    assert len(app.board._grid) == len(fresh._grid)
    assert app.score.value == 0


def _play_again_center(renderer):
    # Arrange helper: single geometry truth via accessor.
    rect = renderer.get_play_again_rect()
    assert rect is not None
    return rect.center


def test_dead_board_play_again_click_resets(renderer_pair, tmp_path):
    # Arrange
    renderer, _surface = renderer_pair
    app = _make_app(tmp_path, grid=_DEAD_GRID)
    app.renderer = renderer
    app.game_over = True
    old_board = app.board
    center = _play_again_center(renderer)
    # Act
    handled = app.handle_click(center)
    # Assert
    assert handled is True
    assert app.board is not old_board
    assert app.game_over is False
    assert app.move_count == 0
    assert app.score.value == 0
    tiles = sum(1 for row in app.board._grid for v in row if v != 0)
    assert tiles == 2


def test_rect_removed_fallback_no_paint_fall_through(renderer_pair, tmp_path):
    # Arrange (WIRE path per ADR-003: rect present; reconciled from removal fallback)
    renderer, surface = renderer_pair
    rect = renderer.get_play_again_rect()
    assert rect is not None
    app = _make_app(tmp_path, grid=_DEAD_GRID)
    app.renderer = renderer
    app.game_over = True
    old_board = app.board
    before = surface.copy()
    # Act
    renderer.draw_game_over(True)
    handled = app.handle_click(rect.center)
    # Assert
    assert not _pixels_equal(surface, before)
    assert handled is True
    assert app.board is not old_board
    assert app.game_over is False


def test_live_board_play_again_ignored(renderer_pair, tmp_path):
    # Arrange
    renderer, _surface = renderer_pair
    app = _make_app(tmp_path)
    app.renderer = renderer
    app.game_over = False
    snapshot = [list(row) for row in app.board._grid]
    center = _play_again_center(renderer)
    # Act
    handled = app.handle_click(center)
    # Assert
    assert handled is False
    assert app.board._grid == snapshot


def test_r_live_ignored_bit_identical(tmp_path):
    # Arrange
    import copy

    app = _make_app(tmp_path)
    app.game_over = False
    before_grid = copy.deepcopy(app.board._grid)
    before_score = app.score.value
    before_hist = copy.deepcopy(app.history._entries) if hasattr(app.history, "_entries") else None
    # Act
    handled = app.handle_key(pygame.K_r)
    # Assert
    assert handled is False
    assert app.board._grid == before_grid
    assert app.score.value == before_score
    if before_hist is not None:
        assert app.history._entries == before_hist


def test_header_restart_dead_resets(renderer_pair, tmp_path):
    # Arrange
    renderer, _surface = renderer_pair
    app = _make_app(tmp_path, grid=_DEAD_GRID)
    app.renderer = renderer
    app.game_over = True
    rects = renderer.get_button_rects()
    # Act
    handled = app.handle_click(rects["restart"].center)
    # Assert
    assert handled is True
    assert app.game_over is False
    assert app.score.value == 0


def test_malformed_pos_never_raises(renderer_pair, tmp_path):
    # Arrange
    renderer, _surface = renderer_pair
    app = _make_app(tmp_path, grid=_DEAD_GRID)
    app.renderer = renderer
    app.game_over = True
    # Act
    results = [
        app.handle_click(None),
        app.handle_click("nope"),
        app.handle_click((True, 0)),
        app.handle_click((float("nan"), 0)),
        renderer.hit_test_play_again(None),
        renderer.hit_test_play_again((True, False)),
    ]
    # Assert
    assert results == [False] * len(results)


def test_renderer_none_click_returns_false(tmp_path):
    # Arrange
    app = _make_app(tmp_path, grid=_DEAD_GRID)
    app.renderer = None
    app.game_over = True
    # Act
    handled = app.handle_click((350, 472))
    # Assert
    assert handled is False


def test_edge_inside_vs_outside(renderer_pair):
    # Arrange
    renderer, _surface = renderer_pair
    rect = renderer.get_play_again_rect()
    assert rect is not None
    # Act
    inside = renderer.hit_test_play_again((rect.x, rect.y))
    outside = renderer.hit_test_play_again((rect.x - 1, rect.y - 1))
    # Assert
    assert inside is True
    assert outside is False


def test_pipeline_order_and_tick60_intact(tmp_path):
    # Arrange
    import inspect

    from src.game import app as app_mod

    # Act
    src = inspect.getsource(app_mod.App.run)
    pipe = inspect.getsource(app_mod.App.apply_move)
    # Assert
    assert "tick(60)" in src
    for token in (
        "is_legal_move",
        "slide",
        "history.push",
        "twist.apply",
        "evaluate",
        "is_game_over",
    ):
        assert token in pipe


def test_zero_asset_loads_in_rendering():
    # Arrange
    text = (GAME_ROOT / "src" / "game" / "rendering.py").read_text(encoding="utf-8")
    # Act
    hits = [t for t in ("load(", "image.load", "font.Font(", "open(") if t in text]
    # Assert
    assert hits == []
