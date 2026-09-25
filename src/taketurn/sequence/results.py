"""Sequence execution results: StepResult, SequenceResult, CleanupIssue, RunRecord.

Leaf-ish module: stdlib, taketurn.errors, taketurn.models and taketurn.timing only.
No load/from_dict path; persistence belongs to Phase 7 (C-9).
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 6: Created frozen result records for executor runs
#   (StepResult, SequenceResult with result_for, CleanupIssue, RunRecord).

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from taketurn.models import SessionId
from taketurn.sequence.model import Interaction, JsonValue

StepStatus = Literal["ok", "failed", "not_executed"]
RunStatus = Literal["completed", "failed"]
CleanupStage = Literal["release_hold", "frames", "video", "evidence", "final_observation"]


@dataclass(frozen=True, slots=True)
class StepResult:
    """One operation's execution outcome inside a run."""

    operation_id: str
    index: int
    family: str
    verb: str
    status: StepStatus
    started_ms: int | None = None
    ended_ms: int | None = None
    value: JsonValue | None = None
    artifact_ref: str | None = None
    error_code: str | None = None
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate identifier and index fields at construction time."""
        if not isinstance(self.operation_id, str) or not self.operation_id:
            raise ValueError("operation_id must be a non-empty string")
        if isinstance(self.index, bool) or not isinstance(self.index, int) or self.index < 0:
            raise ValueError("index must be a non-negative integer")
        if self.status not in ("ok", "failed", "not_executed"):
            raise ValueError("status must be one of 'ok', 'failed', 'not_executed'")
        if self.status == "not_executed" and self.started_ms is not None:
            raise ValueError("started_ms must be None when status is 'not_executed'")


@dataclass(frozen=True, slots=True)
class CleanupIssue:
    """A non-fatal problem observed during run cleanup."""

    stage: CleanupStage
    code: str
    message: str
    operation_id: str | None = None

    def __post_init__(self) -> None:
        """Validate stage and text fields at construction time."""
        allowed: tuple[str, ...] = (
            "release_hold",
            "frames",
            "video",
            "evidence",
            "final_observation",
        )
        if self.stage not in allowed:
            raise ValueError(f"stage must be one of {allowed}, got {self.stage!r}")
        if not isinstance(self.code, str) or not self.code:
            raise ValueError("code must be a non-empty string")
        if not isinstance(self.message, str):
            raise ValueError("message must be a string")


@dataclass(frozen=True, slots=True)
class SequenceResult:
    """Immutable outcome of one executed interaction."""

    interaction_id: str
    run_id: str
    session_id: SessionId
    status: RunStatus
    steps: tuple[StepResult, ...] = ()
    failing_operation_id: str | None = None
    failing_index: int | None = None
    cleanup_issues: tuple[CleanupIssue, ...] = ()
    evidence_dir: str | None = None

    def result_for(self, operation_id: str) -> StepResult:
        """Return the StepResult for an operation id.

        Args:
            operation_id: Operation identifier captured in the interaction.

        Returns:
            The matching StepResult.

        Raises:
            KeyError: If the operation id is unknown for this run.
        """
        for step in self.steps:
            if step.operation_id == operation_id:
                return step
        raise KeyError(operation_id)


@dataclass(frozen=True, slots=True)
class RunRecord:
    """Internal immutable input for the (later) evidence writer."""

    interaction: Interaction
    result: SequenceResult
    started_utc: datetime = field(default_factory=datetime.now)
    primary_code: str | None = None
    primary_class: str | None = None
    primary_message: str | None = None
