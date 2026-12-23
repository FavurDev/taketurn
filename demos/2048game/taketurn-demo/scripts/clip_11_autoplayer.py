"""Clip 11: one seeded expectimax autoplayer game plus replay over run_script (Phase 6 Sprint 3 Task 6).

Plays one seeded 2048 game with ``ExpectimaxPolicy`` through the existing
``ClosedLoopPlayer`` + ``GameCapture`` + ``assemble_replay`` composition over
the frozen ``harness.script.run_script`` scaffold (ADR-409/410/411).

Prints ``GAME=<game_json>``, ``EXPORT=<webp>``, optional ``STOP_REASON=max_moves``,
and the three trailing ``RUN_ID=`` / ``RUN_PACKAGE=`` / ``RUN_STATUS=`` lines.
Exits 0 only when the game completes cleanly with every gate passing and a
non-empty replay WebP exists; exits 1 on unexpected outcome or ``--force-failure``
with the run retained as failed; exits 2 on setup failure before a run id exists.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import logging
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from autoplayer.capture import GAME_NAME, GameCapture
from autoplayer.player import ClosedLoopPlayer, GameOutcome
from autoplayer.policy import ExpectimaxPolicy
from autoplayer.replay import ReplayRecord, assemble_replay
from harness import (
    GameProcess,
    HarnessConfig,
    HarnessError,
    LaunchMode,
    RunRecord,
    attach_game,
    bind_instrument,
    bounded_teardown,
    ensure_game_env,
    launch_game,
    load_config,
    run_script,
    write_run_record,
)
from harness.script import build_parser as harness_build_parser

SCRIPT_NAME: str = "clip_11_autoplayer"
CLIP_ID: str = "11"
DEFAULT_SEED: int = 7
DEFAULT_SETTLE_MS: int = 60
DEFAULT_POLICY: str = "expectimax"
REPLAY_PRESET: str = "social"
GAMES_DIR: Path = Path(__file__).resolve().parents[1] / "autoplayer" / "games"
VIDEO_SUFFIXES: tuple[str, ...] = (".mp4", ".webm", ".gif", ".webp")


@dataclass(frozen=True)
class _ClipRunResult:
    """Lightweight run-result view passed to ``ScriptContext.set_run``."""

    run_id: str
    seed: int | None
    frames_captured: int
    video: Any = None


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for Clip 11.

    Extends ``harness.script.build_parser()`` with ``--max-moves`` (bounded
    verification aid) and ``--settle-ms`` (per-move settle override).

    Returns:
        Configured :class:`argparse.ArgumentParser`.
    """
    parser = harness_build_parser()
    parser.add_argument(
        "--max-moves",
        type=int,
        default=None,
        help="optional move cap for bounded verification runs (default: full game)",
    )
    parser.add_argument(
        "--settle-ms",
        type=int,
        default=None,
        help=f"per-move settle delay in milliseconds (default: {DEFAULT_SETTLE_MS})",
    )
    return parser


def _utc_now() -> str:
    """Return the current UTC timestamp formatted as ISO-8601 with trailing ``Z``."""
    return datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _library_version() -> str:
    """Read the installed ``taketurn`` version string, falling back to ``'unknown'``."""
    try:
        return importlib.metadata.version("taketurn")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _format_game_line(game_json_path: str | Path, outcome: GameOutcome) -> str:
    """Format the summary line for a played 2048 game.

    Args:
        game_json_path: Path to the game's ``game.json`` index file.
        outcome: Completed or halted :class:`GameOutcome`.

    Returns:
        Formatted summary string ``GAME=... STATUS=... SCORE=... MAX_TILE=... MOVES=...``.
    """
    display_status = "capped" if outcome.stop_reason == "max_moves" else outcome.status
    return (
        f"GAME={game_json_path} STATUS={display_status} "
        f"SCORE={outcome.final_score} MAX_TILE={outcome.max_tile} MOVES={outcome.moves}"
    )


