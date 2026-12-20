"""Clip 08: green-then-red double-merge regression across shipped and patch-1 builds (ADR-509).

Runs the generated double-merge regression module (``tests/generated/test_regress_double_merge.py``)
in two in-process stages under one ``run_script`` invocation:

1. ``shipped`` build (expected ``green``).
2. ``patch-1`` throwaway build with ``keep=True`` (expected ``red``).

Prints one ``STAGE=`` line per stage, writes one child ``RunRecord`` per stage carrying
``build`` metadata, and writes one synthetic parent ``RunRecord`` carrying ``stages``,
``children``, and ``verdict``. Exits 0 only for ``green-then-red``, 1 for any other
well-formed stage combination (including ``--force-failure``), and 2 for setup errors
including a dirty shipped tree.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from harness import (
    GitMissingError,
    HarnessConfig,
    HarnessError,
    LaunchMode,
    RunRecord,
    ScriptContext,
    StageResult,
    attach_game,
    bind_instrument,
    bounded_teardown,
    launch_game,
    load_config,
    parse_args,
    prepare_build,
    run_git,
    run_script,
    write_run_record,
)

_LOGGER = logging.getLogger(__name__)

SCRIPT_NAME: str = "clip_08_regression"
CLIP_ID: str = "08"
DEFAULT_SEED: int = 42
TT125_CODE: str = "TT-125"
STAGE_BUILDS: tuple[tuple[str, bool], ...] = (("shipped", False), ("patch-1", True))
GENERATED_MODULE_RELPATH: Path = Path("tests") / "generated" / "test_regress_double_merge.py"
SHIPPED_TREE_PATH: str = "demos/2048game/src/game"


@dataclass(frozen=True)
class StageCollaborators:
    """Injectable collaborator bundle for headless and live execution of clip 08."""

    prepare_build: Callable[..., Any]
    launch_game: Callable[..., Any]
    attach_game: Callable[..., str]
    bind_instrument: Callable[..., Any]
    load_module: Callable[[Path], Any]
    teardown: Callable[..., Any]
    now: Callable[[], str]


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
    """Return the TakeTurn library version, or ``'unknown'`` when it cannot be determined."""
    try:
        return str(turn.get_library_version())
    except Exception:
        return "unknown"


def _platform_label(config: HarnessConfig) -> str:
    """Map ``config.platform`` to the RunRecord platform label."""
    if config.platform == "linux":
        return "linux-x11"
    return "windows"


def _environment_label(config: HarnessConfig) -> str | None:
    """Return the optional environment label for ``config.platform``."""
    if config.platform == "windows":
        return "windows-host"
    return None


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
        _LOGGER.warning("clip08 stage teardown: %s", message)


def default_collaborators() -> StageCollaborators:
    """Construct the default production collaborator bundle."""
    return StageCollaborators(
        prepare_build=prepare_build,
        launch_game=launch_game,
        attach_game=attach_game,
        bind_instrument=bind_instrument,
        load_module=load_generated_module,
        teardown=_stage_teardown,
        now=_utc_now,
    )


def decide_verdict(stage_results: Sequence[StageResult] | None) -> tuple[str, int]:
    """Compute the combined clip-08 verdict and exit code from two stage results.

    Args:
        stage_results: Sequence of two :class:`StageResult` objects in stage order.

    Returns:
        ``(verdict, exit_code)`` where exit code is 0 only for ``"green-then-red"``,
        1 for any other well-formed two-stage combination, and 2 for malformed input.
    """
    if stage_results is None:
        return ("error", 2)
    items = list(stage_results)
    if len(items) != 2:
        return ("error", 2)
    for item in items:
        verdict_val = getattr(item, "verdict", None)
        if not isinstance(verdict_val, str) or not verdict_val:
            return ("error", 2)
    verdict = f"{items[0].verdict}-then-{items[1].verdict}"
    if verdict == "green-then-red":
        return (verdict, 0)
    return (verdict, 1)


def format_stage_line(stage_result: StageResult) -> str:
    """Format the single-line stdout summary for one stage.

    Args:
        stage_result: Completed :class:`StageResult`.

    Returns:
        ``STAGE=<stage> RUN_ID=<id|none> RUN_PACKAGE=<path|none> VERDICT=<verdict>``.
    """
    run_id_text = stage_result.run_id if stage_result.run_id else "none"
    package_text = stage_result.package_path if stage_result.package_path else "none"
    return (
        f"STAGE={stage_result.stage} RUN_ID={run_id_text} "
        f"RUN_PACKAGE={package_text} VERDICT={stage_result.verdict}"
    )


def parent_run_id(run_ids: Sequence[str | None]) -> str:
    """Compute a deterministic synthetic parent run id from child run ids.

    Args:
        run_ids: Non-empty sequence of child run ids (``None`` mapped to ``"none"``).

    Returns:
        Synthetic run id matching ``^run_[0-9a-f]{16}$``.

    Raises:
        ValueError: If ``run_ids`` is empty.
    """
    parts = [str(run_id) if run_id else "none" for run_id in run_ids]
    if not parts:
        raise ValueError("at least one child run id is required")
    digest = hashlib.sha256(":".join(parts).encode("utf-8")).hexdigest()
    return f"run_{digest[:16]}"


def build_child_record(
    stage_result: StageResult,
    *,
    build_id: str,
    patch_sha256: str | None,
    script: str,
    clip: str,
    platform: str,
    environment: str | None,
    seed: int | None,
    started_utc: str,
    finished_utc: str,
    taketurn_version: str,
) -> RunRecord:
    """Build a child :class:`RunRecord` for a single clip-08 stage.

    Args:
        stage_result: Completed :class:`StageResult` with a non-empty ``run_id``.
        build_id: Build identifier (``"shipped"`` or ``"patch-1"``).
        patch_sha256: Patch SHA-256 hex digest, or ``None`` for the shipped build.
        script: Script name.
        clip: Clip identifier string.
        platform: Platform label (``"windows"`` or ``"linux-x11"``).
        environment: Optional environment label (e.g. ``"windows-host"``).
        seed: Seed used for the stage.
        started_utc: Stage start timestamp (ISO-8601 UTC ``Z``).
        finished_utc: Stage finish timestamp (ISO-8601 UTC ``Z``).
        taketurn_version: Installed TakeTurn version string.

    Returns:
        Frozen child :class:`RunRecord` carrying ``build`` metadata.

    Raises:
        ValueError: If ``stage_result.run_id`` is missing or empty.
    """
    if not stage_result.run_id:
        raise ValueError("child record requires a run id")
    passed = stage_result.verdict == "green"
    status = "passed" if passed else "failed"
    exit_code = 0 if passed else 1
    failure: dict[str, str] | None = None
    if not passed:
        error_type = "AssertionFailure" if stage_result.verdict == "red" else "SequenceStepError"
        step_name = "check_expectations" if stage_result.verdict == "red" else "run_regression"
        failure = {
            "step": step_name,
            "error_type": error_type,
            "message": stage_result.detail or f"stage verdict {stage_result.verdict}",
        }
    return RunRecord(
        script=script,
        clip=clip,
        platform=platform,
        run_id=stage_result.run_id,
        package_path=stage_result.package_path or "",
        status=status,
        exit_code=exit_code,
        failure=failure,
        recording={"requested": "frames", "used": "frames", "frame_count": 0},
        seed=seed,
        started_utc=started_utc,
        finished_utc=finished_utc,
        taketurn_version=taketurn_version,
        children=None,
        build={"build_id": build_id, "patch_sha256": patch_sha256},
        environment=environment,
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
    seed: int | None,
    parent_run_id: str,
    package_path: str,
    started_utc: str,
    finished_utc: str,
    taketurn_version: str,
    dirty_files: Sequence[str] = (),
) -> RunRecord:
    """Build the synthetic parent :class:`RunRecord` aggregating both stages.

    Args:
        stage_results: Sequence of :class:`StageResult` in stage order.
        child_records: Sequence of child :class:`RunRecord` instances that exist.
        verdict: Observed combined verdict string from :func:`decide_verdict`.
        exit_code: Exit code from :func:`decide_verdict`.
        script: Script name.
        clip: Clip identifier string.
        platform: Platform label.
        environment: Optional environment label.
        seed: Seed used for the run.
        parent_run_id: Deterministic synthetic parent run id.
        package_path: Declared parent package path string.
        started_utc: Parent start timestamp (ISO-8601 UTC ``Z``).
        finished_utc: Parent finish timestamp (ISO-8601 UTC ``Z``).
        taketurn_version: Installed TakeTurn version string.
        dirty_files: Shipped-tree paths reported dirty before or after the run.
            When non-empty, the record is forced to ``status="failed"`` with
            ``exit_code=2`` and a ``tree_guard`` failure entry regardless of the
            observed verdict.

    Returns:
        Frozen parent :class:`RunRecord` carrying ``stages``, ``children``, and ``verdict``.
    """
    children = tuple(record.run_id for record in child_records)
    if dirty_files:
        status = "failed"
        record_exit_code = 2
        failure: dict[str, str] | None = {
            "step": "tree_guard",
            "error_type": "HarnessError",
            "message": f"shipped_tree_dirty: {', '.join(dirty_files)}",
        }
    else:
        status = "passed" if exit_code == 0 else "failed"
        record_exit_code = exit_code
        failure = None
        if exit_code != 0:
            failure = {
                "step": "verdict",
                "error_type": "AssertionFailure",
                "message": f"clip 08 verdict {verdict} (expected green-then-red)",
            }
    return RunRecord(
        script=script,
        clip=clip,
        platform=platform,
        run_id=parent_run_id,
        package_path=package_path,
        status=status,
        exit_code=record_exit_code,
        failure=failure,
        recording={"requested": "frames", "used": "frames", "frame_count": 0},
        seed=seed,
        started_utc=started_utc,
        finished_utc=finished_utc,
        taketurn_version=taketurn_version,
        children=children,
        build=None,
        environment=environment,
        stages=tuple(stage_results),
        verdict=verdict,
    )


def load_generated_module(path: Path) -> Any:
    """Load the generated double-merge regression module without invoking pytest.

    Attempts a package import first and falls back to ``importlib.util.spec_from_file_location``
    when ``tests/generated`` is not a package.

    Args:
        path: Filesystem path to ``test_regress_double_merge.py``.

    Returns:
        Loaded module exposing ``run_regression`` and ``check_expectations``.

    Raises:
        HarnessError: With ``reason="generated_module_missing"`` if ``path`` does not
            exist, or ``reason="generated_module_unloadable"`` if spec loading fails.
    """
    if not path.is_file():
        raise HarnessError(
            f"generated regression module not found: {path}",
            reason="generated_module_missing",
        )
    try:
        return importlib.import_module("tests.generated.test_regress_double_merge")
    except ImportError:
        pass
    spec = importlib.util.spec_from_file_location("taketurn_generated_double_merge", str(path))
    if spec is None or spec.loader is None:
        raise HarnessError(
            f"cannot load generated module: {path}",
            reason="generated_module_unloadable",
        )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _default_git_runner(argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
    """Run a bounded git command without a shell and return ``(returncode, stdout, stderr)``."""
    completed = run_git(argv, cwd=cwd)
    return (completed.returncode, completed.stdout, completed.stderr)


def _extract_porcelain_paths(lines: Sequence[str]) -> list[str]:
    """Extract file paths from ``git status --porcelain`` output lines."""
    paths: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        path_part = line[3:].strip() if len(line) > 3 else line.strip()
        if path_part:
            paths.append(path_part)
    return paths


def _discover_repo_root(start: Path) -> Path | None:
    """Walk upward from ``start`` looking for a ``.git`` entry."""
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def guard_shipped_tree(
    git_runner: Callable[[Sequence[str], Path], tuple[int, str, str]],
    config: HarnessConfig,
) -> list[str]:
    """Check ``git status --porcelain`` on the shipped 2048 game source tree.

    Args:
        git_runner: Callable executing ``(argv, cwd) -> (returncode, stdout, stderr)``.
        config: Harness configuration providing ``game_root``.

    Returns:
        List of dirty paths under ``demos/2048game/src/game`` (empty when clean or
        when no ``.git`` ancestor exists).

    Raises:
        HarnessError: With ``reason="git_missing"`` if ``git`` cannot be spawned, or
            ``reason="git_failed"`` if ``git status`` exits non-zero.
    """
    repo_root = _discover_repo_root(config.game_root)
    if repo_root is None:
        return []
    try:
        code, stdout_text, stderr_text = git_runner(
            ["git", "status", "--porcelain", "--", SHIPPED_TREE_PATH],
            repo_root,
        )
    except (GitMissingError, OSError) as exc:
        raise HarnessError(f"git not available: {exc}", reason="git_missing") from exc
    if code != 0:
        raise HarnessError(
            f"git status failed: {stderr_text.strip()}",
            reason="git_failed",
        )
    return _extract_porcelain_paths(stdout_text.splitlines())


def _resolve_package_path(result: Any, config: HarnessConfig) -> str | None:
    """Resolve the on-disk run package directory for ``result``."""
    run_id = str(getattr(result, "run_id", "") or "")
    if not run_id:
        return None
    return str(Path(config.storage_root) / "runs" / run_id)


def _run_stage(
    build_id: str,
    *,
    keep: bool,
    turn: Any,
    config: HarnessConfig,
    seed: int,
    collaborators: StageCollaborators,
    force_failure: bool,
    stdout: TextIO,
    platform_label: str,
    environment: str | None,
    ctx: ScriptContext,
) -> tuple[StageResult, RunRecord | None]:
    """Execute one clip-08 stage against ``build_id``, print its STAGE line, and write its child record."""
    _ = ctx
    started_utc = collaborators.now()
    child_record: RunRecord | None = None
    module_path = Path(__file__).resolve().parents[1] / GENERATED_MODULE_RELPATH

    with collaborators.prepare_build(config, build_id, keep=keep) as build:
        build_config = build.config
        with collaborators.launch_game(build_config, LaunchMode.MCP, seed=seed) as game:
            session_id: str | None = None
            try:
                session_id = collaborators.attach_game(
                    turn,
                    game,
                    title=build_config.window_title,
                )
                collaborators.bind_instrument(
                    turn,
                    session_id,
                    instrument_id="mcp",
                    game=game,
                )
                module = collaborators.load_module(module_path)

                verdict = "error"
                detail = ""
                run_id: str | None = None
                package_path: str | None = None

                try:
                    result = module.run_regression(turn, session_id)
                    run_id = str(getattr(result, "run_id", "") or "") or None
                    package_path = _resolve_package_path(result, build_config)
                    try:
                        module.check_expectations(result)
                        verdict = "green"
                        detail = ""
                    except AssertionError as exc:
                        verdict = "red"
                        detail = str(exc)
                except AssertionError as exc:
                    verdict = "red"
                    detail = str(exc)
                except Exception as exc:
                    if getattr(exc, "code", None) == TT125_CODE:
                        partial = getattr(exc, "result", None)
                        if partial is not None:
                            run_id = run_id or (
                                str(getattr(partial, "run_id", "") or "") or None
                            )
                            package_path = package_path or _resolve_package_path(
                                partial,
                                build_config,
                            )
                        verdict = "error"
                        detail = str(exc)
                    else:
                        raise
            finally:
                collaborators.teardown(
                    turn,
                    [session_id] if session_id else [],
                    [game],
                )

        if force_failure and build_id == "shipped":
            verdict = "red"
            detail = "forced failure (--force-failure)"

        stage_result = StageResult(
            stage=build_id,
            run_id=run_id,
            package_path=package_path,
            verdict=verdict,
            detail=detail,
        )

        stdout.write(format_stage_line(stage_result) + "\n")
        stdout.flush()
        if verdict in ("red", "error") and detail:
            stdout.write(f"STAGE_ASSERTION={detail}\n")
            stdout.flush()

        if run_id:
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
    """Run Clip 08 (shipped green then patch-1 red double-merge regression).

    Exits via ``run_script`` with code 0 only for ``green-then-red``, 1 for any
    other two-stage verdict combination (including ``--force-failure``), or 2 for
    setup errors including a dirty shipped tree.

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.
        collaborators: Optional injected :class:`StageCollaborators` bundle.
        run_git: Optional injectable git runner for the shipped-tree guard.
        turn_factory: Optional injectable ``TakeTurn`` facade factory.
        exit_fn: Optional injectable exit callable forwarded to ``run_script``.
        stdout: Optional output stream (defaults to :data:`sys.stdout`).
    """
    args = parse_args(argv)
    config = load_config(platform=args.platform)
    seed = args.seed if args.seed is not None else DEFAULT_SEED
    platform_label = _platform_label(config)
    environment = _environment_label(config)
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
        stage_results: list[StageResult] = []
        child_records: list[RunRecord] = []

        ctx.record_step("stage:shipped")
        result_1, record_1 = _run_stage(
            "shipped",
            keep=False,
            turn=turn,
            config=config,
            seed=seed,
            collaborators=deps,
            force_failure=args.force_failure,
            stdout=out,
            platform_label=platform_label,
            environment=environment,
            ctx=ctx,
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
            collaborators=deps,
            force_failure=False,
            stdout=out,
            platform_label=platform_label,
            environment=environment,
            ctx=ctx,
        )
        stage_results.append(result_2)
        if record_2 is not None:
            child_records.append(record_2)
        dirty_after = guard_shipped_tree(git_runner, config)

        verdict, exit_code = decide_verdict(stage_results)
        dirty_files = sorted(set(dirty_before) | set(dirty_after))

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
            dirty_files=dirty_files,
        )
        write_run_record(parent_record, config.storage_root)

        if dirty_files:
            out.write(f"TREE_GUARD=dirty FILES={','.join(dirty_files)}\n")
            out.flush()
            raise HarnessError(
                f"shipped tree changed: {', '.join(dirty_files)}",
                reason="shipped_tree_dirty",
            )

        ctx.set_run(
            _ParentRunResult(
                run_id=p_id,
                seed=seed,
                frames_captured=0,
                video=None,
            )
        )
        if exit_code != 0:
            ctx.fail(f"clip 08 verdict {verdict} (expected green-then-red)")


if __name__ == "__main__":
    main()
