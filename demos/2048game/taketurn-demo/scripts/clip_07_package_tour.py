"""Clip 07: run package tour with TT-144 frames-only fallback (Phase 4 Sprint 2 Task 6).

Runs a short plain-mode captured interaction against the 2048 game, then
enumerates and inspects the resulting run package via ``turn.runs.list()``
and ``turn.runs.load()``. When ``runs.load`` raises ``TT-144`` for a
frames-only package (known finding ``F-033``), falls back to a recursive
directory listing, cites ``F-033``, and still exits 0 once package evidence
is verified.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from harness import (
    LABEL_FINAL,
    LABEL_START,
    GameProcess,
    LaunchMode,
    ScriptContext,
    attach_game,
    bounded_teardown,
    ensure_game_env,
    label_move,
    launch_game,
    load_config,
    parse_args,
    run_script,
)

SCRIPT_NAME: str = "clip_07_package_tour"
CLIP_ID: str = "07"
DEFAULT_SEED: int = 42
MOVE_DIRECTIONS: tuple[str, ...] = ("left", "down")
MOVE_AFTER_MS: int = 200
FINAL_HOLD_MS: int = 500
KNOWN_FINDING: str = "F-033"
TT144_CODE: str = "TT-144"
VIDEO_SUFFIXES: tuple[str, ...] = (".mp4", ".webm", ".gif", ".webp")


def _list_package_entries(package_dir: Path) -> list[tuple[str, int | None]]:
    """Return sorted recursive entries under ``package_dir``.

    Args:
        package_dir: Root directory of the retained run package.

    Returns:
        List of ``(relative_posix_path, size_bytes_or_None)`` tuples;
        directories carry a trailing ``/`` and ``None`` size.
    """
    if not package_dir.exists() or not package_dir.is_dir():
        return []
    entries: list[tuple[str, int | None]] = []
    paths = sorted(
        package_dir.rglob("*"),
        key=lambda item: item.relative_to(package_dir).as_posix(),
    )
    for path in paths:
        rel = path.relative_to(package_dir).as_posix()
        if path.is_dir():
            entries.append((f"{rel}/", None))
        else:
            entries.append((rel, path.stat().st_size))
    return entries


def _has_evidence(package_dir: Path) -> bool:
    """Return True if ``package_dir`` contains timestamped frames or a video file.

    Args:
        package_dir: Root directory of the retained run package.

    Returns:
        True when ``frames/`` has at least one file or a root video file exists.
    """
    if not package_dir.exists() or not package_dir.is_dir():
        return False
    frames_dir = package_dir / "frames"
    if frames_dir.is_dir() and any(entry.is_file() for entry in frames_dir.iterdir()):
        return True
    return any(
        entry.is_file() and entry.suffix.lower() in VIDEO_SUFFIXES
        for entry in package_dir.iterdir()
    )


MAX_RUNS_FOR_FULL_LIST: int = 200


def _tour_package(ctx: ScriptContext, package_dir: Path) -> None:
    """Enumerate and load the run package, falling back on TT-144 (F-033).

    Args:
        ctx: Active ``ScriptContext`` holding the TakeTurn facade and run id.
        package_dir: Resolved path to the run package directory.
    """
    runs_root = package_dir.parent
    run_dirs = [p for p in runs_root.iterdir() if p.is_dir()] if runs_root.is_dir() else []
    if len(run_dirs) <= MAX_RUNS_FOR_FULL_LIST:
        summaries = ctx.turn.runs.list()
        print(f"RUNS_LISTED={len(summaries)}")
        for summary in summaries:
            print(f"RUN_SUMMARY={summary.run_id} status={summary.status}")
        listed_ids = {summary.run_id for summary in summaries}
    else:
        print(f"RUNS_LISTED={len(run_dirs)} (fast_dir_count; skipped full scan)")
        listed_ids = {p.name for p in run_dirs}

    run_id = ctx.run_id
    if run_id is not None and run_id not in listed_ids:
        print(f"RUNS_LIST_MISSING={run_id}")

    if run_id is not None:
        try:
            package = ctx.turn.runs.load(run_id)
        # Isolation point: TT-144 is detected by code/message; anything else is re-raised.
        except Exception as exc:
            code = getattr(exc, "code", None)
            text = str(exc)
            if code == TT144_CODE or TT144_CODE in text:
                print("PACKAGE_TOUR_FALLBACK=directory-listing")
                print(f"KNOWN_FINDING={KNOWN_FINDING}")
                print("TT144_FALLBACK=manifest_missing")
                print(f"TT144_MESSAGE={text[:200]}")
            else:
                raise
        else:
            print(f"PACKAGE_LOADED={run_id}")
            print(f"PACKAGE_STATUS={getattr(package, 'status', 'unknown')}")

    entries = _list_package_entries(package_dir)
    print(f"PACKAGE_DIR={package_dir}")
    print(f"PACKAGE_ENTRY_COUNT={len(entries)}")
    for rel, size in entries:
        if size is None:
            print(f"PACKAGE_ENTRY={rel}")
        else:
            print(f"PACKAGE_ENTRY={rel} ({size} bytes)")

    if not _has_evidence(package_dir):
        ctx.fail(f"Run package {package_dir} contains no frames or video after the tour.")


def main(argv: Sequence[str] | None = None) -> None:
    """Run Clip 07 (short plain-mode interaction + run-package tour).

    Exits the process via ``run_script`` with code 0 on pass, 1 on assertion
    failure, or 2 on setup/unhandled error.

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.
    """
    args = parse_args(argv)
    config = load_config(platform=args.platform)
    ensure_game_env(config)
    seed = args.seed if args.seed is not None else DEFAULT_SEED

    with run_script(
        SCRIPT_NAME,
        CLIP_ID,
        config,
        force_failure=args.force_failure,
        debug=args.debug,
    ) as ctx:
        turn = ctx.turn
        sessions: list[str] = []
        games: list[GameProcess] = []
        try:
            with launch_game(config, LaunchMode.PLAIN, seed=seed) as proc:
                games.append(proc)
                window_sid = attach_game(turn, proc)
                sessions.append(window_sid)
                turn.window.focus(window_sid)

                ctx.record_step(LABEL_START)
                builder = turn.interact(
                    window_sid,
                    recording=ctx.recording_policy,
                    evidence=ctx.evidence_policy,
                )
                builder.observe.screenshot(label=LABEL_START)
                for index, direction in enumerate(MOVE_DIRECTIONS, start=1):
                    move_label = label_move(index)
                    ctx.record_step(move_label)
                    builder.window.key(
                        direction,
                        after_ms=MOVE_AFTER_MS,
                        label=move_label,
                    )
                ctx.record_step(LABEL_FINAL)
                builder.observe.screenshot(label=LABEL_FINAL)
                builder.wait(FINAL_HOLD_MS)
                interaction = builder.run()
                result = turn.execute(interaction)
                ctx.set_run(result)

                package_dir = (
                    Path(ctx.package_path)
                    if ctx.package_path
                    else Path(config.storage_root) / "runs" / str(ctx.run_id)
                )
            _tour_package(ctx, package_dir)
        finally:
            bounded_teardown(turn, sessions, games)


if __name__ == "__main__":
    main()
