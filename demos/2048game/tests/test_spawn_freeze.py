"""Freeze spawn determinism. Headless, seeded RNG only, no pygame."""

import random

import pytest

from conftest import load_spike

_spike = load_spike("spike_spawn_determinism")
spawn_tile = _spike.spawn_tile


def test_1000_spawn_distribution(seeded_rng):
    # Arrange
    rng = random.Random(12345)
    twos = 0
    fours = 0
    # Act
    for i in range(1000):
        empties = [(r, c) for r in range(4) for c in range(4) if (r + c + i) % 3 != 0] or [(0, 0)]
        _, _, value = spawn_tile(rng, empties)
        if value == 2:
            twos += 1
        else:
            fours += 1
    # Assert
    assert 870 <= twos <= 930
    assert 70 <= fours <= 130


def test_spawn_lands_on_empty_cell(seeded_rng):
    # Arrange
    empties = [(0, 0), (2, 3), (3, 3)]
    # Act
    row, col, value = spawn_tile(seeded_rng, empties)
    # Assert
    assert (row, col) in empties
    assert value in (2, 4)


def test_getstate_setstate_200_replay():
    # Arrange
    rng = random.Random(12345)
    empties = [(r, c) for r in range(4) for c in range(4)]
    for _ in range(50):
        spawn_tile(rng, empties)
    saved = rng.getstate()
    # Act
    first = [spawn_tile(rng, empties) for _ in range(200)]
    rng.setstate(saved)
    second = [spawn_tile(rng, empties) for _ in range(200)]
    # Assert
    assert first == second


def test_spawn_empty_raises(seeded_rng):
    # Arrange
    # Act + Assert
    with pytest.raises(ValueError):
        spawn_tile(seeded_rng, [])
