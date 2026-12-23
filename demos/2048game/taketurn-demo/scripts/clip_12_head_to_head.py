"""Clip 12: expectimax vs baseline head-to-head comparison on one seed (Phase 6 Sprint 3 Task 6).

Runs two sequential 2048 games on the same seed (``expectimax`` then ``baseline``)
through the frozen ``harness.script.run_script`` scaffold, writing two child
``RunRecord``s and a parent ``RunRecord`` whose ``children`` field lists both
child run ids (mirroring the Clip 10 parent/child pattern locally without
cross-module private imports).

Prints two ``STAGE=<policy> RUN_ID=<id> GAME=<path>`` lines, a comparison table
(``POLICY SCORE MAX_TILE MOVES``), ``VERDICT=<auto_wins|baseline_wins|tie>``,
and the three trailing ``RUN_ID=`` / ``RUN_PACKAGE=`` / ``RUN_STATUS=`` lines.
Exits 0 only when both stages pass, ``auto_score > base_score``, and
``--force-failure`` is not set; otherwise exits 1 with parent status ``failed``.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import logging
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from autoplayer.baseline import RandomLegalPolicy
from autoplayer.capture import GameCapture
from autoplayer.player import ClosedLoopPlayer, GameOutcome
from autoplayer.policy import ExpectimaxPolicy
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

SCRIPT_NAME: str = "clip_12_head_to_head"
CLIP_ID: str = "12"
DEFAULT_SEED: int = 7
DEFAULT_SETTLE_MS: int = 60
STAGES: tuple[str, str] = ("expectimax", "baseline")
GAMES_DIR: Path = Path(__file__).resolve().parents[1] / "autoplayer" / "games"
VIDEO_SUFFIXES: tuple[str, ...] = (".mp4", ".webm", ".gif", ".webp")


@dataclass(frozen=True)
class _StageOutcome:
    """Outcome returned by a single head-to-head stage (expectimax or baseline)."""

    stage: str
    run_id: str | None
    package_path: str | None
    status: str
    exit_code: int
    failure: dict[str, str] | None
    frame_count: int
    score: int
    max_tile: int
    moves: int
    game_json: str
    seed: int
    started_utc: str
    finished_utc: str


@dataclass(frozen=True)
class _ParentRunResult:
    """Lightweight run-result view passed to ``ScriptContext.set_run`` for the parent."""

    run_id: str
    seed: int | None
    frames_captured: int
    video: Any = None


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for Clip 12.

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


def _has_package_evidence(package_dir: Path) -> bool:
    """Return True if ``package_dir`` contains non-empty ``frames/`` or a root video file.

    Args:
        package_dir: Path to the retained child run package directory.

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


logger = logging.getLogger("scripts.clip_12_head_to_head")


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


def parent_run_id(run_auto: str, run_base: str) -> str:
    """Compute a deterministic, order-sensitive synthetic parent run id.

    Args:
        run_auto: Non-empty run id of the ``expectimax`` stage.
        run_base: Non-empty run id of the ``baseline`` stage.

    Returns:
        Synthetic run id matching ``^run_[0-9a-f]{16}$``.

    Raises:
        ValueError: If either child run id is not a non-empty string.
    """
    if not isinstance(run_auto, str) or not run_auto.strip():
        raise ValueError("run_auto must be a non-empty string")
    if not isinstance(run_base, str) or not run_base.strip():
        raise ValueError("run_base must be a non-empty string")
    digest = hashlib.sha256(f"{run_auto}:{run_base}".encode()).hexdigest()
    return f"run_{digest[:16]}"


def compare_scores(auto_score: int, base_score: int) -> str:
    """Classify the head-to-head score comparison.

    Args:
        auto_score: Final score achieved by the expectimax autoplayer.
        base_score: Final score achieved by the random-legal baseline.

    Returns:
        ``"auto_wins"`` if ``auto_score > base_score``, ``"baseline_wins"`` if
        ``auto_score < base_score``, or ``"tie"`` if equal.
    """
    if auto_score > base_score:
        return "auto_wins"
    if auto_score < base_score:
        return "baseline_wins"
    return "tie"


def build_child_record(
    outcome: _StageOutcome,
    *,
    script: str,
    clip: str,
    platform: str,
    taketurn_version: str = "unknown",
) -> RunRecord:
    """Build a child :class:`RunRecord` for a single head-to-head stage outcome.

    Args:
        outcome: Completed :class:`_StageOutcome` with a non-empty ``run_id``.
        script: Script name.
        clip: Clip identifier string.
        platform: Platform label (``"windows"`` or ``"linux-x11"``).
        taketurn_version: Installed ``taketurn`` version string.

    Returns:
        Frozen :class:`RunRecord` with ``children=None``.

    Raises:
        ValueError: If ``outcome.run_id`` is missing or empty.
    """
    if not outcome.run_id:
        raise ValueError("child record requires a run id")
    return RunRecord(
        script=script,
        clip=clip,
        platform=platform,
        run_id=outcome.run_id,
        package_path=outcome.package_path or "",
        status=outcome.status,
        exit_code=outcome.exit_code,
        failure=outcome.failure,
        recording={"requested": "video", "used": "frames", "frame_count": outcome.frame_count},
        seed=outcome.seed,
        started_utc=outcome.started_utc,
        finished_utc=outcome.finished_utc,
        taketurn_version=taketurn_version,
        children=None,
    )


