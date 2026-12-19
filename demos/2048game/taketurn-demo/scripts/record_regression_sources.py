"""Frame-free regression source recorder CLI (Phase 5 Sprint 2, ADR-505).

Records each selected 2048 regression scenario as one real TakeTurn interaction
in MCP mode with explicit ``RecordingPolicy(frames=False, video="off")`` and
``EvidencePolicy(retention="always")``, reloads each persisted package via
``turn.runs.load``, verifies every selected RFC 6901 pointer against the final
``get_state`` step result, and writes ``regression-sources.json`` atomically
only when every selected scenario succeeds.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

import taketurn
from harness import (
    LaunchMode,
    attach_game,
    bind_instrument,
    bounded_teardown,
    ensure_game_env,
    launch_game,
    load_config,
    print_run_lines,
)
from harness.script import EXIT_FAILED, EXIT_OK, run_script
from scripts._regression_scenarios import (
    SCENARIO_NAMES,
    RegressionScenario,
    scenario_for,
    select_scenarios,
)
from taketurn import EvidencePolicy, RecordingPolicy
from taketurn.regression import resolve_pointer

SOURCE_INDEX_SCHEMA: str = "taketurn-demo/regression-sources/1"
INDEX_RELATIVE_PATH: str = "docs/evidence/phase-5-sprint-2/regression-sources.json"
SCENARIO_INSTRUMENT_ID: str = "mcp"

_TMP_COUNTER = itertools.count(1)


def _utc_now() -> str:
    """Return the current UTC timestamp in ISO-8601 format ending with 'Z'."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _no_frame_recording_policy() -> RecordingPolicy:
    """Build the explicit frame-free recording policy required by ADR-505."""
    return RecordingPolicy(frames=False, video="off")


def _always_evidence_policy() -> EvidencePolicy:
    """Build the always-retained evidence policy for regression source runs."""
    return EvidencePolicy(retention="always")


@dataclass(frozen=True, slots=True)
class PointerCheck:
    """Outcome of reloading a run package and resolving its selected pointers."""

    loaded: bool
    pointers_resolved: bool
    missing_pointers: tuple[str, ...]
    step_index: int
    pointers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScenarioOutcome:
    """Recorded outcome for a single regression scenario."""

    name: str
    passed: bool
    run_id: str | None
    package_path: str | None
    pointer_check: PointerCheck | None
    detail: str


def build_interaction(
    builder: Any,
    scenario: RegressionScenario,
    *,
    on_step: Callable[[str], Any] | None = None,
) -> None:
    """Record a scenario's declarative steps onto a TakeTurn interaction builder.

    Args:
        builder: Open interaction builder returned by ``turn.interact``.
        scenario: Regression scenario whose steps are to be recorded.
        on_step: Optional callback invoked with each step label before recording.
    """
    for step in scenario.steps:
        if on_step is not None:
            on_step(step.label)
        if step.kind == "instrument_call":
            builder.instrument.call(
                step.name,
                dict(step.arguments),
                instrument=SCENARIO_INSTRUMENT_ID,
                after_ms=0,
            )
        elif step.kind == "window_key":
            builder.window.key(step.name, after_ms=step.after_ms, label=step.label)
        elif step.kind == "screenshot":
            builder.observe.screenshot(label=step.label)


