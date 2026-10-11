"""Ghost marker suite: peek outline, None no-op, queue untouched (dummy drivers)."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import random

import pygame
import pytest

from src.game import palette
from src.game.achievements import Achievements
from src.game.app import App
from src.game.board import Board
from src.game.rendering import Renderer
from src.game.twist import Twist


def _make_renderer():
    pygame.init()
    surface = pygame.display.set_mode(palette.WINDOW_SIZE)
    return Renderer(surface), surface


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


@pytest.fixture()
def twist_board():
    # Arrange
    board = Board()
    board._grid = [[0] * 5 for _ in range(5)]
    board._grid[0][0] = 2
    board._grid[0][1] = 2
    twist = Twist(rng=random.Random(42))
    twist.apply(board)
    return twist, board


def test_peek_paints_outline_with_hint(renderer_pair, twist_board):
    # Arrange
    renderer, surface = renderer_pair
    twist, _board = twist_board
    peek = twist.peek()
    assert peek is not None
    _value, row, col = peek
    before = surface.copy()
    # Act
    renderer.draw_ghost(peek)
    # Assert
    rect = _tile_rect(row, col)
    changed = any(
        surface.get_at((x, y)) != before.get_at((x, y))
        for x in range(rect.x, rect.x + rect.width, 7)
        for y in (rect.y, rect.y + rect.height - 1)
    )
    assert changed


def test_none_peek_paints_nothing(renderer_pair):
    # Arrange
    renderer, surface = renderer_pair
    before = surface.copy()
    # Act
    renderer.draw_ghost(None)
    # Assert
    assert _pixels_equal(surface, before)


def test_draw_never_advances_queue(renderer_pair, twist_board):
    # Arrange
    renderer, _surface = renderer_pair
    twist, _board = twist_board
    peek_before = twist.peek()
    depth_before = len(twist._queue) if hasattr(twist, "_queue") else None
    describe_before = twist.describe()
    # Act
    renderer.draw_ghost(peek_before)
    renderer.draw_ghost(peek_before)
    renderer.draw_ghost(peek_before)
    # Assert
    assert twist.peek() == peek_before
    assert twist.describe() == describe_before
    if depth_before is not None:
        assert len(twist._queue) == depth_before


def test_out_of_range_peek_renders_nothing(renderer_pair, twist_board):
    # Arrange
    renderer, surface = renderer_pair
    twist, _board = twist_board
    peek_before = twist.peek()
    before = surface.copy()
    # Act
    renderer.draw_ghost((2, 9, 9))
    # Assert
    assert _pixels_equal(surface, before)
    assert twist.peek() == peek_before


def test_ghost_integration_with_app(tmp_path):
    # Arrange
    board = Board()
    board._grid = [[0] * 5 for _ in range(5)]
    board._grid[0][0] = 2
    board._grid[0][1] = 2
    twist = Twist(rng=random.Random(42))
    twist.apply(board)
    app = App(board, Achievements(), twist, tmp_path / "hs.txt")
    # Act
    changed = app.apply_move("left")
    peek = app.twist.peek()
    # Assert
    assert changed is True
    assert peek is None or (len(peek) == 3 and 0 <= peek[1] <= 4 and 0 <= peek[2] <= 4)
