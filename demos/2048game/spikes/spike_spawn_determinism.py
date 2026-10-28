"""Throwaway spike module providing a deterministic 2048 tile spawn for the freeze tests; stdlib only."""

import random

TWO_PROBABILITY = 0.9
LOW_VALUE = 2
HIGH_VALUE = 4


def spawn_tile(rng: random.Random, empties: list[tuple[int, int]]) -> tuple[int, int, int]:
    """Choose one candidate cell and one tile value (2 or 4) deterministically.

    Args:
        rng: Injected random number generator; sole source of randomness.
        empties: Candidate (row, col) cells; never mutated.

    Returns:
        Tuple of (row, col, value) where value is 2 or 4.

    Raises:
        ValueError: When empties is empty, before any RNG draw.
    """
    if len(empties) == 0:
        raise ValueError("No empty cells available")
    index = rng.randrange(len(empties))
    row, col = empties[index]
    if rng.random() < TWO_PROBABILITY:
        value = LOW_VALUE
    else:
        value = HIGH_VALUE
    return row, col, value
