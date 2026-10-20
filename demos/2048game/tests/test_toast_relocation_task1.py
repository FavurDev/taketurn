"""Toast relocation TDD red-phase tests (Phase 5 Sprint 1 Task 1)."""

import os
import pathlib
import random

import pygame
import pytest

from src.game import palette
from src.game.rendering import Renderer

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

GAME_ROOT = pathlib.Path(__file__).resolve().parents[1]

EXPECTED_ANCHOR = (20, 82, 660, 32)


def _make_renderer():
    pygame.init()
    surface = pygame.display.set_mode(palette.WINDOW_SIZE)
    return Renderer(surface), surface


def _snapshot(surface):
    return surface.copy()


def _pixels_equal(a, b):
    return pygame.image.tostring(a, "RGB") == pygame.image.tostring(b, "RGB")


def _cell_rects():
    rects = []
    for r in range(palette.GRID_ROWS):
        for c in range(palette.GRID_COLS):
            x = palette.GRID_ORIGIN_X + c * (palette.TILE_SIZE + palette.GUTTER)
            y = palette.GRID_ORIGIN_Y + r * (palette.TILE_SIZE + palette.GUTTER)
            rects.append(pygame.Rect(x, y, palette.TILE_SIZE, palette.TILE_SIZE))
    return rects


@pytest.fixture()
def renderer_pair():
    # Arrange
    renderer, surface = _make_renderer()
    yield renderer, surface
    pygame.quit()


def test_toast_relocation_visible_at_0s_names_newest(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast(["First", "Newest"], 0.0)
    # Assert
    assert not _pixels_equal(surface, before)
    assert renderer.get_toast_rect() == pygame.Rect(*EXPECTED_ANCHOR)


def test_toast_anchor_disjoint_from_all_cells(renderer_pair):
    # Arrange
    renderer, _ = renderer_pair
    # Act
    anchor = renderer.get_toast_rect()
    # Assert
    assert (anchor.x, anchor.y, anchor.width, anchor.height) == EXPECTED_ANCHOR
    assert anchor.bottom <= palette.GRID_ORIGIN_Y
    for cell in _cell_rects():
        assert not anchor.colliderect(cell)


def test_bottom_row_pixels_untouched_by_toast(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast(["Seeded"], 0.0)
    # Assert
    for col in range(palette.GRID_COLS):
        x = palette.GRID_ORIGIN_X + col * (palette.TILE_SIZE + palette.GUTTER)
        y = palette.GRID_ORIGIN_Y + 4 * (palette.TILE_SIZE + palette.GUTTER)
        assert surface.get_at((x + 5, y + 5)) == before.get_at((x + 5, y + 5))


def test_toast_expired_at_3s_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast(["Newest"], 3.0)
    mid = _snapshot(surface)
    renderer.draw_toast(["Newest"], 5.0)
    # Assert
    assert _pixels_equal(mid, before)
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


def test_toast_fade_midpoint_paints(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast(["Seeded"], 1.5)
    # Assert
    assert not _pixels_equal(surface, before)


def test_toast_signature_compatibility_two_and_three_arg(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_toast(["Seeded"], 0.0)
    two_arg_changed = not _pixels_equal(surface, before)
    renderer.draw_toast(["Seeded"], 0.0, ())
    # Assert
    assert two_arg_changed
    assert not _pixels_equal(surface, before)


def test_unlock_to_toast_integration_seeded(tmp_path):
    # Arrange
    rng = random.Random(7)
    _ = rng.random()
    from src.game.achievements import Achievements
    from src.game.app import App
    from src.game.board import Board
    from src.game.twist import Twist

    pygame.init()
    try:
        board = Board(rng=random.Random(7))
        achievements = Achievements()
        twist = Twist(rng=random.Random(7))
        app = App(
            board=board, achievements=achievements, twist=twist, high_score_path=tmp_path / "hs.txt"
        )
        screen = app.initialize()
        # Act
        moved = False
        for direction in ("left", "up", "right", "down"):
            if app.apply_move(direction):
                moved = True
                break
        before = screen.copy()
        if app.toast_names:
            app.renderer.draw_toast(list(app.toast_names), 0.0)
        changed_at_0 = not _pixels_equal(screen, before)
        snap = screen.copy()
        if app.toast_names:
            app.renderer.draw_toast(list(app.toast_names), 3.0)
        # Assert
        assert moved or not app.toast_names
        if app.toast_names:
            assert changed_at_0
            assert _pixels_equal(screen, snap)
    finally:
        pygame.quit()


def test_asset_scan_zero_loads():
    # Arrange
    # Act
    text = (GAME_ROOT / "src" / "game" / "rendering.py").read_text(encoding="utf-8")
    # Assert
    assert "pygame.image.load" not in text
    assert "pygame.font.Font(" not in text
    assert "open(" not in text or "font" not in text.lower().split("open(")[0][-200:]
