"""Slide/merge, spawn tolerance, and replay suites for Board. Headless, stdlib+pytest only.

Contract: no pygame import here; SDL dummy drivers come from the shared
conftest. No wall-clock reads and no sleeps — determinism comes from fixed
seeds only. Production Board stays unseeded (rng=None); every test below
constructs Board with the DOCUMENTED_DEFAULT_SEED stream.
"""

import copy
import random

import pytest

from src.game.board import SIZE, Board

DOCUMENTED_DEFAULT_SEED = 12345


def embed_row_along_axis(input_row, direction):
    """Embed input row into a 5x5 grid along the slide axis."""
    grid = [[0] * SIZE for _ in range(SIZE)]
    if direction in ("left", "right"):
        grid[0] = list(input_row)
    elif direction in ("up", "down"):
        for r in range(SIZE):
            grid[r][0] = input_row[r]
    else:
        raise ValueError(f"Unknown direction {direction!r}")
    return grid


def extract_row_along_axis(grid, direction):
    """Extract resolved row from a 5x5 grid along the slide axis."""
    if direction in ("left", "right"):
        return list(grid[0])
    if direction in ("up", "down"):
        return [grid[r][0] for r in range(SIZE)]
    raise ValueError(f"Unknown direction {direction!r}")


def blocked_grid_for(direction):
    """Build the delta-0 orthogonal-pair-break grid for direction."""
    grid = [[0] * SIZE for _ in range(SIZE)]
    if direction in ("left", "right"):
        grid[0] = [0, 0, 2, 0, 0]
        grid[1] = [4, 0, 2, 0, 0] if direction == "left" else [0, 0, 2, 0, 4]
    elif direction in ("up", "down"):
        if direction == "up":
            grid[0] = [4, 0, 0, 0, 0]
            grid[2] = [2, 2, 0, 0, 0]
        else:
            grid[2] = [2, 2, 0, 0, 0]
            grid[4] = [4, 0, 0, 0, 0]
    else:
        raise ValueError(f"Unknown direction {direction!r}")
    return grid


def expected_blocked_grid_for(direction):
    """Expected resolved grid after sliding the blocked grid."""
    grid = [[0] * SIZE for _ in range(SIZE)]
    if direction == "left":
        grid[0] = [2, 0, 0, 0, 0]
        grid[1] = [4, 2, 0, 0, 0]
    elif direction == "right":
        grid[0] = [0, 0, 0, 0, 2]
        grid[1] = [0, 0, 0, 2, 4]
    elif direction == "up":
        grid[0] = [4, 2, 0, 0, 0]
        grid[1] = [2, 0, 0, 0, 0]
    elif direction == "down":
        grid[3] = [2, 0, 0, 0, 0]
        grid[4] = [4, 2, 0, 0, 0]
    else:
        raise ValueError(f"Unknown direction {direction!r}")
    return grid


CANONICAL_CASES = [
    ([2, 2, 4, 0, 0], [4, 4, 0, 0, 0], 4),
    ([4, 4, 8, 8, 0], [8, 16, 0, 0, 0], 24),
    ([4, 4, 4, 0, 0], [8, 4, 0, 0, 0], 8),
    ([2, 2, 2, 0, 0], [4, 2, 0, 0, 0], 4),
    ([8, 8, 16, 16, 0], [16, 32, 0, 0, 0], 48),
]

DIRECTIONS = ["left", "right", "up", "down"]


@pytest.mark.parametrize("direction", DIRECTIONS)
@pytest.mark.parametrize("input_row,expected_row,expected_delta", CANONICAL_CASES)
def test_canonical_rows_parametrized(direction, input_row, expected_row, expected_delta):
    # Arrange: board embedding input row along slide axis.
    grid = embed_row_along_axis(input_row, direction)
    board = Board(grid=grid, rng=random.Random(DOCUMENTED_DEFAULT_SEED))
    # Act: slide in the parametrized direction.
    resolved, delta, changed = board.slide(direction)
    # Assert: exact row, exact delta, changed True.
    if direction in ("right", "down"):
        mirror = {
            (4, 4, 0, 0, 0): [0, 0, 0, 4, 4],
            (8, 16, 0, 0, 0): [0, 0, 0, 8, 16],
            (8, 4, 0, 0, 0): [0, 0, 0, 4, 8],
            (4, 2, 0, 0, 0): [0, 0, 0, 2, 4],
            (16, 32, 0, 0, 0): [0, 0, 0, 16, 32],
        }
        expected = mirror[tuple(expected_row)]
    else:
        expected = expected_row
    assert extract_row_along_axis(resolved, direction) == expected
    assert delta == expected_delta
    assert changed is True


