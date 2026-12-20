"""Caption text resolution from label maps or ``frames.jsonl`` files.

Stdlib only; never imports Pillow.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from taketurn.errors import AnimationInputError
from taketurn.media.plan import FrameRef


def caption_from_record(record: Mapping[str, Any], default_label: str) -> str:
    """Format a single JSONL frame record into a caption string.

    Args:
        record: Parsed JSON object for a frame.
        default_label: Fallback label when no structured fields are present.

    Returns:
        Formatted caption string.
    """
    parts: list[str] = []
    move = record.get("move")
    if isinstance(move, int) and not isinstance(move, bool):
        parts.append(f"Move {move}")
    if "score" in record and record["score"] is not None:
        parts.append(f"Score {record['score']}")
    if "max_tile" in record and record["max_tile"] is not None:
        parts.append(f"Max {record['max_tile']}")
    if not parts:
        return default_label
    return " · ".join(parts)


def load_captions_jsonl(path: Path | str) -> dict[str, str]:
    """Load label-to-caption mappings from a UTF-8 JSONL file.

    Args:
        path: Path to the ``frames.jsonl`` file.

    Returns:
        Mapping of frame label to formatted caption text.

    Raises:
        AnimationInputError: If the file cannot be read or contains invalid JSON (TT-162).
    """
    file_path = Path(path)
    try:
        raw_text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise AnimationInputError(
            reason="unreadable_captions",
            path=file_path,
            hint="verify the captions file is readable JSONL",
        ) from exc

    mapping: dict[str, str] = {}
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise AnimationInputError(
                reason="unreadable_captions",
                path=file_path,
                hint="verify the captions file is readable JSONL",
            ) from exc
        if not isinstance(record, Mapping):
            raise AnimationInputError(
                reason="unreadable_captions",
                path=file_path,
                hint="verify the captions file is readable JSONL",
            )
        label = record.get("label")
        if isinstance(label, str):
            mapping[label] = caption_from_record(record, label)
    return mapping


def build_captions(
    frames: Sequence[FrameRef],
    captions: Mapping[str, str] | Path | str | None,
) -> tuple[str, ...]:
    """Resolve one caption string per frame in ``frames``.

    Args:
        frames: Ordered sequence of frames.
        captions: Optional label-to-text mapping, path to a ``frames.jsonl`` file,
            or ``None`` to fall back to each frame's label.

    Returns:
        Tuple of caption strings matching ``len(frames)``.

    Raises:
        AnimationInputError: If a captions file path is unreadable or invalid (TT-162).
    """
    if captions is None:
        mapping: Mapping[str, str] = {}
    elif isinstance(captions, Mapping):
        mapping = captions
    else:
        mapping = load_captions_jsonl(Path(captions))
    return tuple(mapping.get(frame.label) or frame.label for frame in frames)
