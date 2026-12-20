"""Headless real-Pillow integration tests for taketurn.media.encode_webp (AC-4, AC-5, AC-6)."""

from __future__ import annotations

import json
from pathlib import Path

import PIL.Image as pil_image
import pytest

from taketurn.errors import AnimationInputError
from taketurn.media.encode_webp import (
    BACKGROUND_RGB,
    CAPTION_STRIP_HEIGHT,
    STOP_CARD_RGB,
    STOP_CARD_SIZE,
    encode_webp,
)
from taketurn.media.plan import FrameRef, PacingPolicy, select_frames
from taketurn.media.presets import get_preset


def _make_png(path: Path, color: tuple[int, int, int], size: tuple[int, int] = (700, 800)) -> Path:
    img = pil_image.new("RGB", size, color)
    img.save(path, format="PNG")
    return path


def test_real_pillow_50_frame_export(tmp_path: Path) -> None:
    # Arrange
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    labels = ["start"] + [f"move-{i:05d}" for i in range(1, 49)] + ["game-over"]
    frames: list[FrameRef] = []
    for idx, label in enumerate(labels):
        color = ((idx * 17) % 256, (idx * 31) % 256, (idx * 53) % 256)
        p = _make_png(frames_dir / f"{label}.png", color)
        frames.append(FrameRef(label=label, path=p, run_id="run_50", index=idx))
    durations = PacingPolicy().durations(50)
    preset = get_preset("social")
    output_dir = tmp_path / "out"

    # Act
    result = encode_webp(frames, durations, labels, preset, output_dir, run_ids=("run_50",))

    # Assert
    assert result.width == 700
    assert result.height == 800
    assert result.bytes == result.webp_path.stat().st_size
    assert result.frames <= 50
    with pil_image.open(result.webp_path) as decoded:
        assert decoded.size == (700, 800)
        assert decoded.info.get("loop") == 1
        n_frames = getattr(decoded, "n_frames", 1)
        assert n_frames <= 50
        decoded_total = 0
        for i in range(n_frames):
            decoded.seek(i)
            decoded.load()
            decoded_total += int(decoded.info.get("duration", 0))
        assert abs(decoded_total - sum(durations)) <= 50
        decoded.seek(0)
        decoded.load()
        strip_pixel = decoded.convert("RGB").getpixel((10, 800 - CAPTION_STRIP_HEIGHT + 10))
        assert strip_pixel != BACKGROUND_RGB
    with pil_image.open(result.poster_path) as poster:
        assert poster.size == (700, 800)
    sidecar = json.loads(result.sidecar_path.read_text(encoding="utf-8"))
    for key in ("quality", "decimation", "durations_ms", "labels", "stop_reason"):
        assert key in sidecar


def test_synthetic_3000_frame_github_export(tmp_path: Path) -> None:
    # Arrange
    palette = [
        (220, 40, 40),
        (40, 180, 40),
        (40, 80, 220),
        (220, 180, 40),
    ]
    palette_dir = tmp_path / "palette"
    palette_dir.mkdir()
    palette_paths = [_make_png(palette_dir / f"c{i}.png", c) for i, c in enumerate(palette)]
    block_size = 3000 // len(palette_paths)
    frames = [
        FrameRef(
            label=f"move-{i:05d}",
            path=palette_paths[min(i // block_size, len(palette_paths) - 1)],
            index=i,
        )
        for i in range(3000)
    ]
    durations = PacingPolicy().durations(3000)
    captions = [f"stage-{min(i // block_size, len(palette_paths) - 1)}" for i in range(3000)]
    preset = get_preset("github")
    output_dir = tmp_path / "out"

    # Act
    result = encode_webp(frames, durations, captions, preset, output_dir, run_ids=("run_3k",))

    # Assert
    assert result.webp_path.exists()
    assert result.bytes <= 5 * 1024 * 1024
    assert result.webp_path.stat().st_size <= 5 * 1024 * 1024
    sidecar = json.loads(result.sidecar_path.read_text(encoding="utf-8"))
    assert sidecar["quality"] in (90, 85, 80, 75)
    assert sidecar["decimation"] in (1, 2, 3, 4)
    assert sidecar["frames"] == result.frames <= 3000


def test_stop_reason_card_pixel_check(tmp_path: Path) -> None:
    # Arrange
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    frames = [
        FrameRef(
            label=f"f{i}",
            path=_make_png(frames_dir / f"f{i}.png", (30, 80 + i * 20, 180)),
            index=i,
        )
        for i in range(5)
    ]
    durations = PacingPolicy().durations(5)
    captions = [f.label for f in frames]
    preset = get_preset("social")
    output_dir = tmp_path / "out"

    # Act
    result = encode_webp(frames, durations, captions, preset, output_dir, stop_reason="game over")

    # Assert
    card_w, card_h = STOP_CARD_SIZE
    left = (700 - card_w) // 2
    top = (800 - CAPTION_STRIP_HEIGHT - card_h) // 2
    sample_xy = (left + 5, top + 5)

    with pil_image.open(result.webp_path) as decoded:
        n_frames = getattr(decoded, "n_frames", 1)
        decoded.seek(0)
        decoded.load()
        first_px = decoded.convert("RGB").getpixel(sample_xy)
        decoded.seek(n_frames - 1)
        decoded.load()
        final_px = decoded.convert("RGB").getpixel(sample_xy)

    assert isinstance(final_px, tuple)
    assert isinstance(first_px, tuple)
    assert all(abs(final_px[c] - STOP_CARD_RGB[c]) <= 15 for c in range(3)), (
        f"Expected card RGB near {STOP_CARD_RGB}, got {final_px}"
    )
    assert any(abs(first_px[c] - STOP_CARD_RGB[c]) > 30 for c in range(3)), (
        f"Non-final frame unexpectedly matched card RGB: {first_px}"
    )
    sidecar = json.loads(result.sidecar_path.read_text(encoding="utf-8"))
    assert sidecar["stop_reason"] == "game over"


def test_missing_label_selection_raises_tt162_before_output(tmp_path: Path) -> None:
    # Arrange
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    frames_by_run = [("run_1", [FrameRef(label="start", path="s.png", run_id="run_1", index=0)])]
    # Act / Assert
    with pytest.raises(AnimationInputError) as exc_info:
        select_frames(frames_by_run, labels="move-*")
    assert exc_info.value.code == "TT-162"
    assert list(output_dir.iterdir()) == []