def check_pointer_resolution(package: Any, scenario: RegressionScenario) -> PointerCheck:
    """Verify that every post-move pointer resolves in the reloaded package.

    Args:
        package: Reloaded ``RunPackage`` returned by ``turn.runs.load``.
        scenario: Regression scenario whose post-move pointers are checked.

    Returns:
        :class:`PointerCheck` describing whether all selected pointers resolved.
    """
    post_index = max(assertion.step_index for assertion in scenario.assertions)
    seen: list[str] = []
    for assertion in scenario.assertions:
        if assertion.step_index == post_index and assertion.pointer not in seen:
            seen.append(assertion.pointer)
    pointers = tuple(seen)

    if post_index >= len(package.steps):
        return PointerCheck(
            loaded=True,
            pointers_resolved=False,
            missing_pointers=pointers,
            step_index=post_index,
            pointers=pointers,
        )

    step = package.steps[post_index]
    if step.family != "instrument" or step.verb != "call" or not isinstance(step.value, Mapping):
        return PointerCheck(
            loaded=True,
            pointers_resolved=False,
            missing_pointers=pointers,
            step_index=post_index,
            pointers=pointers,
        )

    # Real TakeTurn ToolResult step values nest the structured payload under
    # "structured"; flat mappings (e.g. unit-test doubles) are resolved directly.
    structured = step.value.get("structured")
    target_value: Mapping[str, Any] = structured if isinstance(structured, Mapping) else step.value

    missing: list[str] = []
    for pointer in pointers:
        try:
            resolve_pointer(target_value, pointer)
        except (KeyError, ValueError, TypeError):
            missing.append(pointer)

    return PointerCheck(
        loaded=True,
        pointers_resolved=(len(missing) == 0),
        missing_pointers=tuple(missing),
        step_index=post_index,
        pointers=pointers,
    )


def _teardown_scenario_sessions(
    turn: Any,
    sessions: Sequence[str],
    games: Sequence[Any],
) -> None:
    """Detach instruments, close sessions, and reap games without shutting down ``turn``.

    ``run_script`` owns ``turn.shutdown()`` across a multi-scenario run; calling
    ``bounded_teardown`` between scenarios would shut down the shared facade and
    cause subsequent scenarios to fail with TT-111.
    """
    for sid in sessions:
        try:
            turn.instrument.detach(sid)
        except Exception:  # noqa: BLE001 — best-effort per-scenario cleanup
            pass
        try:
            turn.sessions.close(sid)
        except Exception:  # noqa: BLE001 — best-effort per-scenario cleanup
            pass
    for game in games:
        try:
            game.reap()
        except Exception:  # noqa: BLE001 — best-effort per-scenario cleanup
            pass


def _emit_scenario_lines(
    *,
    scenario_name: str,
    run_id: str | None,
    package_path: str | None,
    status: str,
    stream: TextIO,
) -> None:
    """Write the scenario marker line followed by standard harness run lines."""
    stream.write(f"SCENARIO={scenario_name}\n")
    print_run_lines(
        run_id=run_id,
        package_path=package_path,
        status=status,
        stream=stream,
    )


