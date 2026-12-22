"""Twist module: deterministic single-preview spawn queue."""

# CHANGELOG:
# - Phase 2 Sprint 3: Created Twist module (deterministic single-preview spawn queue with undo rewind).

from __future__ import annotations

import copy
import random


class Twist:
    """Hold one pending spawn preview with one-step rewind.

    Args:
        rng: None (fresh unseeded), int (seed once), or random.Random instance.
    """

    def __init__(self, rng: random.Random | int | None = None) -> None:
        if rng is None:
            self._rng = random.Random()
        elif isinstance(rng, int):
            self._rng = random.Random(rng)
        else:
            self._rng = rng
        self._pending: tuple[int, int, int] | None = None
        self._prior: tuple[int, int, int] | None = None
        self._has_prior = False

    def apply(self, board: object) -> None:
        """Advance the preview from live empty cells without mutating the grid.

        Args:
            board: Board state exposing empty_cells() in row-major order.
        """
        cells = board.empty_cells()  # type: ignore[union-attr]
        if not cells:
            return
        self._prior = copy.deepcopy(self._pending)
        self._has_prior = True
        idx = self._rng.randrange(len(cells))
        row, col = cells[idx]
        roll = self._rng.random()
        value = 2 if roll < 0.9 else 4
        self._pending = (value, row, col)

    def peek(self) -> tuple[int, int, int] | None:
        """Return an isolated copy of the pending preview.

        Returns:
            Copy of (value, row, col) triple, or None when empty.
        """
        if self._pending is None:
            return None
        return (self._pending[0], self._pending[1], self._pending[2])

    def describe(self) -> str:
        """Return the twist identity string.

        Returns:
            Exact text `spawn preview`.
        """
        return "spawn preview"

    def undo(self) -> None:
        """Rewind the preview one step; empty slot is a silent no-op."""
        if not self._has_prior:
            return
        self._pending = copy.deepcopy(self._prior)
        self._prior = None
        self._has_prior = False
