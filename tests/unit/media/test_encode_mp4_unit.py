"""Headless unit tests for taketurn.media.encode_mp4 error and atomic-write paths."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from taketurn.errors import (
    AnimationExportError,
    AnimationOutputError,
    MediaDependencyMissingError,
)
from taketurn.media.plan import FrameRef


def _make_fixture_frames(
    tmp_path: Path, count: int = 3
) -> tuple[list[FrameRef], list[int], list[str]]:
    """Create deterministic 700x800 PNG frames for unit tests."""
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    frames: list[FrameRef] = []
    durations: list[int] = []
    captions: list[str] = []
    for idx in range(count):
        path = frames_dir / f"frame_{idx:03d}.png"
        Image.new("RGB", (700, 800), (40 + idx * 30, 80, 120)).save(path, format="PNG")
        frames.append(
            FrameRef(path=path, label=f"move-{idx:05d}", run_id="run_0123456789ab", index=idx)
        )
        durations.append(120)
        captions.append(f"Move {idx}")
    return frames, durations, captions


def test_encode_mp4_missing_ffmpeg_raises_typed_error_without_partial_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing ffmpeg raises MediaDependencyMissingError (TT-161) and leaves no file at destination."""
    # Arrange
    from taketurn.media import encode_mp4
    from taketurn.media.presets import get_preset

    frames, durations, captions = _make_fixture_frames(tmp_path)
    out_path = tmp_path / "nested" / "out.mp4"
    monkeypatch.setattr("shutil.which", lambda _name: None)

    # Act / Assert
    with pytest.raises(MediaDependencyMissingError) as exc_info:
        encode_mp4.encode_mp4(
            frames,
            durations,
            captions,
            get_preset("x"),
            out_path,
        )
    assert isinstance(exc_info.value, AnimationExportError)
    assert exc_info.value.code == "TT-161"
    assert not out_path.exists()
    if out_path.parent.exists():
        assert list(out_path.parent.iterdir()) == []


def test_encode_mp4_ffmpeg_failure_raises_tt164_without_partial_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-zero ffmpeg exit raises AnimationOutputError (TT-164) and leaves no partial file."""
    # Arrange
    from taketurn.media import encode_mp4
    from taketurn.media.presets import get_preset

    frames, durations, captions = _make_fixture_frames(tmp_path)
    out_path = tmp_path / "nested" / "failed.mp4"
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")

    def fake_run(*_args: Any, **_kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(
            args=["ffmpeg"],
            returncode=1,
            stdout=b"",
            stderr=b"simulated ffmpeg encode failure",
        )

    monkeypatch.setattr("subprocess.run", fake_run)

    # Act / Assert
    with pytest.raises(AnimationOutputError) as exc_info:
        encode_mp4.encode_mp4(
            frames,
            durations,
            captions,
            get_preset("x"),
            out_path,
        )
    assert isinstance(exc_info.value, AnimationExportError)
    assert exc_info.value.code == "TT-164"
    assert not out_path.exists()
    if out_path.parent.exists():
        assert list(out_path.parent.iterdir()) == []
