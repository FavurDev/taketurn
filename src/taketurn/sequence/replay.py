"""Replay orchestration, equivalence envelope, and comparison models (Phase 7 Sprint 3 Task 2).

Pure comparison via compare_runs under ADR-705 plus ReplayOrchestrator.replay
which preflight-checks compatibility, reconstructs a faithful Interaction, and
dispatches through SequenceExecutor.run_async with source_run_id linkage.
"""

# CHANGELOG:
# - Phase 7 Sprint 3 Task 2: Created replay module with StepDifference,
#   ReplayComparison, compare_runs, and ReplayOrchestrator.
# - Phase 8 Sprint 1 Task 7: Removed preflight patch seam; replay preflight is now a fixed internal check.

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from taketurn.sequence.compat import CompatibilityChecker, LiveSessionView
from taketurn.sequence.ids import IdAllocator
from taketurn.sequence.model import Interaction
from taketurn.sequence.package import RunPackage
from taketurn.sequence.results import SequenceResult

_PROTOCOL_STAMP = "io.modelcontextprotocol/"

DifferenceField = Literal["count", "family", "verb", "status", "value", "error_code"]


@dataclass(frozen=True, slots=True)
class StepDifference:
    """Single divergence between original and replay runs."""

    index: int
    field: DifferenceField
    expected: str
    actual: str


@dataclass(frozen=True, slots=True)
class ReplayComparison:
    """Equivalence comparison outcome for an original/replay run pair."""

    equivalent: bool
    original_run_id: str
    replay_run_id: str
    differences: tuple[StepDifference, ...]


def _answer_of(value: Any) -> Any:
    """Return a step's value without the stamps of the MCP protocol itself.

    A server on 2026-07-28 puts its own name and version on each answer, and one on
    2025-11-25 does not. That says nothing about what the app answered.
    """
    if not isinstance(value, Mapping) or not isinstance(value.get("_meta"), Mapping):
        return value
    kept = {k: v for k, v in value["_meta"].items() if not str(k).startswith(_PROTOCOL_STAMP)}
    rest = {k: v for k, v in value.items() if k != "_meta"}
    return {**rest, "_meta": kept} if kept else rest


def compare_runs(
    original: RunPackage,
    replay: RunPackage | SequenceResult,
) -> ReplayComparison:
    """Compare an original RunPackage with a replay outcome under ADR-705."""
    replay_source_id = getattr(replay, "source_run_id", None)
    if replay_source_id is None or replay_source_id != original.run_id:
        raise ValueError("replay run does not link to original run_id")
    original_steps = original.steps
    replay_steps = replay.steps
    replay_run_id = replay.run_id
    differences: list[StepDifference] = []
    if len(original_steps) != len(replay_steps):
        differences.append(
            StepDifference(
                index=-1,
                field="count",
                expected=str(len(original_steps)),
                actual=str(len(replay_steps)),
            )
        )
    common_count = min(len(original_steps), len(replay_steps))
    for step_index in range(common_count):
        orig_step = original_steps[step_index]
        rep_step = replay_steps[step_index]
        if orig_step.family != rep_step.family:
            differences.append(
                StepDifference(
                    index=step_index,
                    field="family",
                    expected=str(orig_step.family),
                    actual=str(rep_step.family),
                )
            )
        if orig_step.verb != rep_step.verb:
            differences.append(
                StepDifference(
                    index=step_index,
                    field="verb",
                    expected=str(orig_step.verb),
                    actual=str(rep_step.verb),
                )
            )
        if orig_step.status != rep_step.status:
            differences.append(
                StepDifference(
                    index=step_index,
                    field="status",
                    expected=str(orig_step.status),
                    actual=str(rep_step.status),
                )
            )
        orig_value, rep_value = _answer_of(orig_step.value), _answer_of(rep_step.value)
        if orig_value != rep_value:
            differences.append(
                StepDifference(
                    index=step_index,
                    field="value",
                    expected=repr(orig_value),
                    actual=repr(rep_value),
                )
            )
        orig_err = getattr(orig_step, "error_code", None)
        rep_err = getattr(rep_step, "error_code", None)
        if orig_err != rep_err:
            differences.append(
                StepDifference(
                    index=step_index,
                    field="error_code",
                    expected=repr(orig_err),
                    actual=repr(rep_err),
                )
            )
    equivalent = len(differences) == 0
    return ReplayComparison(
        equivalent=equivalent,
        original_run_id=original.run_id,
        replay_run_id=replay_run_id,
        differences=tuple(differences),
    )


class ReplayOrchestrator:
    """Coordinate preflight checks, Interaction reconstruction, and dispatch."""

    def __init__(
        self,
        executor: Any,
        live_view_factory: Callable[[str], Awaitable[LiveSessionView]] | None = None,
        allocator: IdAllocator | None = None,
    ) -> None:
        """Initialize orchestrator with executor and live session view factory."""
        self._executor = executor
        self._live_view_factory = live_view_factory
        self._allocator = allocator if allocator is not None else IdAllocator()

    async def replay(self, pkg: RunPackage, *, session_id: str) -> SequenceResult:
        """Preflight-check compatibility, reconstruct Interaction, execute replay."""
        from taketurn.models import SessionId

        factory = self._live_view_factory

        async def perform_preflight() -> None:
            if factory is None:
                live_view = LiveSessionView(session_id=session_id)
            else:
                live_view = await factory(session_id)
            CompatibilityChecker.check(pkg, live_view)

        fresh_id = self._allocator.next_interaction_id()
        reconstructed_ops = [op.to_operation() for op in pkg.operations]
        interaction = Interaction(
            interaction_id=fresh_id,
            session_id=SessionId(session_id),
            operations=tuple(reconstructed_ops),
            limits=pkg.limits,
            evidence=pkg.evidence,
            recording=pkg.recording,
        )
        execution_result: SequenceResult = await self._executor.run_async(
            interaction,
            source_run_id=pkg.run_id,
            preflight=perform_preflight,
        )
        if execution_result.source_run_id is None or execution_result.source_run_id != pkg.run_id:
            raise RuntimeError(
                f"Replay execution returned invalid source_run_id {execution_result.source_run_id!r} "
                f"(expected {pkg.run_id!r}); remediation hint: executor must return "
                "SequenceResult with source_run_id matching replayed package run_id"
            )
        return execution_result
