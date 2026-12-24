"""TakeTurn animated WebP media planning, presets, captions, and lazy-Pillow encoder.

Never imports Pillow at module import time.
"""

from __future__ import annotations

from taketurn.media.caption import build_captions, load_captions_jsonl
from taketurn.media.encode_mp4 import Mp4Export
from taketurn.media.encode_webp import AnimationExport, encode_webp
from taketurn.media.layout import (
    append_caption_strip,
    compose_side_by_side,
    validate_layout,
)
from taketurn.media.plan import FrameRef, PacingPolicy, decimate_indices, select_frames
from taketurn.media.presets import (
    PRESETS,
    ExportPreset,
    Mp4EncodeParams,
    get_preset,
    step_down_x_preset,
)

__all__ = [
    "PRESETS",
    "AnimationExport",
    "ExportPreset",
    "FrameRef",
    "Mp4EncodeParams",
    "Mp4Export",
    "PacingPolicy",
    "append_caption_strip",
    "build_captions",
    "compose_side_by_side",
    "decimate_indices",
    "encode_webp",
    "get_preset",
    "load_captions_jsonl",
    "select_frames",
    "step_down_x_preset",
    "validate_layout",
]
