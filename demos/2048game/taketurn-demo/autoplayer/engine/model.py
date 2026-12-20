"""Pure, stdlib-only 4x4 rules model for 2048.

Represents a board as an immutable 16-tuple of non-negative tile exponents
(``0`` = empty, ``k`` = ``2**k``) in row-major order (``index = row * 4 + col``).
Resolves slides via a precomputed 65,536-entry four-nibble row table with a
direct fallback for exponents above 15.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .rules_spec import CANONICAL_SPEC, RulesSpec, require_canonical

_VALID_DIRECTIONS = frozenset(("up", "down", "left", "right"))
_SIM_REQUIRED_KEYS = (
    "direction",
    "legal",
    "board_after_slide",
    "score_delta",
    "spawn",
    "board",
)


def resolve_row_left(row: tuple[int, int, int, int]) -> tuple[tuple[int, int, int, int], int]:
    """Resolve one four-exponent row leftwards with one merge per tile.

    Args:
        row: Tuple of four non-negative tile exponents.

    Returns:
        Tuple of ``(moved_row, score_gain)`` where ``score_gain`` is the sum
        of merged tile values (``2 ** merged_exponent``).
    """
    compact = [e for e in row if e != 0]
    resolved: list[int] = []
    gain = 0
    i = 0
    n = len(compact)
    while i < n:
        if i + 1 < n and compact[i + 1] == compact[i]:
            merged = compact[i] + 1
            resolved.append(merged)
            gain += 1 << merged
            i += 2
        else:
            resolved.append(compact[i])
            i += 1
    while len(resolved) < 4:
        resolved.append(0)
    return (resolved[0], resolved[1], resolved[2], resolved[3]), gain


def _build_row_table() -> tuple[tuple[tuple[int, int, int, int], int], ...]:
    """Precompute ``resolve_row_left`` for all 65,536 four-nibble rows."""
    return tuple(
        resolve_row_left(
            (
                index & 0xF,
                (index >> 4) & 0xF,
                (index >> 8) & 0xF,
                (index >> 12) & 0xF,
            )
        )
        for index in range(65536)
    )


ROW_TABLE: tuple[tuple[tuple[int, int, int, int], int], ...] = _build_row_table()


def _pack_row(row: tuple[int, int, int, int]) -> int:
    """Pack four nibble-range exponents (0..15) into a 16-bit table index."""
    return row[0] | (row[1] << 4) | (row[2] << 8) | (row[3] << 12)


def _resolve_row(row: tuple[int, int, int, int]) -> tuple[tuple[int, int, int, int], int]:
    """Resolve one row leftwards using ROW_TABLE or the high-exponent fallback."""
    if row[0] <= 15 and row[1] <= 15 and row[2] <= 15 and row[3] <= 15:
        return ROW_TABLE[_pack_row(row)]
    return resolve_row_left(row)


def _validate_state(state: tuple[int, ...]) -> None:
    """Validate that ``state`` is a 16-tuple of non-negative ints (no bools).

    Raises:
        ValueError: If ``state`` is not a 16-tuple of non-negative ints.
    """
    if not isinstance(state, tuple):
        raise ValueError("state: expected tuple of 16 exponents")
    if len(state) != 16:
        raise ValueError(f"state: expected 16 exponents, got {len(state)}")
    for e in state:
        if isinstance(e, bool) or not isinstance(e, int):
            raise ValueError("state: exponent must be int")
        if e < 0:
            raise ValueError("state: exponent must be >= 0")


def _transpose(state: tuple[int, ...]) -> tuple[int, ...]:
    """Return the transpose of a flat 4x4 row-major tuple."""
    return tuple(state[c * 4 + r] for r in range(4) for c in range(4))


def _reverse_rows(state: tuple[int, ...]) -> tuple[int, ...]:
    """Return a flat 4x4 tuple with each row reversed."""
    return (
        state[3],
        state[2],
        state[1],
        state[0],
        state[7],
        state[6],
        state[5],
        state[4],
        state[11],
        state[10],
        state[9],
        state[8],
        state[15],
        state[14],
        state[13],
        state[12],
    )


def slide(state: tuple[int, ...], direction: str) -> tuple[tuple[int, ...], int, bool]:
    """Slide the 4x4 board in ``direction`` and return ``(new_state, score_delta, changed)``.

    Args:
        state: 16-tuple of non-negative tile exponents.
        direction: One of ``"up"``, ``"down"``, ``"left"``, ``"right"``.

    Returns:
        Tuple of ``(new_state, score_delta, changed)``.

    Raises:
        ValueError: If ``state`` is malformed or ``direction`` is unknown.
    """
    _validate_state(state)
    if direction not in _VALID_DIRECTIONS:
        raise ValueError(f"unknown direction {direction!r}; valid set: up, down, left, right")

    if direction == "left":
        work = state
    elif direction == "right":
        work = _reverse_rows(state)
    elif direction == "up":
        work = _transpose(state)
    else:  # "down"
        work = _reverse_rows(_transpose(state))

    flat: list[int] = []
    delta = 0
    for r in range(4):
        base = r * 4
        moved_row, gain = _resolve_row((work[base], work[base + 1], work[base + 2], work[base + 3]))
        flat.extend(moved_row)
        delta += gain

    resolved = tuple(flat)
    if direction == "left":
        new_state = resolved
    elif direction == "right":
        new_state = _reverse_rows(resolved)
    elif direction == "up":
        new_state = _transpose(resolved)
    else:  # "down"
        new_state = _transpose(_reverse_rows(resolved))

    changed = new_state != state
    return new_state, delta, changed


def from_board(board: Sequence[Sequence[int]]) -> tuple[int, ...]:
    """Convert a 4x4 integer grid into a 16-tuple of tile exponents.

    Args:
        board: 4x4 sequence of non-negative power-of-two ints (or 0 for empty).

    Returns:
        16-tuple of exponents in row-major order.

    Raises:
        ValueError: If ``board`` is not 4x4 or contains any non-int, bool,
            negative, or non-power-of-two value.
    """
    if not isinstance(board, (list, tuple)):
        raise ValueError("board: expected 4x4 sequence")
    if len(board) != 4:
        raise ValueError(f"board: expected 4 rows, got {len(board)}")

    exponents: list[int] = []
    for row in board:
        if not isinstance(row, (list, tuple)) or len(row) != 4:
            raise ValueError("board: expected 4 columns in every row")
        for value in row:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"board: tile value must be int, got {value!r}")
            if value == 0:
                exponents.append(0)
            elif value < 0 or (value & (value - 1)) != 0:
                raise ValueError(f"board: tile value must be 0 or a power of two, got {value!r}")
            else:
                exponents.append(value.bit_length() - 1)
    return tuple(exponents)


def to_board(state: tuple[int, ...]) -> list[list[int]]:
    """Convert a 16-tuple of tile exponents into a 4x4 integer grid.

    Args:
        state: 16-tuple of non-negative tile exponents.

    Returns:
        4x4 list of lists of tile values (``0`` for empty, ``2**e`` otherwise).

    Raises:
        ValueError: If ``state`` is malformed.
    """
    _validate_state(state)
    return [
        [0 if state[r * 4 + c] == 0 else (1 << state[r * 4 + c]) for c in range(4)]
        for r in range(4)
    ]


def spawn_outcomes(state: tuple[int, ...], spec: RulesSpec) -> list[tuple[int, int, float]]:
    """Enumerate all possible tile spawns after a slide.

    Args:
        state: 16-tuple of non-negative tile exponents.
        spec: Parsed :class:`RulesSpec`; must match :data:`CANONICAL_SPEC`.

    Returns:
        List of ``(cell_index, tile_value, probability)`` in ascending cell
        index and payload value order. Returns ``[]`` if the board is full.

    Raises:
        RulesSpecMismatch: If ``spec`` differs from :data:`CANONICAL_SPEC`.
        ValueError: If ``state`` is malformed.
    """
    require_canonical(spec)
    _validate_state(state)
    empty_cells = [i for i in range(16) if state[i] == 0]
    if not empty_cells:
        return []
    k = len(empty_cells)
    return [
        (cell, value, weight / k) for cell in empty_cells for value, weight in spec.spawn_values
    ]


def apply_spawn(state: tuple[int, ...], cell: int, value: int) -> tuple[int, ...]:
    """Return a new state with one spawned tile placed into an empty cell.

    Args:
        state: 16-tuple of non-negative tile exponents.
        cell: Row-major cell index in ``0..15``.
        value: Tile value (power of two >= 2).

    Returns:
        New 16-tuple with ``cell`` set to ``log2(value)``.

    Raises:
        ValueError: If ``state`` is malformed, ``cell`` is out of range or
            occupied, or ``value`` is not a power of two >= 2.
    """
    _validate_state(state)
    if isinstance(cell, bool) or not isinstance(cell, int) or cell < 0 or cell > 15:
        raise ValueError(f"cell: expected index 0..15, got {cell!r}")
    if state[cell] != 0:
        raise ValueError(f"cell {cell} is not empty")
    if isinstance(value, bool) or not isinstance(value, int) or value < 2 or (value & (value - 1)):
        raise ValueError(f"value: expected a power of two >= 2, got {value!r}")

    exponent = value.bit_length() - 1
    new_state = list(state)
    new_state[cell] = exponent
    return tuple(new_state)


def legal_moves(state: tuple[int, ...]) -> tuple[str, ...]:
    """Return the legal slide directions in canonical order.

    Args:
        state: 16-tuple of non-negative tile exponents.

    Returns:
        Tuple of legal direction names in ``CANONICAL_SPEC.directions`` order.

    Raises:
        ValueError: If ``state`` is malformed.
    """
    _validate_state(state)
    result: list[str] = []
    for direction in CANONICAL_SPEC.directions:
        _new_state, _delta, changed = slide(state, direction)
        if changed:
            result.append(direction)
    return tuple(result)


def is_game_over(state: tuple[int, ...]) -> bool:
    """Return True iff no legal move exists on ``state``.

    Args:
        state: 16-tuple of non-negative tile exponents.

    Returns:
        True when ``legal_moves(state)`` is empty, False otherwise.

    Raises:
        ValueError: If ``state`` is malformed.
    """
    return len(legal_moves(state)) == 0


@dataclass(frozen=True)
class RulesCheck:
    """Single-direction comparison result from :func:`check_against`."""

    direction: str
    match: bool
    field: str | None
    expected: object
    actual: object


def check_against(
    sim_result: Mapping[str, object],
    state: tuple[int, ...],
    spec: RulesSpec,
) -> RulesCheck:
    """Compare a single-direction ``simulate_move`` result against the model.

    Checks ``legal``, ``board_after_slide``, ``score_delta``, ``spawn``, and
    ``board`` in that fixed order, returning on the first mismatch.

    Args:
        sim_result: Mapping shaped like ``SimulateMoveResult``.
        state: Pre-move 16-tuple of non-negative tile exponents.
        spec: Parsed :class:`RulesSpec`; must match :data:`CANONICAL_SPEC`.

    Returns:
        Frozen :class:`RulesCheck` naming the first mismatched field, or
        ``match=True`` with ``field=expected=actual=None``.

    Raises:
        RulesSpecMismatch: If ``spec`` differs from :data:`CANONICAL_SPEC`.
        ValueError: If ``state`` is malformed, ``sim_result`` is not a mapping,
            a required key is missing, or ``direction`` is unknown.
    """
    require_canonical(spec)
    _validate_state(state)
    if not isinstance(sim_result, Mapping):
        raise ValueError("sim_result: expected object")
    for key in _SIM_REQUIRED_KEYS:
        if key not in sim_result:
            raise ValueError(f"sim_result: missing key: {key}")

    direction = sim_result["direction"]
    if not isinstance(direction, str) or direction not in _VALID_DIRECTIONS:
        raise ValueError(f"sim_result: unknown direction {direction!r}")

    model_state, model_delta, model_changed = slide(state, direction)
    model_board_after = to_board(model_state)
    model_legal = model_changed

    if sim_result["legal"] != model_legal:
        return RulesCheck(
            direction=direction,
            match=False,
            field="legal",
            expected=model_legal,
            actual=sim_result["legal"],
        )

    if sim_result["board_after_slide"] != model_board_after:
        return RulesCheck(
            direction=direction,
            match=False,
            field="board_after_slide",
            expected=model_board_after,
            actual=sim_result["board_after_slide"],
        )

    if sim_result["score_delta"] != model_delta:
        return RulesCheck(
            direction=direction,
            match=False,
            field="score_delta",
            expected=model_delta,
            actual=sim_result["score_delta"],
        )

    sim_spawn = sim_result["spawn"]
    if not model_legal:
        if sim_spawn is not None:
            return RulesCheck(
                direction=direction,
                match=False,
                field="spawn",
                expected=None,
                actual=sim_spawn,
            )
        expected_board = model_board_after
    else:
        outcomes = spawn_outcomes(model_state, spec)
        if not outcomes:
            if sim_spawn is not None:
                return RulesCheck(
                    direction=direction,
                    match=False,
                    field="spawn",
                    expected=None,
                    actual=sim_spawn,
                )
            expected_board = model_board_after
        else:
            outcome_pairs = [(c, v) for c, v, _p in outcomes]
            if (
                not isinstance(sim_spawn, Mapping)
                or "value" not in sim_spawn
                or "row" not in sim_spawn
                or "col" not in sim_spawn
            ):
                return RulesCheck(
                    direction=direction,
                    match=False,
                    field="spawn",
                    expected=outcome_pairs,
                    actual=sim_spawn,
                )
            row = sim_spawn["row"]
            col = sim_spawn["col"]
            value = sim_spawn["value"]
            if (
                isinstance(row, bool)
                or not isinstance(row, int)
                or isinstance(col, bool)
                or not isinstance(col, int)
                or isinstance(value, bool)
                or not isinstance(value, int)
            ):
                return RulesCheck(
                    direction=direction,
                    match=False,
                    field="spawn",
                    expected=outcome_pairs,
                    actual=sim_spawn,
                )
            cell = row * 4 + col
            if (cell, value) not in outcome_pairs:
                return RulesCheck(
                    direction=direction,
                    match=False,
                    field="spawn",
                    expected=outcome_pairs,
                    actual=sim_spawn,
                )
            expected_board = to_board(apply_spawn(model_state, cell, value))

    if sim_result["board"] != expected_board:
        return RulesCheck(
            direction=direction,
            match=False,
            field="board",
            expected=expected_board,
            actual=sim_result["board"],
        )

    return RulesCheck(
        direction=direction,
        match=True,
        field=None,
        expected=None,
        actual=None,
    )
