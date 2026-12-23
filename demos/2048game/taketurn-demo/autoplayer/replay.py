"""Per-game replay assembler delegating encoding to ``turn.runs.export_animation``."""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from autoplayer.capture import _atomic_write_json
from autoplayer.player import PlayerError

logger = logging.getLogger("autoplayer.replay")

DEMO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPLAYS_DIR = Path(__file__).parent / "replays"
REPLAY_PRESET_DEFAULT = "social"


def _portable_path(path: Path) -> str:
    """Return a POSIX path relative to ``DEMO_ROOT`` when inside the demo tree."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(DEMO_ROOT).as_posix()
    except ValueError:
        return str(path)


@dataclass(frozen=True)
class ReplayRecord:
    """Replay metadata persisted into ``game.json['replay']``."""

    webp: str
    poster: str
    bytes: int
    frames: int
    width: int = 0
    height: int = 0


def assemble_replay(
    game_path: Path | str,
    *,
    turn: Any,
    preset: str = REPLAY_PRESET_DEFAULT,
    replays_dir: Path | str | None = None,
) -> ReplayRecord:
    """Assemble a WebP replay and poster for one game via ``turn.runs.export_animation``.

    Args:
        game_path: Path to the game's ``game.json`` index file.
        turn: TakeTurn facade (or compatible double) exposing ``runs.export_animation``.
        preset: Animation preset name (``"social"`` or ``"github"``).
        replays_dir: Destination directory for copied WebP and poster files;
            defaults to ``autoplayer/replays/``.

    Returns:
        ``ReplayRecord`` describing the copied WebP, poster, byte size, and frame count.

    Raises:
        PlayerError: If ``game.json`` is unreadable or contains no ``run_ids``.
    """
    resolved_game_path = Path(game_path)
    try:
        game_json = json.loads(resolved_game_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PlayerError(
            f"Unable to read game index {resolved_game_path}: {exc}",
            reason="game_index_unreadable",
        ) from exc

    run_ids = [str(rid) for rid in (game_json.get("run_ids") or [])]
    if not run_ids:
        raise PlayerError(
            f"Game index {resolved_game_path} contains no run_ids",
            reason="no_run_ids",
        )

    frames_path = resolved_game_path.parent / str(game_json.get("frames", "frames.jsonl"))
    export_run_ids = run_ids
    if frames_path.exists():
        seen_ids: set[str] = set()
        frame_run_ids: list[str] = []
        for raw_line in frames_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            rid = entry.get("run_id") if isinstance(entry, dict) else None
            if isinstance(rid, str) and rid and rid not in seen_ids:
                seen_ids.add(rid)
                frame_run_ids.append(rid)
        if frame_run_ids:
            export_run_ids = frame_run_ids
    stop_reason = (
        (game_json.get("halt_reason") or game_json.get("stop_reason"))
        if game_json.get("status") == "halted"
        else None
    )

    export = turn.runs.export_animation(
        export_run_ids,
        preset=preset,
        captions=frames_path if frames_path.exists() else None,
        stop_reason=stop_reason,
    )

    target_dir = Path(replays_dir) if replays_dir is not None else DEFAULT_REPLAYS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    seed_part = game_json.get("seed")
    webp_dest = target_dir / f"{seed_part}-{run_ids[0]}.webp"
    poster_dest = target_dir / f"{seed_part}-{run_ids[0]}-poster.png"
    shutil.copy2(Path(export.webp_path), webp_dest)
    shutil.copy2(Path(export.poster_path), poster_dest)

    webp_bytes = getattr(
        export,
        "bytes_written",
        getattr(export, "bytes", webp_dest.stat().st_size),
    )
    frame_count = getattr(export, "frame_count", getattr(export, "frames", 0))
    width = int(getattr(export, "width", 0))
    height = int(getattr(export, "height", 0))

    record = ReplayRecord(
        webp=_portable_path(webp_dest),
        poster=_portable_path(poster_dest),
        bytes=int(webp_bytes),
        frames=int(frame_count),
        width=width,
        height=height,
    )
    game_json["replay"] = {
        "webp": record.webp,
        "poster": record.poster,
        "bytes": record.bytes,
        "frames": record.frames,
        "width": record.width,
        "height": record.height,
    }
    _atomic_write_json(resolved_game_path, game_json)
    logger.info(
        "replay assembled game=%s webp=%s bytes=%d frames=%d",
        game_json.get("game_id"),
        record.webp,
        record.bytes,
        record.frames,
    )
    return record