def record_scenario(
    turn: Any,
    config: Any,
    scenario: RegressionScenario,
    *,
    seed: int | None = None,
    launch: Any = launch_game,
    attach: Any = attach_game,
    bind: Any = bind_instrument,
    teardown: Any = bounded_teardown,
    stdout: TextIO | None = None,
    on_step: Callable[[str], Any] | None = None,
    on_result: Callable[[Any], None] | None = None,
) -> ScenarioOutcome:
    """Record one regression scenario end to end in MCP mode without frames.

    Args:
        turn: Public ``TakeTurn`` facade instance.
        config: Harness configuration providing ``storage_root`` and ``platform``.
        scenario: Regression scenario to execute.
        seed: Optional seed override; defaults to ``scenario.game_seed``.
        launch: Injectable game launcher (defaults to ``launch_game``).
        attach: Injectable window attacher (defaults to ``attach_game``).
        bind: Injectable instrument binder (defaults to ``bind_instrument``).
        teardown: Injectable teardown helper (defaults to ``bounded_teardown``).
        stdout: Optional output stream for scenario and run lines.
        on_step: Optional step-label observer callback.
        on_result: Optional callback receiving the ``SequenceResult`` after execute.

    Returns:
        :class:`ScenarioOutcome` capturing pass/fail status, run_id, package_path,
        and pointer-check results.
    """
    stream = sys.stdout if stdout is None else stdout
    chosen_seed = scenario.game_seed if seed is None else seed
    sessions: list[str] = []
    games: list[Any] = []

    try:
        with launch(config, LaunchMode.MCP, seed=chosen_seed) as proc:
            games.append(proc)
            session_id = attach(turn, proc)
            sessions.append(session_id)
            bind(turn, session_id, instrument_id=SCENARIO_INSTRUMENT_ID, game=proc)

            turn.window.focus(session_id)

            builder = turn.interact(
                session_id,
                evidence=_always_evidence_policy(),
                recording=_no_frame_recording_policy(),
            )
            build_interaction(builder, scenario, on_step=on_step)
            interaction = builder.run()
            result = turn.execute(interaction)
            if on_result is not None:
                on_result(result)

            candidate_path = Path(config.storage_root) / "runs" / result.run_id
            candidate_str = str(candidate_path) if candidate_path.is_dir() else None

            if result.status != "completed" or result.failing_operation_id is not None:
                _emit_scenario_lines(
                    scenario_name=scenario.name,
                    run_id=result.run_id,
                    package_path=candidate_str,
                    status="failed",
                    stream=stream,
                )
                return ScenarioOutcome(
                    name=scenario.name,
                    passed=False,
                    run_id=result.run_id,
                    package_path=None,
                    pointer_check=None,
                    detail=f"interaction failed: failing_operation_id={result.failing_operation_id}",
                )

            try:
                package = turn.runs.load(result.run_id)
            except Exception as exc:  # noqa: BLE001 — isolation point for TT-144/TT-145 reload failures
                code = getattr(exc, "code", None) or type(exc).__name__
                pointer_check = PointerCheck(
                    loaded=False,
                    pointers_resolved=False,
                    missing_pointers=(),
                    step_index=-1,
                    pointers=(),
                )
                _emit_scenario_lines(
                    scenario_name=scenario.name,
                    run_id=result.run_id,
                    package_path=candidate_str,
                    status="failed",
                    stream=stream,
                )
                return ScenarioOutcome(
                    name=scenario.name,
                    passed=False,
                    run_id=result.run_id,
                    package_path=None,
                    pointer_check=pointer_check,
                    detail=f"reload failed: {code}: {exc}",
                )

            pointer_check = check_pointer_resolution(package, scenario)
            if not pointer_check.pointers_resolved:
                _emit_scenario_lines(
                    scenario_name=scenario.name,
                    run_id=result.run_id,
                    package_path=candidate_str,
                    status="failed",
                    stream=stream,
                )
                return ScenarioOutcome(
                    name=scenario.name,
                    passed=False,
                    run_id=result.run_id,
                    package_path=None,
                    pointer_check=pointer_check,
                    detail="missing pointers: " + ", ".join(pointer_check.missing_pointers),
                )

            if candidate_str is None:
                _emit_scenario_lines(
                    scenario_name=scenario.name,
                    run_id=result.run_id,
                    package_path=None,
                    status="failed",
                    stream=stream,
                )
                return ScenarioOutcome(
                    name=scenario.name,
                    passed=False,
                    run_id=result.run_id,
                    package_path=None,
                    pointer_check=pointer_check,
                    detail="package_path unresolved",
                )

            _emit_scenario_lines(
                scenario_name=scenario.name,
                run_id=result.run_id,
                package_path=candidate_str,
                status="passed",
                stream=stream,
            )
            return ScenarioOutcome(
                name=scenario.name,
                passed=True,
                run_id=result.run_id,
                package_path=candidate_str,
                pointer_check=pointer_check,
                detail="ok",
            )
    finally:
        teardown(turn, sessions, games)


