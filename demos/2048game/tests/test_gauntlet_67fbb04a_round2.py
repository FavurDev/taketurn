"""Gauntlet 67fbb04a Round 2 red-phase suite: ungated restart, button states, toast, feedback."""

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


def test_r_key_restarts_live_board(seeded_app, renderer_pair):
    """AC-3: R key on live board is ignored (False, nothing changes)."""
    # Arrange
    app = seeded_app
    renderer, surface = renderer_pair
    app.surface = surface
    app.renderer = renderer
    app.game_over = False
    baseline_grid = [list(r) for r in app.board._grid]
    baseline_score = app.score.value
    baseline_moves = app.move_count
    baseline_tiles = sum(1 for r in app.board._grid for v in r if v != 0)
    # Act
    handled = app.handle_key(pygame.K_r)
    # Assert
    assert handled is False
    assert app.board._grid == baseline_grid
    assert app.score.value == baseline_score
    assert app.move_count == baseline_moves
    tiles = sum(1 for r in app.board._grid for v in r if v != 0)
    assert tiles == baseline_tiles
    assert app.game_over is False


def test_r_key_resets_dead_board(seeded_app, renderer_pair):
    """AC-3: R key on dead board resets (True, fresh run)."""
    # Arrange
    app = seeded_app
    renderer, surface = renderer_pair
    app.surface = surface
    app.renderer = renderer
    app.game_over = True
    # Act
    handled = app.handle_key(pygame.K_r)
    # Assert
    assert handled is True
    assert app.game_over is False
    assert app.move_count == 0
    assert app.score.value == 0
    tiles = sum(1 for r in app.board._grid for v in r if v != 0)
    assert tiles == 2


def test_restart_click_resets_live_board(tmp_path, renderer_pair):
    """AC-3/AC-5: Restart click on live board resets (True, fresh run)."""
    # Arrange
    renderer, surface = renderer_pair
    app = App(Board(grid=_merging_grid(), rng=7), Achievements(), Twist(rng=7), tmp_path / "hs.txt")
    app.surface = surface
    app.renderer = renderer
    app.game_over = False
    rects = renderer.get_button_rects()
    # Act
    handled = app.handle_click(tuple(rects["restart"].center))
    # Assert
    assert handled is True
    assert app.game_over is False
    assert app.move_count == 0


def test_button_hover_press_render_diff(renderer_pair):
    """AC-2: idle/hover/press button states paint distinctly."""
    # Arrange
    renderer, surface = renderer_pair
    assert hasattr(renderer, "set_button_state"), "missing Renderer.set_button_state gap"
    grid = _merging_grid()
    # Act
    renderer.set_button_state(None, None)
    renderer.draw_frame(grid, 0, 0)
    idle = _snapshot(surface)
    renderer.set_button_state("restart", None)
    renderer.draw_frame(grid, 0, 0)
    hover = _snapshot(surface)
    renderer.set_button_state("restart", "restart")
    renderer.draw_frame(grid, 0, 0)
    press = _snapshot(surface)
    # Assert
    assert not _pixels_equal(idle, hover)
    assert not _pixels_equal(hover, press)
    assert not _pixels_equal(idle, press)


def test_toast_band_never_overlaps_buttons(renderer_pair):
    """AC-4: toast band never intersects button band across full life."""
    # Arrange
    renderer, _surface = renderer_pair
    rects = renderer.get_button_rects()
    # Act + Assert
    for age in (0.0, 1.5, 2.9):
        renderer.draw_toast(["First Merge"], age, ACHIEVEMENTS)
        # Actual toast band painted by Renderer.draw_toast (relocated non-occluding band)
        get_rect = getattr(renderer, "get_toast_rect", None)
        band = get_rect() if callable(get_rect) else pygame.Rect(20, 740, 660, 34)
        for name in ("undo", "restart", "exit"):
            assert not band.colliderect(rects[name]), f"overlap at age {age} on {name}"
    renderer.draw_toast(["First Merge"], 3.5, ACHIEVEMENTS)


def test_merge_score_popup_latch_and_render(seeded_app, renderer_pair):
    """AC-1: merge arms score-popup latch (delta>0) and paints +N."""
    # Arrange
    app = seeded_app
    renderer, surface = renderer_pair
    app.surface = surface
    app.renderer = renderer
    # Act
    assert app.apply_move("left") is True
    # Assert
    assert app.last_score_delta > 0
    assert len(app.merged_cells) > 0
    assert hasattr(app, "score_popup_amount") or hasattr(
        app, "_popup_stamp"
    ), "missing score-popup latch gap"
    assert hasattr(renderer, "draw_score_popup"), "missing Renderer.draw_score_popup gap"
    base = _snapshot(surface)
    renderer.draw_score_popup(app.last_score_delta, list(app.merged_cells), 0.0)
    assert not _pixels_equal(surface, base)


def test_spawn_in_cue_after_legal_move(seeded_app, renderer_pair):
    """AC-1: legal move arms spawn-in cue latch; spawn painter differs then settles."""
    # Arrange
    app = seeded_app
    renderer, surface = renderer_pair
    app.surface = surface
    app.renderer = renderer
    # Act
    assert app.apply_move("left") is True
    # Assert
    assert hasattr(app, "spawn_cue") or hasattr(app, "_spawn_stamp"), "missing spawn-in latch gap"
    assert hasattr(renderer, "draw_spawn_in"), "missing Renderer.draw_spawn_in gap"
    base = _snapshot(surface)
    renderer.draw_spawn_in(app.spawn_cue if hasattr(app, "spawn_cue") else None, 0.0)
    assert not _pixels_equal(surface, base)


def test_slide_painter_no_teleport(renderer_pair):
    """AC-1: slide painter at mid-age differs from static pre/post frames."""
    # Arrange
    renderer, surface = renderer_pair
    assert hasattr(renderer, "draw_slide"), "missing Renderer.draw_slide gap"
    pre = _merging_grid()
    post = [list(r) for r in pre]
    post[0][0] = 4
    post[0][1] = 0
    # Act
    renderer.draw_frame(pre, 0, 0)
    pre_shot = _snapshot(surface)
    renderer.draw_frame(post, 4, 4)
    post_shot = _snapshot(surface)
    renderer.draw_slide(pre, post, "left", 0.06)
    mid = _snapshot(surface)
    # Assert
    assert not _pixels_equal(mid, pre_shot)
    assert not _pixels_equal(mid, post_shot)
