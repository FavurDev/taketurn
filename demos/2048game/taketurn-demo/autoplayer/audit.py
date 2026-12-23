"""Packages-only fair-play and replay audit for 2048 autoplayer runs."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger("autoplayer.audit")

AUDIT_SCHEMA = "taketurn-demo/fairplay-audit/1"
ALLOWED_TOOLS: frozenset[str] = frozenset(
    {"reset", "get_state", "simulate_move", "get_rules", "get_ready"}
)
ARROW_KEYS: frozenset[str] = frozenset({"up", "down", "left", "right"})

VIOLATION_DISALLOWED_TOOL = "disallowed_tool"
VIOLATION_SECOND_RESET = "second_reset"
VIOLATION_NON_ARROW_INPUT = "non_arrow_input"
VIOLATION_FRAMES_MISMATCH = "frames_mismatch"
VIOLATION_UNREADABLE_PACKAGE = "unreadable_package"
VIOLATION_SCREENSHOT_COUNT_MISMATCH = "screenshot_count_mismatch"


@dataclass(frozen=True)
class GameAudit:
    """Per-game fair-play and screenshot-count audit result."""

    game_id: str
    run_ids: tuple[str, ...]
    disallowed_calls: tuple[dict[str, object], ...]
    non_arrow_inputs: tuple[dict[str, object], ...]
    second_resets: tuple[dict[str, object], ...]
    unreadable: tuple[dict[str, object], ...]
    screenshot_count: int
    moves: int
    frames_count: int
    ok: bool

    def to_dict(self) -> dict[str, object]:
        """Serialise the per-game audit record to a JSON-compatible dictionary."""
        return {
            "game_id": self.game_id,
            "run_ids": list(self.run_ids),
            "disallowed_calls": list(self.disallowed_calls),
            "non_arrow_inputs": list(self.non_arrow_inputs),
            "second_resets": list(self.second_resets),
            "unreadable": list(self.unreadable),
            "screenshot_count": self.screenshot_count,
            "moves": self.moves,
            "frames_count": self.frames_count,
            "ok": self.ok,
        }


@dataclass(frozen=True)
class FairPlayAuditReport:
    """Top-level ``taketurn-demo/fairplay-audit/1`` audit report."""

    schema: str
    results_file: str
    games: tuple[GameAudit, ...]
    violations: int
    replay_audit: tuple[dict[str, object], ...]

    def to_dict(self) -> dict[str, object]:
        """Serialise the audit report to a JSON-compatible dictionary."""
        return {
            "schema": self.schema,
            "results_file": self.results_file,
            "games": [game.to_dict() for game in self.games],
            "violations": self.violations,
            "replay_audit": list(self.replay_audit),
        }


def _resolve_inputs(results_or_games: Sequence[Path | str]) -> list[Path]:
    """Expand a sequence of ``game.json`` paths or results files into game paths."""
    resolved: list[Path] = []
    for raw in results_or_games:
        path = Path(raw)
        if path.suffix == ".json" and path.exists():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                resolved.append(path)
                continue
            if isinstance(payload, dict) and isinstance(payload.get("games"), list):
                for entry in payload["games"]:
                    if isinstance(entry, str):
                        resolved.append(Path(entry))
                    elif isinstance(entry, dict) and entry.get("game_json"):
                        candidate = Path(str(entry["game_json"]))
                        if not candidate.is_absolute():
                            candidate = path.parent / candidate
                        resolved.append(candidate)
                continue
        resolved.append(path)
    return resolved


def _count_frames_lines(frames_path: Path) -> int:
    """Count non-empty lines in ``frames.jsonl``, returning 0 if absent or unreadable."""
    if not frames_path.exists():
        return 0
    try:
        text = frames_path.read_text(encoding="utf-8")
    except OSError:
        return 0
    return sum(1 for line in text.splitlines() if line.strip())


def _count_violations(game_audit: GameAudit) -> int:
    """Count total violations for one audited game."""
    frames_mismatch = 1 if game_audit.frames_count != game_audit.screenshot_count else 0
    screenshot_mismatch = 1 if game_audit.screenshot_count != game_audit.moves + 2 else 0
    return (
        len(game_audit.disallowed_calls)
        + len(game_audit.non_arrow_inputs)
        + len(game_audit.second_resets)
        + len(game_audit.unreadable)
        + frames_mismatch
        + screenshot_mismatch
    )


def _build_replay_audit_entry(
    game_json: dict[str, Any],
    *,
    game_dir: Path | None = None,
) -> dict[str, object]:
    """Extract replay metadata and poster/dimension/size checks from ``game.json['replay']``."""
    replay = game_json.get("replay") or {}
    webp_bytes = replay.get("bytes")
    width = replay.get("width")
    height = replay.get("height")
    poster = replay.get("poster")
    poster_exists = False
    if isinstance(poster, str) and poster:
        poster_path = Path(poster)
        if poster_path.is_absolute():
            poster_exists = poster_path.exists()
        else:
            poster_exists = poster_path.exists() or (
                game_dir is not None and (game_dir / poster_path).exists()
            )
    ok = (
        webp_bytes is not None
        and int(webp_bytes) <= 15728640
        and width == 700
        and height == 800
        and poster_exists
    )
    return {
        "game_id": str(game_json.get("game_id", "")),
        "webp_bytes": webp_bytes,
        "width": width,
        "height": height,
        "frames": replay.get("frames"),
        "poster": poster,
        "poster_exists": poster_exists,
        "ok": ok,
    }


def _audit_one_game(
    game_json: dict[str, Any],
    game_path: Path,
    run_ids: Sequence[str],
    *,
    turn: Any,
) -> GameAudit:
    """Audit all TakeTurn run packages referenced by one ``game.json``."""
    seen_first_reset = False
    disallowed_calls: list[dict[str, object]] = []
    non_arrow_inputs: list[dict[str, object]] = []
    second_resets: list[dict[str, object]] = []
    unreadable: list[dict[str, object]] = []
    screenshot_count = 0
    moves = 0
    # Global operation index across all run packages in this game (not a per-call counter).
    op_global_index = 0

    for run_id in run_ids:
        try:
            package = turn.runs.load(run_id)
        except Exception as exc:  # noqa: BLE001 — audit records load failures as data
            logger.warning("unreadable package run_id=%s error=%s", run_id, type(exc).__name__)
            unreadable.append({"run_id": run_id, "reason": type(exc).__name__})
            continue

        operations = sorted(package.operations, key=lambda op: op.position)
        for operation in operations:
            family = operation.family
            verb = operation.verb
            args = operation.args or {}

            if family == "instrument" and verb == "call":
                tool = args.get("name")
                if tool == "reset":
                    if seen_first_reset:
                        second_resets.append(
                            {"run_id": run_id, "op_index": op_global_index, "tool": "reset"}
                        )
                    else:
                        seen_first_reset = True
                elif not seen_first_reset or tool not in ALLOWED_TOOLS:
                    disallowed_calls.append(
                        {"run_id": run_id, "op_index": op_global_index, "tool": tool}
                    )
            elif family == "window" and verb == "key":
                key = args.get("key")
                if not isinstance(key, str) or key.lower() not in ARROW_KEYS:
                    non_arrow_inputs.append(
                        {"run_id": run_id, "op_index": op_global_index, "key": key}
                    )
                else:
                    moves += 1
            elif family == "observe" and verb == "screenshot":
                screenshot_count += 1

            op_global_index += 1

    frames_name = str(game_json.get("frames", "frames.jsonl"))
    frames_count = _count_frames_lines(game_path.parent / frames_name)
    frames_mismatch = frames_count != screenshot_count
    screenshot_mismatch = screenshot_count != moves + 2
    ok = (
        not disallowed_calls
        and not non_arrow_inputs
        and not second_resets
        and not unreadable
        and not frames_mismatch
        and not screenshot_mismatch
    )
    return GameAudit(
        game_id=str(game_json.get("game_id", game_path.parent.name)),
        run_ids=tuple(run_ids),
        disallowed_calls=tuple(disallowed_calls),
        non_arrow_inputs=tuple(non_arrow_inputs),
        second_resets=tuple(second_resets),
        unreadable=tuple(unreadable),
        screenshot_count=screenshot_count,
        moves=moves,
        frames_count=frames_count,
        ok=ok,
    )


def audit_games(results_or_games: Sequence[Path | str], *, turn: Any) -> FairPlayAuditReport:
    """Audit one or more ``game.json`` paths (or results files) via ``turn.runs.load``.

    Args:
        results_or_games: Sequence of ``game.json`` paths or results manifest paths.
        turn: TakeTurn facade (or compatible double) exposing ``runs.load(run_id)``.

    Returns:
        ``FairPlayAuditReport`` with per-game records and total violation count.
    """
    game_paths = _resolve_inputs(results_or_games)
    results_file = str(results_or_games[0]) if results_or_games else ""
    games: list[GameAudit] = []
    replay_audit: list[dict[str, object]] = []
    violations_total = 0

    for game_path in game_paths:
        try:
            game_json = json.loads(game_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("unreadable game index path=%s error=%s", game_path, type(exc).__name__)
            unreadable_audit = GameAudit(
                game_id=game_path.parent.name,
                run_ids=(),
                disallowed_calls=(),
                non_arrow_inputs=(),
                second_resets=(),
                unreadable=({"run_id": str(game_path), "reason": type(exc).__name__},),
                screenshot_count=0,
                moves=0,
                frames_count=0,
                ok=False,
            )
            games.append(unreadable_audit)
            violations_total += _count_violations(unreadable_audit)
            continue

        run_ids = [str(rid) for rid in (game_json.get("run_ids") or [])]
        game_audit = _audit_one_game(game_json, game_path, run_ids, turn=turn)
        games.append(game_audit)
        violations_total += _count_violations(game_audit)
        if game_json.get("replay") is not None:
            replay_audit.append(_build_replay_audit_entry(game_json, game_dir=game_path.parent))

    logger.info("audit complete games=%d violations=%d", len(games), violations_total)
    return FairPlayAuditReport(
        schema=AUDIT_SCHEMA,
        results_file=results_file,
        games=tuple(games),
        violations=violations_total,
        replay_audit=tuple(replay_audit),
    )


audit = audit_games
