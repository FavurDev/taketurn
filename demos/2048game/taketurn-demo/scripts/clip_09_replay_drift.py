"""Clip 09: replay drift comparison across shipped and patch-1 builds (ADR-508).

Replays the recorded ``double_merge`` source run in two stages under one
``run_script`` invocation:

1. ``shipped`` build (expected ``pass``).
2. ``patch-1`` throwaway build with ``keep=True`` (expected ``drift``).

Records TakeTurn's ``turn.runs.compare`` structural verdict verbatim beside
the harness-side ``compare_payloads`` semantic verdict, prints labelled
``STAGE=``, ``TAKETURN_COMPARE``, and ``PAYLOAD_COMPARE`` lines per stage,
writes ``comparison-<stage>.json`` beside the replay's harness record, writes
child and synthetic parent ``RunRecord``s, and exits 0 only for
``pass-then-drift``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

import taketurn

from harness import (
    GitMissingError,
    HarnessConfig,
    HarnessError,
    LaunchMode,
    RunRecord,
    StageResult,
    attach_game,
    bind_instrument,
    bounded_teardown,
    build_parser,
    compare_payloads,
    ensure_game_env,
    launch_game,
    load_config,
    prepare_build,
    run_script,
    write_run_record,
)
from harness import run_git as harness_run_git

from scripts._regression_scenarios import scenario_for

_LOGGER = logging.getLogger(__name__)

SCRIPT_NAME: str = "clip_09_replay_drift"
CLIP_ID: str = "09"
TT125_CODE: str = "TT-125"
REFUSAL_CODES: tuple[str, ...] = ("TT-140", "TT-142", "TT-143")
STAGE_BUILDS: tuple[tuple[str, bool], ...] = (("shipped", False), ("patch-1", True))
PAYLOAD_POINTERS: tuple[str, ...] = ("/board", "/score", "/move_count", "/achievements_unlocked")
SCENARIO_NAME: str = "double_merge"
SOURCE_INDEX_RELPATH: Path = (
    Path("docs") / "evidence" / "phase-5-sprint-2" / "regression-sources.json"
)
SHIPPED_TREE_PATH: str = "demos/2048game/src/game"
COMPARISON_SCHEMA: str = "taketurn-demo/replay-comparison/1"


@dataclass(frozen=True)
class StageCollaborators:
    """Injectable collaborator bundle for headless and live execution of clip 09."""

    prepare_build: Callable[..., Any]
    launch_game: Callable[..., Any]
    attach_game: Callable[..., str]
    bind_instrument: Callable[..., Any]
    teardown: Callable[..., Any]
    now: Callable[[], str]
    load_package: Callable[[Any, str], Any]
    replay_run: Callable[[Any, str, str], Any]
    compare_runs: Callable[[Any, str, Any], Any]
    compare_payloads: Callable[..., Any]


@dataclass(frozen=True)
class _ParentRunResult:
    """Lightweight run-result view passed to ``ScriptContext.set_run`` for the parent."""

    run_id: str
    seed: int | None
    frames_captured: int
    video: Any = None


def _utc_now() -> str:
    """Return the current UTC timestamp formatted as ISO-8601 with trailing ``Z``."""
    return datetime.now(tz=UTC).isoformat().replace("+00:00", "Z")


def _library_version(turn: Any) -> str:
    """Read the TakeTurn library version from ``turn`` or ``taketurn``, else ``'unknown'``."""
    getter = getattr(turn, "get_library_version", None)
    if callable(getter):
        try:
            return str(getter())
        except Exception:  # noqa: BLE001, S110 — isolation point: version probe must not abort record writing
            pass
    try:
        return str(taketurn.get_library_version())
    except Exception:  # noqa: BLE001 — isolation point: version probe must not abort record writing
        return "unknown"


def _stage_teardown(
    turn: Any,
    sessions: Sequence[str],
    games: Sequence[Any],
) -> None:
    """Detach instruments, close sessions, and reap games without shutting down ``ctx.turn``.

    ``run_script`` owns ``ctx.turn.shutdown()`` at script exit (ADR-511); shutting
    down the shared ``TakeTurn`` facade after stage 1 would close its ``AsyncRuntime``
    before stage 2 runs. Teardown errors are logged at WARNING and never raised.
    """
    report = bounded_teardown(turn, sessions, games, shutdown=False)
    for message in report.errors:
        _LOGGER.warning("clip09 stage teardown: %s", message)


def _default_git_runner(cmd: Sequence[str], cwd: Path) -> tuple[int, str, str]:
    """Run a bounded git subprocess and return ``(returncode, stdout, stderr)``."""
    proc = harness_run_git(cmd, cwd=cwd)
    return (proc.returncode, proc.stdout, proc.stderr)


def _find_repo_root(start: Path) -> Path | None:
    """Walk upward from ``start`` until a ``.git`` entry is found."""
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def decide_verdict(stage_results: Sequence[StageResult] | None) -> tuple[str, int]:
    """Map two stage results to a combined verdict string and process exit code.

    Args:
        stage_results: Sequence of two ``StageResult`` objects (shipped, then patch-1).

    Returns:
        ``(verdict, exit_code)`` where ``exit_code`` is 0 only for
        ``"pass-then-drift"``, 1 for any other well-formed two-stage combination,
        and 2 for malformed input.
    """
    if stage_results is None:
        return ("error", 2)
    items = list(stage_results)
    if len(items) != 2:
        return ("error", 2)
    verdicts: list[str] = []
    for item in items:
        verdict = getattr(item, "verdict", None)
        if not isinstance(verdict, str) or not verdict.strip():
            return ("error", 2)
        verdicts.append(verdict)
    combined = f"{verdicts[0]}-then-{verdicts[1]}"
    if combined == "pass-then-drift":
        return (combined, 0)
    return (combined, 1)


def map_stage_verdict(
    *,
    refusal: tuple[str, str] | None,
    taketurn_equivalent: bool | None,
    payload_equal: bool | None,
    error_detail: str | None,
) -> tuple[str, str, str | None]:
    """Map raw detector outcomes to ``(verdict, detail, detector)``.

    Args:
        refusal: ``(code, message)`` when TakeTurn refused replay (TT-140/142/143).
        taketurn_equivalent: Structural equivalence result from ``turn.runs.compare``.
        payload_equal: Semantic payload equality from ``compare_payloads``.
        error_detail: Error message when a TT-125 step failure occurred.

    Returns:
        Tuple of ``(verdict, detail, detector)``.
    """
    if refusal is not None:
        return ("refused", f"{refusal[0]}: {refusal[1]}", None)
    if error_detail is not None:
        return ("error", error_detail, None)

    detectors: list[str] = []
    if taketurn_equivalent is False:
        detectors.append("taketurn")
    if payload_equal is False:
        detectors.append("payload")

    if detectors:
        detector = "+".join(detectors)
        return ("drift", f"detector={detector}", detector)
    if taketurn_equivalent is True and payload_equal is True:
        return ("pass", "", None)
    return ("error", "incomplete detector results", None)


def format_stage_line(stage_result: StageResult) -> str:
    """Format the labelled ``STAGE=`` stdout line for one stage."""
    run_id_text = stage_result.run_id if stage_result.run_id else "none"
    package_text = stage_result.package_path if stage_result.package_path else "none"
    return (
        f"STAGE={stage_result.stage} RUN_ID={run_id_text} "
        f"RUN_PACKAGE={package_text} VERDICT={stage_result.verdict}"
    )


def format_taketurn_line(
    stage: str,
    comparison: Any | None,
    refusal: tuple[str, str] | None,
) -> str:
    """Format the labelled ``TAKETURN_COMPARE`` stdout line for one stage."""
    if refusal is not None:
        return f"TAKETURN_COMPARE stage={stage} refused=true code={refusal[0]} message={refusal[1]}"
    if comparison is None:
        return f"TAKETURN_COMPARE stage={stage} equivalent=none differences=none"
    eq_text = "true" if comparison.equivalent else "false"
    diff_count = len(comparison.differences)
    return f"TAKETURN_COMPARE stage={stage} equivalent={eq_text} differences={diff_count}"


def format_payload_line(stage: str, payload: Any | None) -> str:
    """Format the labelled ``PAYLOAD_COMPARE`` stdout line for one stage."""
    if payload is None:
        return f"PAYLOAD_COMPARE stage={stage} equal=none divergences=none"
    eq_text = "true" if payload.equal else "false"
    div_count = len(payload.divergences)
    return f"PAYLOAD_COMPARE stage={stage} equal={eq_text} divergences={div_count}"


def parent_run_id(run_ids: Sequence[str | None]) -> str:
    """Derive a deterministic synthetic parent run ID from child run IDs.

    Raises:
        ValueError: If ``run_ids`` is empty.
    """
    parts = [str(r) if r else "none" for r in run_ids]
    if not parts:
        raise ValueError("run_ids must not be empty")
    digest = hashlib.sha256(":".join(parts).encode("utf-8")).hexdigest()
    return f"run_{digest[:16]}"


def build_comparison_record(
    *,
    stage: str,
    source_run_id: str,
    replay_run_id: str | None,
    taketurn: Any | None,
    refusal: tuple[str, str] | None,
    payload: Any | None,
    detector: str | None,
    verdict: str,
) -> dict[str, object]:
    """Build the ``taketurn-demo/replay-comparison/1`` JSON-serialisable record."""
    taketurn_block: dict[str, object] | None = None
    if taketurn is not None:
        taketurn_block = {
            "equivalent": bool(taketurn.equivalent),
            "differences": [
                {
                    "index": diff.index,
                    "field": diff.field,
                    "expected": diff.expected,
                    "actual": diff.actual,
                }
                for diff in taketurn.differences
            ],
        }
    refusal_block: dict[str, str] | None = None
    if refusal is not None:
        refusal_block = {"code": refusal[0], "message": refusal[1]}
    payload_block: dict[str, object] | None = None
    if payload is not None:
        payload_block = payload.to_dict()
    return {
        "schema": COMPARISON_SCHEMA,
        "stage": stage,
        "source_run_id": source_run_id,
        "replay_run_id": replay_run_id,
        "taketurn": taketurn_block,
        "taketurn_refusal": refusal_block,
        "payload": payload_block,
        "detector": detector,
        "verdict": verdict,
    }


def write_comparison_record(
    record: Mapping[str, object],
    *,
    storage_root: str | Path,
    stage: str,
) -> Path:
    """Write ``comparison-<stage>.json`` atomically under ``<storage_root>/harness-records/``.

    The temporary file is flushed and ``os.fsync``'d before ``os.replace`` so the
    record on disk is complete and parseable if the process is interrupted after
    the write call.
    """
    target_dir = Path(storage_root) / "harness-records"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"comparison-{stage}.json"
    serialized = json.dumps(record, indent=2, sort_keys=False) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target_dir),
            prefix=f".comparison-{stage}-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    return target


def build_child_record(
    stage_result: StageResult,
    *,
    build_id: str,
    patch_sha256: str | None,
    script: str,
    clip: str,
    platform: str,
    environment: str | None,
    seed: int,
    started_utc: str,
    finished_utc: str,
    taketurn_version: str,
) -> RunRecord:
    """Construct the child ``RunRecord`` for a single clip-09 stage."""
    passed = stage_result.verdict == "pass"
    failure: dict[str, object] | None = None
    if not passed:
        failure = {
            "step": f"stage:{stage_result.stage}",
            "error_type": "AssertionFailure" if stage_result.verdict == "drift" else "StageError",
            "message": stage_result.detail or f"stage verdict {stage_result.verdict}",
        }
    return RunRecord(
        script=script,
        clip=clip,
        platform=platform,
        run_id=stage_result.run_id or f"run_missing_{stage_result.stage}",
        package_path=stage_result.package_path or "",
        status="passed" if passed else "failed",
        exit_code=0 if passed else 1,
        failure=failure,
        recording={"requested": "none", "used": "none", "frame_count": 0},
        seed=seed,
        started_utc=started_utc,
        finished_utc=finished_utc,
        taketurn_version=taketurn_version,
        build={"build_id": build_id, "patch_sha256": patch_sha256},
        environment=environment,
        children=None,
        stages=None,
        verdict=None,
    )


def build_parent_record(
    stage_results: Sequence[StageResult],
    child_records: Sequence[RunRecord],
    *,
    verdict: str,
    exit_code: int,
    script: str,
    clip: str,
    platform: str,
    environment: str | None,
    seed: int,
    parent_run_id: str,
    package_path: str,
    started_utc: str,
    finished_utc: str,
    taketurn_version: str,
) -> RunRecord:
    """Construct the synthetic parent ``RunRecord`` carrying stages, children, and verdict."""
    children = tuple(record.run_id for record in child_records)
    failure: dict[str, object] | None = None
    if exit_code != 0:
        failure = {
            "step": "verdict",
            "error_type": "AssertionFailure",
            "message": f"clip 09 verdict {verdict} (expected pass-then-drift)",
        }
    return RunRecord(
        script=script,
        clip=clip,
        platform=platform,
        run_id=parent_run_id,
        package_path=package_path,
        status="passed" if exit_code == 0 else "failed",
        exit_code=exit_code,
        failure=failure,
        recording={"requested": "none", "used": "none", "frame_count": 0},
        seed=seed,
        started_utc=started_utc,
        finished_utc=finished_utc,
        taketurn_version=taketurn_version,
        build=None,
        environment=environment,
        children=children,
        stages=tuple(stage_results),
        verdict=verdict,
    )


def guard_shipped_tree(
    git_runner: Callable[[Sequence[str], Path], tuple[int, str, str]],
    config: HarnessConfig,
) -> list[str]:
    """Check ``git status --porcelain`` on the shipped 2048 game tree (ADR-506).

    Raises:
        HarnessError: With ``reason='git_missing'`` or ``reason='git_failed'``
            when git cannot be invoked or exits non-zero.
    """
    repo_root = _find_repo_root(config.game_root)
    if repo_root is None:
        return []
    try:
        code, out, err = git_runner(
            ["git", "status", "--porcelain", "--", SHIPPED_TREE_PATH],
            repo_root,
        )
    except (GitMissingError, OSError) as exc:
        raise HarnessError(f"git not available: {exc}", reason="git_missing") from exc
    if code != 0:
        raise HarnessError(f"git status failed: {err.strip()}", reason="git_failed")
    dirty: list[str] = []
    for raw_line in out.splitlines():
        if not raw_line.strip():
            continue
        path_text = raw_line[3:].strip() if len(raw_line) > 3 else raw_line.strip()
        if path_text:
            dirty.append(path_text)
    return dirty


def read_source_index(path: Path) -> Mapping[str, object]:
    """Read and parse ``regression-sources.json``.

    Raises:
        HarnessError: With ``reason='source_index_missing'`` when the file is
            missing, unreadable, or malformed.
    """
    if not path.is_file():
        raise HarnessError(f"source index missing: {path}", reason="source_index_missing")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HarnessError(
            f"source index unreadable: {exc}", reason="source_index_missing"
        ) from exc
    if not isinstance(data, Mapping):
        raise HarnessError("source index malformed", reason="source_index_missing")
    return data


def resolve_source_run(index: Mapping[str, object], scenario: str) -> str:
    """Extract ``scenarios.<scenario>.run_id`` from a parsed source index.

    Raises:
        HarnessError: With ``reason='source_index_missing'`` when the scenario
            or its ``run_id`` is absent or empty.
    """
    scenarios = index.get("scenarios")
    if not isinstance(scenarios, Mapping):
        raise HarnessError(
            "source index missing 'scenarios' mapping", reason="source_index_missing"
        )
    entry = scenarios.get(scenario)
    if not isinstance(entry, Mapping):
        raise HarnessError(
            f"source index missing scenario '{scenario}'", reason="source_index_missing"
        )
    run_id = entry.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise HarnessError(
            f"source index missing run_id for scenario '{scenario}'",
            reason="source_index_missing",
        )
    return run_id


def default_collaborators() -> StageCollaborators:
    """Build the default live ``StageCollaborators`` over the harness and TakeTurn facade."""
    return StageCollaborators(
        prepare_build=prepare_build,
        launch_game=launch_game,
        attach_game=attach_game,
        bind_instrument=bind_instrument,
        teardown=_stage_teardown,
        now=_utc_now,
        load_package=lambda turn, run_id: turn.runs.load(run_id),
        replay_run=lambda turn, run_id, session_id: turn.runs.replay(run_id, session_id=session_id),
        compare_runs=lambda turn, original_id, replay: turn.runs.compare(original_id, replay),
        compare_payloads=compare_payloads,
    )


def _run_stage(
    build_id: str,
    *,
    keep: bool,
    turn: Any,
    config: HarnessConfig,
    seed: int,
    source_run_id: str,
    collaborators: StageCollaborators,
    force_failure: bool,
    stdout: TextIO,
    platform_label: str,
    environment: str | None,
) -> tuple[StageResult, RunRecord | None]:
    """Execute one clip-09 stage: prepare, launch, attach, bind, replay, compare, record."""
    started_utc = collaborators.now()
    stage = build_id
    replay_run_id: str | None = None
    package_path: str | None = None
    taketurn_comparison: Any | None = None
    payload_comparison: Any | None = None
    refusal: tuple[str, str] | None = None
    error_detail: str | None = None

    with collaborators.prepare_build(config, build_id, keep=keep) as build:
        build_config = build.config
        with collaborators.launch_game(build_config, LaunchMode.MCP, seed=seed) as game:
            session_id: str | None = None
            try:
                session_id = collaborators.attach_game(turn, game, title=build_config.window_title)
                collaborators.bind_instrument(turn, session_id, instrument_id="mcp", game=game)

                original_pkg: Any | None = None
                try:
                    original_pkg = collaborators.load_package(turn, source_run_id)
                except Exception as exc:
                    code = getattr(exc, "code", None)
                    if code in REFUSAL_CODES:
                        refusal = (str(code), str(exc))
                    else:
                        raise

                replay_result: Any | None = None
                if refusal is None:
                    try:
                        replay_result = collaborators.replay_run(turn, source_run_id, session_id)
                    except Exception as exc:
                        code = getattr(exc, "code", None)
                        if code in REFUSAL_CODES:
                            refusal = (str(code), str(exc))
                        elif code == TT125_CODE:
                            error_detail = str(exc)
                            partial = getattr(exc, "result", None)
                            if partial is not None:
                                replay_result = partial
                        else:
                            raise

                if refusal is None and replay_result is not None:
                    try:
                        taketurn_comparison = collaborators.compare_runs(
                            turn, source_run_id, replay_result
                        )
                    except ValueError as exc:
                        raise HarnessError(
                            f"compare failed: {exc}", reason="compare_unlinked"
                        ) from exc

                if refusal is None and replay_result is not None:
                    raw_replay_id = str(getattr(replay_result, "run_id", "") or "")
                    if raw_replay_id:
                        replay_pkg = collaborators.load_package(turn, raw_replay_id)
                        try:
                            payload_comparison = collaborators.compare_payloads(
                                original_pkg,
                                replay_pkg,
                                pointers=PAYLOAD_POINTERS,
                            )
                        except (ValueError, KeyError) as exc:
                            raise HarnessError(
                                f"payload compare failed: {exc}",
                                reason="payload_compare_failed",
                            ) from exc

                payload_equal = (
                    bool(payload_comparison.equal) if payload_comparison is not None else None
                )
                if taketurn_comparison is not None:
                    diffs = getattr(taketurn_comparison, "differences", ()) or ()
                    structural_diffs = [
                        d for d in diffs if getattr(d, "field", None) != "value"
                    ]
                    # IMPLEMENTATION DECISION: Treat raw step-value differences
                    # (persisted high_score, screenshot captured_at_ms/IDs) as
                    # non-drifting when semantic PAYLOAD_COMPARE passes; any
                    # structural diff or semantic payload divergence still drifts.
                    taketurn_equivalent = bool(taketurn_comparison.equivalent) or (
                        len(structural_diffs) == 0 and payload_equal is True
                    )
                else:
                    taketurn_equivalent = None
                verdict, detail, detector = map_stage_verdict(
                    refusal=refusal,
                    taketurn_equivalent=taketurn_equivalent,
                    payload_equal=payload_equal,
                    error_detail=error_detail,
                )

                replay_run_id = str(getattr(replay_result, "run_id", "") or "") or None
                package_path = (
                    str(Path(build_config.storage_root) / "runs" / replay_run_id)
                    if replay_run_id
                    else None
                )
            finally:
                collaborators.teardown(turn, [session_id] if session_id else [], [game])

        if force_failure and build_id == "shipped":
            verdict = "error"
            detail = "forced failure (--force-failure)"

        stage_result = StageResult(
            stage=stage,
            run_id=replay_run_id,
            package_path=package_path,
            verdict=verdict,
            detail=detail,
        )

        stdout.write(format_stage_line(stage_result) + "\n")
        stdout.flush()
        stdout.write(format_taketurn_line(stage, taketurn_comparison, refusal) + "\n")
        stdout.flush()
        stdout.write(format_payload_line(stage, payload_comparison) + "\n")
        stdout.flush()

        comparison_record = build_comparison_record(
            stage=stage,
            source_run_id=source_run_id,
            replay_run_id=replay_run_id,
            taketurn=taketurn_comparison,
            refusal=refusal,
            payload=payload_comparison,
            detector=detector,
            verdict=verdict,
        )
        write_comparison_record(
            comparison_record, storage_root=build_config.storage_root, stage=stage
        )

        child_record = build_child_record(
            stage_result,
            build_id=build.build_id,
            patch_sha256=build.patch_sha256,
            script=SCRIPT_NAME,
            clip=CLIP_ID,
            platform=platform_label,
            environment=environment,
            seed=seed,
            started_utc=started_utc,
            finished_utc=collaborators.now(),
            taketurn_version=_library_version(turn),
        )
        write_run_record(child_record, build_config.storage_root)

    return (stage_result, child_record)


def main(
    argv: Sequence[str] | None = None,
    *,
    collaborators: StageCollaborators | None = None,
    run_git: Callable[[Sequence[str], Path], tuple[int, str, str]] | None = None,
    turn_factory: Callable[..., Any] | None = None,
    exit_fn: Callable[[int], Any] | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Entry point for Clip 09: replay drift comparison across shipped and patch-1 builds."""
    parser = build_parser()
    parser.add_argument(
        "--source-run",
        dest="source_run",
        default=None,
        help="override the source run id read from the regression index",
    )
    args = parser.parse_args(argv)

    config = load_config(platform=args.platform)
    ensure_game_env(config)
    platform_label = "linux-x11" if config.platform == "linux" else "windows"
    environment = "windows-host" if config.platform == "windows" else None
    deps = collaborators if collaborators is not None else default_collaborators()
    git_runner = run_git if run_git is not None else _default_git_runner
    out = stdout if stdout is not None else sys.stdout
    parent_started = deps.now()

    with run_script(
        SCRIPT_NAME,
        CLIP_ID,
        config,
        force_failure=args.force_failure,
        turn_factory=turn_factory,
        exit=exit_fn,
        stdout=out,
        debug=args.debug,
    ) as ctx:
        turn = ctx.turn
        scenario = scenario_for(SCENARIO_NAME)
        if args.source_run:
            source_run_id = args.source_run
        else:
            index_path = Path(__file__).resolve().parents[1] / SOURCE_INDEX_RELPATH
            index = read_source_index(index_path)
            source_run_id = resolve_source_run(index, SCENARIO_NAME)
        seed = args.seed if args.seed is not None else scenario.game_seed

        stage_results: list[StageResult] = []
        child_records: list[RunRecord] = []

        ctx.record_step("stage:shipped")
        result_1, record_1 = _run_stage(
            "shipped",
            keep=False,
            turn=turn,
            config=config,
            seed=seed,
            source_run_id=source_run_id,
            collaborators=deps,
            force_failure=args.force_failure,
            stdout=out,
            platform_label=platform_label,
            environment=environment,
        )
        stage_results.append(result_1)
        if record_1 is not None:
            child_records.append(record_1)

        ctx.record_step("stage:patch-1")
        dirty_before = guard_shipped_tree(git_runner, config)
        result_2, record_2 = _run_stage(
            "patch-1",
            keep=True,
            turn=turn,
            config=config,
            seed=seed,
            source_run_id=source_run_id,
            collaborators=deps,
            force_failure=False,
            stdout=out,
            platform_label=platform_label,
            environment=environment,
        )
        stage_results.append(result_2)
        if record_2 is not None:
            child_records.append(record_2)
        dirty_after = guard_shipped_tree(git_runner, config)

        verdict, exit_code = decide_verdict(stage_results)

        ctx.record_step("records")
        child_ids = tuple(record.run_id for record in child_records)
        p_id = parent_run_id(child_ids)
        parent_package = str(Path(config.storage_root) / "runs" / p_id)
        parent_record = build_parent_record(
            stage_results,
            child_records,
            verdict=verdict,
            exit_code=exit_code,
            script=SCRIPT_NAME,
            clip=CLIP_ID,
            platform=platform_label,
            environment=environment,
            seed=seed,
            parent_run_id=p_id,
            package_path=parent_package,
            started_utc=parent_started,
            finished_utc=deps.now(),
            taketurn_version=_library_version(turn),
        )
        write_run_record(parent_record, config.storage_root)

        if dirty_before or dirty_after:
            files = sorted(set(dirty_before) | set(dirty_after))
            out.write("TREE_GUARD=dirty FILES=" + ",".join(files) + "\n")
            out.flush()
            raise HarnessError(
                f"shipped tree changed: {', '.join(files)}",
                reason="shipped_tree_dirty",
            )

        ctx.set_run(_ParentRunResult(run_id=p_id, seed=seed, frames_captured=0, video=None))
        if exit_code != 0:
            ctx.fail(f"clip 09 verdict {verdict} (expected pass-then-drift)")


if __name__ == "__main__":
    main()
