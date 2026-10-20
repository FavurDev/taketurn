"""TDD red-phase tests for Renderer plus static window (Phase 3 Sprint 1 Task 2).

AC mapping: AC-1 -> smoke; AC-2 -> handoff; AC-3+AC-6 -> isolation;
AC-4 -> zero-asset scan; AC-5 -> cache-once. All fail until rendering.py ships.
"""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import random

import pytest

from src.game import palette
from src.game.board import Board


@pytest.fixture
def seeded_board():
    # Arrange helper: live Board with two starting tiles, fixed seed.
    board = Board(rng=random.Random(12345))
    board.spawn_tile()
    board.spawn_tile()
    return board


def _snapshot(board):
    # Arrange helper: defensive row-copy snapshot.
    grid = [[board._grid[r][c] for c in range(4)] for r in range(4)]
    return [list(row) for row in grid]


def test_draw_frame_smoke_flips_once(seeded_board, monkeypatch):
    # Arrange
    import pygame
    from src.game.rendering import Renderer

    pygame.init()
    screen = pygame.display.set_mode(palette.WINDOW_SIZE)
    renderer = Renderer(screen)
    snapshot = _snapshot(seeded_board)
    flips = {"n": 0}
    real_flip = pygame.display.flip

    def counting_flip():
        flips["n"] += 1
        return real_flip()

    monkeypatch.setattr(pygame.display, "flip", counting_flip)
    # Act
    renderer.draw_frame(snapshot, 0, 0)
    # Assert
    assert flips["n"] == 1
    pygame.quit()


def test_snapshot_handoff_title_size_tiles(seeded_board):
    # Arrange
    import pygame
    from src.game.rendering import Renderer, run_static_window

    pygame.init()
    screen = pygame.display.set_mode(palette.WINDOW_SIZE)
    renderer = Renderer(screen)
    snapshot = _snapshot(seeded_board)
    # Act
    renderer.draw_frame(snapshot, 0, 0)
    run_static_window()
    # Assert
    assert snapshot == _snapshot(seeded_board)
    assert palette.WINDOW_TITLE == "Favur 2048"
    assert palette.WINDOW_SIZE == (700, 800)
    assert sum(1 for r in snapshot for v in r if v != 0) == 2
    assert pygame.display.get_caption()[0] == "Favur 2048"
    assert pygame.display.get_surface().get_size() == (700, 800)
    pygame.quit()


def test_200_frame_isolation_core_untouched(seeded_board, monkeypatch):
    # Arrange
    import pygame
    from src.game.rendering import Renderer

    pygame.init()
    screen = pygame.display.set_mode(palette.WINDOW_SIZE)
    renderer = Renderer(screen)
    snapshot = _snapshot(seeded_board)
    before = [list(row) for row in snapshot]
    calls = {"slide": 0, "spawn": 0}
    monkeypatch.setattr(
        Board, "slide", lambda self, d: (_ for _ in ()).throw(AssertionError("slide called"))
    )
    monkeypatch.setattr(
        Board, "spawn_tile", lambda self: (_ for _ in ()).throw(AssertionError("spawn called"))
    )
    # Act
    for _ in range(200):
        renderer.draw_frame(snapshot, 0, 0)
    # Assert
    assert snapshot == before
    assert calls == {"slide": 0, "spawn": 0}
    pygame.quit()


def test_zero_asset_scan(seeded_board, monkeypatch):
    # Arrange
    import pygame
    from src.game.rendering import Renderer

    loads = []
    monkeypatch.setattr(
        pygame.image,
        "load",
        lambda *a, **k: (loads.append("image"), (_ for _ in ()).throw(AssertionError()))[1],
    )
    monkeypatch.setattr(
        pygame.font,
        "Font",
        lambda *a, **k: (loads.append("font"), (_ for _ in ()).throw(AssertionError()))[1],
    )
    pygame.init()
    screen = pygame.display.set_mode(palette.WINDOW_SIZE)
    renderer = Renderer(screen)
    values = [0, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048]
    grid = [[values[(r * 4 + c) % len(values)] for c in range(4)] for r in range(4)]
    # Act
    renderer.draw_frame(grid, 0, 0)
    # Assert
    assert loads == []
    pygame.quit()


def test_cache_once_sysfont_count_is_two(monkeypatch):
    # Arrange
    import pygame

    pygame.init()
    calls = {"n": 0}
    real_sysfont = pygame.font.SysFont

    def counting_sysfont(*a, **k):
        calls["n"] += 1
        return real_sysfont(*a, **k)

    monkeypatch.setattr(pygame.font, "SysFont", counting_sysfont)
    from src.game.rendering import Renderer

    screen = pygame.display.set_mode(palette.WINDOW_SIZE)
    # Act
    renderer = Renderer(screen)
    grid = [[0] * 4 for _ in range(4)]
    for _ in range(3):
        renderer.draw_frame(grid, 0, 0)
    # Assert
    assert calls["n"] == 2
    pygame.quit()
