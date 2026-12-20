"""Deterministic, stdlib-only expectimax search for 2048.

Decisions are a pure function of ``(state, spec, settings)``. ``perf_counter``
is called strictly twice inside :func:`choose_move` solely to populate
``Decision.elapsed_ms`` and never influences search depth, nodes, or move
selection.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from time import perf_counter

from . import heuristic, model
from .heuristic import HeuristicWeights
from .rules_spec import RulesSpec, require_canonical

TIE_ORDER: tuple[str, ...] = ("up", "left", "right", "down")


def _is_strict_int(value: object) -> bool:
    """Return True iff ``value`` is an ``int`` and not a ``bool``."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_number(value: object) -> bool:
    """Return True iff ``value`` is an ``int`` or ``float`` and not a ``bool``."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@dataclass(frozen=True)
class EngineSettings:
    """Frozen, validated configuration for expectimax search.

    Attributes:
        depth_schedule: Strictly descending ``(min_empties, depth)`` pairs.
        chance_cutoff: Probability threshold in ``(0, 1]`` below which chance
            outcomes evaluate the heuristic directly instead of recursing.
        terminal_value: Score returned by a depth > 0 max node with no legal move.
        weights: :class:`HeuristicWeights` bundle hashed into ``settings_hash``.
    """

    depth_schedule: tuple[tuple[int, int], ...] = ((4, 2), (0, 3))
    chance_cutoff: float = 1e-4
    terminal_value: float = -1_000_000.0
    weights: HeuristicWeights = field(default_factory=HeuristicWeights)

    def __post_init__(self) -> None:
        """Validate all configuration fields on construction.

        Raises:
            ValueError: If any field violates its domain invariant.
        """
        if not isinstance(self.depth_schedule, (tuple, list)) or len(self.depth_schedule) == 0:
            raise ValueError(
                "depth_schedule: expected non-empty sequence of (min_empties, depth)"
            )
        previous_min: int | None = None
        for pair in self.depth_schedule:
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                raise ValueError(
                    "depth_schedule: entries must be (min_empties >= 0, depth >= 0) ints"
                )
            min_empties, depth = pair
            if (
                not _is_strict_int(min_empties)
                or not _is_strict_int(depth)
                or min_empties < 0
                or depth < 0
            ):
                raise ValueError(
                    "depth_schedule: entries must be (min_empties >= 0, depth >= 0) ints"
                )
            if previous_min is not None and min_empties >= previous_min:
                raise ValueError("depth_schedule: min_empties must be strictly descending")
            previous_min = min_empties

        if (
            not _is_strict_number(self.chance_cutoff)
            or not math.isfinite(float(self.chance_cutoff))
            or not (0.0 < float(self.chance_cutoff) <= 1.0)
        ):
            raise ValueError("chance_cutoff: expected 0 < cutoff <= 1")

        if not _is_strict_number(self.terminal_value) or not math.isfinite(
            float(self.terminal_value)
        ):
            raise ValueError("terminal_value: expected a finite number")

        if not isinstance(self.weights, HeuristicWeights):
            raise ValueError("weights: expected HeuristicWeights")

    def depth_for(self, empties: int) -> int:
        """Return the scheduled search depth for ``empties`` empty cells.

        Args:
            empties: Non-negative count of empty cells on the board.

        Returns:
            Scheduled player-move depth.

        Raises:
            ValueError: If ``empties`` is not a non-negative int.
        """
        if not _is_strict_int(empties) or empties < 0:
            raise ValueError("empties: expected non-negative int")
        for min_empties, depth in self.depth_schedule:
            if empties >= min_empties:
                return depth
        return self.depth_schedule[-1][1]

    @property
    def settings_hash(self) -> str:
        """Return a stable 64-character lowercase SHA-256 hex digest of all fields."""
        payload = {
            "chance_cutoff": float(self.chance_cutoff),
            "depth_schedule": [[min_e, depth] for min_e, depth in self.depth_schedule],
            "terminal_value": float(self.terminal_value),
            "weights": {
                "empty_weight": float(self.weights.empty_weight),
                "monotonicity_weight": float(self.weights.monotonicity_weight),
                "smoothness_weight": float(self.weights.smoothness_weight),
                "merge_weight": float(self.weights.merge_weight),
                "corner_weight": float(self.weights.corner_weight),
                "twist_weight": float(self.weights.twist_weight),
            },
        }
        text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Decision:
    """Immutable result of one expectimax move decision.

    Attributes:
        direction: Chosen direction in :data:`TIE_ORDER`.
        expected_value: Root max-node expected value.
        depth: Scheduled depth used for this decision.
        nodes: Total nodes entered (root, max, and chance nodes).
        elapsed_ms: Measured wall-clock duration in milliseconds.
        cache_hits: Transposition cache hits during this decision.
    """

    direction: str
    expected_value: float
    depth: int
    nodes: int
    elapsed_ms: float
    cache_hits: int


class NoLegalMove(Exception):
    """Raised by :func:`choose_move` when no legal slide exists on ``state``.

    Attributes:
        state: The terminal 16-tuple board state passed to :func:`choose_move`.
    """

    def __init__(self, state: tuple[int, ...]) -> None:
        """Initialise the exception with the terminal board state.

        Args:
            state: 16-tuple exponent state with no legal moves.
        """
        self.state = state
        super().__init__("no legal move on state")


@dataclass
class _SearchContext:
    """Per-decision mutable state shared across recursive search calls."""

    spec: RulesSpec
    weights: HeuristicWeights
    p4: float
    chance_cutoff: float
    terminal_value: float
    cache: dict[tuple[tuple[int, ...], int], float] = field(default_factory=dict)
    nodes: int = 0
    cache_hits: int = 0


def _max_node(state: tuple[int, ...], depth: int, ctx: _SearchContext) -> float:
    """Evaluate a max node with per-decision transposition caching.

    Args:
        state: Valid 16-tuple exponent board state.
        depth: Remaining player-move depth.
        ctx: Per-decision search context.

    Returns:
        Expected value of ``state`` at ``depth``.
    """
    ctx.nodes += 1
    key = (state, depth)
    cached = ctx.cache.get(key)
    if cached is not None:
        ctx.cache_hits += 1
        return cached

    if depth <= 0:
        value = heuristic.evaluate(state, ctx.weights, ctx.p4)
    else:
        best: float | None = None
        for direction in TIE_ORDER:
            post, _delta, changed = model.slide(state, direction)
            if not changed:
                continue
            child_value = _chance_node(post, depth - 1, ctx)
            if best is None or child_value > best:
                best = child_value
        value = ctx.terminal_value if best is None else best

    ctx.cache[key] = value
    return value


def _chance_node(
    post_slide_state: tuple[int, ...],
    depth: int,
    ctx: _SearchContext,
) -> float:
    """Evaluate a chance node over the spawn distribution of ``post_slide_state``.

    Args:
        post_slide_state: Valid 16-tuple exponent board state after a slide.
        depth: Remaining player-move depth for spawned child max nodes.
        ctx: Per-decision search context.

    Returns:
        Expected value across all spawn outcomes.
    """
    ctx.nodes += 1
    outcomes = model.spawn_outcomes(post_slide_state, ctx.spec)
    if not outcomes:
        return heuristic.evaluate(post_slide_state, ctx.weights, ctx.p4)

    total = 0.0
    for cell, tile_value, prob in outcomes:
        child = model.apply_spawn(post_slide_state, cell, tile_value)
        if prob < ctx.chance_cutoff:
            leaf = heuristic.evaluate(child, ctx.weights, ctx.p4)
        else:
            leaf = _max_node(child, depth, ctx)
        total += prob * leaf
    return total


def choose_move(
    state: tuple[int, ...],
    spec: RulesSpec,
    settings: EngineSettings,
) -> Decision:
    """Choose the best legal move for ``state`` under ``spec`` and ``settings``.

    Args:
        state: 16-tuple of non-negative tile exponents in row-major order.
        spec: Parsed :class:`RulesSpec`; must match :data:`CANONICAL_SPEC`.
        settings: Frozen :class:`EngineSettings` configuration.

    Returns:
        Frozen :class:`Decision` with chosen direction, expected value, depth,
        node count, measured ``elapsed_ms``, and cache hit count.

    Raises:
        RulesSpecMismatch: If ``spec`` differs from :data:`CANONICAL_SPEC`.
        ValueError: If ``state`` is malformed.
        NoLegalMove: If ``state`` has no legal slide direction.
    """
    require_canonical(spec)
    legal = model.legal_moves(state)
    if not legal:
        raise NoLegalMove(state)

    empties = state.count(0)
    depth = settings.depth_for(empties)
    p4 = heuristic.four_spawn_probability(spec)

    start = perf_counter()

    ctx = _SearchContext(
        spec=spec,
        weights=settings.weights,
        p4=p4,
        chance_cutoff=settings.chance_cutoff,
        terminal_value=settings.terminal_value,
    )
    ctx.nodes = 1
    best_direction: str | None = None
    best_value: float | None = None
    for direction in TIE_ORDER:
        if direction not in legal:
            continue
        post_slide, _delta, _changed = model.slide(state, direction)
        value = _chance_node(post_slide, depth - 1, ctx)
        if best_direction is None or value > best_value:  # type: ignore[operator]
            best_value = value
            best_direction = direction

    end = perf_counter()
    elapsed_ms = (end - start) * 1000.0

    return Decision(
        direction=best_direction,  # type: ignore[arg-type]
        expected_value=float(best_value),  # type: ignore[arg-type]
        depth=depth,
        nodes=ctx.nodes,
        elapsed_ms=elapsed_ms,
        cache_hits=ctx.cache_hits,
    )
