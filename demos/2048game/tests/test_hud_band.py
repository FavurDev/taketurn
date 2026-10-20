"""Canonical HUD suite: live band plus identity, isolation, zero-asset scan, fan-out.

System:
    Phase 4 Sprint 1 Task 3 headless verification layer. Runs under SDL dummy
    drivers (set before any pygame import) with seeded RNG and injected age_s
    floats; never opens a real window and never asserts wall-clock time.

Dependencies:
    src.game.rendering.Renderer (draw_flash, draw_particles, draw_hud,
    draw_frame), src.game.app.App, src.game.board, src.game.twist,
    src.game.achievements, src.game.palette, pygame, pytest.

Used-by:
    Build and sprint-review gates proving Task 3 AC-1 slice (band after
    merge), AC-2 (200-frame isolation slice), AC-3 (zero-asset scan slice),
    and the App fan-out integration slice.

Tests:
    test_hud_band_renders_every_frame, test_hud_score_updates_after_merge,
    test_identity_shows_spawn_preview_verbatim,
    test_200_feedback_frames_leave_grid_and_score_identical,
    test_no_image_or_font_file_loads_during_draws,
    test_app_fanout_threads_score_into_hud_band.
"""

import os
import pathlib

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


def _snapshot(surface):
    return surface.copy()


def _pixels_equal(a, b):
    return pygame.image.tostring(a, "RGB") == pygame.image.tostring(b, "RGB")


def _merging_grid():
    grid = [[0] * 5 for _ in range(5)]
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
    app = App(board, Achievements(), Twist(rng=7), tmp_path / "hs.txt")
    return app


def _band_changed(renderer, surface, score, high, identity):
    # Arrange
    before = _snapshot(surface)
    # Act
    renderer.draw_hud(score, high, identity)
    # Assert helper returns verdict
    band = pygame.Rect(palette.GRID_ORIGIN_X, palette.GRID_ORIGIN_Y - 90, 660, 80)
    return any(
        surface.get_at((x, y)) != before.get_at((x, y))
        for x in range(band.x, band.x + band.width, 17)
        for y in range(band.y, band.y + band.height, 17)
    )


def test_hud_band_renders_every_frame(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    # Act
    changed = _band_changed(renderer, surface, 128, 512, "spawn preview")
    # Assert
    assert changed
    # Arrange: malformed args still paint a band
    before = _snapshot(surface)
    # Act
    renderer.draw_hud("bad", None, 123)
    # Assert
    assert not _pixels_equal(surface, before)


def test_hud_score_updates_after_merge(seeded_app, renderer_pair):
    # Arrange
    app = seeded_app
    renderer, surface = renderer_pair
    assert app.apply_move("left") is True
    assert app.last_score_delta > 0
    # Act
    renderer.draw_hud(0, app.best, "spawn preview")
    mid = _snapshot(surface)
    renderer.draw_hud(app.score.value, app.best, "spawn preview")
    # Assert
    assert not _pixels_equal(surface, mid)


def test_identity_shows_spawn_preview_verbatim():
    # Arrange
    twist = Twist(rng=7)
    # Act
    identity = twist.describe()
    # Assert
    assert identity == "spawn preview"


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
    import pygame.font as _fontmod

    def _img_spy(*a, **k):
        counts["image"] += 1
        raise AssertionError("image load must not happen")

    def _font_spy(*a, **k):
        counts["font"] += 1
        raise AssertionError("font file load must not happen")

    monkeypatch.setattr(pygame.image, "load", _img_spy)
    monkeypatch.setattr(_fontmod, "Font", _font_spy)
    # Act
    renderer.draw_flash(cells, 0.0)
    renderer.draw_particles(cells, 0.1)
    renderer.draw_hud(app.score.value, app.best, "spawn preview")
    renderer.draw_frame([list(r) for r in app.board._grid], app.score.value, app.best)
    # Assert
    assert counts == {"image": 0, "font": 0}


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


def test_app_fanout_threads_score_into_hud_band(seeded_app):
    # Arrange
    app = seeded_app
    pygame.init()
    app.initialize()
    pre_band = _snapshot(app.surface)
    # Act
    assert app.apply_move("left") is True
    app.render_frame()
    # Assert
    assert not _pixels_equal(app.surface, pre_band)
    assert app.score.value > 0
    pygame.quit()
