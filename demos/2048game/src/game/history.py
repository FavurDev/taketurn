"""History module: unbounded snapshot stack of pre-move (grid, score) pairs."""

# CHANGELOG:
# - Sprint 2: Created snapshot stack plus exact undo.

from __future__ import annotations

import copy


class History:
    """Store isolated pre-move snapshots with exact-restore undo.

    Creates an empty stack with zero depth.
    """

    def __init__(self) -> None:
        self._entries: list[tuple[list[list[int]], int]] = []

    def push(self, board: object, score: int) -> None:
        """Snapshot a deep copy of the grid plus score before a move.

        Args:
            board: Board instance (with grid/_grid attribute) or raw grid.
            score: Score value captured verbatim.

        Returns:
            Nothing.
        """
        grid_attr = getattr(board, "grid", None)
        if grid_attr is None:
            grid_attr = getattr(board, "_grid", None)
        if callable(grid_attr):
            live = grid_attr()
        elif grid_attr is not None:
            live = grid_attr
        else:
            live = board
        grid_copy = copy.deepcopy(live)
        self._entries.append((grid_copy, int(score)))

    def undo(self) -> tuple[list[list[int]], int] | None:
        """Pop the most recent snapshot and return an isolated pair.

        Returns:
            Deep-copied (grid, score) pair, or None on empty stack.
        """
        if not self._entries:
            return None
        stored_grid, stored_score = self._entries.pop()
        return (copy.deepcopy(stored_grid), int(stored_score))

    def depth(self) -> int:
        """Report the exact count of stored snapshots.

        Returns:
            Number of stored pairs.
        """
        return len(self._entries)
