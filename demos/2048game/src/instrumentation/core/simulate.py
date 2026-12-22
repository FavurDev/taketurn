"""Copy-based exact move oracle (simulate_move) and static rules (get_rules). Stdlib only."""

from __future__ import annotations

import copy
from collections.abc import Mapping

from src.game import rules
from src.game.board import Board
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.schema import build_rules, build_simulate_move, direction_error


def _check_simulate_params(params: object) -> str:
    """Validate params for ``simulate_move`` and return the validated direction.

    Args:
        params: Submitted params mapping or None.

    Returns:
        Validated direction string in ``("up", "down", "left", "right")``.

    Raises:
        CoreError: ``INVALID_PARAMS`` if params is not a mapping, contains
            unknown keys, omits ``direction``, or supplies an invalid direction.
    """
    if params is None:
        params = {}
    if not isinstance(params, Mapping):
        raise CoreError(ErrorCode.INVALID_PARAMS, "simulate_move: params: expected object")
    for key in params:
        if key != "direction":
            raise CoreError(
                ErrorCode.INVALID_PARAMS, "simulate_move: unknown parameter: " + str(key)
            )
    if "direction" not in params:
        raise CoreError(ErrorCode.INVALID_PARAMS, "simulate_move: direction required")
    direction = params["direction"]
    reason = direction_error(direction)
    if reason is not None:
        raise CoreError(ErrorCode.INVALID_PARAMS, "simulate_move: direction: " + reason)
    return direction


def _check_read_params(name: str, params: object) -> None:
    """Accept None or an empty mapping for parameterless read tools.

    Args:
        name: Tool name prefix for error messages.
        params: Submitted params mapping or None.

    Raises:
        CoreError: ``INVALID_PARAMS`` if params is not a mapping or is non-empty.
    """
    if params is None:
        return
    if not isinstance(params, Mapping):
        raise CoreError(ErrorCode.INVALID_PARAMS, name + ": params: expected object")
    if len(params) == 0:
        return
    first_key = next(iter(params))
    raise CoreError(ErrorCode.INVALID_PARAMS, name + ": unknown parameter: " + str(first_key))


def handle_simulate_move(port: object, params: object, frame_source: object) -> dict:
    """Predict a slide plus the pending twist spawn on isolated copies.

    Never mutates the live board, score, history, move_count, twist, or RNG.

    Args:
        port: ModelPort bound to a live App.
        params: Mapping containing ``{"direction": "<up|down|left|right>"}``.
        frame_source: Unused frame-counter callable (standard handler signature).

    Returns:
        SimulateMoveResult dict in frozen schema key order.

    Raises:
        CoreError: ``INVALID_PARAMS`` when params fail validation.
    """
    direction = _check_simulate_params(params)

    live_grid = port.board()
    live_score = port.score()
    live_move_count = port.move_count()

    board_copy = Board(grid=copy.deepcopy(live_grid))
    twist_copy = copy.deepcopy(port.twist())

    legal = rules.is_legal_move(board_copy, direction)
    if not legal:
        game_over = rules.is_game_over(board_copy)
        return build_simulate_move(
            direction=direction,
            legal=False,
            board_after_slide=copy.deepcopy(live_grid),
            board=copy.deepcopy(live_grid),
            score_delta=0,
            score=live_score,
            spawn=None,
            game_over=game_over,
            move_count=live_move_count,
        )

    _resolved, delta, _changed = board_copy.slide(direction)
    board_after_slide = [list(row) for row in board_copy._grid]

    twist_copy.apply(board_copy)
    peeked = twist_copy.peek()
    if peeked is None:
        spawn = None
    else:
        value, row, col = peeked
        board_copy._grid[row][col] = value
        spawn = {"value": value, "row": row, "col": col}

    board_after = [list(row) for row in board_copy._grid]
    game_over = rules.is_game_over(board_copy)

    return build_simulate_move(
        direction=direction,
        legal=True,
        board_after_slide=board_after_slide,
        board=board_after,
        score_delta=delta,
        score=live_score + delta,
        spawn=spawn,
        game_over=game_over,
        move_count=live_move_count + 1,
    )


def handle_get_rules(port: object, params: object, frame_source: object) -> dict:
    """Return the static 2048 rules constants.

    Args:
        port: Unused ModelPort (standard handler signature).
        params: Must be None or empty mapping.
        frame_source: Unused frame-counter callable (standard handler signature).

    Returns:
        RulesResult dict in frozen schema key order.

    Raises:
        CoreError: ``INVALID_PARAMS`` when params is non-empty or not a mapping.
    """
    _check_read_params("get_rules", params)
    return build_rules()
