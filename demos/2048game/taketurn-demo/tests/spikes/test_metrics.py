"""Phase 1 Sprint 3 Task 2 red-phase suite for spikes._metrics."""

from __future__ import annotations

import pytest

from spikes._metrics import check_labels, classify_rss


def test_classify_rss_flat_series_is_bounded() -> None:
    # Arrange
    samples = [50_000_000, 50_100_000, 50_050_000, 49_950_000, 50_020_000, 50_010_000]
    # Act
    result = classify_rss(samples)
    # Assert
    assert result.verdict == "bounded"
    assert abs(result.slope_bytes_per_100_moves) < 1_000_000


def test_classify_rss_slope_is_bytes_per_100_moves_without_multiplier() -> None:
    # Arrange
    base = 50_000_000
    per_sample_delta = 996
    samples = [
        base,
        base,
        base + per_sample_delta * 1,
        base + per_sample_delta * 2,
        base + per_sample_delta * 3,
        base + per_sample_delta * 4,
    ]
    # Act
    result = classify_rss(samples)
    # Assert
    assert result.slope_bytes_per_100_moves == pytest.approx(996, rel=1e-9)
    assert result.verdict == "bounded"
    assert result.slope_bytes_per_100_moves < 1_000
    assert result.first_ref == samples[2]
    assert result.last == samples[-1]
    assert result.sample_count == len(samples)


def test_classify_rss_linear_growth_is_growing() -> None:
    # Arrange
    base = 10_000_000
    samples = [base, base, base + 2_000_000, base + 4_000_000, base + 6_000_000, base + 8_000_000]
    # Act
    result = classify_rss(samples)
    # Assert
    assert result.verdict == "growing"
    assert result.slope_bytes_per_100_moves > 1_000_000
    assert result.last > 1.25 * result.first_ref


def test_classify_rss_fit_window_excludes_warmup() -> None:
    # Arrange
    samples = [99_000_000, 99_000_000, 50_000_000, 50_000_000, 50_000_000, 50_000_000]
    # Act
    result = classify_rss(samples)
    # Assert
    assert result.first_ref == samples[2]
    assert result.verdict == "bounded"
    assert result.sample_count == len(samples)


def test_classify_rss_sample_three_is_index_two() -> None:
    # Arrange
    samples = [91_000_000, 92_000_000, 50_000_000, 50_000_000, 50_000_000, 50_000_000]
    # Act
    result = classify_rss(samples)
    # Assert
    assert result.first_ref == samples[2]
    assert result.first_ref == 50_000_000


@pytest.mark.parametrize("count", [0, 1, 2, 3])
def test_classify_rss_too_few_samples_raises(count: int) -> None:
    # Arrange
    short = [50_000_000] * count
    # Act
    with pytest.raises(ValueError) as exc_info:
        classify_rss(short)
    # Assert
    assert str(count) in str(exc_info.value)
    assert "4" in str(exc_info.value)


def test_classify_rss_slope_only_does_not_trigger_growing() -> None:
    # Arrange
    samples = [50_000_000, 50_000_000, 50_000_000, 60_000_000, 61_000_000, 61_000_000]
    # Act
    result = classify_rss(samples)
    # Assert
    assert result.verdict == "bounded"
    assert not (result.last > 1.25 * result.first_ref)


def test_classify_rss_verdict_fields() -> None:
    # Arrange
    base = 10_000_000
    samples = [base, base, base + 2_000_000, base + 4_000_000, base + 6_000_000, base + 8_000_000]
    # Act
    result = classify_rss(samples)
    # Assert
    assert result.slope_bytes_per_100_moves > 1_000_000
    assert result.first_ref == samples[2]
    assert result.last == samples[-1]


def test_check_labels_contiguous_sequence_is_valid() -> None:
    # Arrange
    labels = [f"move-{i:05d}" for i in range(1, 1001)]
    # Act
    result = check_labels(labels)
    # Assert
    assert result.valid is True
    assert result.first_offending_index is None
    assert result.reason is None


def test_check_labels_duplicate_is_invalid() -> None:
    # Arrange
    labels = ["move-00001", "move-00002", "move-00002", "move-00003"]
    # Act
    result = check_labels(labels)
    # Assert
    assert result.valid is False
    assert result.first_offending_index == 2
    assert result.reason == "duplicate"


def test_check_labels_gap_is_invalid() -> None:
    # Arrange
    labels = ["move-00001", "move-00002", "move-00004"]
    # Act
    result = check_labels(labels)
    # Assert
    assert result.valid is False
    assert result.first_offending_index == 2
    assert result.reason == "gap"


def test_check_labels_chunked_run_packages_are_valid() -> None:
    # Arrange
    chunk_a = [f"move-{i:05d}" for i in range(1, 251)]
    chunk_b = [f"move-{i:05d}" for i in range(251, 501)]
    chunk_c = [f"move-{i:05d}" for i in range(501, 751)]
    combined = chunk_a + chunk_b + chunk_c
    # Act
    result = check_labels(combined)
    # Assert
    assert result.valid is True
    assert result.first_offending_index is None


def test_check_labels_malformed_is_format_failure() -> None:
    # Arrange
    labels = ["move-00001", "move-1"]
    # Act
    result = check_labels(labels)
    # Assert
    assert result.valid is False
    assert result.first_offending_index == 1
    assert result.reason == "format"


def test_check_labels_decrease_precedes_gap() -> None:
    # Arrange
    labels = ["move-00005", "move-00003"]
    # Act
    result = check_labels(labels)
    # Assert
    assert result.valid is False
    assert result.first_offending_index == 1
    assert result.reason == "decrease"


def test_check_labels_empty_is_valid() -> None:
    # Arrange
    labels: list[str] = []
    # Act
    result = check_labels(labels)
    # Assert
    assert result.valid is True
    assert result.first_offending_index is None
    assert result.reason is None


@pytest.mark.parametrize(
    ("labels", "expected_valid", "expected_index", "expected_reason"),
    [
        (["move-00001"], True, None, None),
        (["move-00001", "move-00003"], False, 1, "gap"),
        (["move-00002", "move-00001"], False, 1, "decrease"),
        (["move-00001", "move-00001"], False, 1, "duplicate"),
        (["move-00001", "move-0002"], False, 1, "format"),
        (["move-00001", None], False, 1, "format"),
    ],
)
def test_check_labels_parametrized_table(
    labels: list, expected_valid: bool, expected_index: int | None, expected_reason: str | None
) -> None:
    # Arrange
    # Act
    result = check_labels(labels)
    # Assert
    assert result.valid is expected_valid
    assert result.first_offending_index == expected_index
    assert result.reason == expected_reason


def test_module_import_is_headless_and_side_effect_free() -> None:
    # Arrange
    import spikes._metrics as metrics

    # Act
    rss = classify_rss([50_000_000, 50_000_000, 50_000_000, 50_000_000])
    labels = check_labels(["move-00001", "move-00002"])
    # Assert
    assert rss.verdict in ("bounded", "growing")
    assert labels.valid is True
    assert hasattr(metrics, "classify_rss")
    assert hasattr(metrics, "check_labels")