def write_index_atomic(path: Path | str, payload: Mapping[str, Any]) -> Path:
    """Write ``payload`` as UTF-8 JSON atomically via temp file + fsync + replace.

    Args:
        path: Destination path for the index JSON file.
        payload: JSON-serializable mapping to persist.

    Returns:
        Resolved :class:`Path` of the written file.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    tmp = target.parent / f".{target.name}.tmp-{os.getpid()}-{next(_TMP_COUNTER)}"
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise
    return target


def record_all(
    ctx: Any,
    config: Any,
    scenarios: Sequence[RegressionScenario],
    *,
    seed: int | None = None,
    stdout: TextIO | None = None,
    launch: Any = launch_game,
    attach: Any = attach_game,
    bind: Any = bind_instrument,
    teardown: Any = bounded_teardown,
    utc_now: Callable[[], str] = _utc_now,
    index_path: Path | str | None = None,
    library_version: Callable[[], str] = taketurn.get_library_version,
) -> tuple[tuple[ScenarioOutcome, ...], int]:
    """Record every selected scenario and write the source index on full success.

    Args:
        ctx: Active ``ScriptContext`` providing ``turn``, ``record_step``, and ``set_run``.
        config: Harness configuration.
        scenarios: Ordered scenarios to record.
        seed: Optional seed override applied to every scenario.
        stdout: Optional output stream for scenario and run lines.
        launch: Injectable game launcher.
        attach: Injectable window attacher.
        bind: Injectable instrument binder.
        teardown: Injectable teardown helper.
        utc_now: Injectable UTC ISO-8601 timestamp provider.
        index_path: Optional override for the output index JSON path.
        library_version: Injectable provider for ``taketurn_version``.

    Returns:
        Tuple of ``(outcomes, exit_code)`` where ``exit_code`` is ``0`` on full
        success and ``1`` if any scenario failed (in which case no index is written).
    """
    scenario_teardown = (
        _teardown_scenario_sessions
        if teardown is bounded_teardown and len(scenarios) > 1
        else teardown
    )
    outcomes: list[ScenarioOutcome] = []
    for scenario in scenarios:
        outcome = record_scenario(
            ctx.turn,
            config,
            scenario,
            seed=seed,
            launch=launch,
            attach=attach,
            bind=bind,
            teardown=scenario_teardown,
            stdout=stdout,
            on_step=ctx.record_step,
            on_result=ctx.set_run,
        )
        outcomes.append(outcome)
        if not outcome.passed:
            return (tuple(outcomes), EXIT_FAILED)

    version_str = str(library_version())
    scenarios_payload: dict[str, Any] = {}
    for outcome in outcomes:
        if outcome.pointer_check is None:
            raise RuntimeError(f"Passed outcome {outcome.name!r} is missing pointer_check")
        scenarios_payload[outcome.name] = {
            "run_id": outcome.run_id,
            "package_path": outcome.package_path,
            "game_seed": scenario_for(outcome.name).game_seed if seed is None else seed,
            "taketurn_version": version_str,
            "pointer_check": {
                "loaded": outcome.pointer_check.loaded,
                "pointers_resolved": outcome.pointer_check.pointers_resolved,
                "missing_pointers": list(outcome.pointer_check.missing_pointers),
                "step_index": outcome.pointer_check.step_index,
                "pointers": list(outcome.pointer_check.pointers),
            },
        }

    payload: dict[str, Any] = {
        "schema": SOURCE_INDEX_SCHEMA,
        "platform": config.platform,
        "recorded_utc": utc_now(),
        "scenarios": scenarios_payload,
    }
    target = (
        Path(index_path)
        if index_path is not None
        else Path(config.storage_root).parent / INDEX_RELATIVE_PATH
    )
    write_index_atomic(target, payload)
    return (tuple(outcomes), EXIT_OK)


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``record_regression_sources``."""
    parser = argparse.ArgumentParser(
        description="Record frame-free regression source runs for 2048 scenarios.",
    )
    parser.add_argument(
        "--platform",
        choices=("windows", "linux"),
        default=None,
        help="Target host platform (defaults to auto-detected host).",
    )
    parser.add_argument(
        "--scenario",
        choices=(*SCENARIO_NAMES, "all"),
        default="all",
        help="Scenario to record, or 'all' for all three scenarios.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Optional game seed override applied to all selected scenarios.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=False,
        help="Enable debug logging in the harness script scaffold.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    """CLI entry point for recording frame-free regression source runs."""
    args = build_parser().parse_args(argv)
    config = load_config(platform=args.platform)
    ensure_game_env(config)
    scenarios = select_scenarios(args.scenario)

    with run_script("record_regression_sources", "p5s2", config, debug=args.debug) as ctx:
        outcomes, code = record_all(ctx, config, scenarios, seed=args.seed)
        if code != EXIT_OK:
            failed = [o for o in outcomes if not o.passed]
            names = ", ".join(o.name for o in failed)
            ctx.fail(f"regression source recording failed: {names}")


if __name__ == "__main__":
    main()
