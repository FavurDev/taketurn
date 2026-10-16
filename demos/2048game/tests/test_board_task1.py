"""TDD red-phase tests for Board module (Phase 2 Sprint 1 Task 1)."""

import pathlib
import random

import pytest

from src.game.board import Board

GAME_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _grid_with_row(row):
    grid = [[0] * 4 for _ in range(4)]
    grid[0] = list(row)
    return grid


def _grid_for_direction(direction, row):
    # Arrange tiles on the pushing edge so the merge resolves toward it:
    # rows for left/right, columns for up/down (per BoardSlide column semantics).
    grid = [[0] * 4 for _ in range(4)]
    if direction in ("left", "right"):
        grid[0] = list(row)
    else:
        for r, v in enumerate(row):
            grid[r][0] = v
    return grid


@pytest.mark.parametrize("direction", ["left", "right", "up", "down"])
def test_canonical_row_all_directions(direction):
    # Arrange
    board = Board(grid=_grid_for_direction(direction, [2, 2, 4, 0]), rng=random.Random(12345))
    # Act
    grid, delta, changed = board.slide(direction)
    # Assert
    assert delta == 4
    assert changed is True
    flat = [v for r in grid for v in r if v != 0]
    assert sorted(flat) == [4, 4]


@pytest.mark.parametrize("direction", ["left", "right", "up", "down"])
def test_double_merge_guard_all_directions(direction):
    # Arrange
    board = Board(grid=_grid_for_direction(direction, [4, 4, 8, 8]), rng=random.Random(12345))
    # Act
    grid, delta, changed = board.slide(direction)
    # Assert
    assert delta == 24
    assert changed is True
    flat = [v for r in grid for v in r if v != 0]
    assert sorted(flat) == [8, 16]


def test_one_merge_per_tile():
    # Arrange
    board = Board(grid=_grid_with_row([2, 2, 2, 0]), rng=random.Random(12345))
    # Act
    grid, delta, changed = board.slide("left")
    # Assert
    assert grid[0] == [4, 2, 0, 0]
    assert delta == 4
    assert changed is True


def test_noop_contract():
    # Arrange
    settled = [[4, 8, 16, 32]] + [[0] * 4 for _ in range(3)]
    board = Board(grid=settled, rng=random.Random(12345))
    # Act
    grid, delta, changed = board.slide("left")
    # Assert
    assert grid == settled
    assert delta == 0
    assert changed is False


def test_seeded_spawn_tolerance():
    # Arrange
    rng = random.Random(12345)
    twos = 0
    fours = 0
    # Act
    for _ in range(1000):
        board = Board(rng=rng)
        for r in range(4):
            for c in range(4):
                if (r, c) != (0, 0):
                    board._grid[r][c] = 2
        _, _, value = board.spawn_tile()
        if value == 2:
            twos += 1
        else:
            fours += 1
    # Assert
    assert 870 <= twos <= 930
    assert 70 <= fours <= 130


def test_bad_direction_raises():
    # Arrange
    board = Board(rng=random.Random(12345))
    # Act / Assert
    with pytest.raises(ValueError):
        board.slide("CENTRAL")
    with pytest.raises(ValueError):
        board.slide("Left")


def test_spawn_on_full_raises():
    # Arrange
    full = [[2] * 4 for _ in range(4)]
    board = Board(grid=full, rng=random.Random(12345))
    # Act / Assert
    with pytest.raises(ValueError):
        board.spawn_tile()
    assert board._grid == full


def test_purity_no_pygame_systemrandom():
    # Arrange
    path = GAME_ROOT / "src" / "game" / "board.py"
    # Act
    text = path.read_text(encoding="utf-8")
    # Assert
    assert "pygame" not in text
    assert "SystemRandom" not in text
