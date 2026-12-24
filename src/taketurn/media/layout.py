"""Frame layout composition helpers for media export (Phase 8 Sprint 2 Task 1).

Provides caption-strip-below composition and two-run side-by-side composition.
Pillow is imported lazily inside functions, never at module import time.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from taketurn.errors import AnimationInputError, MediaDependencyMissingError

CAPTION_STRIP_HEIGHT = 64
CAPTION_STRIP_RGB = (24, 24, 24)
CAPTION_TEXT_RGB = (240, 240, 240)
GUTTER_RGB = (16, 16, 16)
DEFAULT_GUTTER_PX = 20
_MAX_CAPTION_CHARS = 120


def _load_pil() -> tuple[Any, Any, Any]:
    try:
        import PIL.Image as pil_image
        import PIL.ImageDraw as pil_draw
        import PIL.ImageFont as pil_font
    except ImportError as exc:
        raise MediaDependencyMissingError() from exc
    return pil_image, pil_draw, pil_font


def validate_layout(layout: str, run_count: int) -> None:
    """Validate an export layout name and source run count.

    Only ``"single"`` (1 or more runs) and ``"side-by-side"`` (exactly 2 runs)
    are supported. Grid layouts (e.g., ``"2x2"``, ``"grid"``, ``"3x3"``) and
    invalid run counts are rejected with :class:`AnimationInputError` (TT-162).

    Args:
        layout: Requested layout name.
        run_count: Number of source runs provided.

    Raises:
        AnimationInputError: If ``layout`` is unsupported or ``run_count`` does
            not match the layout contract (TT-162).
    """
    if layout == "single":
        if run_count < 1:
            raise AnimationInputError(reason="no_frames")
        return
    if layout == "side-by-side":
        if run_count != 2:
            raise AnimationInputError(
                reason="side_by_side_requires_two_runs",
                label=layout,
                hint="pass exactly two run IDs for side-by-side layout",
            )
        return
    raise AnimationInputError(
        reason="unsupported_layout",
        label=layout,
        hint='choose layout "single" or "side-by-side" (grid layouts are not supported)',
    )


def append_caption_strip(
    image: Any,
    text: str,
    *,
    strip_height: int = CAPTION_STRIP_HEIGHT,
) -> Any:
    """Append a caption strip BELOW ``image`` without modifying any frame pixel.

    Args:
        image: Source Pillow-compatible RGB image (e.g., 700x800).
        text: Caption text rendered inside the appended bottom strip.
        strip_height: Height of the appended strip in pixels (default 64).

    Returns:
        New RGB image of size ``(width, height + strip_height)`` with the
        original frame pasted verbatim at ``(0, 0)``.

    Raises:
        MediaDependencyMissingError: If Pillow is not installed (TT-161).
    """
    pil_image, pil_draw, pil_font = _load_pil()
    width, height = image.size
    canvas = pil_image.new("RGB", (width, height + strip_height), CAPTION_STRIP_RGB)
    canvas.paste(image, (0, 0))
    draw = pil_draw.Draw(canvas)
    font = pil_font.load_default()
    truncated = text if len(text) <= _MAX_CAPTION_CHARS else text[: _MAX_CAPTION_CHARS - 3] + "..."
    draw.text((8, height + 8), truncated, fill=CAPTION_TEXT_RGB, font=font)
    return canvas


def compose_side_by_side(
    frames: Sequence[Any],
    *,
    gutter: int = DEFAULT_GUTTER_PX,
) -> Any:
    """Compose exactly two frame images side by side with a vertical gutter.

    Args:
        frames: Sequence of exactly two Pillow-compatible RGB images.
        gutter: Horizontal separation in pixels between the two frames.

    Returns:
        New RGB image of size ``(w1 + gutter + w2, max(h1, h2))`` with both
        input frames pasted verbatim.

    Raises:
        AnimationInputError: If ``len(frames) != 2`` or either side is empty (TT-162).
    """
    if len(frames) != 2:
        raise AnimationInputError(
            reason="side_by_side_requires_two_runs",
            hint="pass exactly two runs for side-by-side layout",
        )
    left, right = frames[0], frames[1]
    for side, item in (("left", left), ("right", right)):
        if item is None or (isinstance(item, Sequence) and len(item) == 0):
            raise AnimationInputError(
                reason=f"empty_{side}_side",
                hint=f"provide at least one frame for the {side} side of a side-by-side layout",
            )
    pil_image, _, _ = _load_pil()
    left_w, left_h = left.size
    right_w, right_h = right.size
    total_w = left_w + gutter + right_w
    total_h = max(left_h, right_h)
    canvas = pil_image.new("RGB", (total_w, total_h), GUTTER_RGB)
    canvas.paste(left, (0, 0))
    canvas.paste(right, (left_w + gutter, 0))
    return canvas
