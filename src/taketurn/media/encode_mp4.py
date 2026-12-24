"""FFmpeg-backed MP4 encoder with x-preset step-down and atomic writes.

Pillow is imported lazily inside functions, never at module import time.
FFmpeg is invoked via :func:`subprocess.run` with a bounded timeout and
atomic temp-file-then-replace output semantics.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from taketurn.errors import (
    AnimationInputError,
    AnimationOutputError,
    MediaDependencyMissingError,
)
from taketurn.media.layout import (
    DEFAULT_GUTTER_PX,
    append_caption_strip,
    compose_side_by_side,
)
from taketurn.media.plan import FrameRef
from taketurn.media.presets import ExportPreset, step_down_x_preset

DEFAULT_FFMPEG_TIMEOUT_S = 300.0


@dataclass(frozen=True, slots=True)
class Mp4Export:
    """Metadata describing a completed MP4 export.

    Attributes:
        mp4_path: Final path of the written MP4 file.
        bytes: Byte size of the written MP4 file.
        frames: Number of source frames included in the export.
        fps: Encoded video frame rate in frames per second.
        bitrate_kbps: Encoded video bitrate in kilobits per second.
        preset: Name of the export preset used.
        width: Encoded video width in pixels (even).
        height: Encoded video height in pixels (even).
        duration_s: Planned video duration in seconds.
    """

    mp4_path: Path
    bytes: int
    frames: int
    fps: int
    bitrate_kbps: int
    preset: str
    width: int
    height: int
    duration_s: float


def _load_pil_image() -> Any:
    try:
        import PIL.Image as pil_image
    except ImportError as exc:
        raise MediaDependencyMissingError() from exc
    return pil_image


def _fit_even_dimensions(src_w: int, src_h: int, max_w: int, max_h: int) -> tuple[int, int]:
    """Scale ``(src_w, src_h)`` to fit within ``(max_w, max_h)`` with even dimensions."""
    scale = min(1.0, max_w / src_w, max_h / src_h)
    width = max(2, (int(src_w * scale) // 2) * 2)
    height = max(2, (int(src_h * scale) // 2) * 2)
    return width, height


def _open_rgb_frame(pil_image: Any, frame: FrameRef) -> Any:
    try:
        with pil_image.open(frame.path) as raw:
            return raw.convert("RGB")
    except OSError as exc:
        raise AnimationInputError(
            reason="unreadable_frame",
            run_id=frame.run_id or "",
            label=frame.label,
            path=frame.path,
        ) from exc


def _render_frame_images(
    pil_image: Any,
    frames: Sequence[FrameRef],
    captions: Sequence[str],
    preset: ExportPreset,
    *,
    paired_frames: Sequence[tuple[FrameRef, FrameRef]] | None,
    paired_captions: Sequence[tuple[str, str]] | None,
    gutter: int,
    work_dir: Path,
) -> tuple[list[Path], int, int]:
    """Render all frames with caption strips below and save to ``work_dir``."""
    rendered_paths: list[Path] = []
    target_w = 0
    target_h = 0
    resampling = getattr(pil_image, "Resampling", pil_image).LANCZOS

    if paired_frames is not None:
        for idx, (left_ref, right_ref) in enumerate(paired_frames):
            left_img = _open_rgb_frame(pil_image, left_ref)
            right_img = _open_rgb_frame(pil_image, right_ref)
            if paired_captions is not None:
                left_cap, right_cap = paired_captions[idx]
            else:
                left_cap, right_cap = left_ref.label, right_ref.label
            left_captioned = append_caption_strip(left_img, left_cap)
            right_captioned = append_caption_strip(right_img, right_cap)
            composed = compose_side_by_side([left_captioned, right_captioned], gutter=gutter)
            if idx == 0:
                target_w, target_h = _fit_even_dimensions(
                    composed.size[0], composed.size[1], preset.size[0], preset.size[1]
                )
            if composed.size != (target_w, target_h):
                composed = composed.resize((target_w, target_h), resampling)
            out_file = work_dir / f"frame_{idx:06d}.png"
            composed.save(out_file, format="PNG", compress_level=1)
            rendered_paths.append(out_file)
    else:
        for idx, (frame_ref, caption_text) in enumerate(zip(frames, captions, strict=True)):
            img = _open_rgb_frame(pil_image, frame_ref)
            captioned = append_caption_strip(img, caption_text)
            if idx == 0:
                target_w, target_h = _fit_even_dimensions(
                    captioned.size[0], captioned.size[1], preset.size[0], preset.size[1]
                )
            if captioned.size != (target_w, target_h):
                captioned = captioned.resize((target_w, target_h), resampling)
            out_file = work_dir / f"frame_{idx:06d}.png"
            captioned.save(out_file, format="PNG", compress_level=1)
            rendered_paths.append(out_file)

    return rendered_paths, target_w, target_h


def _write_concat_file(
    work_dir: Path,
    frame_paths: Sequence[Path],
    durations_ms: Sequence[int],
    max_duration_s: int,
) -> tuple[Path, float]:
    """Write an ffmpeg concat demuxer manifest respecting ``max_duration_s``."""
    raw_total_s = sum(max(1, d) for d in durations_ms) / 1000.0
    scale = (max_duration_s - 0.5) / raw_total_s if raw_total_s > max_duration_s else 1.0
    scaled_durations = [max(0.017, (max(1, d) / 1000.0) * scale) for d in durations_ms]
    total_s = sum(scaled_durations)

    concat_path = work_dir / "concat.txt"
    lines: list[str] = []
    for path, dur_s in zip(frame_paths, scaled_durations, strict=True):
        escaped = path.as_posix().replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
        lines.append(f"duration {dur_s:.6f}")
    last_escaped = frame_paths[-1].as_posix().replace("'", "'\\''")
    lines.append(f"file '{last_escaped}'")
    concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return concat_path, total_s


def _run_ffmpeg_once(
    ffmpeg_bin: str,
    concat_path: Path,
    tmp_mp4: Path,
    *,
    preset: ExportPreset,
    bitrate_kbps: int,
    fps: int,
    timeout_s: float,
) -> int:
    """Invoke ffmpeg once and return the resulting file size in bytes."""
    profile = preset.profile or "high"
    pix_fmt = preset.pix_fmt or "yuv420p"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_path),
        "-c:v",
        "libx264",
        "-profile:v",
        profile,
        "-pix_fmt",
        pix_fmt,
        "-r",
        str(fps),
        "-b:v",
        f"{bitrate_kbps}k",
        "-maxrate",
        f"{bitrate_kbps}k",
        "-bufsize",
        f"{bitrate_kbps * 2}k",
        "-t",
        str(preset.max_duration_s),
        "-movflags",
        "+faststart",
        str(tmp_mp4),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        raise AnimationOutputError(
            reason="ffmpeg_timeout",
            path=tmp_mp4,
            hint=f"ffmpeg exceeded timeout of {timeout_s}s",
        ) from exc
    except OSError as exc:
        raise AnimationOutputError(
            reason="encode_failed",
            path=tmp_mp4,
            hint=str(exc),
        ) from exc

    if proc.returncode != 0 or not tmp_mp4.exists():
        stderr_first = (
            proc.stderr.strip().splitlines()[0] if proc.stderr.strip() else "ffmpeg failed"
        )
        raise AnimationOutputError(
            reason="encode_failed",
            path=tmp_mp4,
            hint=stderr_first,
        )
    return tmp_mp4.stat().st_size


def encode_mp4(
    frames: Sequence[FrameRef],
    durations: Sequence[int],
    captions: Sequence[str],
    preset: ExportPreset,
    output_path: Path | str,
    *,
    paired_frames: Sequence[tuple[FrameRef, FrameRef]] | None = None,
    paired_captions: Sequence[tuple[str, str]] | None = None,
    gutter: int = DEFAULT_GUTTER_PX,
    timeout_s: float = DEFAULT_FFMPEG_TIMEOUT_S,
) -> Mp4Export:
    """Encode frame series into an MP4 file via ffmpeg with atomic write semantics.

    Args:
        frames: Ordered frame descriptors for single-run export.
        durations: Per-frame display durations in milliseconds.
        captions: Per-frame caption strings rendered in a strip below each frame.
        preset: Target export preset (typically ``PRESETS["x"]``).
        output_path: Destination MP4 file path (parents are created on demand).
        paired_frames: Optional sequence of ``(left, right)`` FrameRef pairs for
            side-by-side export.
        paired_captions: Optional sequence of ``(left_caption, right_caption)``
            pairs when ``paired_frames`` is provided.
        gutter: Horizontal gutter width in pixels for side-by-side layout.
        timeout_s: Bounded timeout in seconds per ffmpeg invocation.

    Returns:
        :class:`Mp4Export` metadata for the written MP4 file.

    Raises:
        MediaDependencyMissingError: If ``ffmpeg`` is not on PATH or Pillow is
            not installed (TT-161).
        AnimationInputError: If inputs are empty or mismatched (TT-162).
        AnimationSizeBudgetError: If step-down cannot satisfy ``preset.max_bytes``
            (TT-163).
        AnimationOutputError: If ffmpeg fails, times out, or writing fails (TT-164).
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        raise MediaDependencyMissingError(
            message="ffmpeg is required for MP4 export but was not found on PATH",
            reason="ffmpeg_missing",
            hint="install ffmpeg and ensure it is on PATH",
        )

    frame_count = len(paired_frames) if paired_frames is not None else len(frames)
    if frame_count == 0:
        raise AnimationInputError(reason="no_frames")
    if len(durations) != frame_count:
        raise AnimationInputError(reason="duration_mismatch")
    if paired_frames is None and len(captions) != frame_count:
        raise AnimationInputError(reason="caption_mismatch")

    pil_image = _load_pil_image()
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp4 = dest.parent / f".{dest.name}.{os.getpid()}.tmp.mp4"

    try:
        with tempfile.TemporaryDirectory(prefix="taketurn_mp4_") as tmp_dir_str:
            work_dir = Path(tmp_dir_str)
            frame_paths, width, height = _render_frame_images(
                pil_image,
                frames,
                captions,
                preset,
                paired_frames=paired_frames,
                paired_captions=paired_captions,
                gutter=gutter,
                work_dir=work_dir,
            )
            concat_path, duration_s = _write_concat_file(
                work_dir, frame_paths, durations, preset.max_duration_s
            )

            def _measure(bitrate_kbps: int, fps: int) -> int:
                return _run_ffmpeg_once(
                    ffmpeg_bin,
                    concat_path,
                    tmp_mp4,
                    preset=preset,
                    bitrate_kbps=bitrate_kbps,
                    fps=fps,
                    timeout_s=timeout_s,
                )

            chosen = step_down_x_preset(preset, _measure)
            final_bytes = tmp_mp4.stat().st_size
            os.replace(tmp_mp4, dest)
            return Mp4Export(
                mp4_path=dest,
                bytes=final_bytes,
                frames=frame_count,
                fps=chosen.fps,
                bitrate_kbps=chosen.bitrate_kbps,
                preset=preset.name,
                width=width,
                height=height,
                duration_s=duration_s,
            )
    finally:
        if tmp_mp4.exists():
            try:
                tmp_mp4.unlink()
            except OSError:
                pass
