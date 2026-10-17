"""State/AchievementEntry builders plus hand-written I-2 validators. Stdlib only."""

from __future__ import annotations

import os

from src.game.achievements import ACHIEVEMENTS
from src.game.score import HighScoreError, load_high_score

STATE_SCHEMA_ID: str = "favur2048.state/1"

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


def validate_seed(value: object) -> bool:
    """Validate a seed value per I-2 rules.

    Args:
        value: Candidate seed.

    Returns:
        True when value is an int (not bool) in 0..2**63-1, else False.
    """
    if isinstance(value, bool):
        return False
    if not isinstance(value, int):
        return False
    return not (value < 0 or value > _MAX_SEED)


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
    if not isinstance(value, list):
        return False
    if len(value) != rows:
        return False
    for row in value:
        if not isinstance(row, list):
            return False
        if len(row) != cols:
            return False
        for cell in row:
            if isinstance(cell, bool):
                return False
            if not isinstance(cell, int):
                return False
            if cell < 0:
                return False
            if cell == 0:
                continue
            if cell < 2:
                return False
            if cell > _MAX_TILE:
                return False
            if cell & (cell - 1) != 0:
                return False
    return True


def validate_score(value: object) -> bool:
    """Validate a score value per I-2 rules.

    Args:
        value: Candidate score.

    Returns:
        True when value is an int (not bool) >= 0, else False.
    """
    if isinstance(value, bool):
        return False
    if not isinstance(value, int):
        return False
    return value >= 0


def validate_path(value: object) -> bool:
    """Validate a filesystem path value per I-2 rules.

    Args:
        value: Candidate path string.

    Returns:
        True when value is an absolute, non-directory path whose parent
        exists, else False. Never raises.
    """
    try:
        if not isinstance(value, str):
            return False
        if value == "":
            return False
        if "\x00" in value:
            return False
        if not os.path.isabs(value):
            return False
        if os.path.exists(value) and os.path.isdir(value):
            return False
        parent = os.path.dirname(value)
        if not os.path.exists(parent):
            return False
        if os.path.isfile(value):
            try:
                load_high_score(value)
            except HighScoreError:
                return False
            except OSError:
                return False
        return True
    except OSError:
        return False


def build_high_score_info(port: object) -> dict:
    """Build the HighScoreInfo payload from a ModelPort.

    Args:
        port: ModelPort bound to a live App.

    Returns:
        Dict with keys "high_score_path" and "high_score" in that order.
    """
    return {"high_score_path": port.high_score_path(), "high_score": port.best()}
