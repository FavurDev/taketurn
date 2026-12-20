"""Headless unit tests for taketurn.media.caption."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from taketurn.errors import AnimationInputError
from taketurn.media.caption import build_captions
from taketurn.media.plan import FrameRef


def test_build_captions_mapping_and_fallback() -> None:
    # Arrange
    frames = [
        FrameRef(label="start", path="f0.png"),
        FrameRef(label="move-00001", path="f1.png"),
    ]
    mapping = {"start": "Opening Board"}
    # Act
    captions = build_captions(frames, mapping)
    # Assert
    assert captions == ("Opening Board", "move-00001")


def test_build_captions_jsonl(tmp_path: Path) -> None:
    # Arrange
    jsonl_path = tmp_path / "frames.jsonl"
    lines = [
        json.dumps({"label": "move-00001", "move": 1, "score": 100, "max_tile": 64}),
        json.dumps({"label": "start"}),
    ]
    jsonl_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    frames = [
        FrameRef(label="move-00001", path="f1.png"),
        FrameRef(label="start", path="f0.png"),
    ]
    # Act
    captions = build_captions(frames, jsonl_path)
    # Assert
    assert captions == ("Move 1 · Score 100 · Max 64", "start")


def test_build_captions_unreadable_raises_tt162(tmp_path: Path) -> None:
    # Arrange
    missing = tmp_path / "does_not_exist.jsonl"
    frames = [FrameRef(label="start", path="f0.png")]
    # Act / Assert
    with pytest.raises(AnimationInputError) as exc_info:
        build_captions(frames, missing)
    assert exc_info.value.code == "TT-162"
    assert exc_info.value.reason == "unreadable_captions"
