"""Headless unit tests for the ``x`` MP4 export preset and deterministic step-down."""

from __future__ import annotations

import pytest

from taketurn.errors import AnimationSizeBudgetError
from taketurn.media.presets import PRESETS, get_preset


def test_x_preset_resolves_to_sow_limits() -> None:
    """The ``x`` preset resolves to the SOW MP4 limits (H.264 High, yuv420p, even dims)."""
    # Arrange / Act
    preset = get_preset("x")

    # Assert
    assert preset == PRESETS["x"]
    assert preset.name == "x"
    assert preset.max_bytes == 15 * 1024 * 1024  # 15,728,640 bytes
    max_width, max_height = preset.size
    assert max_width <= 1280
    assert max_height <= 1024
    assert max_width % 2 == 0
    assert max_height % 2 == 0
    assert preset.codec == "h264"
    assert preset.profile.lower() == "high"
    assert preset.pix_fmt == "yuv420p"
    assert preset.max_fps == 60
    assert preset.max_duration_s == 140


def test_x_preset_step_down_lowers_bitrate_and_fps_deterministically() -> None:
    """Step-down lowers bitrate/fps deterministically until the size bound holds."""
    # Arrange
    from taketurn.media.presets import step_down_x_preset

    preset = get_preset("x")
    observed_attempts: list[tuple[int, int]] = []

    def fake_measure(bitrate_kbps: int, fps: int) -> int:
        observed_attempts.append((bitrate_kbps, fps))
        if len(observed_attempts) < 3:
            return preset.max_bytes + 500_000
        return preset.max_bytes - 1024

    # Act
    chosen_first = step_down_x_preset(preset, measure_bytes=fake_measure)
    first_trace = list(observed_attempts)
    observed_attempts.clear()
    chosen_second = step_down_x_preset(preset, measure_bytes=fake_measure)

    # Assert
    assert chosen_first == chosen_second
    assert first_trace == observed_attempts
    assert len(first_trace) == 3
    assert first_trace[-1][0] <= first_trace[0][0]
    assert first_trace[-1][1] <= first_trace[0][1]
    assert first_trace[-1] != first_trace[0]
    assert chosen_first.bitrate_kbps == first_trace[-1][0]
    assert chosen_first.fps == first_trace[-1][1]
    assert chosen_first.fps <= preset.max_fps


def test_x_preset_step_down_raises_tt163_when_budget_exhausted() -> None:
    """When every step-down rung exceeds max_bytes, AnimationSizeBudgetError (TT-163) is raised."""
    # Arrange
    from taketurn.media.presets import step_down_x_preset

    preset = get_preset("x")

    def always_oversize(_bitrate_kbps: int, _fps: int) -> int:
        return preset.max_bytes + 1

    # Act / Assert
    with pytest.raises(AnimationSizeBudgetError) as exc_info:
        step_down_x_preset(preset, measure_bytes=always_oversize)
    assert exc_info.value.code == "TT-163"
