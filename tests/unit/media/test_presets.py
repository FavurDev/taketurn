"""Headless unit tests for taketurn.media.presets (AC-5)."""

from __future__ import annotations

import pytest

from taketurn.errors import AnimationInputError
from taketurn.media.presets import PRESETS, get_preset


def test_presets_values() -> None:
    # Arrange / Act
    github = PRESETS["github"]
    social = PRESETS["social"]
    # Assert
    assert github.name == "github"
    assert github.max_bytes == 5 * 1024 * 1024
    assert github.size == (700, 800)
    assert github.quality_ladder == (90, 85, 80, 75)
    assert github.decimate_steps == (2, 3, 4)
    assert social.name == "social"
    assert social.max_bytes == 15 * 1024 * 1024
    assert social.size == (700, 800)
    assert social.quality_ladder == (90, 85, 80, 75)
    assert social.decimate_steps == (2, 3, 4)


def test_get_preset_unknown_raises_tt162() -> None:
    # Arrange / Act
    assert get_preset("github") == PRESETS["github"]
    # Assert
    with pytest.raises(AnimationInputError) as exc_info:
        get_preset("nope")
    assert exc_info.value.code == "TT-162"
    assert exc_info.value.reason == "unknown_preset"
    assert "nope" in str(exc_info.value)
