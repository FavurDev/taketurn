"""Task-scoped TDD red-phase tests for draw_flash, draw_particles, draw_hud."""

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


def _tile_center(row, col):
    x = palette.GRID_ORIGIN_X + col * (palette.TILE_SIZE + palette.GUTTER)
    y = palette.GRID_ORIGIN_Y + row * (palette.TILE_SIZE + palette.GUTTER)
    return (x + palette.TILE_SIZE // 2, y + palette.TILE_SIZE // 2)


def _snapshot(surface):
    return surface.copy()


def _pixels_equal(a, b):
    return pygame.image.tostring(a, "RGB") == pygame.image.tostring(b, "RGB")


# Arrange
@pytest.fixture()
def renderer_pair():
    # Arrange
    renderer, surface = _make_renderer()
    yield renderer, surface
    pygame.quit()


def test_flash_paints_highlight_over_merged_cells_at_fresh_age(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    merged = [(0, 0), (1, 1)]
    before = _snapshot(surface)
    # Act
    renderer.draw_flash(merged, 0.0)
    # Assert
    for row, col in merged:
        assert surface.get_at(_tile_center(row, col)) != before.get_at(_tile_center(row, col))
    assert surface.get_at(_tile_center(4, 4)) == before.get_at(_tile_center(4, 4))


def test_flash_and_particles_noop_on_empty_list(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_flash([], 0.0)
    renderer.draw_particles([], 0.0)
    # Assert
    assert _pixels_equal(surface, before)


def test_particles_deterministic_across_repeated_calls():
    # Arrange
    merged = [(0, 0), (2, 3)]
    pygame.init()
    s1 = pygame.display.set_mode(palette.WINDOW_SIZE)
    r1 = Renderer(s1)
    # Act
    r1.draw_particles(merged, 0.1)
    snap1 = _snapshot(s1)
    pygame.quit()
    pygame.init()
    s2 = pygame.display.set_mode(palette.WINDOW_SIZE)
    r2 = Renderer(s2)
    r2.draw_particles(merged, 0.1)
    snap2 = _snapshot(s2)
    pygame.quit()
    # Assert
    assert _pixels_equal(snap1, snap2)
    assert not hasattr(r1, "_particles") and not hasattr(r1, "particles")


def test_hud_renders_score_and_identity_verbatim(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    identity = "spawn preview"
    # Act
    renderer.draw_hud(128, 512, identity)
    # Assert
    band = pygame.Rect(palette.GRID_ORIGIN_X, palette.GRID_ORIGIN_Y - 90, 660, 80)
    changed = any(
        surface.get_at((x, y)) != before.get_at((x, y))
        for x in range(band.x, band.x + band.width, 17)
        for y in range(band.y, band.y + band.height, 17)
    )
    assert changed
    mid = _snapshot(surface)
    renderer.draw_hud(256, 512, identity)
    assert not _pixels_equal(surface, mid)
