"""State/AchievementEntry builders plus hand-written I-2 validators. Stdlib only."""

from __future__ import annotations

import os

from src.game.achievements import ACHIEVEMENTS
from src.game.board import DIRECTIONS
from src.game.score import HighScoreError, load_high_score

STATE_SCHEMA_ID: str = "favur2048.state/1"
SIMULATE_MOVE_SCHEMA_ID: str = "favur2048/simulate-move/1"
RULES_SCHEMA_ID: str = "favur2048/rules/1"

_MAX_SEED: int = 2**63 - 1
_MAX_TILE: int = 131072


def build_state(port: object) -> dict:
    """Build the versioned State payload from a ModelPort.

    Args:
        port: ModelPort bound to a live App.

    Returns:
        State dict with keys in frozen order: schema, rows, cols, board,
        score, high_score, move_count, history_depth, game_over,
        achievements_unlocked, twist.
    """
    grid = port.board()
    rows = len(grid)
    cols = len(grid[0])
    score_value = port.score()
    best_value = port.best()
    high_score = max(best_value, score_value)
    unlocked = port.achievements_unlocked()
    ordered = [entry.name for entry in ACHIEVEMENTS if entry.name in unlocked]
    preview = port.twist_preview()
    if preview is None:
        preview_dict = None
    else:
        preview_dict = {"value": preview[0], "row": preview[1], "col": preview[2]}
    twist = {"name": port.twist_name(), "preview": preview_dict}
    return {
        "schema": STATE_SCHEMA_ID,
        "rows": rows,
        "cols": cols,
        "board": grid,
        "score": score_value,
        "high_score": high_score,
        "move_count": port.move_count(),
        "history_depth": port.history_depth(),
        "game_over": port.game_over(),
        "achievements_unlocked": ordered,
        "twist": twist,
    }


def build_achievements(port: object) -> dict:
    """Project the frozen ACHIEVEMENTS registry into entry records.

    Args:
        port: ModelPort bound to a live App.

    Returns:
        Dict with a single key "achievements" holding the ordered entry list.
    """
    unlocked = port.achievements_unlocked()
    entries = []
    for achievement in ACHIEVEMENTS:
        entries.append(
            {
                "name": achievement.name,
                "description": achievement.description,
                "unlocked": achievement.name in unlocked,
            }
        )
    return {"achievements": entries}


def seed_error(value: object) -> str | None:
    """Return the seed rejection reason, or None when valid.

    Args:
        value: Candidate seed.

    Returns:
        Reason string without echoing the value, or None when valid.
    """
    if isinstance(value, bool):
        return "expected integer"
    if not isinstance(value, int):
        return "expected integer"
    if value < 0 or value > _MAX_SEED:
        return "out of range 0..2**63-1"
    return None


def validate_seed(value: object) -> bool:
    """Validate a seed value per I-2 rules.

    Args:
        value: Candidate seed.

    Returns:
        True when value is an int (not bool) in 0..2**63-1, else False.
    """
    return seed_error(value) is None


def board_error(value: object, rows: int, cols: int) -> str | None:
    """Return the board rejection reason, or None when valid.

    Args:
        value: Candidate grid.
        rows: Expected row count.
        cols: Expected column count.

    Returns:
        Reason string without echoing the value, or None when valid.
    """
    if not isinstance(value, list):
        return "expected list of rows"
    if len(value) != rows:
        return f"expected {rows} rows"
    for row in value:
        if not isinstance(row, list):
            return "expected list of rows"
        if len(row) != cols:
            return f"expected {cols} columns"
        for cell in row:
            if isinstance(cell, bool):
                return "expected integer"
            if not isinstance(cell, int):
                return "expected integer"
            if cell < 0 or cell > _MAX_TILE:
                return "out of range 0..131072"
            if cell == 0:
                continue
            if cell < 2:
                return "expected power of two"
            if cell & (cell - 1) != 0:
                return "expected power of two"
    return None


def validate_board(value: object, rows: int, cols: int) -> bool:
    """Validate a board grid against a declared shape per I-2 rules.

    Args:
        value: Candidate grid.
        rows: Expected row count.
        cols: Expected column count.

    Returns:
        True when value is a rows x cols list of 0-or-power-of-two cells
        in 2..131072, else False.
    """
    return board_error(value, rows, cols) is None


def score_error(value: object) -> str | None:
    """Return the score rejection reason, or None when valid.

    Args:
        value: Candidate score.

    Returns:
        Reason string without echoing the value, or None when valid.
    """
    if isinstance(value, bool):
        return "expected integer"
    if not isinstance(value, int):
        return "expected integer"
    if value < 0:
        return "out of range >= 0"
    return None


