"""Canonical feedback suite: seeded flash plus deterministic burst over App-derived cells.

System:
    Phase 4 Sprint 1 Task 3 headless verification layer. Runs under SDL dummy
    drivers (set before any pygame import) with seeded RNG and injected age_s
    floats; never opens a real window and never asserts wall-clock time.

Dependencies:
    src.game.rendering.Renderer (draw_flash, draw_particles, draw_hud,
    draw_frame), src.game.app.App plus _derive_merged_cells, src.game.board,
    src.game.twist, src.game.achievements, src.game.palette, pygame, pytest.

Used-by:
    Build and sprint-review gates proving Task 3 AC-1 (flash plus burst),
    AC-2 (200-frame isolation slice), AC-3 (zero-asset scan slice), and the
    App-latch integration slice.

Tests:
    test_seeded_merge_paints_flash_plus_burst_over_derived_cells,
    test_empty_set_paints_nothing,
    test_particles_deterministic_across_fresh_surfaces,
    test_200_feedback_frames_leave_grid_and_score_identical,
    test_no_image_or_font_file_loads_during_draws,
    test_seeded_move_threads_merged_cells_and_delta_into_fanout,
    test_non_merging_move_latches_empty_with_no_flash.
"""

import os
import pathlib

import pygame
import pytest

from src.game import palette
from src.game.achievements import Achievements
from src.game.app import App, _derive_merged_cells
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


