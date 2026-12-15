"""Board module: 4x4 sliding-tile grid with slide/merge and seeded spawn."""

# CHANGELOG:
# - Sprint 1: Created Board with 5x5 grid, slide/merge and seeded spawn.
# - Phase 1 Sprint 3: Refactored grid from 5x5 to 4x4 per operator directive.

from __future__ import annotations

import random

SIZE = 4
EMPTY = 0
DIRECTIONS = ("up", "down", "left", "right")


class Board:
    """Own the 4x4 grid and injected RNG stream.

    Args:
        grid: Optional 4x4 list of ints (0 means empty); deep-copied.
        rng: None (fresh unseeded), int (seed), or random.Random instance.
    """

    def __init__(self, grid: list[list[int]] | None = None, rng: random.Random | int | None = None) -> None:
        if grid is None:
            self._grid: list[list[int]] = [[0] * SIZE for _ in range(SIZE)]
        else:
            self._grid = [list(row) for row in grid]
        if rng is None:
            self._rng = random.Random()
        elif isinstance(rng, int):
            self._rng = random.Random(rng)
        else:
            self._rng = rng

    @staticmethod
    def _compress_row_left(row: list[int]) -> tuple[list[int], int]:
        """Resolve one row leftwards with one-merge-per-tile.

        Args:
            row: List of 4 ints.

        Returns:
            Tuple of resolved row and row score delta.
        """
        compact = [v for v in row if v != 0]
        resolved: list[int] = []
        delta = 0
        i = 0
        while i < len(compact):
            if i + 1 < len(compact) and compact[i + 1] == compact[i]:
                merged = compact[i] * 2
                resolved.append(merged)
                delta += merged
                i += 2
            else:
                resolved.append(compact[i])
                i += 1
        while len(resolved) < SIZE:
            resolved.append(0)
        return resolved, delta

    def slide(self, direction: str) -> tuple[list[list[int]], int, bool]:
        """Slide the grid in the given direction.

        Args:
            direction: One of up, down, left, right (case-sensitive).

        Returns:
            Tuple of resolved grid (deep copy), score delta, changed flag.

        Raises:
            ValueError: If direction is unknown.
        """
        if direction not in DIRECTIONS:
            raise ValueError(f"Unknown direction {direction!r}; valid set: {', '.join(DIRECTIONS)}")
        before = [list(row) for row in self._grid]
        resolved: list[list[int]] = [[0] * SIZE for _ in range(SIZE)]
        total = 0
        if direction == "left":
            for r in range(SIZE):
                row, d = self._compress_row_left(self._grid[r])
                resolved[r] = row
                total += d
        elif direction == "right":
            for r in range(SIZE):
                rev = list(reversed(self._grid[r]))
                row, d = self._compress_row_left(rev)
                resolved[r] = list(reversed(row))
                total += d
        elif direction == "up":
            for c in range(SIZE):
                col = [self._grid[r][c] for r in range(SIZE)]
                new_col, d = self._compress_row_left(col)
                total += d
                for r in range(SIZE):
                    resolved[r][c] = new_col[r]
        else:  # down
            for c in range(SIZE):
                col = [self._grid[r][c] for r in range(SIZE - 1, -1, -1)]
                new_col, d = self._compress_row_left(col)
                total += d
                for i, r in enumerate(range(SIZE - 1, -1, -1)):
                    resolved[r][c] = new_col[i]
        changed = resolved != before
        if changed:
            self._grid = [list(row) for row in resolved]
        return [list(row) for row in resolved], total, changed

    def spawn_tile(self) -> tuple[int, int, int]:
        """Spawn a 2 (90%) or 4 (10%) tile in a uniform empty cell.

        Returns:
            Tuple of row, col, value.

        Raises:
            ValueError: If the board is full.
        """
        cells = self.empty_cells()
        if not cells:
            raise ValueError("Cannot spawn on a full board")
        idx = self._rng.randrange(len(cells))
        row, col = cells[idx]
        roll = self._rng.random()
        value = 2 if roll < 0.9 else 4
        self._grid[row][col] = value
        return row, col, value

    def grid(self) -> list[list[int]]:
        """Return a fresh copy of the grid.

        Returns:
            New list of row lists; mutating it cannot affect the board.
        """
        return [list(row) for row in self._grid]

    def empty_cells(self) -> list[tuple[int, int]]:
        """Return zero positions in row-major order.

        Returns:
            List of (row, col) tuples for cells holding 0, in row-major order.
        """
        cells: list[tuple[int, int]] = []
        for r in range(SIZE):
            for c in range(SIZE):
                if self._grid[r][c] == 0:
                    cells.append((r, c))
        return cells

    def is_empty(self) -> bool:
        """Return True only when every cell is 0.

        Returns:
            True when all 16 cells are 0, False otherwise.
        """
        return len(self.empty_cells()) == SIZE * SIZE

    def possible_merges(self) -> int:
        """Count adjacent equal non-zero pairs (right + down only).

        Returns:
            Count of right-neighbour plus down-neighbour equal non-zero pairs.
        """
        count = 0
        for r in range(SIZE):
            for c in range(SIZE):
                v = self._grid[r][c]
                if v == 0:
                    continue
                if c + 1 < SIZE and self._grid[r][c + 1] == v:
                    count += 1
                if r + 1 < SIZE and self._grid[r + 1][c] == v:
                    count += 1
        return count
