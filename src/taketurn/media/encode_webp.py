"""Lazy-Pillow animated WebP encoder with quality ladder, decimation, and atomic writes.

Pillow is imported exclusively inside :func:`_load_image_module` (and lazy draw helpers),
never at module import time.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from taketurn._logging import get_logger
from taketurn.errors import (
    AnimationInputError,
    AnimationOutputError,
    AnimationSizeBudgetError,
    MediaDependencyMissingError,
)
from taketurn.media.plan import FrameRef, decimate_indices
from taketurn.media.presets import ExportPreset

CAPTION_STRIP_HEIGHT = 64
CAPTION_STRIP_RGB = (24, 24, 24)
CAPTION_TEXT_RGB = (240, 240, 240)
STOP_CARD_RGB = (200, 40, 40)
STOP_CARD_SIZE = (600, 120)
STOP_CARD_TEXT_RGB = (255, 255, 255)
BACKGROUND_RGB = (0, 0, 0)
WEBP_METHOD = 4
WEBP_LOOP = 1
_MAX_CAPTION_CHARS = 80


@dataclass(frozen=True, slots=True)
class AnimationExport:
    """Result metadata for a completed animated WebP export.

    Attributes:
        webp_path: Final path to the written animated WebP file.
        poster_path: Final path to the poster PNG (final composited frame).
        sidecar_path: Final path to the JSON sidecar metadata file.
        bytes: Size of the written WebP file in bytes.
        frames: Number of frames encoded into the WebP.
        width: Output width in pixels.
        height: Output height in pixels.
        quality: Final WebP quality rung used.
        decimation: Decimation divisor used (``1`` means no decimation).
        preset: Preset name used.
        run_ids: Ordered tuple of source run identifiers.
    """

    webp_path: Path
    poster_path: Path
    sidecar_path: Path
    bytes: int
    frames: int
    width: int
    height: int
    quality: int
    decimation: int
    preset: str
    run_ids: tuple[str, ...]


def _load_image_module(image_module: Any | None) -> Any:
    if image_module is not None:
        return image_module
    try:
        import PIL.Image as pil_image
    except ImportError as exc:
        raise MediaDependencyMissingError() from exc
    return pil_image


def _get_image_draw(image_module: Any) -> Any:
    draw_mod = getattr(image_module, "ImageDraw", None)
    if draw_mod is not None:
        return draw_mod
    import PIL.ImageDraw as pil_draw

    return pil_draw


def _get_image_font(image_module: Any) -> Any:
    font_mod = getattr(image_module, "ImageFont", None)
    if font_mod is not None:
        return font_mod
    import PIL.ImageFont as pil_font

    return pil_font


def _close_quietly(image: Any) -> None:
    if image is not None and hasattr(image, "close"):
        image.close()


def _letterbox(image_module: Any, frame_image: Any, size: tuple[int, int]) -> Any:
    target_w, target_h = size
    source_w, source_h = frame_image.size
    scale = min(target_w / source_w, target_h / source_h)
    new_w = max(1, round(source_w * scale))
    new_h = max(1, round(source_h * scale))
    resized = frame_image.resize((new_w, new_h))
    canvas: Any = None
    try:
        canvas = image_module.new("RGB", (target_w, target_h), BACKGROUND_RGB)
        offset_x = (target_w - new_w) // 2
        offset_y = (target_h - new_h) // 2
        canvas.paste(resized, (offset_x, offset_y))
    except Exception:
        _close_quietly(canvas)
        raise
    finally:
        _close_quietly(resized)
    return canvas


def _draw_caption_strip(
    image_module: Any,
    canvas: Any,
    text: str,
    size: tuple[int, int],
) -> Any:
    target_w, target_h = size
    draw = _get_image_draw(image_module).Draw(canvas)
    top = target_h - CAPTION_STRIP_HEIGHT
    draw.rectangle([0, top, target_w, target_h], fill=CAPTION_STRIP_RGB)
    font = _get_image_font(image_module).load_default()
    truncated = text if len(text) <= _MAX_CAPTION_CHARS else text[: _MAX_CAPTION_CHARS - 3] + "..."
    draw.text((8, top + 8), truncated, fill=CAPTION_TEXT_RGB, font=font)
    return canvas


def _draw_stop_card(
    image_module: Any,
    canvas: Any,
    stop_reason: str,
    size: tuple[int, int],
) -> Any:
    target_w, target_h = size
    card_w, card_h = STOP_CARD_SIZE
    left = (target_w - card_w) // 2
    top = (target_h - CAPTION_STRIP_HEIGHT - card_h) // 2
    draw = _get_image_draw(image_module).Draw(canvas)
    draw.rectangle([left, top, left + card_w, top + card_h], fill=STOP_CARD_RGB)
    font = _get_image_font(image_module).load_default()
    draw.text((left + 12, top + 12), f"STOP: {stop_reason}", fill=STOP_CARD_TEXT_RGB, font=font)
    return canvas


def _build_single_frame(
    image_module: Any,
    frame: FrameRef,
    caption: str,
    preset: ExportPreset,
    stop_reason: str | None,
) -> Any:
    opened: Any = None
    try:
        opened = image_module.open(frame.path)
        opened.load()
        rgb = opened.convert("RGB")
    except Exception as exc:
        raise AnimationInputError(
            reason="unreadable_frame",
            path=frame.path,
        ) from exc
    finally:
        _close_quietly(opened)
    canvas: Any = None
    try:
        canvas = _letterbox(image_module, rgb, preset.size)
    finally:
        _close_quietly(rgb)
    try:
        canvas = _draw_caption_strip(image_module, canvas, caption, preset.size)
        if stop_reason is not None:
            canvas = _draw_stop_card(image_module, canvas, stop_reason, preset.size)
    except Exception:
        _close_quietly(canvas)
        raise
    return canvas


_STREAMING_FRAME_THRESHOLD = 64


class _StreamingAppendImage:
    """Multi-frame image adapter so Pillow's WebP _save_all streams frames with O(1) memory."""

    def __init__(
        self,
        image_module: Any,
        frames: Sequence[FrameRef],
        captions: Sequence[str],
        indices: Sequence[int],
        preset: ExportPreset,
        stop_reason: str | None,
        last_global_index: int,
    ) -> None:
        self._image_module = image_module
        self._frames = frames
        self._captions = captions
        self._indices = indices
        self._preset = preset
        self._stop_reason = stop_reason
        self._last_global_index = last_global_index
        self.n_frames = len(indices)
        self.mode = "RGB"
        self._current: Any = None

    def seek(self, frame_index: int) -> None:
        idx = self._indices[frame_index]
        frame_stop = self._stop_reason if idx == self._last_global_index else None
        previous = self._current
        self._current = None
        _close_quietly(previous)
        self._current = _build_single_frame(
            self._image_module,
            self._frames[idx],
            self._captions[idx],
            self._preset,
            frame_stop,
        )
        self.mode = self._current.mode

    def getim(self) -> Any:
        if self._current is None:
            self.seek(0)
        return self._current.getim()

    def close(self) -> None:
        previous = self._current
        self._current = None
        _close_quietly(previous)


