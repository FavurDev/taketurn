"""Pure, stdlib-only weighted heuristic evaluation for 2048 expectimax search."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .rules_spec import RulesSpec, require_canonical

_WEIGHT_FIELDS: tuple[str, ...] = (
    "empty_weight",
    "monotonicity_weight",
    "smoothness_weight",
    "merge_weight",
    "corner_weight",
    "twist_weight",
)

_LINES: tuple[tuple[int, int, int, int], ...] = (
    # Rows
    (0, 1, 2, 3),
    (4, 5, 6, 7),
    (8, 9, 10, 11),
    (12, 13, 14, 15),
    # Columns
    (0, 4, 8, 12),
    (1, 5, 9, 13),
    (2, 6, 10, 14),
    (3, 7, 11, 15),
)

_ADJACENT_PAIRS: tuple[tuple[int, int], ...] = (
    # Horizontal pairs
    (0, 1),
    (1, 2),
    (2, 3),
    (4, 5),
    (5, 6),
    (6, 7),
    (8, 9),
    (9, 10),
    (10, 11),
    (12, 13),
    (13, 14),
    (14, 15),
    # Vertical pairs
    (0, 4),
    (4, 8),
    (8, 12),
    (1, 5),
    (5, 9),
    (9, 13),
    (2, 6),
    (6, 10),
    (10, 14),
    (3, 7),
    (7, 11),
    (11, 15),
)

_CORNER_INDICES: tuple[int, ...] = (0, 3, 12, 15)

_CORNER_LANES: dict[int, tuple[int, ...]] = {
    0: (1, 2, 3, 4, 8, 12),
    3: (0, 1, 2, 7, 11, 15),
    12: (0, 4, 8, 13, 14, 15),
    15: (3, 7, 11, 12, 13, 14),
}


@dataclass(frozen=True)
class HeuristicWeights:
    """Frozen, validated weight bundle for the six 2048 heuristic terms.

    Attributes:
        empty_weight: Reward per empty cell.
        monotonicity_weight: Penalty per unit of line monotonicity violation.
        smoothness_weight: Penalty per unit of adjacent log-tile difference.
        merge_weight: Reward per adjacent equal pair, weighted by exponent.
        corner_weight: Reward for the maximum tile occupying a corner.
        twist_weight: Penalty per empty cell in the max-tile corner lane,
            scaled by the 4-spawn probability.
    """

    empty_weight: float = 2.7
    monotonicity_weight: float = 1.0
    smoothness_weight: float = 0.1
    merge_weight: float = 0.5
    corner_weight: float = 1.0
    twist_weight: float = 2.0

    def __post_init__(self) -> None:
        """Validate that every weight is a finite non-bool number.

        Raises:
            ValueError: If any weight is a bool, non-numeric, NaN, or infinite.
        """
        for field_name in _WEIGHT_FIELDS:
            value = getattr(self, field_name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
            ):
                raise ValueError(f"HeuristicWeights.{field_name}: expected a finite number")


def four_spawn_probability(spec: RulesSpec) -> float:
    """Return the total spawn probability weight for a 4 tile under ``spec``.

    Args:
        spec: Parsed :class:`RulesSpec`; must match :data:`CANONICAL_SPEC`.

    Returns:
        Sum of spawn weights whose tile value equals 4 (``0.1`` for canonical).

    Raises:
        RulesSpecMismatch: If ``spec`` differs from :data:`CANONICAL_SPEC`.
    """
    require_canonical(spec)
    total = 0.0
    for value, weight in spec.spawn_values:
        if value == 4:
            total += weight
    return total


def evaluate(state: tuple[int, ...], weights: HeuristicWeights, p4: float) -> float:
    """Score a 4x4 exponent board state using six weighted heuristic terms.

    Assumes ``state`` is a valid 16-tuple of non-negative exponents (validated
    once at the search entry point). Performs no I/O, no clock reads, and no
    legality scans.

    Args:
        state: 16-tuple of non-negative tile exponents in row-major order.
        weights: Validated :class:`HeuristicWeights` bundle.
        p4: Precomputed probability of spawning a 4 tile.

    Returns:
        Finite floating-point heuristic score (``0.0`` for an all-empty board).
    """
    empties = state.count(0)
    max_exp = max(state)
    if max_exp == 0:
        return 0.0

    mono_penalty = 0
    for i0, i1, i2, i3 in _LINES:
        a = state[i0]
        b = state[i1]
        c = state[i2]
        d = state[i3]
        inc = 0
        dec = 0
        if b > a:
            inc += b - a
        elif a > b:
            dec += a - b
        if c > b:
            inc += c - b
        elif b > c:
            dec += b - c
        if d > c:
            inc += d - c
        elif c > d:
            dec += c - d
        mono_penalty += inc if inc < dec else dec

    smooth_penalty = 0
    merge_score = 0
    for i, j in _ADJACENT_PAIRS:
        a = state[i]
        b = state[j]
        if a != 0 and b != 0:
            diff = a - b
            smooth_penalty += diff if diff >= 0 else -diff
            if a == b:
                merge_score += a

    corner_term = 0.0
    twist_term = 0.0
    for idx in _CORNER_INDICES:
        if state[idx] == max_exp:
            corner_term = weights.corner_weight * max_exp
            empty_in_lane = 0
            for lane_idx in _CORNER_LANES[idx]:
                if state[lane_idx] == 0:
                    empty_in_lane += 1
            twist_term = -weights.twist_weight * empty_in_lane * p4
            break

    value = (
        weights.empty_weight * empties
        - weights.monotonicity_weight * mono_penalty
        - weights.smoothness_weight * smooth_penalty
        + weights.merge_weight * merge_score
        + corner_term
        + twist_term
    )
    return float(value)
