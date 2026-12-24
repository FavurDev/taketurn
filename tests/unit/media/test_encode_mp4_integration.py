"""Headless real-ffmpeg integration tests for taketurn.media.encode_mp4."""

from __future__ import annotations

import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image

from taketurn.media.plan import FrameRef

_FFMPEG_MISSING = shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None


@pytest.mark.skipif(
    _FFMPEG_MISSING,
    reason="ENVIRONMENT_LIMITED:toolchain - ffmpeg/ffprobe not available on PATH",
)
def test_encode_mp4_real_ffmpeg_meets_x_preset_limits(tmp_path: Path) -> None:
    """Real ffmpeg export of a fixture frame series yields an MP4 inside every x-preset limit."""
    # Arrange
    from taketurn.media.encode_mp4 import encode_mp4
    from taketurn.media.presets import get_preset

    frames_dir = tmp_path / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    frames: list[FrameRef] = []
    durations: list[int] = []
    captions: list[str] = []
    for idx in range(5):
        img_path = frames_dir / f"frame_{idx:03d}.png"
        Image.new("RGB", (700, 800), (30 + idx * 40, 90, 150)).save(img_path, format="PNG")
        frames.append(
            FrameRef(path=img_path, label=f"move-{idx:05d}", run_id="run_0123456789ab", index=idx)
        )
        durations.append(120)
        captions.append(f"Move {idx}")

    preset = get_preset("x")
    out_path = tmp_path / "nested" / "clip-x.mp4"

    # Act
    encode_mp4(frames, durations, captions, preset, out_path)

    # Assert
    assert out_path.exists()
    file_size = out_path.stat().st_size
    assert 0 < file_size <= 15_728_640

    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    info = json.loads(probe.stdout)
    video_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    assert len(video_streams) == 1
    stream = video_streams[0]
    assert stream["codec_name"] == "h264"
    assert "high" in str(stream.get("profile", "")).lower()
    assert stream["pix_fmt"] == "yuv420p"
    width = int(stream["width"])
    height = int(stream["height"])
    assert width % 2 == 0 and height % 2 == 0
    assert width <= 1280 and height <= 1024
    fps = float(Fraction(stream["r_frame_rate"]))
    assert 0.0 < fps <= 60.0
    duration = float(info["format"]["duration"])
    assert 0.0 < duration <= 140.0
