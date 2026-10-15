# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Animated WebP assembler with quality-ladder fallback and atomic writes."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

QUALITY_LADDER: tuple[int, ...] = (90, 85, 80, 75)
DEFAULT_MAX_BYTES: int = 15 * 1024 * 1024
FRAME_WIDTH: int = 700
FRAME_HEIGHT: int = 800
FRAME_DURATION_MS: int = 40
WEBP_METHOD: int = 4
WEBP_LOOP: int = 0


@dataclass(frozen=True)
class AssemblyReport:
    """Summary of an animated WebP assembly run.

    Args:
        path: Filesystem path of the written WebP.
        frame_count: Number of frames encoded.
        quality_used: Quality rung that produced the accepted bytes.
        bytes: Size in bytes of the accepted output.
        within_cap: True when bytes is within max_bytes.
        attempts: Ordered (quality, bytes) pairs, one per rung tried.
    """

    path: Any
    frame_count: int
    quality_used: int
    bytes: int
    within_cap: bool
    attempts: tuple[tuple[int, int], ...]


def _temp_path_for(out: Path) -> Path:
    """Return a unique temp path in the same directory as out."""
    parent = out.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=out.stem + "_", suffix=".webp", dir=str(parent))
    os.close(fd)
    return Path(name)


def _encode(frames: list[Image.Image], tmp: Path, quality: int, duration_ms: int) -> int:
    """Encode frames to tmp and return its byte size."""
    first = frames[0]
    rest = frames[1:]
    first.save(
        tmp,
        save_all=True,
        append_images=rest,
        duration=duration_ms,
        loop=WEBP_LOOP,
        method=WEBP_METHOD,
        quality=quality,
    )
    return tmp.stat().st_size


class WebpAssembler:
    """Assemble Pillow frames into an animated WebP."""

    def assemble(
        self,
        frames: Sequence[Any],
        out: Any,
        *,
        ladder: tuple[int, ...] = QUALITY_LADDER,
        duration_ms: int = FRAME_DURATION_MS,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> AssemblyReport:
        """Encode frames to out, stepping down the quality ladder to fit max_bytes.

        Args:
            frames: Ordered sequence of Pillow frame images, each 700x800.
            out: Destination filesystem path.
            ladder: Ordered quality rungs; first fitting rung wins.
            duration_ms: Per-frame duration in milliseconds.
            max_bytes: Size cap in bytes.

        Returns:
            AssemblyReport describing the accepted output.

        Raises:
            ValueError: If the frame list is empty or a frame is not 700x800.
        """
        frame_list: list[Image.Image] = list(frames)
        if not frame_list:
            raise ValueError("frame list is empty: no frames to assemble")
        for i, frame in enumerate(frame_list):
            size = frame.size
            width, height = size[0], size[1]
            if width != FRAME_WIDTH or height != FRAME_HEIGHT:
                raise ValueError(
                    f"frame at index {i} has size {width}x{height}, "
                    f"expected {FRAME_WIDTH}x{FRAME_HEIGHT}"
                )
        out_path = Path(out)
        attempts: list[tuple[int, int]] = []
        created: list[Path] = []
        try:
            for quality in ladder:
                tmp = _temp_path_for(out_path)
                created.append(tmp)
                size_q = _encode(frame_list, tmp, quality, duration_ms)
                attempts.append((quality, size_q))
                if size_q <= max_bytes:
                    os.replace(tmp, out_path)
                    created.remove(tmp)
                    return AssemblyReport(
                        path=out,
                        frame_count=len(frame_list),
                        quality_used=quality,
                        bytes=size_q,
                        within_cap=True,
                        attempts=tuple(attempts),
                    )
                tmp.unlink(missing_ok=True)
                created.remove(tmp)
            last_quality = ladder[-1]
            tmp = _temp_path_for(out_path)
            created.append(tmp)
            size_last = _encode(frame_list, tmp, last_quality, duration_ms)
            attempts[-1] = (last_quality, size_last)
            os.replace(tmp, out_path)
            created.remove(tmp)
            return AssemblyReport(
                path=out,
                frame_count=len(frame_list),
                quality_used=last_quality,
                bytes=size_last,
                within_cap=False,
                attempts=tuple(attempts),
            )
        finally:
            for leftover in created:
                try:
                    leftover.unlink(missing_ok=True)
                except OSError:
                    pass
