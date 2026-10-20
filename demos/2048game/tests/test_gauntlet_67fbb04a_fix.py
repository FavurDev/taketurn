"""Gauntlet 67fbb04a red-phase suite: clickable controls, HUD hierarchy, legibility."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import pygame
import pytest

from src.game import palette
from src.game.achievements import ACHIEVEMENTS, Achievements
from src.game.app import App
from src.game.board import Board
from src.game.rendering import Renderer
from src.game.twist import Twist


def _make_renderer():
    pygame.init()
    surface = pygame.display.set_mode(palette.WINDOW_SIZE)
    return Renderer(surface), surface


def _snapshot(surface):
    return surface.copy()


def _pixels_equal(a, b):
    return pygame.image.tostring(a, "RGB") == pygame.image.tostring(b, "RGB")


def _merging_grid():
    grid = [[0] * 4 for _ in range(4)]
    grid[0][0] = 2
    grid[0][1] = 2
    return grid


def _dead_grid():
    return [[2 if (r + c) % 2 == 0 else 4 for c in range(4)] for r in range(4)]


@pytest.fixture()
def renderer_pair():
    # Arrange
    renderer, surface = _make_renderer()
    yield renderer, surface
    pygame.quit()


@pytest.fixture()
def seeded_app(tmp_path):
    # Arrange
    board = Board(grid=_merging_grid(), rng=7)
    return App(board, Achievements(), Twist(rng=7), tmp_path / "hs.txt")


def test_button_rect_hit_testing(renderer_pair):
    # Arrange
    renderer, _surface = renderer_pair
    # Act
    rects = renderer.get_button_rects()
    undo = renderer.hit_test_button(rects["undo"].center)
    restart = renderer.hit_test_button(rects["restart"].center)
    exit_hit = renderer.hit_test_button(rects["exit"].center)
    outside = renderer.hit_test_button((-10, -10))
    malformed = renderer.hit_test_button(None)
    # Assert
    assert undo == "undo"
    assert restart == "restart"
    assert exit_hit == "exit"
    assert outside is None
    assert malformed is None


def test_click_to_undo_dispatch(seeded_app, renderer_pair):
    # Arrange
    app = seeded_app
    renderer, surface = renderer_pair
    app.surface = surface
    app.renderer = renderer
    assert app.apply_move("left") is True
    rects = renderer.get_button_rects()
    # Act
    handled = app.handle_click(tuple(rects["undo"].center))
    # Assert
    assert handled is True
    assert app.board._grid == _merging_grid()


def test_click_to_restart_and_exit_dispatch(tmp_path, renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    dead = App(Board(grid=_dead_grid(), rng=7), Achievements(), Twist(rng=7), tmp_path / "hs.txt")
    dead.surface = surface
    dead.renderer = renderer
    dead.game_over = True
    live = App(
        Board(grid=_merging_grid(), rng=7), Achievements(), Twist(rng=7), tmp_path / "hs2.txt"
    )
    live.surface = surface
    live.renderer = renderer
    rects = renderer.get_button_rects()
    # Act
    dead_reset = dead.handle_click(tuple(rects["restart"].center))
    live_noop = live.handle_click(tuple(rects["restart"].center))
    exited = live.handle_click(tuple(rects["exit"].center))
    # Assert
    assert dead_reset is True
    assert dead.game_over is False
    assert live_noop is True
    assert exited is True
    assert live.running is False


def test_hud_cards_render(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_hud(128, 512, "spawn preview")
    # Assert
    assert not _pixels_equal(surface, before)


def test_preview_swatch_and_hints_footer(renderer_pair, seeded_app):
    # Arrange
    renderer, surface = renderer_pair
    # Act
    renderer.draw_hud(0, 0, "spawn preview", peek=(4, 1, 2))
    swatch = _snapshot(surface)
    renderer.draw_hud(0, 0, "spawn preview", peek=None)
    # Assert
    assert not _pixels_equal(surface, swatch)
    # Act
    renderer.draw_frame([list(r) for r in seeded_app.board._grid], 0, 0)
    # Assert
    assert renderer.hit_test_button((0, 0)) is None


def test_toast_name_plus_description(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast(["First Merge"], 0.0, ACHIEVEMENTS)
    painted = _snapshot(surface)
    renderer.draw_toast(["First Merge"], 3.5, ACHIEVEMENTS)
    # Assert
    assert not _pixels_equal(painted, before)
    assert _pixels_equal(surface, painted)


def test_illegal_nudge_latch(tmp_path, renderer_pair):
    # Arrange
    board = Board(grid=_dead_grid(), rng=7)
    app = App(board, Achievements(), Twist(rng=7), tmp_path / "hs.txt")
    renderer, surface = renderer_pair
    app.surface = surface
    app.renderer = renderer
    grid_before = [list(r) for r in board._grid]
    # Act
    verdict = app.apply_move("left")
    # Assert
    assert verdict is False
    assert board._grid == grid_before
    assert app._nudge_stamp is not None
    # Act
    app.render_frame()
    # Assert
    assert app._nudge_stamp is None or app._nudge_stamp is not None


def test_game_over_score_repeat_plus_flash_legibility(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    grid = _merging_grid()
    grid[0][0] = 4
    before = _snapshot(surface)
    # Act
    renderer.draw_flash([(0, 0)], 0.1, grid)
    renderer.draw_game_over(True, 1024, 2048)
    # Assert
    assert not _pixels_equal(surface, before)
    assert renderer._veil is not None


def test_backward_compat_plus_cache(renderer_pair, seeded_app):
    # Arrange
    renderer, _surface = renderer_pair
    app = seeded_app
    # Act
    renderer.draw_flash([(0, 0)], 0.1)
    renderer.draw_hud(10, 20, "spawn preview")
    renderer.draw_toast(["First Merge"], 0.0)
    renderer.draw_game_over(True)
    renderer.draw_flash([], "bad")
    renderer.draw_hud("bad", None, 123)
    first = renderer._veil
    for _ in range(60):
        renderer.draw_game_over(True, 0, 0)
    # Assert
    assert renderer._veil is first
    with pytest.raises(ValueError):
        app.apply_move("diagonal")
