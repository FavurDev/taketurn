"""TakeTurn animated WebP media planning, presets, captions, and lazy-Pillow encoder.

Never imports Pillow at module import time.
"""

from __future__ import annotations

from taketurn.media.caption import build_captions, load_captions_jsonl
from taketurn.media.encode_webp import AnimationExport, encode_webp
from taketurn.media.plan import FrameRef, PacingPolicy, decimate_indices, select_frames
from taketurn.media.presets import PRESETS, ExportPreset, get_preset

__all__ = [
    "PRESETS",
    "AnimationExport",
    "ExportPreset",
    "FrameRef",
    "PacingPolicy",
    "build_captions",
    "decimate_indices",
    "encode_webp",
    "get_preset",
    "load_captions_jsonl",
    "select_frames",
]
