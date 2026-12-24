"""Headless unit tests for taketurn.media.layout (caption strip below and side-by-side composer)."""

from __future__ import annotations

import pytest
from PIL import Image

from taketurn.errors import AnimationExportError, AnimationInputError


def test_caption_strip_placed_below_700x800_frame_with_unchanged_pixels() -> None:
    """Caption strip is appended below the 700x800 frame and leaves all frame pixels unchanged."""
    # Arrange
    from taketurn.media.layout import append_caption_strip

    original = Image.new("RGB", (700, 800), (24, 96, 180))
    # Paint a distinctive marker near the bottom edge of the 700x800 board
    for x in range(10, 110):
        for y in range(740, 795):
            original.putpixel((x, y), (250, 220, 40))

    # Act
    composited = append_caption_strip(original, "Move 42 | Score 4096")

    # Assert
    assert composited.width == 700
    assert composited.height > 800
    top_region = composited.crop((0, 0, 700, 800))
    assert top_region.tobytes() == original.tobytes()


def test_side_by_side_composer_produces_combined_width_plus_gutter() -> None:
    """Side-by-side composer places two 700x800 frames next to each other with a gutter."""
    # Arrange
    from taketurn.media.layout import compose_side_by_side

    left = Image.new("RGB", (700, 800), (20, 120, 60))
    right = Image.new("RGB", (700, 800), (180, 50, 40))
    gutter = 20

    # Act
    combined = compose_side_by_side([left, right], gutter=gutter)

    # Assert
    assert combined.width == 700 + gutter + 700
    assert combined.height == 800
    assert combined.crop((0, 0, 700, 800)).tobytes() == left.tobytes()
    assert combined.crop((700 + gutter, 0, 700 + gutter + 700, 800)).tobytes() == right.tobytes()


@pytest.mark.parametrize("run_count", [1, 3])
def test_side_by_side_composer_refuses_non_pair_run_counts(run_count: int) -> None:
    """Side-by-side composer refuses 1 or 3 runs with AnimationInputError (TT-162)."""
    # Arrange
    from taketurn.media.layout import compose_side_by_side

    frames = [Image.new("RGB", (700, 800), (50 * idx, 60, 70)) for idx in range(run_count)]

    # Act / Assert
    with pytest.raises(AnimationInputError) as exc_info:
        compose_side_by_side(frames)
    assert isinstance(exc_info.value, AnimationExportError)
    assert exc_info.value.code == "TT-162"


@pytest.mark.parametrize("grid_layout", ["2x2", "grid", "3x3"])
def test_validate_layout_refuses_grid_layouts(grid_layout: str) -> None:
    """Grid layouts are refused with AnimationInputError (TT-162)."""
    # Arrange
    from taketurn.media.layout import validate_layout

    # Act / Assert
    with pytest.raises(AnimationInputError) as exc_info:
        validate_layout(grid_layout, run_count=2)
    assert isinstance(exc_info.value, AnimationExportError)
    assert exc_info.value.code == "TT-162"


def test_side_by_side_composer_empty_left_raises_tt162_naming_left_side() -> None:
    """Empty left sequence raises AnimationInputError (TT-162) naming the left side."""
    # Arrange
    from taketurn.media.layout import compose_side_by_side

    frame = Image.new("RGB", (700, 800), (20, 120, 60))

    # Act
    with pytest.raises(AnimationInputError) as exc_info:
        compose_side_by_side([[], [frame]])

    # Assert
    assert isinstance(exc_info.value, AnimationExportError)
    assert exc_info.value.code == "TT-162"
    assert "left" in str(exc_info.value).lower()


def test_side_by_side_composer_empty_right_raises_tt162_naming_right_side() -> None:
    """Empty right sequence raises AnimationInputError (TT-162) naming the right side."""
    # Arrange
    from taketurn.media.layout import compose_side_by_side

    frame = Image.new("RGB", (700, 800), (180, 50, 40))

    # Act
    with pytest.raises(AnimationInputError) as exc_info:
        compose_side_by_side([[frame], []])

    # Assert
    assert isinstance(exc_info.value, AnimationExportError)
    assert exc_info.value.code == "TT-162"
    assert "right" in str(exc_info.value).lower()
