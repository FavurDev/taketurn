"""Clip 10: two concurrent plain game instances with bounded safe cleanup (Phase 4 Sprint 3 Task 2).

Launches two plain (uninstrumented) ``Favur 2048`` game instances with distinct
seed metadata, each owned by its own ``TakeTurn`` facade and its own storage
root (``.taketurn/clip10-a`` and ``.taketurn/clip10-b``), one session per
instance, driven concurrently from two threads with physical arrow keys inside
captured interactions (ADR-409/410/411).

Emits three ``RunRecord``s: child ``a``, child ``b``, and a parent record whose
``children`` field lists both child run ids. Under ``--force-failure``, only
instance ``b`` is marked failed while instance ``a`` stays passed; the parent
exits 1 whenever either child failed or a leak/retention assertion fails.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness import (
    LABEL_START,
    GameProcess,
    HarnessConfig,
    HarnessError,
    LaunchMode,
    RunRecord,
    attach_game,
    bounded_teardown,
    ensure_game_env,
    label_move,
    launch_game,
    load_config,
    run_script,
    write_run_record,
)
from harness.package_recorder import record_observation_package
from harness.script import build_parser

SCRIPT_NAME: str = "clip_10_concurrency"
CLIP_ID: str = "10"
INSTANCE_TAGS: tuple[str, str] = ("a", "b")
DEFAULT_SEED_A: int = 42
DEFAULT_SEED_B: int = 43
MOVE_DIRECTIONS: tuple[str, ...] = ("left", "down", "right", "up")
MOVE_AFTER_MS: int = 200
FINAL_HOLD_MS: int = 1500
THREAD_JOIN_TIMEOUT_S: float = 180.0
VIDEO_SUFFIXES: tuple[str, ...] = (".mp4", ".webm", ".gif", ".webp")
LABEL_LAUNCHED: str = "launched"
LABEL_INPUT_SENT: str = "input-sent"
LABEL_BEFORE_CLEANUP: str = "before-cleanup"
# IMPLEMENTATION DECISION: place instances a and b side-by-side via SDL_VIDEO_WINDOW_POS.
# Rationale: each Favur 2048 window is 700x800; on non-composited X11 (Xvfb 1920x1080 +
# Openbox), overlapping windows cause XGetImage on the occluded window to return black
# frames (TT-014). Side-by-side placement (20,40 and 760,40) eliminates overlap.
# Alternatives: XComposite redirection (unavailable on plain Xvfb) or serializing launches.
WINDOW_POS_A: str = "20,40"
WINDOW_POS_B: str = "760,40"


@dataclass(frozen=True)
class _ChildOutcome:
    """Outcome returned by a single child worker thread."""

    tag: str
    run_id: str | None
    package_path: str | None
    status: str
    exit_code: int
    failure: dict[str, Any] | None
    recording: dict[str, Any]
    seed: int | None
    started_utc: str
    finished_utc: str
    observation_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class _ParentRunResult:
    """Lightweight run-result view passed to ``ScriptContext.set_run`` for the parent."""

    run_id: str
    seed: int | None
    frames_captured: int
    video: Any = None
    package_path: str | None = None


def _prefixed(tag: str, label: str) -> str:
    """Prefix a frozen-vocabulary label with an instance tag (``a/`` or ``b/``).

    Args:
        tag: Instance tag; must be in ``INSTANCE_TAGS``.
        label: Non-empty base label from the frozen vocabulary.

    Returns:
        Prefixed label string ``f"{tag}/{label}"``.

    Raises:
        ValueError: If ``tag`` is unknown or ``label`` is empty.
    """
    if tag not in INSTANCE_TAGS:
        raise ValueError(f"unknown instance tag: {tag!r}")
    if not isinstance(label, str) or not label.strip():
        raise ValueError("label must be a non-empty string")
    return f"{tag}/{label}"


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


def _utc_now() -> str:
    """Return the current UTC timestamp formatted as ISO-8601 with trailing ``Z``."""
    return datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _library_version(turn: Any) -> str:
    """Read the installed ``taketurn`` version string, falling back to ``'unknown'``."""
    _ = turn
    try:
        taketurn_mod = importlib.import_module("taketurn")
        getter = getattr(taketurn_mod, "get_library_version", None)
        if callable(getter):
            value = getter()
            if isinstance(value, str) and value:
                return value
        return importlib.metadata.version("taketurn")
    except Exception:
        return "unknown"


def _recording_summary(result: Any) -> dict[str, object]:
    """Summarize recording outcome from a ``SequenceResult`` into RunRecord shape.

    Args:
        result: ``SequenceResult`` (or partial result) returned by ``turn.execute``.

    Returns:
        Dictionary with ``requested``, ``used``, and ``frame_count`` keys.
    """
    frame_count = int(getattr(result, "frames_captured", 0) or 0)
    used = "frames"
    video = getattr(result, "video", None)
    if getattr(video, "status", None) == "recorded":
        used = "video"
    return {"requested": "video", "used": used, "frame_count": frame_count}


def _resolve_package_path(result: Any, config: HarnessConfig, turn: Any) -> str | None:
    """Resolve the on-disk run package directory for ``result``.

    Args:
        result: ``SequenceResult`` (or partial result) exposing ``run_id``.
        config: Per-instance ``HarnessConfig`` supplying ``storage_root``.
        turn: ``TakeTurn`` facade for fallback catalog lookup.

    Returns:
        Resolved package directory string, or ``None`` if ``run_id`` is empty.
    """
    run_id = str(getattr(result, "run_id", "") or "")
    if not run_id:
        return None
    derived = Path(config.storage_root) / "runs" / run_id
    if derived.is_dir():
        return str(derived)
    try:
        for entry in turn.runs.list():
            if isinstance(entry, Mapping):
                entry_id = str(entry.get("run_id", "") or "")
                entry_path = entry.get("package_path")
            else:
                entry_id = str(getattr(entry, "run_id", "") or "")
                entry_path = getattr(entry, "package_path", None)
            if entry_id == run_id and entry_path:
                return str(entry_path)
    except Exception:
        pass
    return str(derived)


def _has_package_evidence(package_dir: Path) -> bool:
    """Return True if ``package_dir`` contains non-empty ``frames/`` or a root video file.

    Args:
        package_dir: Path to the child run package directory.

    Returns:
        True when at least one frame file or supported video file exists.
    """
    if not package_dir.is_dir():
        return False
    frames_dir = package_dir / "frames"
    if frames_dir.is_dir() and any(entry.is_file() for entry in frames_dir.iterdir()):
        return True
    return any(
        entry.is_file() and entry.suffix.lower() in VIDEO_SUFFIXES
        for entry in package_dir.iterdir()
    )


def _extract_rect(bounds: Any) -> tuple[float, float, float, float] | None:
    """Extract ``(left, top, width, height)`` from a bounds mapping or object."""
    if bounds is None:
        return None
    if isinstance(bounds, Mapping):
        left = bounds.get("left", bounds.get("x"))
        top = bounds.get("top", bounds.get("y"))
        width = bounds.get("width", bounds.get("w"))
        height = bounds.get("height", bounds.get("h"))
    else:
        left = getattr(bounds, "left", getattr(bounds, "x", None))
        top = getattr(bounds, "top", getattr(bounds, "y", None))
        width = getattr(bounds, "width", getattr(bounds, "w", None))
        height = getattr(bounds, "height", getattr(bounds, "h", None))
    if any(value is None for value in (left, top, width, height)):
        return None
    try:
        return (float(left), float(top), float(width), float(height))
    except (TypeError, ValueError):
        return None


def _rectangles_intersect(a: Any, b: Any) -> bool | None:
    """Return True if two window bounds rectangles intersect, or None if unknown."""
    rect_a = _extract_rect(a)
    rect_b = _extract_rect(b)
    if rect_a is None or rect_b is None:
        return None
    ax1, ay1, aw, ah = rect_a
    bx1, by1, bw, bh = rect_b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    return ax1 < bx2 and bx1 < ax2 and ay1 < by2 and by1 < ay2


def parent_run_id(run_a: str, run_b: str) -> str:
    """Compute a deterministic synthetic parent run id from two child run ids.

    Args:
        run_a: Non-empty run id of child ``a``.
        run_b: Non-empty run id of child ``b``.

    Returns:
        Synthetic run id matching ``^run_[0-9a-f]{16}$``.

    Raises:
        ValueError: If either child run id is not a non-empty string.
    """
    if not isinstance(run_a, str) or not run_a.strip():
        raise ValueError("run_a must be a non-empty string")
    if not isinstance(run_b, str) or not run_b.strip():
        raise ValueError("run_b must be a non-empty string")
    digest = hashlib.sha256(f"{run_a}:{run_b}".encode()).hexdigest()
    return f"run_{digest[:16]}"


def build_child_record(
    outcome: _ChildOutcome,
    *,
    script: str,
    clip: str,
    platform: str,
    taketurn_version: str = "unknown",
) -> RunRecord:
    """Build a ``RunRecord`` for a single child instance outcome.

    Args:
        outcome: Completed ``_ChildOutcome`` with a non-empty ``run_id``.
        script: Script name.
        clip: Clip identifier string.
        platform: Platform label (``"windows"`` or ``"linux-x11"``).
        taketurn_version: Installed ``taketurn`` version string.

    Returns:
        Frozen ``RunRecord`` with ``children=None``.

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
        recording=dict(outcome.recording),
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
) -> RunRecord:
    """Build the parent ``RunRecord`` aggregating two child records.

    Args:
        child_records: Sequence of exactly two child ``RunRecord`` instances in ``(a, b)`` order.
        script: Script name.
        clip: Clip identifier string.
        platform: Platform label.
        parent_run_id: Synthetic parent run id.
        package_path: Declared (non-created) parent package path string.
        started_utc: Parent start timestamp (ISO-8601 UTC ``Z``).
        finished_utc: Parent finish timestamp (ISO-8601 UTC ``Z``).
        taketurn_version: Installed ``taketurn`` version string.
        force_failure: Whether ``--force-failure`` was active.

    Returns:
        Frozen parent ``RunRecord`` listing both child run ids in ``children``.

    Raises:
        ValueError: If ``child_records`` does not have length 2.
    """
    if len(child_records) != 2:
        raise ValueError("parent record requires exactly two child records")
    children = tuple(record.run_id for record in child_records)
    failed = [record for record in child_records if record.status == "failed"]
    failure: dict[str, Any] | None = None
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

    status = "failed" if failure is not None else "passed"
    exit_code = 1 if failure is not None else 0
    used = (
        "video"
        if any(child.recording.get("used") == "video" for child in child_records)
        else "frames"
    )
    frame_count = sum(
        int(str(child.recording.get("frame_count", 0) or 0)) for child in child_records
    )
    recording = {"requested": "video", "used": used, "frame_count": frame_count}

    return RunRecord(
        script=script,
        clip=clip,
        platform=platform,
        run_id=parent_run_id,
        package_path=package_path,
        status=status,
        exit_code=exit_code,
        failure=failure,
        recording=recording,
        seed=None,
        started_utc=started_utc,
        finished_utc=finished_utc,
        taketurn_version=taketurn_version,
        children=children,
    )


