"""Headless unit tests for frame selection and decimation (AC-2, AC-3)."""

from __future__ import annotations

import pytest

from taketurn.errors import AnimationInputError
from taketurn.media.plan import FrameRef, decimate_indices, select_frames


def test_select_frames_preserves_run_order_and_glob() -> None:
    # Arrange
    frames_by_run = [
        (
            "run_b",
            [
                FrameRef(label="start", path="b0.png", run_id="run_b", index=0),
                FrameRef(label="move-00001", path="b1.png", run_id="run_b", index=1),
                FrameRef(label="game-over", path="b2.png", run_id="run_b", index=2),
            ],
        ),
        (
            "run_a",
            [
                FrameRef(label="move-00002", path="a0.png", run_id="run_a", index=0),
            ],
        ),
    ]
    # Act
    selected = select_frames(frames_by_run, labels="move-*")
    # Assert
    assert tuple(f.label for f in selected) == ("move-00001", "move-00002")
    assert tuple(f.run_id for f in selected) == ("run_b", "run_a")


def test_select_frames_labels_none_selects_all() -> None:
    # Arrange
    frames_by_run = [
        ("run_2", [FrameRef(label="start", path="2a.png", run_id="run_2", index=0)]),
        ("run_1", [FrameRef(label="end", path="1a.png", run_id="run_1", index=0)]),
    ]
    # Act
    selected = select_frames(frames_by_run, labels=None)
    # Assert
    assert tuple(f.label for f in selected) == ("start", "end")
    assert tuple(f.run_id for f in selected) == ("run_2", "run_1")


def test_select_frames_empty_selection_raises_tt162() -> None:
    # Arrange
    frames_by_run = [
        (
            "run_1",
            [
                FrameRef(label="start", path="s.png", run_id="run_1", index=0),
                FrameRef(label="game-over", path="g.png", run_id="run_1", index=1),
            ],
        ),
    ]
    # Act / Assert
    with pytest.raises(AnimationInputError) as exc_info:
        select_frames(frames_by_run, labels="move-*")
    assert exc_info.value.code == "TT-162"
    assert exc_info.value.reason == "empty_selection"


def test_select_frames_no_frames_raises_tt162() -> None:
    # Arrange / Act / Assert
    with pytest.raises(AnimationInputError) as exc_info:
        select_frames([])
    assert exc_info.value.code == "TT-162"
    assert exc_info.value.reason == "no_frames"


def test_select_frames_run_without_screenshots_raises_tt162() -> None:
    # Arrange
    frames_by_run: list[tuple[str, list[FrameRef]]] = [("run_empty_42", [])]
    # Act / Assert
    with pytest.raises(AnimationInputError) as exc_info:
        select_frames(frames_by_run)
    assert exc_info.value.code == "TT-162"
    assert exc_info.value.reason == "run_has_no_screenshots"
    assert "run_empty_42" in str(exc_info.value)


def test_decimate_indices_step2() -> None:
    # Arrange / Act
    indices = decimate_indices(10, 2)
    # Assert
    assert indices == (0, 1, 3, 5, 7, 9)


def test_decimate_indices_noop() -> None:
    # Arrange / Act / Assert
    assert decimate_indices(5, 1) == (0, 1, 2, 3, 4)
    assert decimate_indices(2, 3) == (0, 1)
    assert decimate_indices(1, 2) == (0,)
