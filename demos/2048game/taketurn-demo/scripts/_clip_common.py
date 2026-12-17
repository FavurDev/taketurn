"""Shared clip-script helpers: seeded-board constants, state extraction, and load_board args.

Clip-script internal module only; not part of the frozen ``harness`` public API.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

DEFAULT_SEED: int = 42
SEEDED_BOARD: list[list[int]] = [
    [2, 2, 0, 0],
    [0, 4, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
]
MOVE_DIRECTIONS: tuple[str, ...] = ("left", "down", "right", "up")
MOVE_AFTER_MS: int = 200


def extract_state(result: Any) -> dict[str, Any]:
    """Extract the JSON state mapping from a TakeTurn ToolResult.

    Args:
        result: Normalized ToolResult returned by ``turn.instrument.call``.

    Returns:
        State dictionary containing ``board``, ``score``, ``move_count``,
        and ``game_over``.

    Raises:
        ValueError: If the tool result is an error or cannot be decoded.
    """
    if getattr(result, "is_error", False):
        raise ValueError(f"Instrument tool call returned error: {result!r}")
    structured = getattr(result, "structured", None)
    if isinstance(structured, Mapping):
        return dict(structured)
    content = getattr(result, "content", result)
    if isinstance(content, Mapping):
        return dict(content)
    if isinstance(content, str):
        parsed = json.loads(content)
        if isinstance(parsed, Mapping):
            return dict(parsed)
    if isinstance(content, Sequence):
        for item in content:
            if isinstance(item, Mapping) and "board" in item:
                return dict(item)
        for item in content:
            if isinstance(item, Mapping):
                text = item.get("text")
                if isinstance(text, str):
                    parsed = json.loads(text)
                    if isinstance(parsed, Mapping):
                        return dict(parsed)
            else:
                text = getattr(item, "text", None)
                if isinstance(text, str):
                    parsed = json.loads(text)
                    if isinstance(parsed, Mapping):
                        return dict(parsed)
    raise ValueError(f"Could not decode state mapping from tool result: {result!r}")


def load_board_args(
    board: list[list[int]] | None = None,
    score: int = 0,
) -> dict[str, Any]:
    """Build the argument mapping for an instrumentation ``load_board`` call.

    Args:
        board: Optional 4x4 board grid; defaults to :data:`SEEDED_BOARD`.
        score: Initial score to load alongside the board; defaults to ``0``.

    Returns:
        Fresh dictionary ``{"board": ..., "score": ...}`` for ``load_board``.
    """
    chosen = SEEDED_BOARD if board is None else board
    return {"board": chosen, "score": score}
