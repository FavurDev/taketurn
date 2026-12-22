"""Achievements module: 10-entry registry with once-only evaluate."""

# CHANGELOG:
# - Sprint 2: Created achievements registry plus tracker with once-only evaluate.

from __future__ import annotations

import dataclasses
import sys

from src.game.board import SIZE, Board
from src.game.rules import is_game_over


@dataclasses.dataclass(frozen=True)
class Achievement:
    """Single achievement catalog entry.

    Args:
        name: Display name (SOW roster wording).
        description: Short condition description.
        condition: Internal condition key.
    """

    name: str
    description: str
    condition: str


ACHIEVEMENTS: tuple[Achievement, ...] = (
    Achievement(name="First Merge", description="merge any tile", condition="first_merge"),
    Achievement(name="Score 500", description="score reaches 500", condition="score_500"),
    Achievement(name="Tile 128", description="a 128 tile exists", condition="tile_128"),
    Achievement(name="Tile 512", description="a 512 tile exists", condition="tile_512"),
    Achievement(name="Tile 1024", description="a 1024 tile exists", condition="tile_1024"),
    Achievement(name="Marathon 100", description="100 moves in one run", condition="marathon_100"),
    Achievement(
        name="Comeback", description="undo then merge within 3 moves", condition="comeback"
    ),
    Achievement(
        name="Big Merge", description="single move delta reaches 64", condition="big_merge"
    ),
    Achievement(
        name="Full House",
        description="board has zero empty cells without game over",
        condition="full_house",
    ),
    Achievement(
        name="Survivor",
        description="20 consecutive board-changing moves without undo",
        condition="survivor",
    ),
)


class Achievements:
    """Stateful per-run achievement tracker with once-only evaluate.

    Attributes:
        unlocked: Names already reported; each is returned exactly once.
        _comeback_armed: True after an undo until the 3-move window lapses.
        _moves_since_undo: Board-changing moves since the last undo.
        _survivor_streak: Consecutive board-changing moves without undo.
        _seen_any_merge: True once any positive merge delta is observed.
        _last_merge_delta: Score delta of the most recent notified move.
        _comeback_eligible: True when an undo was followed by a merge in time.
    """

    def __init__(self) -> None:
        """Create a fresh tracker with empty unlocked set and zeroed counters."""
        self.unlocked: set[str] = set()
        self._comeback_armed: bool = False
        # NaN sentinel: NaN comparisons are False, so pre-undo merges stay Comeback-ineligible.
        self._moves_since_undo: float | int = float("nan")
        self._survivor_streak: int = 0
        self._seen_any_merge: bool = False
        self._last_merge_delta: int = 0
        self._comeback_eligible: bool = False

    def notify_undo(self) -> None:
        """Record one undo event."""
        self._comeback_armed = True
        self._moves_since_undo = 0
        self._survivor_streak = 0

    def notify_move(self, changed: bool) -> None:
        """Advance move-dependent counters for board-changing moves.

        Args:
            changed: True only for board-changing moves; False is a no-op.
        """
        if not changed:
            return
        if self._comeback_armed:
            self._moves_since_undo += 1
            if self._moves_since_undo > 3:
                self._comeback_armed = False
        self._survivor_streak += 1

    def notify_merge(self, delta: int) -> None:
        """Record one merge delta observed on a board-changing move.

        Args:
            delta: Score delta from the move; >0 means a merge occurred.
        """
        if delta > 0:
            self._seen_any_merge = True
        self._last_merge_delta = delta
        if self._comeback_armed and self._moves_since_undo <= 3 and delta > 0:
            self._comeback_eligible = True

    @staticmethod
    def _valid_grid(board: object) -> list[list[int]] | None:
        try:
            grid = board._grid  # type: ignore[union-attr]
        except AttributeError:
            return None
        if not isinstance(grid, list) or len(grid) != SIZE:
            return None
        for row in grid:
            if not isinstance(row, list) or len(row) != SIZE:
                return None
            for cell in row:
                if isinstance(cell, bool) or not isinstance(cell, int):
                    return None
        return grid

    def evaluate(self, board: object, score: object, move_count: object) -> list[str]:
        """Return newly unlocked names in registry order, each exactly once.

        Args:
            board: Board instance (or None/malformed).
            score: Accumulated score.
            move_count: Run move count.

        Returns:
            Newly unlocked achievement names in registry order.

        Raises:
            Never — malformed board input yields [] per the
            AchievementsEvaluate never-raises failure contract.
        """
        result: list[str] = []
        grid = self._valid_grid(board)
        if grid is None:
            return []
        for entry in ACHIEVEMENTS:
            if entry.name in self.unlocked:
                continue
            if self._holds(entry.condition, board, grid, score, move_count):
                self.unlocked.add(entry.name)
                result.append(entry.name)
                if entry.condition == "comeback":
                    self._comeback_eligible = False
                    self._comeback_armed = False
        return result

    def _holds(
        self,
        condition: str,
        board: object,
        grid: list[list[int]],
        score: object,
        move_count: object,
    ) -> bool:
        try:
            if condition == "first_merge":
                return bool(self._seen_any_merge)
            if condition == "score_500":
                return (
                    isinstance(score, (int, float)) and not isinstance(score, bool) and score >= 500
                )
            if condition == "tile_128":
                return any(cell == 128 for row in grid for cell in row)
            if condition == "tile_512":
                return any(cell == 512 for row in grid for cell in row)
            if condition == "tile_1024":
                return any(cell == 1024 for row in grid for cell in row)
            if condition == "marathon_100":
                return (
                    isinstance(move_count, (int, float))
                    and not isinstance(move_count, bool)
                    and move_count >= 100
                )
            if condition == "comeback":
                return bool(self._comeback_eligible)
            if condition == "big_merge":
                return (
                    isinstance(self._last_merge_delta, (int, float))
                    and not isinstance(self._last_merge_delta, bool)
                    and self._last_merge_delta >= 64
                )
            if condition == "full_house":
                if not isinstance(board, Board):
                    return False
                if board.empty_cells():
                    return False
                return not bool(is_game_over(board))
            if condition == "survivor":
                return self._survivor_streak >= 20
            return False
        # Never-raises isolation point per the AchievementsEvaluate failure
        # contract: any board shape problem makes every condition False.
        except (AttributeError, TypeError, ValueError) as exc:
            sys.stderr.write(
                f"favur2048: achievement condition failed ({exc}); treating as locked\n"
            )
            return False
