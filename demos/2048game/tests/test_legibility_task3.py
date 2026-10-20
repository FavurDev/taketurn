"""Dummy-driver legibility suite (Task 3 TDD red phase)."""

import inspect
import os
import pathlib

import pygame
import pytest

from src.game import palette
from src.game.rendering import Renderer

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

GAME_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _mk():
    pygame.init()
    s = pygame.display.set_mode(palette.WINDOW_SIZE)
    return Renderer(s), s


@pytest.fixture()
def rp():
    r, s = _mk()
    yield r, s
    pygame.quit()


def _grid():
    g = [[0] * 4 for _ in range(4)]
    g[0][0] = 2
    return g


def test_resting_button_fill_differs_from_empty_cell(rp):
    # Arrange
    r, s = rp
    r.set_button_state(None, None)
    # Act
    r.draw_frame(_grid(), 0, 0)
    rects = r.get_button_rects()
    # Assert
    for k, rect in rects.items():
        assert tuple(s.get_at(rect.center)[:3]) != tuple(palette.EMPTY_CELL), k


def test_hover_and_pressed_branches_preserved(rp):
    # Arrange
    r, s = rp
    # Act
    r.set_button_state("undo", None)
    r.draw_frame(_grid(), 0, 0)
    rects = r.get_button_rects()
    hover = tuple(s.get_at((rects["undo"].x + 5, rects["undo"].y + 5))[:3])
    r.set_button_state(None, "restart")
    r.draw_frame(_grid(), 0, 0)
    pressed = tuple(s.get_at((rects["restart"].x + 5, rects["restart"].y + 5))[:3])
    r.set_button_state(None, None)
    r.draw_frame(_grid(), 0, 0)
    resting = tuple(s.get_at((rects["undo"].x + 5, rects["undo"].y + 5))[:3])
    # Assert
    assert hover == tuple(palette.TILE_4)
    assert pressed == tuple(palette.GRID_BACKGROUND)
    assert hover != resting and pressed != resting


def test_empty_peek_renders_label_never_dash(rp):
    # Arrange
    r, s = rp
    # Act: paint empty slot for each malformed peek, sample slot-center pixels
    slot = pygame.Rect(r._origin_x + 440, 58, 200, 54)
    for peek in (None, (2, 0), (2, 9, 9), (True, 0, 0), ("x", 0, 0)):
        s.fill((1, 2, 3))
        before = s.copy()
        r.draw_hud(0, 0, "", peek)
        # Assert: slot region paints something (label/outline), never bare dash
        changed = any(
            s.get_at((x, y)) != before.get_at((x, y))
            for x in range(slot.x, slot.x + slot.width, 4)
            for y in range(slot.y, slot.y + slot.height, 4)
        )
        assert changed, peek
        src = (GAME_ROOT / "src" / "game" / "rendering.py").read_text()
        assert 'render("-", ' not in src and "render('-', " not in src, peek


def test_valid_peek_shows_numeral_swatch(rp):
    # Arrange
    r, s = rp
    # Act
    before = s.copy()
    r.draw_hud(4, 8, "", (4, 0, 0))
    # Assert
    slot = pygame.Rect(r._origin_x + 440, 58, 200, 54)
    assert tuple(s.get_at((slot.x + 5, slot.y + 5))[:3]) == tuple(palette.TILE_4)
    assert s.get_at(slot.center) != before.get_at(slot.center)


def test_flash_numerals_high_contrast_ink(rp):
    # Arrange
    r, s = rp
    snap = [[0] * 4 for _ in range(4)]
    snap[0][0] = 8
    # Act
    before = s.copy()
    r.draw_flash([(0, 0)], 0.0, snap)
    cx = r._origin_x + 0 * (r._tile_size + r._gutter) + r._tile_size // 2
    cy = r._origin_y + 0 * (r._tile_size + r._gutter) + r._tile_size // 2
    # Assert: flash paints highlight AND numeral ink is high-contrast TEXT_DARK
    assert s.get_at((cx, cy)) != before.get_at((cx, cy))
    src = (GAME_ROOT / "src" / "game" / "rendering.py").read_text()
    flash_body = src.split("def draw_flash")[1].split("def draw_particles")[0]
    assert "TEXT_DARK" in flash_body
    assert "TEXT_LIGHT" not in flash_body
    from src.game import palette as _pal

    def _lum(c):
        r, g, b = (v / 255.0 for v in c[:3])

        def _gamma(v):
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

        return 0.2126 * _gamma(r) + 0.7152 * _gamma(g) + 0.0722 * _gamma(b)

    hi = tuple(int(b + (w - b) * 1.0) for b, w in zip(_pal.TILE_2048, (255, 255, 255)))
    assert abs(_lum(hi) - _lum(_pal.TEXT_DARK)) > abs(_lum(hi) - _lum(_pal.TEXT_LIGHT))


def test_malformed_inputs_degrade_silently(rp):
    # Arrange
    r, _s = rp
    # Act / Assert (no raise)
    r.draw_flash(None, 0.0)
    r.draw_flash([], 0.0)
    r.draw_flash([(True, 0)], 0.0)
    r.draw_flash([(0, 0)], -1)
    r.draw_flash([(0, 0)], 9.9)
    r.draw_ghost(None)
    r.draw_ghost((2, 9, 9))
    r.draw_score_popup(0, [(1, 1)], 0.1)
    r.draw_hud("bad", None, 123)


def test_signatures_unchanged():
    # Arrange
    # Act
    h = list(inspect.signature(Renderer.draw_hud).parameters)
    f = list(inspect.signature(Renderer.draw_flash).parameters)
    g = list(inspect.signature(Renderer.draw_ghost).parameters)
    # Assert
    assert h == ["self", "score_value", "high_score", "identity", "peek"]
    assert f == ["self", "merged_cells", "age_s", "board_snapshot"]
    assert g == ["self", "peek"]


def test_zero_asset_loads_scan():
    # Arrange
    src = (GAME_ROOT / "src" / "game" / "rendering.py").read_text()
    # Act / Assert
    assert "image.load" not in src
    assert "pygame.font.Font(" not in src and "font.Font(" not in src


def test_popup_enlarged_and_nudge_thickened(rp):
    # Arrange
    r, s = rp
    # Act: popup paints pixels; ghost paints outline
    before = s.copy()
    r.draw_score_popup(8, [(1, 1)], 0.1)
    popup_changed = any(
        s.get_at((x, y)) != before.get_at((x, y))
        for x in range(0, 700, 7)
        for y in range(0, 800, 8)
    )
    mid = s.copy()
    r.draw_ghost((2, 2, 2))
    ghost_changed = any(
        s.get_at((x, y)) != mid.get_at((x, y)) for x in range(0, 700, 7) for y in range(0, 800, 8)
    )
    # Assert
    assert popup_changed and ghost_changed
    src = (GAME_ROOT / "src" / "game" / "rendering.py").read_text()
    ghost_body = src.split("def draw_ghost")[1].split("def run_static_window")[0]
    widths = [
        int(w) for w in __import__("re").findall(r"rect\(self\._screen,.*?,\s*(\d+)\)", ghost_body)
    ]
    assert widths and max(widths) > 4