@pytest.mark.parametrize("direction", DIRECTIONS)
def test_edge_blocked_holds(direction):
    # Arrange: orthogonal-pair-break grid plus before counts.
    board = Board(grid=blocked_grid_for(direction), rng=random.Random(DOCUMENTED_DEFAULT_SEED))
    merges_before = board.possible_merges()
    empties_before = len(board.empty_cells())
    assert merges_before == 1
    # Act: slide toward the blocked edge.
    resolved, delta, changed = board.slide(direction)
    merges_after = board.possible_merges()
    empties_after = len(board.empty_cells())
    # Assert: exact delta, merge-count drop, empties unchanged, exact grid.
    assert changed is True
    assert delta == 0
    assert merges_after < merges_before
    assert merges_after == 0
    assert empties_after == empties_before
    assert resolved == expected_blocked_grid_for(direction)


@pytest.mark.parametrize("direction", DIRECTIONS)
def test_noop_contract(direction):
    # Arrange: settled grid where slide changes nothing.
    grid = [[2 if (r + c) % 2 == 0 else 4 for c in range(SIZE)] for r in range(SIZE)]
    board = Board(grid=grid, rng=random.Random(DOCUMENTED_DEFAULT_SEED))
    snapshot = copy.deepcopy(grid)
    # Act: slide with a non-changing direction.
    resolved, delta, changed = board.slide(direction)
    # Assert: bit-identical grid, 0 delta, False changed, settled counts.
    assert resolved == snapshot
    assert delta == 0
    assert changed is False
    assert board.empty_cells() == []
    assert len(board.empty_cells()) == 0
    assert board.possible_merges() == 0


def test_seeded_default_rerun_identical():
    # Arrange: two boards with the documented default seed.
    board_a = Board(grid=[[0] * SIZE for _ in range(SIZE)], rng=random.Random(DOCUMENTED_DEFAULT_SEED))
    board_b = Board(grid=[[0] * SIZE for _ in range(SIZE)], rng=random.Random(DOCUMENTED_DEFAULT_SEED))
    # Act: spawn N tiles on each, recording ordered triples.
    seq_a = []
    for _ in range(10):
        before = set(board_a.empty_cells())
        assert before, "board unexpectedly full before spawn"
        row, col, value = board_a.spawn_tile()
        assert (row, col) in before, "spawn landed on previously occupied cell"
        assert value in (2, 4)
        seq_a.append((row, col, value))
    seq_b = []
    for _ in range(10):
        before = set(board_b.empty_cells())
        assert before, "board unexpectedly full before spawn"
        row, col, value = board_b.spawn_tile()
        assert (row, col) in before, "spawn landed on previously occupied cell"
        assert value in (2, 4)
        seq_b.append((row, col, value))
    # Assert: identical ordered spawn triples.
    assert seq_a == seq_b


def test_spawn_tolerance_seeded_1000():
    # Arrange: empty board with fixed seed stream.
    seed = DOCUMENTED_DEFAULT_SEED
    board = Board(grid=[[0] * SIZE for _ in range(SIZE)], rng=random.Random(seed))
    twos = 0
    fours = 0
    # Act: 1000 spawns, resetting to empty when full (stream continues).
    for _ in range(1000):
        before = set(board.empty_cells())
        assert before, "board unexpectedly full before spawn"
        row, col, value = board.spawn_tile()
        assert (row, col) in before, "spawn landed on previously occupied cell"
        assert value in (2, 4)
        if value == 2:
            twos += 1
        else:
            fours += 1
        if not board.empty_cells():
            board = Board(grid=[[0] * SIZE for _ in range(SIZE)], rng=board._rng)
    # Assert: tolerance ranges inclusive.
    assert 870 <= twos <= 930
    assert 70 <= fours <= 130


def test_spawn_replay_getstate_setstate():
    # Arrange: capture RNG state, run N spawns recording sequence A.
    rng = random.Random(DOCUMENTED_DEFAULT_SEED)
    board = Board(grid=[[0] * SIZE for _ in range(SIZE)], rng=rng)
    saved_state = rng.getstate()
    seq_a = []
    for _ in range(10):
        seq_a.append(board.spawn_tile())
    # Act: restore state on a fresh board sharing a restored stream.
    rng2 = random.Random(DOCUMENTED_DEFAULT_SEED)
    rng2.setstate(saved_state)
    board2 = Board(grid=[[0] * SIZE for _ in range(SIZE)], rng=rng2)
    seq_b = [board2.spawn_tile() for _ in range(10)]
    # Assert: identical position-plus-value sequences.
    assert seq_a == seq_b
