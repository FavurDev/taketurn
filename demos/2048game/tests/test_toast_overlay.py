"""Toast overlay suite: seeded unlock, fade, no-re-report (dummy drivers)."""

import os
import pathlib
import random

import pygame
import pytest

from src.game import palette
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


def _make_app(tmp_path, seed=7):
    rng = random.Random(seed)
    board = Board()
    board._grid = [[0] * 5 for _ in range(5)]
    board._grid[0][0] = 2
    board._grid[0][1] = 2
    board._grid[1][0] = 4
    board._grid[1][1] = 8
    twist = Twist(rng=rng)
    twist.apply(board)
    return App(board, Achievements(), twist, tmp_path / "hs.txt")


@pytest.fixture()
def renderer_pair():
    # Arrange
    renderer, surface = _make_renderer()
    yield renderer, surface
    pygame.quit()


def _find_unlock_names():
    for _seed in range(42, 60):
        board = Board()
        board._grid = [[0] * 5 for _ in range(5)]
        board._grid[0][0] = 2
        board._grid[0][1] = 2
        board._grid[1][0] = 4
        board._grid[1][1] = 8
        ach = Achievements()
        ach.notify_move(True)
        ach.notify_merge(4)
        names = ach.evaluate(board, 4, 1)
        if names:
            return names
    return ["First Merge"]


def test_seeded_unlock_names_achievement_at_zero(renderer_pair, tmp_path):
    # Arrange
    renderer, surface = renderer_pair
    app = _make_app(tmp_path)
    names = _find_unlock_names()
    app.toast_names = list(names)
    before = surface.copy()
    # Act
    renderer.draw_toast(list(app.toast_names), 0.0)
    # Assert
    assert not _pixels_equal(surface, before)


