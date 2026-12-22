"""Rules module: pure stateless legality and game-over predicates."""

# CHANGELOG:
# - Sprint 1: Created Rules with is_legal_move, is_game_over and legal_directions.

from __future__ import annotations

from src.game.board import DIRECTIONS, Board


def is_legal_move(board: Board, direction: str) -> bool:
    """Report True only when sliding would change the grid.

    Args:
        board: Board instance to probe (never mutated).
        direction: One of up, down, left, right (case-sensitive).

    Returns:
        True when the slide changes the grid, False otherwise.

    Raises:
        ValueError: If direction is unknown.
        RuntimeError: If the legality probe mutates the caller board.
    """
    if direction not in DIRECTIONS:
        raise ValueError(f"Unknown direction {direction!r}; valid set: {', '.join(DIRECTIONS)}")
    before_grid = [list(row) for row in board._grid]
    probe_board = Board(grid=[list(row) for row in before_grid])
    _, _, changed = probe_board.slide(direction)
    after_grid = [list(row) for row in board._grid]
    if after_grid != before_grid:
        raise RuntimeError(
            f"purity violation: caller board mutated during legality probe (direction={direction!r})"
        )
    return bool(changed)


def is_game_over(board: Board) -> bool:
    """Report True only on a full board with zero merges.

    Args:
        board: Board instance to query (never mutated).

    Returns:
        True only when no empty cell exists and no merges remain.
    """
    if board.empty_cells():
        return False
    return not board.possible_merges() > 0


def legal_directions(board: Board) -> list[str]:
    """List every direction that would change the grid.

    Args:
        board: Board instance to probe (never mutated).

    Returns:
        Directions in DIRECTIONS order where is_legal_move is True.
    """
    legal: list[str] = []
    for direction in DIRECTIONS:
        if is_legal_move(board, direction):
            legal.append(direction)
    return legal