def _make_temp_path(output_dir: Path, prefix: str, suffix: str) -> Path:
    fd, raw_path = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=output_dir)
    os.close(fd)
    return Path(raw_path)


def _encode_once(
    image_module: Any,
    frames: Sequence[FrameRef],
    captions: Sequence[str],
    indices: Sequence[int],
    durations: Sequence[int],
    preset: ExportPreset,
    stop_reason: str | None,
    quality: int,
    tmp_path: Path,
) -> int:
    last_global = len(frames) - 1
    first_idx = indices[0]
    first_stop = stop_reason if first_idx == last_global else None
    first = _build_single_frame(
        image_module, frames[first_idx], captions[first_idx], preset, first_stop
    )
    append_images: list[Any] = []
    try:
        rest_indices = indices[1:]
        if len(rest_indices) > _STREAMING_FRAME_THRESHOLD and hasattr(first, "getim"):
            # IMPLEMENTATION DECISION: pass a single seekable multi-frame adapter when encoding
            # large animations with real Pillow. Rationale: PIL.WebPImagePlugin._save_all calls
            # list(append_images) before encoding, which would hold all uncompressed RGB frames in
            # RAM simultaneously (~6.8 GB for 3,000 700x800 frames). Using n_frames + seek() keeps
            # peak memory O(1) while preserving identical libwebp output.
            append_images.append(
                _StreamingAppendImage(
                    image_module,
                    frames,
                    captions,
                    rest_indices,
                    preset,
                    stop_reason,
                    last_global,
                )
            )
        else:
            for idx in rest_indices:
                append_images.append(
                    _build_single_frame(
                        image_module,
                        frames[idx],
                        captions[idx],
                        preset,
                        stop_reason if idx == last_global else None,
                    )
                )
        try:
            first.save(
                tmp_path,
                format="WEBP",
                save_all=True,
                append_images=append_images,
                duration=list(durations),
                loop=WEBP_LOOP,
                method=WEBP_METHOD,
                quality=quality,
            )
        except AnimationInputError:
            raise
        except Exception as exc:
            raise AnimationOutputError(reason="encode_failed", path=tmp_path) from exc
    finally:
        for img in append_images:
            _close_quietly(img)
        _close_quietly(first)
    return tmp_path.stat().st_size