def build_parent_record(
    child_records: Sequence[RunRecord],
    *,
    script: str,
    clip: str,
    platform: str,
    parent_run_id: str,
    package_path: str,
    started_utc: str,
    finished_utc: str,
    taketurn_version: str,
    force_failure: bool,
    auto_score: int,
    base_score: int,
    seed: int | None = None,
    extra_problems: Sequence[str] = (),
) -> RunRecord:
    """Build the parent :class:`RunRecord` aggregating both head-to-head children.

    Args:
        child_records: Sequence of exactly two child :class:`RunRecord` instances.
        script: Script name.
        clip: Clip identifier string.
        platform: Platform label.
        parent_run_id: Synthetic parent run id.
        package_path: Declared (non-created) parent package path string.
        started_utc: Parent start timestamp (ISO-8601 UTC ``Z``).
        finished_utc: Parent finish timestamp (ISO-8601 UTC ``Z``).
        taketurn_version: Installed ``taketurn`` version string.
        force_failure: Whether ``--force-failure`` was active.
        auto_score: Final score of the expectimax stage.
        base_score: Final score of the baseline stage.
        seed: Optional explicit seed; when ``None`` the first child's seed is used.
        extra_problems: Additional problem strings folded into the failure message
            when no earlier failure condition applies.

    Returns:
        Frozen parent :class:`RunRecord` listing both child run ids in ``children``.

    Raises:
        ValueError: If ``child_records`` does not have length 2.
    """
    if len(child_records) != 2:
        raise ValueError("parent record requires exactly two child records")
    children = (child_records[0].run_id, child_records[1].run_id)
    failed = [record for record in child_records if record.status == "failed"]
    failure: dict[str, str] | None = None
    if failed:
        message = "; ".join(
            f"child {record.run_id} failed: "
            f"{(record.failure or {}).get('message', 'unknown failure')}"
            for record in failed
        )
        failure = {"step": "parent", "error_type": "AssertionFailure", "message": message}
    elif force_failure:
        failure = {
            "step": "parent",
            "error_type": "AssertionFailure",
            "message": "forced failure (--force-failure)",
        }
    elif auto_score <= base_score:
        failure = {
            "step": "assert",
            "error_type": "AssertionFailure",
            "message": (
                f"autoplayer score {auto_score} is not greater than " f"baseline score {base_score}"
            ),
        }
    elif extra_problems:
        failure = {
            "step": "assert",
            "error_type": "AssertionFailure",
            "message": "; ".join(extra_problems),
        }

    status = "failed" if failure is not None else "passed"
    exit_code = 1 if failure is not None else 0
    frame_count = sum(int(child.recording.get("frame_count", 0) or 0) for child in child_records)
    resolved_seed = seed if seed is not None else child_records[0].seed
    return RunRecord(
        script=script,
        clip=clip,
        platform=platform,
        run_id=parent_run_id,
        package_path=package_path,
        status=status,
        exit_code=exit_code,
        failure=failure,
        recording={"requested": "video", "used": "frames", "frame_count": frame_count},
        seed=resolved_seed,
        started_utc=started_utc,
        finished_utc=finished_utc,
        taketurn_version=taketurn_version,
        children=children,
    )