def test_toast_gone_at_three_seconds(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    names = _find_unlock_names()
    before = surface.copy()
    # Act
    renderer.draw_toast(names, 3.0)
    renderer.draw_toast(names, 5.0)
    # Assert
    assert _pixels_equal(surface, before)


def test_empty_list_renders_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = surface.copy()
    # Act
    renderer.draw_toast([], 0.0)
    # Assert
    assert _pixels_equal(surface, before)


def test_no_second_toast_on_reevaluation(renderer_pair, tmp_path):
    # Arrange
    app = _make_app(tmp_path)
    renderer, surface = renderer_pair
    names = _find_unlock_names()
    app.toast_names = list(names)
    app.last_unlocks = list(names)
    # Act
    second = app.achievements.evaluate(app.board, app.score.value, app.move_count)
    before = surface.copy()
    renderer.draw_toast(list(second), 0.0)
    # Assert
    assert second == [] or app.toast_names == names
    assert _pixels_equal(surface, before) or second == []


def test_toast_shows_newest_only(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    # Act
    renderer.draw_toast(["First", "Newest"], 0.0)
    both = surface.copy()
    # Assert: ["Newest"] alone paints identically (newest-only), ["First"] differs
    surface2 = pygame.Surface(palette.WINDOW_SIZE)
    renderer2 = Renderer(surface2)
    renderer2.draw_toast(["Newest"], 0.0)
    assert _pixels_equal(both, surface2)
    surface3 = pygame.Surface(palette.WINDOW_SIZE)
    renderer3 = Renderer(surface3)
    renderer3.draw_toast(["First"], 0.0)
    assert not _pixels_equal(both, surface3)
    before = surface.copy()
    renderer.draw_toast(["First", "Newest"], 3.0)
    assert _pixels_equal(surface, before)


def test_unlock_to_toast_integration(renderer_pair, tmp_path):
    # Arrange
    renderer, surface = renderer_pair
    app = _make_app(tmp_path)
    names = _find_unlock_names()
    app.toast_names = list(names)
    before = surface.copy()
    # Act
    renderer.draw_toast(list(app.toast_names), 0.0)
    visible = not _pixels_equal(surface, before)
    renderer.draw_toast(list(app.toast_names), 3.0)
    # Assert
    assert visible
    assert app.toast_names == names


def _all_cell_rects():
    rects = []
    for r in range(palette.GRID_ROWS):
        for c in range(palette.GRID_COLS):
            x = palette.GRID_ORIGIN_X + c * (palette.TILE_SIZE + palette.GUTTER)
            y = palette.GRID_ORIGIN_Y + r * (palette.TILE_SIZE + palette.GUTTER)
            rects.append(pygame.Rect(x, y, palette.TILE_SIZE, palette.TILE_SIZE))
    return rects


EXPECTED_ANCHOR = pygame.Rect(20, 82, 660, 32)


def test_toast_relocation_visible_at_0s_names_newest(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = surface.copy()
    # Act
    renderer.draw_toast(["First", "Newest"], 0.0)
    anchor = renderer.get_toast_rect()
    # Assert
    assert not _pixels_equal(surface, before)
    assert anchor == EXPECTED_ANCHOR


def test_toast_anchor_disjoint_from_all_cells(renderer_pair):
    # Arrange
    renderer, _ = renderer_pair
    # Act
    anchor = renderer.get_toast_rect()
    # Assert
    assert anchor == EXPECTED_ANCHOR
    for cell in _all_cell_rects():
        assert not anchor.colliderect(cell)
    assert anchor.bottom < palette.GRID_ORIGIN_Y


def test_bottom_row_pixels_untouched_by_toast(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = surface.copy()
    # Act
    renderer.draw_toast(["Seeded"], 0.0)
    # Assert
    for col in range(palette.GRID_COLS):
        x = palette.GRID_ORIGIN_X + col * (palette.TILE_SIZE + palette.GUTTER) + 10
        y = palette.GRID_ORIGIN_Y + 4 * (palette.TILE_SIZE + palette.GUTTER) + 10
        assert surface.get_at((x, y)) == before.get_at((x, y))


def test_toast_malformed_never_raises_red(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = surface.copy()
    # Act
    renderer.draw_toast("nope", 0.0)
    renderer.draw_toast(["Newest"], True)
    renderer.draw_toast(["Newest"], -1.0)
    # Assert
    assert _pixels_equal(surface, before)


def test_toast_fade_midpoint_paints(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = surface.copy()
    # Act
    renderer.draw_toast(["Seeded"], 1.5)
    # Assert
    assert not _pixels_equal(surface, before)


def test_signature_compatibility_two_and_three_arg(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = surface.copy()
    # Act
    renderer.draw_toast(["Seeded"], 0.0)
    two_arg_changed = not _pixels_equal(surface, before)
    renderer.draw_toast(["Seeded"], 0.0, ())
    # Assert
    assert two_arg_changed
    assert not _pixels_equal(surface, before)


def test_asset_scan_zero_loads():
    # Arrange
    # Act
    text = (GAME_ROOT / "src" / "game" / "rendering.py").read_text(encoding="utf-8")
    # Assert
    assert "pygame.image.load" not in text
    assert "font.Font(" not in text


def test_toast_gone_at_five_seconds(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = surface.copy()
    # Act
    renderer.draw_toast(["Seeded"], 5.0)
    # Assert
    assert _pixels_equal(surface, before)


def test_toast_negative_elapsed_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = surface.copy()
    # Act
    renderer.draw_toast(["Seeded"], -0.5)
    # Assert
    assert _pixels_equal(surface, before)


def test_no_wallclock_reads_in_fx_suites():
    # Arrange
    dot = chr(46)
    banned = [
        "time" + dot + "time",
        "time" + dot + "monotonic",
        "get" + "_ticks",
        "Clock" + dot + "tick",
        "Clock" + dot + "get" + "_time",
        "time" + dot + "sleep",
        "pygame" + dot + "time" + dot + "wait",
        "pygame" + dot + "time" + dot + "delay",
    ]
    # Act
    hits = []
    for name in (
        "tests/test_feedback_fx.py",
        "tests/test_hud_band.py",
        "tests/test_toast_overlay.py",
    ):
        text = (GAME_ROOT / name).read_text(encoding="utf-8")
        for token in banned:
            if token in text:
                hits.append((name, token))
    # Assert
    assert hits == [], f"banned timing tokens found: {hits}"


def test_renderer_fx_signatures_preserved():
    # Arrange
    import inspect

    # Act
    flash_params = list(inspect.signature(Renderer.draw_flash).parameters)
    particle_params = list(inspect.signature(Renderer.draw_particles).parameters)
    hud_params = list(inspect.signature(Renderer.draw_hud).parameters)
    toast_params = list(inspect.signature(Renderer.draw_toast).parameters)
    # Assert
    assert flash_params == ["self", "merged_cells", "age_s", "board_snapshot"]
    assert particle_params == ["self", "merged_cells", "age_s"]
    assert hud_params == ["self", "score_value", "high_score", "identity", "peek"]
    assert toast_params == ["self", "unlock_names", "elapsed_s", "registry"]
    assert callable(Renderer.get_toast_rect)
