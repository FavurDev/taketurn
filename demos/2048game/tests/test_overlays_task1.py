"""Task 1 red-phase overlay tests: toast fade, game-over veil, ghost marker."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import pygame
import pytest

from src.game import palette
from src.game.rendering import Renderer


def _make_renderer():
    pygame.init()
    surface = pygame.display.set_mode(palette.WINDOW_SIZE)
    return Renderer(surface), surface


def _snapshot(surface):
    return surface.copy()


def _pixels_equal(a, b):
    return pygame.image.tostring(a, "RGB") == pygame.image.tostring(b, "RGB")


def _tile_rect(row, col):
    x = palette.GRID_ORIGIN_X + col * (palette.TILE_SIZE + palette.GUTTER)
    y = palette.GRID_ORIGIN_Y + row * (palette.TILE_SIZE + palette.GUTTER)
    return pygame.Rect(x, y, palette.TILE_SIZE, palette.TILE_SIZE)


@pytest.fixture()
def renderer_pair():
    # Arrange
    renderer, surface = _make_renderer()
    yield renderer, surface
    pygame.quit()


def test_toast_newest_visible_at_0s(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast(["First", "Newest"], 0.0)
    # Assert
    assert not _pixels_equal(surface, before)


def test_toast_expired_at_3s_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast(["Newest"], 3.0)
    # Assert
    assert _pixels_equal(surface, before)


def test_toast_empty_list_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast([], 0.0)
    # Assert
    assert _pixels_equal(surface, before)


def test_toast_malformed_never_raises(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast("nope", 0.0)
    renderer.draw_toast(["Newest"], True)
    renderer.draw_toast(["Newest"], -1.0)
    # Assert
    assert _pixels_equal(surface, before)


def test_game_over_true_paints_veil(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_game_over(True)
    # Assert
    assert not _pixels_equal(surface, before)


def test_game_over_false_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_game_over(False)
    # Assert
    assert _pixels_equal(surface, before)


def test_ghost_peek_paints_outline(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    peek = (4, 1, 2)
    before = _snapshot(surface)
    # Act
    renderer.draw_ghost(peek)
    # Assert
    rect = _tile_rect(1, 2)
    border_changed = any(
        surface.get_at((x, y)) != before.get_at((x, y))
        for x in range(rect.x, rect.x + rect.width, 7)
        for y in (rect.y, rect.y + rect.height - 1)
    )
    assert border_changed


def test_ghost_none_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_ghost(None)
    # Assert
    assert _pixels_equal(surface, before)


def test_ghost_queue_untouched(renderer_pair):
    # Arrange
    renderer, _surface = renderer_pair
    peek = (2, 0, 0)
    snapshot = (peek[0], peek[1], peek[2])
    # Act
    renderer.draw_ghost(peek)
    renderer.draw_ghost(peek)
    # Assert
    assert peek == snapshot


def test_ghost_out_of_range_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_ghost((2, 9, 0))
    # Assert
    assert _pixels_equal(surface, before)
