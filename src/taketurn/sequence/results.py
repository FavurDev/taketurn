"""Sequence execution results: StepResult, SequenceResult, CleanupIssue, RunRecord.

Leaf-ish module: stdlib, taketurn.errors, taketurn.models and taketurn.timing only.
No load/from_dict path; persistence belongs to Phase 7 (C-9).
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 6: Created frozen result records for executor runs
#   (StepResult, SequenceResult with result_for, CleanupIssue, RunRecord).
# - Phase 7 Sprint 3: Added source_run_id field to SequenceResult for replay
#   linkage (commit 6311696).

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from taketurn.models import SessionId
from taketurn.sequence.model import Interaction, JsonValue

VideoStatus = Literal["recorded", "unavailable", "not_requested"]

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


class VideoOutcome:
    """Immutable outcome metadata for interaction video recording.

    Slotted immutable value object: state lives in private slots exposed
    through read-only properties, so even ``object.__setattr__`` raises
    ``AttributeError`` instead of silently mutating the record.
    """

    __slots__ = ("_backend", "_path", "_reason", "_status")

    _status: VideoStatus
    _backend: str | None
    _reason: str
    _path: str | None

    def __init__(
        self,
        status: VideoStatus,
        backend: str | None = None,
        reason: str = "",
        path: str | None = None,
    ) -> None:
        """Validate status/path/reason combinations and freeze the record."""
        from pathlib import Path

        if status not in ("recorded", "unavailable", "not_requested"):
            raise ValueError("status must be one of 'recorded', 'unavailable', 'not_requested'")
        if status == "recorded":
            if path is None or not str(path).strip():
                raise ValueError("path must be a non-empty string when status is 'recorded'")
            candidate = Path(str(path))
            if not candidate.exists():
                raise ValueError(f"recorded video file does not exist at {path!r}")
            if candidate.stat().st_size == 0:
                raise ValueError("recorded video file must be non-empty (greater than 0 bytes)")
        if status == "unavailable":
            if not str(reason).strip():
                raise ValueError("reason must be a non-empty string when status is 'unavailable'")
            if path is not None:
                raise ValueError("path must be None when status is 'unavailable'")
        if status == "not_requested":
            if path is not None:
                raise ValueError("path must be None when status is 'not_requested'")
        object.__setattr__(self, "_status", status)
        object.__setattr__(self, "_backend", backend)
        object.__setattr__(self, "_reason", reason)
        object.__setattr__(self, "_path", path)

    @property
    def status(self) -> VideoStatus:
        """Return the video status literal."""
        return self._status

    @property
    def backend(self) -> str | None:
        """Return the backend label, if any."""
        return self._backend

    @property
    def reason(self) -> str:
        """Return the human-readable reason string."""
        return self._reason

    @property
    def path(self) -> str | None:
        """Return the artifact path, if any."""
        return self._path

    def __eq__(self, other: object) -> bool:
        """Compare by value across all four fields."""
        if not isinstance(other, VideoOutcome):
            return False
        return (
            self._status == other._status
            and self._backend == other._backend
            and self._reason == other._reason
            and self._path == other._path
        )

    def __hash__(self) -> int:
        """Hash by value across all four fields."""
        return hash((self._status, self._backend, self._reason, self._path))

    def __repr__(self) -> str:
        """Return an unambiguous constructor-style representation."""
        return (
            "VideoOutcome(status="
            + repr(self._status)
            + ", backend="
            + repr(self._backend)
            + ", reason="
            + repr(self._reason)
            + ", path="
            + repr(self._path)
            + ")"
        )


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
    source_run_id: str | None = None
    video: VideoOutcome = field(
        default_factory=lambda: VideoOutcome(
            status="not_requested", backend=None, reason="", path=None
        )
    )
    frames_captured: int = 0

    def __post_init__(self) -> None:
        """Validate additive video/frames fields at construction time."""
        if not isinstance(self.video, VideoOutcome):
            raise ValueError("video must be a VideoOutcome instance")
        if isinstance(self.frames_captured, bool) or not isinstance(self.frames_captured, int):
            raise ValueError("frames_captured must be a non-negative integer")
        if self.frames_captured < 0:
            raise ValueError("frames_captured must be a non-negative integer")
        if self.source_run_id is not None and not isinstance(self.source_run_id, str):
            raise ValueError("source_run_id must be a string or None")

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