def validate_score(value: object) -> bool:
    """Validate a score value per I-2 rules.

    Args:
        value: Candidate score.

    Returns:
        True when value is an int (not bool) >= 0, else False.
    """
    return score_error(value) is None


def path_error(value: object) -> str | None:
    """Return the path rejection reason, or None when valid.

    Args:
        value: Candidate path string.

    Returns:
        Reason string without echoing the value, or None when valid.
        Never raises.
    """
    try:
        if not isinstance(value, str):
            return "expected string"
        if value == "":
            return "must be absolute"
        if chr(0) in value:
            return "must be absolute"
        if not os.path.isabs(value):
            return "must be absolute"
        if os.path.exists(value) and os.path.isdir(value):
            return "invalid path"
        parent = os.path.dirname(value)
        if not os.path.exists(parent):
            return "invalid path"
        if os.path.isfile(value):
            try:
                load_high_score(value)
            except HighScoreError:
                return "invalid path"
            except OSError:
                return "invalid path"
        return None
    except OSError:
        return "invalid path"


def validate_path(value: object) -> bool:
    """Validate a filesystem path value per I-2 rules.

    Args:
        value: Candidate path string.

    Returns:
        True when value is an absolute, non-directory path whose parent
        exists, else False. Never raises.
    """
    return path_error(value) is None


def build_high_score_info(port: object) -> dict:
    """Build the HighScoreInfo payload from a ModelPort.

    Args:
        port: ModelPort bound to a live App.

    Returns:
        Dict with keys "high_score_path" and "high_score" in that order.
    """
    return {"high_score_path": port.high_score_path(), "high_score": port.best()}


def direction_error(value: object) -> str | None:
    """Return the direction rejection reason, or None when valid.

    Args:
        value: Candidate slide direction.

    Returns:
        Reason string without echoing the value, or None when valid.
    """
    if not isinstance(value, str):
        return "expected string"
    if value not in DIRECTIONS:
        return "expected one of up, down, left, right"
    return None


def validate_direction(value: object) -> bool:
    """Validate a slide direction against the frozen DIRECTIONS tuple.

    Args:
        value: Candidate slide direction.

    Returns:
        True when value is one of ("up", "down", "left", "right"), else False.
    """
    return direction_error(value) is None


def build_simulate_move(
    direction: str,
    legal: bool,
    board_after_slide: list[list[int]],
    board: list[list[int]],
    score_delta: int,
    score: int,
    spawn: dict | None,
    game_over: bool,
    move_count: int,
) -> dict:
    """Build the versioned SimulateMoveResult payload in frozen key order.

    Args:
        direction: Validated slide direction echoed from the request.
        legal: Whether sliding in ``direction`` changes the board.
        board_after_slide: 4x4 grid after the slide and before spawn.
        board: 4x4 grid after the slide and spawn.
        score_delta: Points gained by the slide (0 when illegal).
        score: Predicted total score (live score + score_delta).
        spawn: Spawned tile dict ``{"value", "row", "col"}`` or None.
        game_over: Whether no legal moves remain on ``board``.
        move_count: Predicted move count (live move_count + 1 if legal else 0).

    Returns:
        SimulateMoveResult dict with keys in frozen schema order.
    """
    return {
        "schema": SIMULATE_MOVE_SCHEMA_ID,
        "direction": direction,
        "legal": legal,
        "board_after_slide": board_after_slide,
        "board": board,
        "score_delta": score_delta,
        "score": score,
        "spawn": spawn,
        "game_over": game_over,
        "move_count": move_count,
    }


def build_rules() -> dict:
    """Build the static RulesResult payload in frozen key order.

    Returns a fresh dict with fresh nested containers on every call so callers
    cannot mutate shared state.

    Returns:
        RulesResult dict with keys in frozen schema order.
    """
    return {
        "schema": RULES_SCHEMA_ID,
        "size": 4,
        "directions": list(DIRECTIONS),
        "start_tiles": 2,
        "spawn": {
            "cell": "uniform_empty",
            "values": [{"value": 2, "weight": 0.9}, {"value": 4, "weight": 0.1}],
            "source": "twist",
        },
        "twist": {
            "name": "spawn preview",
            "kind": "spawn_preview",
            "preview_depth": 1,
            "undo_rewinds_preview": True,
        },
        "win_tile": 2048,
    }