def _decode_check(
    image_module: Any,
    path: Path,
    preset: ExportPreset,
    planned_durations: Sequence[int],
) -> None:
    try:
        with image_module.open(path) as img:
            if tuple(img.size) != preset.size:
                raise AnimationOutputError(reason="decode_check", path=path)
            if img.info.get("loop") != WEBP_LOOP:
                raise AnimationOutputError(reason="decode_check", path=path)
            n_frames = int(getattr(img, "n_frames", 1))
            if n_frames > len(planned_durations):
                raise AnimationOutputError(reason="decode_check", path=path)
            decoded_total = 0
            for idx in range(n_frames):
                img.seek(idx)
                img.load()
                decoded_total += int(img.info.get("duration", 0))
    except AnimationOutputError:
        raise
    except Exception as exc:
        raise AnimationOutputError(reason="decode_check", path=path) from exc

    planned_total = sum(planned_durations)
    tolerance = len(planned_durations)
    if abs(decoded_total - planned_total) > tolerance:
        raise AnimationOutputError(reason="decode_check", path=path)


def _atomic_write_bytes(path: Path, data_bytes: bytes) -> None:
    tmp_path = _make_temp_path(path.parent, prefix=f"{path.stem}_", suffix=path.suffix)
    try:
        tmp_path.write_bytes(data_bytes)
        os.replace(tmp_path, path)
    except OSError as exc:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise AnimationOutputError(reason="write_failed", path=path) from exc