def _play_stage(
    stage: str,
    seed: int,
    settle_ms: int,
    config: HarnessConfig,
    turn: Any,
    *,
    force_failure_value: str | None,
    max_moves: int | None,
    game_dir: Path,
    progress: Callable[[int], Any] | None = None,
) -> _StageOutcome:
    """Launch, play, and tear down one head-to-head stage.

    Never raises: any exception is captured into ``failure`` so both stages and
    parent record persistence always complete.
    """
    started = _utc_now()
    sessions: list[str] = []
    games: list[GameProcess] = []
    teardown_done = False
    outcome: GameOutcome | None = None
    failure: dict[str, str] | None = None
    run_id: str | None = None
    package_path: str | None = None

    try:
        with ExitStack() as stack:
            proc = stack.enter_context(launch_game(config, LaunchMode.MCP, seed=seed))
            games.append(proc)
            session_id = attach_game(turn, proc)
            sessions.append(session_id)
            bind_instrument(turn, session_id, instrument_id="mcp", game=proc)
            policy: Any = ExpectimaxPolicy() if stage == "expectimax" else RandomLegalPolicy(seed)
            capture = GameCapture(
                game_dir,
                policy_name=stage,
                settle_ms=settle_ms,
                seed=seed,
                force_failure=force_failure_value,
            )
            player = ClosedLoopPlayer(
                turn,
                session_id,
                policy,
                capture=capture,
                settle_ms=settle_ms,
                force_failure=force_failure_value,
                max_moves=max_moves,
                progress=progress,
            )
            outcome = player.play()
            run_id = outcome.terminal_run_id or (outcome.run_ids[-1] if outcome.run_ids else None)
            if run_id is not None:
                package_path = _resolve_package_path(run_id, config, turn)
            bounded_teardown(turn, sessions, games, shutdown=False)
            teardown_done = True
    except Exception as exc:  # noqa: BLE001 — stage isolation captures failure into _StageOutcome
        logger.warning("stage %s failed: %s", stage, exc)
        failure = {"step": stage, "error_type": type(exc).__name__, "message": str(exc)}
    finally:
        if not teardown_done:
            try:
                bounded_teardown(turn, sessions, games, shutdown=False)
            except Exception as exc:  # noqa: BLE001 — teardown must not mask stage outcome
                logger.warning("stage %s teardown failed: %s", stage, exc)

    if outcome is not None and outcome.status != "completed" and failure is None:
        halt_reason = outcome.halt.reason if outcome.halt is not None else "none"
        failure = {
            "step": stage,
            "error_type": "AssertionFailure",
            "message": f"stage {stage} did not complete: status={outcome.status} halt={halt_reason}",
        }
    if (
        outcome is not None
        and outcome.stop_reason not in ("game_over", "max_moves")
        and failure is None
    ):
        failure = {
            "step": stage,
            "error_type": "AssertionFailure",
            "message": f"unexpected stop_reason={outcome.stop_reason}",
        }
    if run_id is None and failure is None:
        failure = {
            "step": stage,
            "error_type": "AssertionFailure",
            "message": f"stage {stage} produced no run id",
        }

    return _StageOutcome(
        stage=stage,
        run_id=run_id,
        package_path=package_path,
        status="failed" if failure is not None else "passed",
        exit_code=1 if failure is not None else 0,
        failure=failure,
        frame_count=len(outcome.run_ids) if outcome is not None else 0,
        score=outcome.final_score if outcome is not None else 0,
        max_tile=outcome.max_tile if outcome is not None else 0,
        moves=outcome.moves if outcome is not None else 0,
        game_json=outcome.game_json if outcome is not None else "",
        seed=seed,
        started_utc=started,
        finished_utc=_utc_now(),
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    game_runner: Callable[[str, int, str | None, int | None], _StageOutcome] | None = None,
    ensure_env_fn: Callable[[HarnessConfig], Any] | None = None,
    exit_fn: Callable[[int], Any] | None = None,
    stdout: TextIO | None = None,
    storage_root: Path | str | None = None,
    turn_factory: Callable[..., Any] | None = None,
) -> None:
    """Run Clip 12 (expectimax vs baseline head-to-head on one seed).

    Exits via ``run_script`` with code 0 only when both stages pass,
    ``auto_score > base_score``, and ``--force-failure`` is not set; exits 1 on
    assertion/stage failure; exits 2 on setup/unhandled error.

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.
        game_runner: Optional headless injection seam
            ``(stage, seed, force_value, max_moves) -> _StageOutcome``.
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
        elif game_runner is None:
            ensure_game_env(config)
    except HarnessError as exc:
        print(f"{SCRIPT_NAME}: setup failed: {exc}", file=sys.stderr, flush=True)
        (exit_fn or sys.exit)(2)
        return
    platform_label = "linux-x11" if config.platform == "linux" else "windows"
    parent_started = _utc_now()
    stamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
    nonce = uuid.uuid4().hex[:8]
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
        turn = ctx.turn if (game_runner is None or turn_factory is not None) else None
        outcomes: dict[str, _StageOutcome] = {}
        try:
            for stage in STAGES:
                ctx.record_step(stage)
                game_dir = GAMES_DIR / f"seed-{seed}-{stage}-{stamp}-{nonce}"
                force_value = "key-drop" if (args.force_failure and stage == "expectimax") else None
                if game_runner is not None:
                    outcomes[stage] = game_runner(stage, seed, force_value, args.max_moves)
                else:
                    outcomes[stage] = _play_stage(
                        stage,
                        seed,
                        settle_ms,
                        config,
                        turn,
                        force_failure_value=force_value,
                        max_moves=args.max_moves,
                        game_dir=game_dir,
                        progress=lambda n, _stage=stage: print(
                            f"PROGRESS stage={_stage} moves={n}",
                            file=out_stream,
                            flush=True,
                        ),
                    )
                stage_outcome = outcomes[stage]
                print(
                    f"STAGE={stage} RUN_ID={stage_outcome.run_id or 'none'} "
                    f"GAME={stage_outcome.game_json or 'none'}",
                    file=out_stream,
                    flush=True,
                )
        finally:
            if turn is not None:
                try:
                    bounded_teardown(turn, [], [], shutdown=True)
                except Exception as exc:  # noqa: BLE001 — shutdown must not mask stage outcomes
                    logger.warning("shutdown failed: %s", exc)

        ctx.record_step("records")
        version = _library_version()
        child_records: list[RunRecord] = []
        for stage in STAGES:
            stage_outcome = outcomes[stage]
            if stage_outcome.run_id:
                record = build_child_record(
                    stage_outcome,
                    script=SCRIPT_NAME,
                    clip=CLIP_ID,
                    platform=platform_label,
                    taketurn_version=version,
                )
            else:
                placeholder = _StageOutcome(
                    stage=stage,
                    run_id=f"run_missing_{stage}",
                    package_path=None,
                    status="failed",
                    exit_code=1,
                    failure=stage_outcome.failure
                    or {
                        "step": stage,
                        "error_type": "AssertionFailure",
                        "message": f"stage {stage} produced no run id",
                    },
                    frame_count=0,
                    score=stage_outcome.score,
                    max_tile=stage_outcome.max_tile,
                    moves=stage_outcome.moves,
                    game_json=stage_outcome.game_json,
                    seed=stage_outcome.seed,
                    started_utc=stage_outcome.started_utc,
                    finished_utc=stage_outcome.finished_utc,
                )
                record = build_child_record(
                    placeholder,
                    script=SCRIPT_NAME,
                    clip=CLIP_ID,
                    platform=platform_label,
                    taketurn_version=version,
                )
            write_run_record(record, config.storage_root)
            child_records.append(record)

        ctx.record_step("compare")
        auto = outcomes["expectimax"]
        base = outcomes["baseline"]
        verdict = compare_scores(auto.score, base.score)
        print("POLICY SCORE MAX_TILE MOVES", file=out_stream, flush=True)
        print(f"expectimax {auto.score} {auto.max_tile} {auto.moves}", file=out_stream, flush=True)
        print(f"baseline {base.score} {base.max_tile} {base.moves}", file=out_stream, flush=True)
        print(f"VERDICT={verdict}", file=out_stream, flush=True)
        wc_seconds = sum(
            max(
                0.0,
                (
                    datetime.fromisoformat(outcomes[s].finished_utc)
                    - datetime.fromisoformat(outcomes[s].started_utc)
                ).total_seconds(),
            )
            for s in STAGES
        )
        print(f"WINDOW_CONTROL_SECONDS={wc_seconds:.2f}", file=out_stream, flush=True)
        if args.max_moves is not None:
            print("STOP_REASON=max_moves STATUS=capped", file=out_stream, flush=True)

        ctx.record_step("assert")
        problems: list[str] = []
        for stage in STAGES:
            stage_outcome = outcomes[stage]
            if stage_outcome.status != "passed":
                msg = (stage_outcome.failure or {}).get("message", "unknown failure")
                problems.append(f"stage {stage} failed: {msg}")
            if stage_outcome.run_id is None:
                problems.append(f"stage {stage} produced no run id")
            if stage_outcome.package_path is None or not _has_package_evidence(
                Path(stage_outcome.package_path)
            ):
                problems.append(
                    f"stage {stage} package missing or empty: {stage_outcome.package_path!r}"
                )
        if verdict != "auto_wins":
            problems.append(
                f"autoplayer score {auto.score} is not greater than baseline score {base.score}"
            )
        if args.force_failure:
            problems.append("forced failure (--force-failure)")

        parent_id = parent_run_id(child_records[0].run_id, child_records[1].run_id)
        parent_package = str(Path(config.storage_root) / "runs" / parent_id)
        parent_record = build_parent_record(
            child_records,
            script=SCRIPT_NAME,
            clip=CLIP_ID,
            platform=platform_label,
            parent_run_id=parent_id,
            package_path=parent_package,
            started_utc=parent_started,
            finished_utc=_utc_now(),
            taketurn_version=version,
            force_failure=args.force_failure,
            auto_score=auto.score,
            base_score=base.score,
            seed=seed,
            extra_problems=problems,
        )
        if problems:
            ctx.fail("; ".join(problems))
        write_run_record(parent_record, config.storage_root)
        ctx.set_run(
            _ParentRunResult(
                run_id=parent_id,
                seed=seed,
                frames_captured=int(parent_record.recording.get("frame_count", 0) or 0),
                video=None,
            )
        )


if __name__ == "__main__":
    main()