def _run_child(
    tag: str,
    *,
    turn: Any,
    session_id: str,
    config: HarnessConfig,
    seed: int,
    recording_policy: Any,
    evidence_policy: Any,
    force_failure: bool,
) -> _ChildOutcome:
    """Execute one child instance's captured interaction on its own thread.

    Never raises: any exception is converted into a failed ``_ChildOutcome``
    so the sibling thread and main-thread teardown always run.

    Args:
        tag: Instance tag (``"a"`` or ``"b"``).
        turn: Dedicated ``TakeTurn`` facade for this instance.
        session_id: Attached window session id.
        config: Per-instance ``HarnessConfig``.
        seed: Seed metadata recorded on the child ``RunRecord``.
        recording_policy: ADR-409 ``RecordingPolicy``.
        evidence_policy: ADR-409 ``EvidencePolicy``.
        force_failure: When True, marks instance ``"b"`` as failed after execution.

    Returns:
        Frozen ``_ChildOutcome`` describing the run.
    """
    started_utc = _utc_now()
    step = _prefixed(tag, LABEL_START)
    observation_ids: list[str] = []
    run_id: str | None = None
    package_path: str | None = None
    failure: dict[str, Any] | None = None
    recording: dict[str, Any] = {"requested": "video", "used": "frames", "frame_count": 0}

    try:
        turn.window.focus(session_id)
        labels = [
            _prefixed(tag, LABEL_LAUNCHED),
            _prefixed(tag, LABEL_INPUT_SENT),
            _prefixed(tag, LABEL_BEFORE_CLEANUP),
        ]

        def _send_input(builder: Any) -> None:
            nonlocal step
            for index, direction in enumerate(MOVE_DIRECTIONS, start=1):
                step = _prefixed(tag, label_move(index))
                builder.window.key(direction, after_ms=MOVE_AFTER_MS, label=step)

        def _hold_before_cleanup(builder: Any) -> None:
            builder.wait(FINAL_HOLD_MS)

        recorded = record_observation_package(
            turn,
            session_id,
            labels,
            between=[_send_input, _hold_before_cleanup],
            recording=recording_policy,
            evidence=evidence_policy,
        )

        run_id = recorded.run_id
        package_path = recorded.package_path or None
        frame_count = 0
        used = "frames"
        if package_path is not None:
            pkg_dir = Path(package_path)
            frames_dir = pkg_dir / "frames"
            if frames_dir.is_dir():
                frame_count = sum(1 for item in frames_dir.iterdir() if item.is_file())
            if pkg_dir.is_dir() and any(
                item.is_file() and item.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov", ".avi"}
                for item in pkg_dir.iterdir()
            ):
                used = "video"
        if frame_count == 0 and run_id:
            try:
                loaded_pkg = turn.runs.load(run_id)
                loaded_summary = _recording_summary(loaded_pkg)
                frame_count = int(loaded_summary.get("frame_count", 0) or 0)
                if loaded_summary.get("used") == "video":
                    used = "video"
            except Exception:
                pass
        recording = {"requested": "video", "used": used, "frame_count": frame_count}

        if force_failure and tag == "b":
            failure = {
                "step": _prefixed("b", "force_failure"),
                "error_type": "AssertionFailure",
                "message": "forced failure (--force-failure) on instance b",
            }
    except Exception as exc:
        partial = getattr(exc, "result", None)
        if partial is not None:
            partial_id = str(getattr(partial, "run_id", "") or "")
            run_id = run_id or partial_id or None
            package_path = package_path or _resolve_package_path(partial, config, turn)
            recording = _recording_summary(partial)
        failure = {
            "step": step,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }

    status = "failed" if failure is not None else "passed"
    exit_code = 1 if failure is not None else 0
    finished_utc = _utc_now()
    return _ChildOutcome(
        tag=tag,
        run_id=run_id,
        package_path=package_path,
        status=status,
        exit_code=exit_code,
        failure=failure,
        recording=recording,
        seed=seed,
        started_utc=started_utc,
        finished_utc=finished_utc,
        observation_ids=tuple(observation_ids),
    )


