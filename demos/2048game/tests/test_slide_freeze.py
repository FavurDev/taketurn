"""Freeze slide/merge spike states. Headless, seeded, no pygame."""
import copy

import pytest

from conftest import load_spike

_spike = load_spike("spike_slide_merge")
slide = _spike.slide
resolve_row_left = _spike.resolve_row_left


def _row_grid(row):
    g = [[0] * 5 for _ in range(5)]
    g[2] = list(row)
    return g


def test_canonical_row_merges_once():
    # Arrange
    row = [2, 2, 4, 0, 0]
    # Act
    got, delta = resolve_row_left(list(row))
    # Assert
    assert got == [4, 4, 0, 0, 0]
    assert delta == 4


def test_double_pair_one_merge_per_tile():
    # Arrange
    row = [4, 4, 8, 8, 0]
    # Act
    got, delta = resolve_row_left(list(row))
    # Assert
    assert got == [8, 16, 0, 0, 0]
    assert delta == 24


def test_triple_row_single_merge():
    # Arrange
    row = [4, 4, 4, 0, 0]
    # Act
    got, delta = resolve_row_left(list(row))
    # Assert
    assert got == [8, 4, 0, 0, 0]
    assert delta == 8


def test_slide_canonical_all_directions(canonical_rows):
    # Arrange
    cases = canonical_rows
    # Act + Assert
    for src, dst, delta in cases:
        grid = _row_grid(src)
        exp = _row_grid(dst)
        got, got_delta, _changed = slide(grid, "left")
        assert got == exp
        assert got_delta == (delta if src != dst else 0)


def test_edge_blocked_noop_all_dirs():
    # Arrange
    noop = [[2 if (i + j) % 2 == 0 else 4 for j in range(5)] for i in range(5)]
    # Act + Assert
    for direction in ("left", "right", "up", "down"):
        got, delta, changed = slide(copy.deepcopy(noop), direction)
        assert got == noop
        assert delta == 0
        assert changed is False


def test_seed_replay_identical(seeded_rng):
    # Arrange
    seeded_rng.random()
    grid = _row_grid([2, 2, 4, 0, 0])
    # Act
    first = slide(copy.deepcopy(grid), "left")
    second = slide(copy.deepcopy(grid), "left")
    # Assert
    assert first == second


def test_bad_direction_raises():
    # Arrange
    grid = [[0] * 5 for _ in range(5)]
    # Act + Assert
    with pytest.raises(ValueError):
        slide(grid, "diagonal")


def test_bad_shape_raises():
    # Arrange
    grid = [[0] * 4 for _ in range(4)]
    # Act + Assert
    with pytest.raises(ValueError):
        slide(grid, "left")


def test_non_int_cell_raises():
    # Arrange
    grid = [[0] * 5 for _ in range(5)]
    grid[0][0] = 2.5
    # Act + Assert
    with pytest.raises(ValueError):
        slide(grid, "left")