def _has_package_evidence(package_dir: Path) -> bool:
    """Return True if ``package_dir`` contains non-empty ``frames/`` or a root video file.

    Args:
        package_dir: Path to the retained run package directory.

    Returns:
        True when at least one frame file or supported video file exists.
    """
    if not package_dir.is_dir():
        return False
    for subdir_name in ("frames", "observations"):
        subdir = package_dir / subdir_name
        if subdir.is_dir() and any(entry.is_file() for entry in subdir.iterdir()):
            return True
    return any(
        entry.is_file() and entry.suffix.lower() in VIDEO_SUFFIXES
        for entry in package_dir.iterdir()
    )


def _resolve_package_path(run_id: str, config: HarnessConfig, turn: Any) -> str | None:
    """Resolve the on-disk run package directory for ``run_id``.

    Args:
        run_id: Run identifier string.
        config: Resolved :class:`HarnessConfig` supplying ``storage_root``.
        turn: Optional ``TakeTurn`` facade for fallback catalog lookup.

    Returns:
        Resolved package directory path string, or ``None`` if ``run_id`` is empty.
    """
    if not run_id:
        return None
    derived = Path(config.storage_root) / "runs" / run_id
    if derived.is_dir():
        return str(derived)
    if turn is not None:
        try:
            for entry in turn.runs.list():
                if isinstance(entry, Mapping):
                    entry_id = str(entry.get("run_id", "") or "")
                    entry_path = entry.get("package_path")
                else:
                    entry_id = str(entry.run_id or "")
                    entry_path = entry.package_path
                if entry_id == run_id and entry_path:
                    return str(entry_path)
        except Exception as exc:  # noqa: BLE001 — fallback catalog lookup is best-effort
            logger.warning("runs.list lookup failed for %s: %s", run_id, exc)
    return str(derived)


logger = logging.getLogger("scripts.clip_11_autoplayer")


def _default_turn_factory(*, storage_root: Path | str) -> Any:
    """Lazily import public ``taketurn`` and construct a ``TakeTurn`` facade.

    Args:
        storage_root: Storage root directory for this ``TakeTurn`` instance.

    Returns:
        A configured ``taketurn.TakeTurn`` instance.

    Raises:
        HarnessError: If ``taketurn`` cannot be imported.
    """
    try:
        taketurn_mod = importlib.import_module("taketurn")
    except ImportError as exc:
        raise HarnessError(
            "taketurn is not importable",
            reason="missing_taketurn",
        ) from exc
    return taketurn_mod.TakeTurn(storage_root=storage_root)


def evaluate_outcome(
    outcome: GameOutcome,
    replay: ReplayRecord | None,
    *,
    max_moves: int | None,
) -> list[str]:
    """Evaluate a played game outcome and replay record for acceptance problems.

    Args:
        outcome: :class:`GameOutcome` returned by ``ClosedLoopPlayer.play()``.
        replay: :class:`ReplayRecord` returned by ``assemble_replay``, or ``None``.
        max_moves: The ``--max-moves`` cap supplied on the CLI, or ``None`` for a full game.

    Returns:
        List of human-readable problem descriptions; empty list means all checks passed.
    """
    problems: list[str] = []
    if outcome.status != "completed":
        halt_reason = outcome.halt.reason if outcome.halt is not None else "none"
        problems.append(f"game did not complete: status={outcome.status} halt={halt_reason}")
    if outcome.exit_code != 0:
        problems.append(f"player exit_code={outcome.exit_code}")
    if not (
        outcome.stop_reason == "game_over"
        or (outcome.stop_reason == "max_moves" and max_moves is not None)
    ):
        problems.append(f"unexpected stop_reason={outcome.stop_reason}")
    if outcome.halt is not None:
        problems.append(
            f"halt reason={outcome.halt.reason} gate={outcome.halt.gate} "
            f"direction={outcome.halt.direction}"
        )
    if not outcome.run_ids:
        problems.append("game produced no run ids")
    if replay is None:
        problems.append("replay not assembled")
    else:
        webp_path = Path(replay.webp)
        if not webp_path.is_file() or webp_path.stat().st_size == 0:
            problems.append(f"replay webp missing or empty: {replay.webp}")
    return problems