def encode_webp(
    frames: Sequence[FrameRef],
    durations: Sequence[int],
    captions: Sequence[str],
    preset: ExportPreset,
    output_dir: Path,
    *,
    stem: str = "animation",
    stop_reason: str | None = None,
    run_ids: Sequence[str] = (),
    image_module: Any | None = None,
) -> AnimationExport:
    """Encode a sequence of frames into an animated WebP with poster and sidecar.

    Args:
        frames: Ordered sequence of source frame descriptors.
        durations: Per-frame durations in milliseconds matching ``frames``.
        captions: Per-frame caption strings matching ``frames``.
        preset: Export preset controlling size, byte budget, quality ladder, and decimation.
        output_dir: Destination directory for ``<stem>.webp``, ``<stem>-poster.png``,
            and ``<stem>-sidecar.json``.
        stem: Output filename stem (must stay within ``output_dir``).
        stop_reason: Optional stop reason rendered as a card on the final frame.
        run_ids: Ordered source run identifiers recorded in the sidecar.
        image_module: Optional Pillow-compatible image module seam for unit testing.

    Returns:
        :class:`AnimationExport` describing the written artifacts.

    Raises:
        MediaDependencyMissingError: If Pillow is not installed and ``image_module`` is
            ``None`` (TT-161).
        AnimationInputError: If inputs are empty, mismatched, invalid, or unreadable (TT-162).
        AnimationSizeBudgetError: If the byte budget cannot be met after quality ladder
            and decimation (TT-163).
        AnimationOutputError: If containment, encoding, decode verification, or atomic
            write fails (TT-164).
    """
    logger = get_logger()

    if not frames:
        raise AnimationInputError(reason="no_frames")
    if len(durations) != len(frames):
        raise AnimationInputError(reason="duration_mismatch")
    if len(captions) != len(frames):
        raise AnimationInputError(reason="caption_mismatch")
    if any(d < 1 for d in durations):
        raise AnimationInputError(reason="invalid_duration")

    image = _load_image_module(image_module)

    out_dir = Path(output_dir).resolve()
    webp_path = out_dir / f"{stem}.webp"
    poster_path = out_dir / f"{stem}-poster.png"
    sidecar_path = out_dir / f"{stem}-sidecar.json"
    for target in (webp_path, poster_path, sidecar_path):
        if target.resolve().parent != out_dir:
            raise AnimationOutputError(reason="outside_output_dir", path=target)

    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AnimationOutputError(reason="write_failed", path=out_dir) from exc

    effective_stop = stop_reason if stop_reason else None
    all_indices = tuple(range(len(frames)))

    attempts: list[tuple[int, int, int]] = []
    chosen: tuple[int, int, Path, int, tuple[int, ...], tuple[int, ...]] | None = None
    temp_paths: list[Path] = []
    try:
        for quality in preset.quality_ladder:
            tmp = _make_temp_path(out_dir, prefix=f"{stem}_", suffix=".webp")
            temp_paths.append(tmp)
            size_bytes = _encode_once(
                image,
                frames,
                captions,
                all_indices,
                durations,
                preset,
                effective_stop,
                quality,
                tmp,
            )
            attempts.append((quality, 1, size_bytes))
            logger.info(
                f"webp export attempt quality={quality} decimation=1 bytes={size_bytes}"
            )
            if size_bytes <= preset.max_bytes:
                chosen = (quality, 1, tmp, size_bytes, tuple(durations), all_indices)
                break
            tmp.unlink(missing_ok=True)
            temp_paths.remove(tmp)

        if chosen is None:
            last_quality = preset.quality_ladder[-1]
            for step in preset.decimate_steps:
                keep = decimate_indices(len(frames), step)
                if len(keep) == len(frames):
                    continue
                kept_durations = tuple(durations[i] for i in keep)
                tmp = _make_temp_path(out_dir, prefix=f"{stem}_", suffix=".webp")
                temp_paths.append(tmp)
                size_bytes = _encode_once(
                    image,
                    frames,
                    captions,
                    keep,
                    kept_durations,
                    preset,
                    effective_stop,
                    last_quality,
                    tmp,
                )
                attempts.append((last_quality, step, size_bytes))
                logger.info(
                    f"webp export attempt quality={last_quality} decimation={step} bytes={size_bytes}"
                )
                if size_bytes <= preset.max_bytes:
                    chosen = (last_quality, step, tmp, size_bytes, kept_durations, keep)
                    break
                tmp.unlink(missing_ok=True)
                temp_paths.remove(tmp)

        if chosen is None:
            smallest_q, smallest_d, smallest_b = min(attempts, key=lambda item: item[2])
            raise AnimationSizeBudgetError(
                reason="budget_exceeded",
                smallest_bytes=smallest_b,
                max_bytes=preset.max_bytes,
                quality=smallest_q,
                decimation=smallest_d,
            )

        quality, decimation, webp_tmp, size_bytes, kept_durations, kept_indices = chosen

        _decode_check(image, webp_tmp, preset, kept_durations)

        last_kept_idx = kept_indices[-1]
        poster_image = _build_single_frame(
            image,
            frames[last_kept_idx],
            captions[last_kept_idx],
            preset,
            effective_stop,
        )
        try:
            poster_tmp = _make_temp_path(out_dir, prefix=f"{stem}_poster_", suffix=".png")
            temp_paths.append(poster_tmp)
            poster_image.save(poster_tmp, format="PNG")
        finally:
            _close_quietly(poster_image)
        os.replace(poster_tmp, poster_path)
        temp_paths.remove(poster_tmp)

        sidecar = {
            "schema": "taketurn-demo/animation-export/1",
            "preset": preset.name,
            "run_ids": list(run_ids),
            "width": preset.size[0],
            "height": preset.size[1],
            "frames": len(kept_indices),
            "planned_frames": len(frames),
            "bytes": size_bytes,
            "quality": quality,
            "decimation": decimation,
            "stop_reason": effective_stop,
            "durations_ms": list(kept_durations),
            "labels": [frames[i].label for i in kept_indices],
            "webp": webp_path.name,
            "poster": poster_path.name,
        }
        sidecar_bytes = json.dumps(sidecar, indent=2, ensure_ascii=False).encode("utf-8")
        _atomic_write_bytes(sidecar_path, sidecar_bytes)

        os.replace(webp_tmp, webp_path)
        temp_paths.remove(webp_tmp)

        return AnimationExport(
            webp_path=webp_path,
            poster_path=poster_path,
            sidecar_path=sidecar_path,
            bytes=size_bytes,
            frames=len(kept_indices),
            width=preset.size[0],
            height=preset.size[1],
            quality=quality,
            decimation=decimation,
            preset=preset.name,
            run_ids=tuple(run_ids),
        )
    except (
        AnimationInputError,
        AnimationSizeBudgetError,
        AnimationOutputError,
        MediaDependencyMissingError,
    ):
        raise
    except OSError as exc:
        raise AnimationOutputError(reason="write_failed", path=webp_path) from exc
    finally:
        for leftover in temp_paths:
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass
