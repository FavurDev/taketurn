"""Shared headless fixtures for Gauntlet freeze suite. Stdlib only, no pygame."""

import importlib.util
import os
import random
from pathlib import Path

import pytest

from src.game.board import Board

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

SPIKES_DIR = Path(__file__).resolve().parent.parent / "spikes"


def load_spike(name):
    """Load a spike module from spikes/ via importlib (not a package)."""
    path = SPIKES_DIR / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def seeded_rng():
    """Function-scoped seeded RNG (seed 12345)."""
    return random.Random(12345)


@pytest.fixture
def empty_grid():
    """Factory returning a fresh 5x5 zero grid."""
    def _make():
        return [[0] * 5 for _ in range(5)]
    return _make


@pytest.fixture
def canonical_rows():
    """Hand-worked row pairs (input -> expected output, delta)."""
    return [
        ([2, 2, 4, 0, 0], [4, 4, 0, 0, 0], 4),
        ([4, 4, 8, 8, 0], [8, 16, 0, 0, 0], 24),
        ([4, 4, 4, 0, 0], [8, 4, 0, 0, 0], 8),
    ]


@pytest.fixture
def empty_board():
    """Function-scope fresh 5x5 zero Board with injected Random(12345)."""
    return Board(grid=[[0] * 5 for _ in range(5)], rng=random.Random(12345))


def embed_row_along_axis(input_row, direction):
    """Embed input row into a 5x5 grid along the slide axis."""
    grid = [[0] * 5 for _ in range(5)]
    if direction == "left" or direction == "right":
        grid[0] = list(input_row)
    elif direction == "up" or direction == "down":
        for r in range(5):
            grid[r][0] = input_row[r]
    else:
        raise ValueError(f"Unknown direction {direction!r}")
    return grid


def extract_row_along_axis(grid, direction):
    """Extract resolved row from a 5x5 grid along the slide axis."""
    if direction == "left":
        return list(grid[0])
    if direction == "right":
        return list(grid[0])
    if direction == "up":
        return [grid[r][0] for r in range(5)]
    if direction == "down":
        return [grid[r][0] for r in range(5)]
    raise ValueError(f"Unknown direction {direction!r}")


@pytest.fixture
def full_dead_board():
    """Full 5x5 checkerboard 2/4 board with zero merges."""
    grid = [[2 if (r + c) % 2 == 0 else 4 for c in range(5)] for r in range(5)]
    return Board(grid=grid, rng=random.Random(12345))


@pytest.fixture
def full_pair_board():
    """Full 5x5 board with exactly one equal adjacent pair."""
    grid = [[2 if (r + c) % 2 == 0 else 4 for c in range(5)] for r in range(5)]
    grid[0][0] = 2
    grid[0][1] = 2
    return Board(grid=grid, rng=random.Random(12345))