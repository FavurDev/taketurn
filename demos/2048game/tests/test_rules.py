"""Legality and game-over suites for Rules. Headless, stdlib+pytest only."""

import copy
import random

from src.game.board import SIZE, Board
from src.game.rules import is_game_over, is_legal_move, legal_directions


def _canonical_grid():
    grid = [[0] * SIZE for _ in range(SIZE)]
    grid[0] = [2, 2, 4, 0, 0]
    return grid


def _dead_grid():
    return [[2 if (r + c) % 2 == 0 else 4 for c in range(SIZE)] for r in range(SIZE)]


def test_legality_round_trip_legal():
    # Arrange: board where slide changes the grid.
    board = Board(grid=_canonical_grid(), rng=random.Random(12345))
    snapshot = copy.deepcopy(board._grid)
    # Act: legality probe then real slide.
    legal = is_legal_move(board, "left")
    # Assert: legal True and slide changes the grid.
    assert legal is True
    resolved, _, changed = board.slide("left")
    assert changed is True
    assert resolved != snapshot


def test_legality_round_trip_illegal():
    # Arrange: dead board where slide changes nothing.
    board = Board(grid=_dead_grid(), rng=random.Random(12345))
    snapshot = copy.deepcopy(board._grid)
    empties_before = len(board.empty_cells())
    # Act: legality probe.
    legal = is_legal_move(board, "left")
    # Assert: False, bit-identical grid, no spawn performed.
    assert legal is False
    assert board._grid == snapshot
    assert len(board.empty_cells()) == empties_before


def test_game_over_false_with_empty():
    # Arrange: board with an empty cell.
    board = Board(grid=[[0] * SIZE for _ in range(SIZE)], rng=random.Random(12345))
    # Act: game-over query.
    flag = is_game_over(board)
    # Assert: False.
    assert flag is False


def test_game_over_false_with_pair_on_full():
    # Arrange: full board with one equal adjacent pair.
    grid = _dead_grid()
    grid[0][0] = 2
    grid[0][1] = 2
    board = Board(grid=grid, rng=random.Random(12345))
    # Act: game-over query.
    flag = is_game_over(board)
    # Assert: False.
    assert flag is False


def test_game_over_true_full_zero_merges():
    # Arrange: full board with zero merges.
    board = Board(grid=_dead_grid(), rng=random.Random(12345))
    assert board.possible_merges() == 0
    # Act: game-over query.
    flag = is_game_over(board)
    # Assert: True.
    assert flag is True


def test_legal_directions_dead_empty():
    # Arrange: dead board.
    board = Board(grid=_dead_grid(), rng=random.Random(12345))
    # Act: enumerate legal directions.
    directions = legal_directions(board)
    # Assert: empty list and False in every direction.
    assert directions == []
    for direction in ("up", "down", "left", "right"):
        assert is_legal_move(board, direction) is False
