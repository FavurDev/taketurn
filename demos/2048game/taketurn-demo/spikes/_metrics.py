# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""RSS-trend classifier and label-monotonicity checker (Phase 1 spike).

Indexing convention (pinned): "sample 1" = samples[0]; "sample 2" =
samples[1]; "sample 3" = samples[2] (warm-up boundary / first_ref);
"sample N" = samples[-1]. RSS is sampled every 100 moves, so the
per-sample OLS slope is already expressed in bytes per 100 moves and is
reported directly without further scaling.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from re import Pattern

GROWTH_THRESHOLD_BYTES_PER_100_MOVES: int = 1_000_000
RATIO_THRESHOLD: float = 1.25
WARMUP_SAMPLES: int = 2
MIN_SAMPLES_FOR_FIT: int = 4
LABEL_PATTERN: Pattern[str] = re.compile(r"^move-\d{5}$")
LABEL_STEP: int = 1


@dataclass(frozen=True)
class RssVerdict:
    """Classification outcome for a sampled RSS series."""

    verdict: str
    slope_bytes_per_100_moves: float
    first_ref: int
    last: int
    sample_count: int


@dataclass(frozen=True)
class LabelVerdict:
    """Monotonicity verdict for a list of move labels."""

    valid: bool
    first_offending_index: int | None
    reason: str | None


def classify_rss(samples: Sequence[int]) -> RssVerdict:
    """Classify a sampled RSS series as 'bounded' or 'growing'.

    Fit window is samples 3..N (zero-based indexes 2..n-1); the first two
    warm-up samples are excluded. RSS is sampled every 100 moves, so the
    per-sample OLS slope is already in bytes per 100 moves and is compared
    directly against GROWTH_THRESHOLD_BYTES_PER_100_MOVES. 'growing' iff the
    slope exceeds GROWTH_THRESHOLD_BYTES_PER_100_MOVES AND the last sample
    exceeds RATIO_THRESHOLD * samples[2]. Raises ValueError when fewer than
    MIN_SAMPLES_FOR_FIT samples are supplied.
    """
    n = len(samples)
    if n < MIN_SAMPLES_FOR_FIT:
        raise ValueError(
            "classify_rss requires at least "
            + str(MIN_SAMPLES_FOR_FIT)
            + " samples, received "
            + str(n)
        )
    fit_indexes = list(range(WARMUP_SAMPLES, n))
    fit_values = [samples[i] for i in fit_indexes]
    x_mean = sum(fit_indexes) / len(fit_indexes)
    y_mean = sum(fit_values) / len(fit_values)
    numerator = sum((x - x_mean) * (y - y_mean) for x, y in zip(fit_indexes, fit_values))
    denominator = sum((x - x_mean) ** 2 for x in fit_indexes)
    slope_per_sample = numerator / denominator
    slope_bytes_per_100_moves = slope_per_sample
    first_ref = samples[WARMUP_SAMPLES]
    last = samples[n - 1]
    slope_exceeds = slope_bytes_per_100_moves > GROWTH_THRESHOLD_BYTES_PER_100_MOVES
    ratio_exceeds = last > RATIO_THRESHOLD * first_ref
    if slope_exceeds and ratio_exceeds:
        verdict = "growing"
    else:
        verdict = "bounded"
    return RssVerdict(
        verdict=verdict,
        slope_bytes_per_100_moves=slope_bytes_per_100_moves,
        first_ref=first_ref,
        last=last,
        sample_count=n,
    )


def check_labels(labels: Sequence[str]) -> LabelVerdict:
    """Validate move labels as a strictly increasing, well-formed sequence.

    Each label must match ^move-\\d{5}$ and be exactly one greater than its
    predecessor. Returns valid=False with the first offending index and a
    reason in {'format','duplicate','decrease','gap'}; never raises. An empty
    sequence is valid.
    """
    previous_value: int | None = None
    for index, label in enumerate(labels):
        if label is None or not LABEL_PATTERN.fullmatch(label):
            return LabelVerdict(valid=False, first_offending_index=index, reason="format")
        current_value = int(label[5:])
        if previous_value is not None:
            if current_value == previous_value:
                return LabelVerdict(valid=False, first_offending_index=index, reason="duplicate")
            elif current_value < previous_value:
                return LabelVerdict(valid=False, first_offending_index=index, reason="decrease")
            elif current_value != previous_value + LABEL_STEP:
                return LabelVerdict(valid=False, first_offending_index=index, reason="gap")
        previous_value = current_value
    return LabelVerdict(valid=True, first_offending_index=None, reason=None)