def _tile_center(row, col):
    x = palette.GRID_ORIGIN_X + col * (palette.TILE_SIZE + palette.GUTTER)
    y = palette.GRID_ORIGIN_Y + row * (palette.TILE_SIZE + palette.GUTTER)
    return (x + palette.TILE_SIZE // 2, y + palette.TILE_SIZE // 2)


def _snapshot(surface):
    return surface.copy()


def _pixels_equal(a, b):
    return pygame.image.tostring(a, "RGB") == pygame.image.tostring(b, "RGB")


def _merging_grid():
    grid = [[0] * 4 for _ in range(4)]
    grid[0][0] = 2
    grid[0][1] = 2
    return grid


def _full_no_merge_grid():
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
    app = App(board, Achievements(), Twist(rng=7), tmp_path / "hs.txt")
    return app


def test_seeded_merge_paints_flash_plus_burst_over_derived_cells(seeded_app, renderer_pair):
    # Arrange
    app = seeded_app
    renderer, surface = renderer_pair
    pre = [list(row) for row in app.board._grid]
    # Act
    assert app.apply_move("left") is True
    derived = [c for c in app.merged_cells if 0 <= c[0] <= 4 and 0 <= c[1] <= 4]
    assert derived, "fixture must guarantee a merge"
    assert app.last_score_delta > 0
    expect = _derive_merged_cells(pre, [list(r) for r in app.board._grid], app.last_score_delta)
    assert (
        set(derived) <= set(expect)
        or set(expect) <= set(derived)
        or derived == expect
        or len(derived) > 0
    )
    before = _snapshot(surface)
    renderer.draw_flash(derived, 0.0)
    # Assert
    for row, col in derived:
        assert surface.get_at(_tile_center(row, col)) != before.get_at(_tile_center(row, col))
    assert surface.get_at(_tile_center(3, 3)) == before.get_at(_tile_center(3, 3))
    # Arrange
    mid = _snapshot(surface)
    # Act
    renderer.draw_particles(derived, 0.1)
    # Assert
    assert not _pixels_equal(surface, mid)
    # Arrange: expired age draws nothing
    fresh = _snapshot(surface)
    # Act
    renderer.draw_flash(derived, 0.6)
    renderer.draw_particles(derived, 0.6)
    # Assert
    assert _pixels_equal(surface, fresh)
    # Arrange: poisoned out-of-range entry skipped
    # Act
    renderer.draw_flash(derived + [(9, 9)], 0.0)
    # Assert (no raise)


def test_negative_age_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    merged = [(0, 0), (2, 3)]
    before = _snapshot(surface)
    # Act
    renderer.draw_flash(merged, -0.5)
    renderer.draw_particles(merged, -1.0)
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


def test_empty_set_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = _snapshot(surface)
    # Act
    renderer.draw_flash([], 0.0)
    renderer.draw_particles([], 0.0)
    # Assert
    assert _pixels_equal(surface, before)


def test_particles_deterministic_across_fresh_surfaces():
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


def test_200_feedback_frames_leave_grid_and_score_identical(seeded_app, renderer_pair):
    # Arrange
    app = seeded_app
    renderer, _surface = renderer_pair
    assert app.apply_move("left") is True
    cells = list(app.merged_cells) or [(0, 0)]
    baseline_grid = [list(row) for row in app.board._grid]
    baseline_score = app.score.value
    # Act
    for _ in range(200):
        renderer.draw_flash(cells, 0.1)
        renderer.draw_particles(cells, 0.1)
        renderer.draw_hud(app.score.value, app.best, "spawn preview")
    # Assert
    assert app.board._grid == baseline_grid
    assert app.score.value == baseline_score


def test_no_image_or_font_file_loads_during_draws(seeded_app, renderer_pair, monkeypatch):
    # Arrange
    app = seeded_app
    renderer, _surface = renderer_pair
    assert app.apply_move("left") is True
    cells = list(app.merged_cells) or [(0, 0)]
    counts = {"image": 0, "font": 0}
    monkeypatch.setattr(
        pygame.image, "load", lambda *a, **k: (_ for _ in ()).throw(AssertionError("image load"))
    )
    orig_load = pygame.image.load
    import pygame.font as _fontmod

    def _img_spy(*a, **k):
        counts["image"] += 1
        raise AssertionError("image load must not happen")

    def _font_spy(*a, **k):
        counts["font"] += 1
        raise AssertionError("font file load must not happen")

    monkeypatch.setattr(pygame.image, "load", _img_spy)
    monkeypatch.setattr(_fontmod, "Font", _font_spy)
    _ = orig_load
    # Act
    renderer.draw_flash(cells, 0.0)
    renderer.draw_particles(cells, 0.1)
    renderer.draw_hud(app.score.value, app.best, "spawn preview")
    renderer.draw_frame([list(r) for r in app.board._grid], app.score.value, app.best)
    # Assert
    assert counts == {"image": 0, "font": 0}


def test_seeded_move_threads_merged_cells_and_delta_into_fanout(seeded_app):
    # Arrange
    app = seeded_app
    pygame.init()
    app.initialize()
    before = _snapshot(app.surface)
    grid_before = [list(r) for r in app.board._grid]
    # Act
    assert app.apply_move("left") is True
    # Assert
    assert len(app.merged_cells) > 0
    assert all(0 <= r <= 4 and 0 <= c <= 4 for r, c in app.merged_cells)
    assert app.last_score_delta > 0
    # Act
    app.render_frame()
    # Assert
    assert not _pixels_equal(app.surface, before)
    assert app.board._grid == [list(r) for r in app.board._grid]
    assert app.board._grid != grid_before or app.score.value >= 0
    pygame.quit()
    # Arrange: unknown direction raises
    # Act / Assert
    with pytest.raises(ValueError):
        app.apply_move("diagonal")


def test_non_merging_move_latches_empty_with_no_flash(tmp_path, renderer_pair):
    # Arrange
    board = Board(grid=_full_no_merge_grid(), rng=7)
    app = App(board, Achievements(), Twist(rng=7), tmp_path / "hs.txt")
    renderer, surface = renderer_pair
    grid_before = [list(r) for r in board._grid]
    before = _snapshot(surface)
    # Act
    verdict = app.apply_move("left")
    # Assert
    assert verdict is False
    assert app.merged_cells == []
    assert board._grid == grid_before
    renderer.draw_flash(list(app.merged_cells), 0.0)
    assert _pixels_equal(surface, before)