def _parse_clip10_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse Clip 10 CLI arguments, extending the shared parser with ``--hold-ms``.

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.

    Returns:
        Parsed :class:`argparse.Namespace` including ``hold_ms`` (default 0).
    """
    parser = build_parser()
    parser.add_argument(
        "--hold-ms",
        type=int,
        default=0,
        help="optional post-attach hold in milliseconds before interaction (default: 0)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    """Run Clip 10 (two concurrent plain instances with bounded safe cleanup).

    Exits via ``run_script`` with code 0 on pass, 1 on assertion/child failure,
    or 2 on setup/unhandled error.

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.
    """
    args = _parse_clip10_args(argv)
    hold_ms = max(0, int(args.hold_ms))
    config = load_config(platform=args.platform)
    ensure_game_env(config)

    seed_a = args.seed if args.seed is not None else DEFAULT_SEED_A
    seed_b = (args.seed + 1) if args.seed is not None else DEFAULT_SEED_B
    config_a = load_config(
        platform=args.platform,
        storage_root=Path(config.storage_root) / "clip10-a",
    )
    config_b = load_config(
        platform=args.platform,
        storage_root=Path(config.storage_root) / "clip10-b",
    )
    platform_label = "linux-x11" if config.platform == "linux" else "windows"
    parent_started = _utc_now()

    with run_script(
        SCRIPT_NAME,
        CLIP_ID,
        config,
        force_failure=args.force_failure,
        debug=args.debug,
        turn_factory=_default_turn_factory,
    ) as ctx:
        turn_a = _default_turn_factory(storage_root=config_a.storage_root)
        turn_b = _default_turn_factory(storage_root=config_b.storage_root)
        sessions_a: list[str] = []
        sessions_b: list[str] = []
        games_a: list[GameProcess] = []
        games_b: list[GameProcess] = []
        outcomes: dict[str, _ChildOutcome] = {}
        teardown_done = False
        overlap_detected = False
        bounds_a: Any = None
        bounds_b: Any = None

        try:
            with ExitStack() as stack:
                ctx.record_step("launch")
                game_a = stack.enter_context(
                    launch_game(
                        config_a,
                        LaunchMode.PLAIN,
                        seed=seed_a,
                        extra_env={"SDL_VIDEO_WINDOW_POS": WINDOW_POS_A},
                    )
                )
                games_a = [game_a]
                game_b = stack.enter_context(
                    launch_game(
                        config_b,
                        LaunchMode.PLAIN,
                        seed=seed_b,
                        extra_env={"SDL_VIDEO_WINDOW_POS": WINDOW_POS_B},
                    )
                )
                games_b = [game_b]

                ctx.record_step("attach")
                sid_a = attach_game(turn_a, game_a)
                sessions_a.append(sid_a)
                sid_b = attach_game(turn_b, game_b)
                sessions_b.append(sid_b)

                # Window geometry report (turn.window exposes no move/resize verb).
                try:
                    bounds_a = turn_a.window.bounds(sid_a)
                    bounds_b = turn_b.window.bounds(sid_b)
                except Exception:
                    bounds_a = None
                    bounds_b = None
                overlap = _rectangles_intersect(bounds_a, bounds_b)
                overlap_detected = overlap is True
                overlap_text = (
                    "true" if overlap is True else ("false" if overlap is False else "unknown")
                )
                print(
                    f"CLIP10_WINDOWS a={bounds_a} b={bounds_b} overlap={overlap_text}",
                    flush=True,
                )
                if hold_ms > 0:
                    time.sleep(hold_ms / 1000.0)

                ctx.record_step("interact")

                def _worker(
                    tag: str,
                    turn: Any,
                    sid: str,
                    cfg: HarnessConfig,
                    seed: int,
                ) -> None:
                    outcomes[tag] = _run_child(
                        tag,
                        turn=turn,
                        session_id=sid,
                        config=cfg,
                        seed=seed,
                        recording_policy=ctx.recording_policy,
                        evidence_policy=ctx.evidence_policy,
                        force_failure=args.force_failure,
                    )

                threads: list[threading.Thread] = [
                    threading.Thread(
                        target=_worker,
                        args=(tag, turn, sid, cfg, seed),
                        name=f"clip10-{tag}",
                        daemon=False,
                    )
                    for tag, turn, sid, cfg, seed in (
                        ("a", turn_a, sid_a, config_a, seed_a),
                        ("b", turn_b, sid_b, config_b, seed_b),
                    )
                ]
                for worker in threads:
                    worker.start()
                for worker in threads:
                    worker.join(timeout=THREAD_JOIN_TIMEOUT_S)

                for tag, seed in (("a", seed_a), ("b", seed_b)):
                    if tag not in outcomes:
                        outcomes[tag] = _ChildOutcome(
                            tag=tag,
                            run_id=None,
                            package_path=None,
                            status="failed",
                            exit_code=1,
                            failure={
                                "step": tag,
                                "error_type": "TimeoutError",
                                "message": (
                                    f"instance thread did not finish within "
                                    f"{THREAD_JOIN_TIMEOUT_S} s"
                                ),
                            },
                            recording={"requested": "video", "used": "frames", "frame_count": 0},
                            seed=seed,
                            started_utc=parent_started,
                            finished_utc=_utc_now(),
                            observation_ids=(),
                        )

                ctx.record_step("teardown")
                report_a = bounded_teardown(turn_a, sessions_a, games_a)
                report_b = bounded_teardown(turn_b, sessions_b, games_b)
                alive_a = game_a.alive()
                alive_b = game_b.alive()
                teardown_done = True

            ctx.record_step("records")
            child_records: list[RunRecord] = []
            turns_by_tag = {"a": turn_a, "b": turn_b}
            configs_by_tag = {"a": config_a, "b": config_b}
            for tag in INSTANCE_TAGS:
                outcome = outcomes[tag]
                version = _library_version(turns_by_tag[tag])
                if outcome.run_id:
                    record = build_child_record(
                        outcome,
                        script=SCRIPT_NAME,
                        clip=CLIP_ID,
                        platform=platform_label,
                        taketurn_version=version,
                    )
                    write_run_record(record, configs_by_tag[tag].storage_root)
                    child_records.append(record)
                else:
                    placeholder = _ChildOutcome(
                        tag=tag,
                        run_id=f"run_missing_{tag}",
                        package_path=None,
                        status="failed",
                        exit_code=1,
                        failure={
                            "step": tag,
                            "error_type": "AssertionFailure",
                            "message": "no run id produced",
                        },
                        recording={"requested": "video", "used": "frames", "frame_count": 0},
                        seed=outcome.seed,
                        started_utc=outcome.started_utc,
                        finished_utc=outcome.finished_utc,
                        observation_ids=(),
                    )
                    child_records.append(
                        build_child_record(
                            placeholder,
                            script=SCRIPT_NAME,
                            clip=CLIP_ID,
                            platform=platform_label,
                            taketurn_version=version,
                        )
                    )

            ctx.record_step("assert")
            problems: list[str] = []
            if report_a.leftover_pids or report_b.leftover_pids:
                problems.append(
                    f"leftover game pid(s): a={report_a.leftover_pids}, b={report_b.leftover_pids}"
                )
            if alive_a or alive_b:
                problems.append(
                    f"game process still alive after teardown: a={alive_a}, b={alive_b}"
                )
            if report_a.leftover_sessions or report_b.leftover_sessions:
                problems.append(
                    "sessions.list() not empty before shutdown: "
                    f"a={report_a.leftover_sessions}, b={report_b.leftover_sessions}"
                )
            for tag in INSTANCE_TAGS:
                outcome = outcomes[tag]
                if outcome.package_path is None or not _has_package_evidence(
                    Path(outcome.package_path)
                ):
                    problems.append(
                        f"instance {tag} package missing or empty: {outcome.package_path!r}"
                    )
            if args.force_failure:
                if outcomes["b"].status != "failed":
                    problems.append("instance b was not labelled failed under --force-failure")
                if outcomes["a"].status != "passed":
                    problems.append("instance a did not stay passed under --force-failure")
            for tag in INSTANCE_TAGS:
                if outcomes[tag].run_id is None:
                    detail = outcomes[tag].failure
                    if detail:
                        problems.append(
                            f"instance {tag} produced no run id "
                            f"({detail.get('error_type')}: {detail.get('message')})"
                        )
                    else:
                        problems.append(f"instance {tag} produced no run id")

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
                taketurn_version=_library_version(turn_a),
                force_failure=args.force_failure,
            )
            if problems or parent_record.status == "failed":
                message = (
                    "; ".join(problems)
                    if problems
                    else str((parent_record.failure or {}).get("message", "child failed"))
                )
                ctx.fail(message)
                if parent_record.status != "failed":
                    parent_record = RunRecord(
                        script=parent_record.script,
                        clip=parent_record.clip,
                        platform=parent_record.platform,
                        run_id=parent_record.run_id,
                        package_path=parent_record.package_path,
                        status="failed",
                        exit_code=1,
                        failure={
                            "step": "assert",
                            "error_type": "AssertionFailure",
                            "message": message,
                        },
                        recording=dict(parent_record.recording),
                        seed=None,
                        started_utc=parent_record.started_utc,
                        finished_utc=parent_record.finished_utc,
                        taketurn_version=parent_record.taketurn_version,
                        children=parent_record.children,
                    )

            write_run_record(parent_record, config.storage_root)
            total_frames = int(str(parent_record.recording.get("frame_count", 0) or 0))
            registered_run_id = outcomes["a"].run_id or parent_id
            registered_package_path = outcomes["a"].package_path
            ctx.set_run(
                _ParentRunResult(
                    run_id=registered_run_id,
                    seed=None,
                    frames_captured=total_frames,
                    video=None,
                    package_path=registered_package_path,
                )
            )
            if overlap_detected or bounds_a is None or bounds_b is None:
                print(
                    f"CLIP10_FINDING overlap={overlap_detected} "
                    f"bounds_a={bounds_a} bounds_b={bounds_b}",
                    flush=True,
                )
        finally:
            if not teardown_done:
                try:
                    bounded_teardown(turn_a, sessions_a, games_a)
                except Exception:
                    pass
                try:
                    bounded_teardown(turn_b, sessions_b, games_b)
                except Exception:
                    pass


if __name__ == "__main__":
    main()