def build_run_record(
    run_id: str,
    package_path: str,
    outcome: GameOutcome,
    *,
    platform: str,
    seed: int,
    started_utc: str,
    finished_utc: str,
    taketurn_version: str,
    failure: dict[str, str] | None,
) -> RunRecord:
    """Build a :class:`RunRecord` for Clip 11.

    Args:
        run_id: Terminal or last run identifier from the game.
        package_path: Retained run package directory path string.
        outcome: :class:`GameOutcome` returned by the player.
        platform: Platform label (``"windows"`` or ``"linux-x11"``).
        seed: Game seed integer.
        started_utc: Run start timestamp (ISO-8601 UTC ``Z``).
        finished_utc: Run finish timestamp (ISO-8601 UTC ``Z``).
        taketurn_version: Installed ``taketurn`` version string.
        failure: Optional failure payload dictionary; ``None`` on pass.

    Returns:
        Frozen :class:`RunRecord` with ``children=None``.
    """
    return RunRecord(
        script=SCRIPT_NAME,
        clip=CLIP_ID,
        platform=platform,
        run_id=run_id,
        package_path=package_path,
        status="failed" if failure is not None else "passed",
        exit_code=1 if failure is not None else 0,
        failure=failure,
        # GameOutcome does not expose captured PNG frame count; 0 avoids conflating run_ids with frames.
        recording={"requested": "video", "used": "frames", "frame_count": 0},
        seed=seed,
        started_utc=started_utc,
        finished_utc=finished_utc,
        taketurn_version=taketurn_version,
        children=None,
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    player_factory: Callable[[int, int, str | None], Any] | None = None,
    replay_fn: Callable[[str, Any], ReplayRecord | None] | None = None,
    ensure_env_fn: Callable[[HarnessConfig], Any] | None = None,
    exit_fn: Callable[[int], Any] | None = None,
    stdout: TextIO | None = None,
    storage_root: Path | str | None = None,
    turn_factory: Callable[..., Any] | None = None,
) -> None:
    """Run Clip 11 (one seeded expectimax autoplayer game plus replay).

    Exits via ``run_script`` with code 0 on pass, 1 on assertion/player failure,
    or 2 on setup/unhandled error.

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.
        player_factory: Optional headless injection seam ``(seed, settle_ms, force_value) -> player``.
        replay_fn: Optional headless injection seam ``(game_json, turn) -> ReplayRecord | None``.
        ensure_env_fn: Optional headless injection seam replacing ``ensure_game_env(config)``.
        exit_fn: Optional exit callable ``(code: int) -> Any``; defaults to ``sys.exit``.
        stdout: Optional output stream; defaults to ``sys.stdout``.
        storage_root: Optional storage root override for ``load_config``.
    """
    args = build_parser().parse_args(argv)
    seed = args.seed if args.seed is not None else DEFAULT_SEED
    settle_ms = args.settle_ms if args.settle_ms is not None else DEFAULT_SETTLE_MS
    try:
        config = load_config(platform=args.platform, storage_root=storage_root)
        if ensure_env_fn is not None:
            ensure_env_fn(config)
        elif player_factory is None:
            ensure_game_env(config)
    except HarnessError as exc:
        print(f"{SCRIPT_NAME}: setup failed: {exc}", file=sys.stderr, flush=True)
        (exit_fn or sys.exit)(2)
        return
    platform_label = "linux-x11" if config.platform == "linux" else "windows"
    stamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
    nonce = uuid.uuid4().hex[:8]
    game_dir = GAMES_DIR / f"seed-{seed}-{DEFAULT_POLICY}-{stamp}-{nonce}"
    started_utc = _utc_now()
    out_stream = stdout if stdout is not None else sys.stdout
    turn_factory_value = turn_factory if turn_factory is not None else _default_turn_factory

    with run_script(
        SCRIPT_NAME,
        CLIP_ID,
        config,
        force_failure=args.force_failure,
        debug=args.debug,
        turn_factory=turn_factory_value,
        exit=exit_fn,
        stdout=stdout,
    ) as ctx:
        turn = ctx.turn if (player_factory is None or turn_factory is not None) else None
        sessions: list[str] = []
        games: list[GameProcess] = []
        teardown_done = False
        force_value = "key-drop" if args.force_failure else None

        try:
            wc_start = time.monotonic()
            if player_factory is not None:
                ctx.record_step("play")
                player = player_factory(seed, settle_ms, force_value)
                outcome: GameOutcome = player.play()
                teardown_done = True
            else:
                with ExitStack() as stack:
                    ctx.record_step("launch")
                    proc = stack.enter_context(launch_game(config, LaunchMode.MCP, seed=seed))
                    games.append(proc)
                    ctx.record_step("attach")
                    session_id = attach_game(turn, proc)
                    sessions.append(session_id)
                    bind_instrument(turn, session_id, instrument_id="mcp", game=proc)
                    capture = GameCapture(
                        game_dir,
                        policy_name=DEFAULT_POLICY,
                        settle_ms=settle_ms,
                        seed=seed,
                        force_failure=force_value,
                    )
                    ctx.record_step("play")
                    player = ClosedLoopPlayer(
                        turn,
                        session_id,
                        ExpectimaxPolicy(),
                        capture=capture,
                        settle_ms=settle_ms,
                        force_failure=force_value,
                        max_moves=args.max_moves,
                        progress=lambda n: print(
                            f"PROGRESS stage={DEFAULT_POLICY} moves={n}",
                            file=out_stream,
                            flush=True,
                        ),
                    )
                    outcome = player.play()
                    ctx.record_step("teardown")
                    bounded_teardown(turn, sessions, games, shutdown=False)
                    teardown_done = True
            window_control_s = time.monotonic() - wc_start

            ctx.record_step("replay")
            game_json = outcome.game_json or str(game_dir / GAME_NAME)
            if replay_fn is not None:
                replay = replay_fn(game_json, turn)
            else:
                replay = assemble_replay(game_json, turn=turn, preset=REPLAY_PRESET)

            ctx.record_step("records")
            run_id = outcome.terminal_run_id or (outcome.run_ids[-1] if outcome.run_ids else None)
            package_path = (
                _resolve_package_path(run_id, config, turn) if run_id is not None else None
            )
            print(_format_game_line(game_json, outcome), file=out_stream, flush=True)
            print(f"WINDOW_CONTROL_SECONDS={window_control_s:.2f}", file=out_stream, flush=True)
            if replay is not None:
                print(f"EXPORT={replay.webp}", file=out_stream, flush=True)
            if outcome.stop_reason == "max_moves":
                print("STOP_REASON=max_moves", file=out_stream, flush=True)

            ctx.record_step("assert")
            problems = evaluate_outcome(outcome, replay, max_moves=args.max_moves)
            if run_id is None:
                problems.append("game produced no run id")
            if package_path is None or not _has_package_evidence(Path(package_path)):
                problems.append(f"run package missing or empty: {package_path!r}")
            if args.force_failure and outcome.status == "completed":
                problems.append("forced failure did not halt the player")
            if problems:
                ctx.fail("; ".join(problems))
            if run_id is not None:
                failure = (
                    {
                        "step": "assert",
                        "error_type": "AssertionFailure",
                        "message": "; ".join(problems),
                    }
                    if problems
                    else None
                )
                record = build_run_record(
                    run_id,
                    package_path or "",
                    outcome,
                    platform=platform_label,
                    seed=seed,
                    started_utc=started_utc,
                    finished_utc=_utc_now(),
                    taketurn_version=_library_version(),
                    failure=failure,
                )
                write_run_record(record, config.storage_root)
                ctx.set_run(
                    _ClipRunResult(
                        run_id=run_id,
                        seed=seed,
                        frames_captured=0,
                        video=None,
                    )
                )
        finally:
            if not teardown_done and turn is not None:
                try:
                    bounded_teardown(turn, sessions, games, shutdown=False)
                except Exception as exc:  # noqa: BLE001 — teardown must not mask primary outcome
                    logger.warning("teardown failed: %s", exc)
            if turn is not None:
                try:
                    bounded_teardown(turn, [], [], shutdown=True)
                except Exception as exc:  # noqa: BLE001 — shutdown must not mask primary outcome
                    logger.warning("shutdown failed: %s", exc)


if __name__ == "__main__":
    main()
