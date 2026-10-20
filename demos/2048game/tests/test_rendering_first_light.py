"""Dummy-driver frame suite proving shipped Renderer output (Phase 3 Sprint 1 Task 3)."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import random

import pytest

from src.game import palette
from src.game.board import Board


@pytest.fixture
def seeded_board():
    board = Board(rng=random.Random(12345))
    board.spawn_tile()
    board.spawn_tile()
    return board


def snapshot_of(board):
    return [list(row) for row in board._grid]


def tile_center(row, col):
    x = palette.GRID_ORIGIN_X + col * (palette.TILE_SIZE + palette.GUTTER) + palette.TILE_SIZE // 2
    y = palette.GRID_ORIGIN_Y + row * (palette.TILE_SIZE + palette.GUTTER) + palette.TILE_SIZE // 2
    return (x, y)


def display_surface():
    import pygame

    pygame.init()
    return pygame.display.set_mode(palette.WINDOW_SIZE)


def test_full_frame_draws_700x800_and_flips_once(seeded_board, monkeypatch):
    # Arrange
    import pygame

    from src.game.rendering import Renderer

    screen = display_surface()
    renderer = Renderer(screen)
    snapshot = snapshot_of(seeded_board)
    before = [list(row) for row in snapshot]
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
    assert screen.get_size() == (700, 800)
    assert snapshot == before
    pygame.quit()


def test_per_value_tiles_carry_distinct_fills(monkeypatch):
    # Arrange
    import pygame

    from src.game.rendering import Renderer, resolve_tile_style

    screen = display_surface()
    renderer = Renderer(screen)
    values = [0, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048]
    grid = [[values[(r * 4 + c) % len(values)] for c in range(4)] for r in range(4)]
    # Act
    renderer.draw_frame(grid, 0, 0)
    # Assert
    seen = {}
    inset = palette.TILE_SIZE // 2 - 6
    for r in range(4):
        for c in range(4):
            expected_fill, _ = resolve_tile_style(grid[r][c])
            cx, cy = tile_center(r, c)
            sampled = tuple(screen.get_at((cx - inset, cy - inset))[:3])
            assert sampled == tuple(expected_fill), f"fill mismatch at {(r, c)}"
            if grid[r][c] != 0:
                assert tuple(expected_fill) != tuple(palette.EMPTY_CELL)
                seen.setdefault(grid[r][c], tuple(expected_fill))
    assert len(seen) == 11
    assert len(set(seen.values())) == 11
    pygame.quit()


def test_numerals_centered_on_occupied_and_absent_on_empty(seeded_board):
    # Arrange
    import pygame

    from src.game.rendering import Renderer, resolve_tile_style

    screen = display_surface()
    renderer = Renderer(screen)
    snapshot = snapshot_of(seeded_board)
    # Act
    renderer.draw_frame(snapshot, 0, 0)
    # Assert
    for r in range(4):
        for c in range(4):
            fill, _ = resolve_tile_style(snapshot[r][c])
            cx, cy = tile_center(r, c)
            half = palette.TILE_SIZE // 2 - 4
            colors = set()
            for dx in range(-half, half + 1, 4):
                for dy in range(-half, half + 1, 4):
                    colors.add(tuple(screen.get_at((cx + dx, cy + dy))[:3]))
            if snapshot[r][c] != 0:
                assert len(colors) >= 2
                assert tuple(fill) in colors
            else:
                assert colors == {tuple(fill)}
    pygame.quit()


def test_200_frame_redraw_leaves_source_bit_identical(seeded_board, monkeypatch):
    # Arrange
    import pygame

    from src.game.rendering import Renderer

    screen = display_surface()
    renderer = Renderer(screen)
    snapshot = snapshot_of(seeded_board)
    before = [list(row) for row in snapshot]
    board_before = snapshot_of(seeded_board)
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
    assert snapshot_of(seeded_board) == board_before
    pygame.quit()


def test_zero_image_and_font_file_loads(monkeypatch):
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
    screen = display_surface()
    renderer = Renderer(screen)
    values = [0, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048]
    coverage = [[values[(r * 4 + c) % len(values)] for c in range(4)] for r in range(4)]
    empty = [[0] * 4 for _ in range(4)]
    # Act
    renderer.draw_frame(coverage, 10, 20)
    renderer.draw_frame(empty, 0, 0)
    # Assert
    assert loads == []
    pygame.quit()
