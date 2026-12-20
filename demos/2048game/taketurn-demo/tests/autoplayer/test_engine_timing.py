"""Headless timing measurement tests for Phase 6 Sprint 2 Task 3 (SOW:P6.16).

Generates a deterministic 200-position set using a seeded pure-model playout
generator (never reads Task 2 corpus files), measures ``Decision.elapsed_ms``
over all 200 positions in memory, asserts the 250 ms decision budget, and
validates the retained record against ``EngineSettings()``.

Regenerating ``docs/evidence/phase-6-sprint-2/engine-timing.json`` is opt-in
only: set ``AUTOPLAYER_REGENERATE_TIMING=1`` in the environment.
"""

from __future__ import annotations

import json
import os
import platform
import random
import statistics
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from autoplayer.engine import (
    CANONICAL_SPEC,
    EngineSettings,
    apply_spawn,
    choose_move,
    legal_moves,
    slide,
    spawn_outcomes,
)

POSITION_COUNT = 200
TIMING_SEED = 6
BUDGET_MS = 250.0
REGENERATE_ENV = "AUTOPLAYER_REGENERATE_TIMING"
RECORD_PATH = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "evidence"
    / "phase-6-sprint-2"
    / "engine-timing.json"
)
ADJUSTMENTS: list[dict[str, object]] = [
    {
        "previous_depth_schedule": [[7, 2], [4, 3], [0, 4]],
        "new_depth_schedule": [[4, 2], [0, 3]],
        "previous_settings_hash": "1e8172698023247d2afa3ee239ee45c8f876222751d6b956d3ce8a5db5435c84",
        "previous_max_ms": 1298.531,
        "previous_median_ms": 101.332,
        "reason": "Initial depth schedule exceeded 250.0 ms budget on this host; lowered per blueprint contingency.",
    }
]


def generate_positions(
    count: int = POSITION_COUNT,
    seed: int = TIMING_SEED,
) -> list[tuple[int, ...]]:
    """Return ``count`` unique legal 4x4 board states from seeded pure-model playouts.

    Args:
        count: Number of unique legal positions to collect.
        seed: Integer seed for ``random.Random(f"engine-timing-{seed}")``.

    Returns:
        List of ``count`` 16-tuple exponent states, each with at least one legal move.

    Raises:
        AssertionError: If 10,000 playouts do not yield ``count`` unique positions.
    """
    rng = random.Random(f"engine-timing-{seed}")
    positions: list[tuple[int, ...]] = []
    seen: set[tuple[int, ...]] = set()
    playouts = 0

    while len(positions) < count:
        playouts += 1
        if playouts > 10_000:
            raise AssertionError("position generator exhausted without enough positions")
        state: tuple[int, ...] = (0,) * 16
        for _ in range(2):
            empty_cells = [i for i, e in enumerate(state) if e == 0]
            cell = rng.choice(empty_cells)
            value = 2 if rng.random() < 0.9 else 4
            state = apply_spawn(state, cell, value)
        for _step in range(400):
            if len(positions) >= count:
                break
            legal = legal_moves(state)
            if not legal:
                break
            if state not in seen:
                seen.add(state)
                positions.append(state)
            direction = rng.choice(legal)
            post, _delta, _changed = slide(state, direction)
            outcomes = spawn_outcomes(post, CANONICAL_SPEC)
            if not outcomes:
                state = post
                break
            cell, value, _prob = outcomes[rng.randrange(len(outcomes))]
            state = apply_spawn(post, cell, value)

    return positions


def _bucket(empties: int) -> str:
    """Return the default depth-schedule bucket label for an empty-cell count."""
    if empties >= 7:
        return "2"
    if empties >= 4:
        return "3"
    return "4"


def _regeneration_requested() -> bool:
    """Return True only when the opt-in regeneration env var is set to ``"1"``."""
    return os.environ.get(REGENERATE_ENV, "") == "1"


def assert_within_budget(max_ms: float, *, budget_ms: float = BUDGET_MS) -> None:
    """Assert that ``max_ms`` does not exceed ``budget_ms``.

    Args:
        max_ms: Observed maximum decision time in milliseconds.
        budget_ms: Maximum allowed decision time in milliseconds.

    Raises:
        AssertionError: If ``max_ms > budget_ms``.
    """
    if max_ms > budget_ms:
        raise AssertionError(f"max_ms={max_ms:.3f} exceeded budget {budget_ms}")


def measure_timing_payload(
    positions: list[tuple[int, ...]] | None = None,
    settings: EngineSettings | None = None,
) -> dict[str, object]:
    """Measure decision timing over ``positions`` in memory and return the payload dict.

    Args:
        positions: Optional list of 16-tuple exponent states; defaults to
            ``generate_positions()``.
        settings: Optional :class:`EngineSettings`; defaults to ``EngineSettings()``.

    Returns:
        Timing payload dictionary matching ``taketurn-demo/engine-timing/1``.
    """
    resolved_positions = generate_positions() if positions is None else positions
    resolved_settings = EngineSettings() if settings is None else settings
    _warmup = choose_move(resolved_positions[0], CANONICAL_SPEC, resolved_settings)

    samples: list[float] = []
    depth_counts: dict[str, int] = {"2": 0, "3": 0, "4": 0}
    for state in resolved_positions:
        decision = choose_move(state, CANONICAL_SPEC, resolved_settings)
        samples.append(decision.elapsed_ms)
        depth_counts[_bucket(state.count(0))] += 1

    max_ms = max(samples)
    median_ms = statistics.median(samples)
    mean_ms = statistics.fmean(samples)
    p95_ms = sorted(samples)[int(0.95 * (len(samples) - 1))]
    weights = resolved_settings.weights
    return {
        "schema": "taketurn-demo/engine-timing/1",
        "measured_utc": datetime.now(UTC).isoformat(),
        "host": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "machine": platform.machine(),
        },
        "positions": len(samples),
        "seed": TIMING_SEED,
        "budget_ms": BUDGET_MS,
        "max_ms": max_ms,
        "median_ms": median_ms,
        "mean_ms": mean_ms,
        "p95_ms": p95_ms,
        "met": max_ms <= BUDGET_MS,
        "depth_counts": depth_counts,
        "settings_hash": resolved_settings.settings_hash,
        "depth_schedule": [[min_e, depth] for min_e, depth in resolved_settings.depth_schedule],
        "chance_cutoff": resolved_settings.chance_cutoff,
        "terminal_value": resolved_settings.terminal_value,
        "weights": {
            "empty_weight": weights.empty_weight,
            "monotonicity_weight": weights.monotonicity_weight,
            "smoothness_weight": weights.smoothness_weight,
            "merge_weight": weights.merge_weight,
            "corner_weight": weights.corner_weight,
            "twist_weight": weights.twist_weight,
        },
        "adjustments": list(ADJUSTMENTS),
    }


def _write_record(payload: dict[str, object], target: Path) -> None:
    """Write ``payload`` atomically to ``target`` via temp file + fsync + replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix="engine-timing-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
        temp_path = None
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink(missing_ok=True)


def test_generate_positions_is_deterministic_and_covers_buckets() -> None:
    # Arrange & Act
    first = generate_positions()
    second = generate_positions()

    # Assert
    assert first == second
    assert len(first) == POSITION_COUNT
    assert len(set(first)) == POSITION_COUNT
    assert all(len(legal_moves(state)) > 0 for state in first)
    assert (0,) * 16 not in first
    empty_counts = [state.count(0) for state in first]
    assert any(e >= 7 for e in empty_counts)
    assert any(4 <= e <= 6 for e in empty_counts)
    assert any(e <= 3 for e in empty_counts)


def test_timing_200_positions_within_budget() -> None:
    # Arrange & Act
    payload = measure_timing_payload()
    max_ms = float(payload["max_ms"])  # type: ignore[arg-type]
    median_ms = float(payload["median_ms"])  # type: ignore[arg-type]

    # Assert
    assert payload["positions"] == POSITION_COUNT
    assert median_ms >= 0.0
    assert_within_budget(max_ms)

    if _regeneration_requested():
        _write_record(payload, RECORD_PATH)


def test_retained_timing_record_is_valid() -> None:
    # Arrange
    record = json.loads(RECORD_PATH.read_text(encoding="utf-8"))
    settings = EngineSettings()
    weights = settings.weights

    # Act & Assert
    assert record["schema"] == "taketurn-demo/engine-timing/1"
    assert record["positions"] == POSITION_COUNT
    assert record["budget_ms"] == BUDGET_MS
    assert isinstance(record["max_ms"], (int, float))
    assert record["max_ms"] <= BUDGET_MS
    assert isinstance(record["median_ms"], (int, float))
    assert record["median_ms"] >= 0.0
    assert record["met"] is True
    assert record["settings_hash"] == settings.settings_hash
    assert len(record["settings_hash"]) == 64
    assert all(ch in "0123456789abcdef" for ch in record["settings_hash"])
    assert record["depth_schedule"] == [[min_e, depth] for min_e, depth in settings.depth_schedule]
    assert record["chance_cutoff"] == settings.chance_cutoff
    assert record["weights"] == {
        "empty_weight": weights.empty_weight,
        "monotonicity_weight": weights.monotonicity_weight,
        "smoothness_weight": weights.smoothness_weight,
        "merge_weight": weights.merge_weight,
        "corner_weight": weights.corner_weight,
        "twist_weight": weights.twist_weight,
    }
    assert isinstance(record["adjustments"], list)
    assert isinstance(record["host"]["python"], str) and len(record["host"]["python"]) > 0
