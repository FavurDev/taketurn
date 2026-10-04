"""Failure diagnosis models and evidence recorder (Phase 8 Sprint 2 Task 1).

Provides:
    FailureSummary: frozen, slotted immutable failure record.
    FailureEvidenceRecorder: attach/record/detach lifecycle with
        refuse-before-write atomic persistence and secret redaction.

Raises:
    OutputPathRefusedError: If the destination exists or parent is missing.
    RegressionGenerationError: If the atomic write fails.
    RuntimeConflictError: If attaching a different session while attached.
"""

# CHANGELOG:
# - Phase 8 Sprint 2 Task 1: Created FailureSummary and FailureEvidenceRecorder with refuse-before-write atomic persistence.

from __future__ import annotations

import datetime
import json
import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from taketurn._logging import _redact_value
from taketurn.artifacts import StorageManager
from taketurn.errors import (
    OutputPathRefusedError,
    RegressionGenerationError,
    RuntimeConflictError,
)

__all__ = ["FailureEvidenceRecorder", "FailureSummary"]


@dataclass(frozen=True, slots=True)
class FailureSummary:
    """Immutable regression failure diagnosis record.

    Attributes:
        session_id: Explicit TakeTurn session identifier for the failure.
        message: Human-readable failure explanation.
        context: Redacted runtime state and diagnostic metadata.
        schema: Schema version identifier (tt-regression-failure/1).
        source_run_id: Provenance run ID the regression was generated from.
        run_id: Execution run ID of the failing run.
        failed_step: 1-based index of the failing step, if applicable.
        expectation: Description of the violated expectation.
        observed: Redacted actual value observed at failure.
        artifact_dir: Absolute directory path of run package artifacts.
        observations: Relative file paths of captured observation PNGs.
    """

    session_id: str
    message: str
    context: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    schema: str = "tt-regression-failure/1"
    source_run_id: str = ""
    run_id: str = ""
    failed_step: int | None = None
    expectation: str = ""
    observed: Any = None
    artifact_dir: str = ""
    observations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Normalize context and observations to immutable forms."""
        ctx: Mapping[str, Any] | None = self.context
        if ctx is None:
            object.__setattr__(self, "context", MappingProxyType({}))
        if not isinstance(self.observations, tuple):
            object.__setattr__(self, "observations", tuple(self.observations))

    def to_dict(self) -> dict[str, Any]:
        """Return a dict mapping each field name to its value.

        Returns:
            Dictionary with observations as a list and context as a dict.
        """
        return {
            "session_id": self.session_id,
            "message": self.message,
            "context": dict(self.context) if self.context is not None else {},
            "schema": self.schema,
            "source_run_id": self.source_run_id,
            "run_id": self.run_id,
            "failed_step": self.failed_step,
            "expectation": self.expectation,
            "observed": self.observed,
            "artifact_dir": self.artifact_dir,
            "observations": list(self.observations),
        }


class FailureEvidenceRecorder:
    """Lifecycle-aware recorder with redacted atomic persistence."""

    def __init__(self, storage: StorageManager | None = None) -> None:
        """Bind optional storage without I/O.

        Args:
            storage: Optional storage manager for relative path resolution.
        """
        self._storage: StorageManager | None = storage
        self._active_session_id: str | None = None
        self._source_run_id: str = ""
        self._run_id: str = ""
        self._evidence_entries: list[dict[str, Any]] = []
        self._is_attached: bool = False

    def attach(self, session_id: str, source_run_id: str = "", run_id: str = "") -> None:
        """Bind the recorder to an active session.

        Args:
            session_id: Non-empty session identifier.
            source_run_id: Provenance run identifier.
            run_id: Execution run identifier.

        Raises:
            ValueError: If session_id is empty or whitespace.
            RuntimeConflictError: If a different session is already attached.
        """
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id must be a non-empty string")
        if self._is_attached:
            if self._active_session_id == session_id:
                return
            raise RuntimeConflictError(message="Recorder already attached to another session")
        self._active_session_id = session_id
        self._source_run_id = source_run_id
        self._run_id = run_id
        self._evidence_entries = []
        self._is_attached = True

    def record(self, entry: Mapping[str, Any], step_index: int | None = None) -> None:
        """Append a redacted evidence entry.

        Args:
            entry: Diagnostic entry mapping to sanitize and store.
            step_index: Optional step index for the entry.

        Raises:
            RuntimeError: If the recorder is not attached.
        """
        if not self._is_attached:
            raise RuntimeError(
                "Cannot record evidence when recorder is not attached to an active session"
            )
        sanitized = _redact_value(dict(entry))
        record: dict[str, Any] = {
            "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "step_index": step_index,
            "data": sanitized,
        }
        self._evidence_entries.append(record)

    def detach(self) -> None:
        """Release the current session attachment, keeping evidence."""
        self._is_attached = False
        self._active_session_id = None
        self._source_run_id = ""
        self._run_id = ""

    def write_evidence(self, destination_path: Path | str, summary: FailureSummary) -> Path:
        """Persist summary plus evidence atomically with refuse-before-write.

        Args:
            destination_path: Target artifact file path.
            summary: Failure summary to persist.

        Returns:
            Resolved destination path.

        Raises:
            OutputPathRefusedError: If target exists or parent is missing.
            RegressionGenerationError: If the write fails.
        """
        resolved_path = Path(destination_path)
        if not resolved_path.is_absolute() and self._storage is not None:
            resolved_path = self._storage.resolve(resolved_path)
        if resolved_path.exists():
            raise OutputPathRefusedError(
                reason="target_exists",
                path=resolved_path,
                hint="refusing to overwrite existing failure evidence artifact",
            )
        if not resolved_path.parent.exists():
            raise OutputPathRefusedError(
                reason="missing_parent",
                path=resolved_path,
                hint="destination parent directory does not exist",
            )
        summary_dict: dict[str, Any] = summary.to_dict()
        summary_dict["evidence_entries"] = list(self._evidence_entries)
        sanitized_payload = _redact_value(summary_dict)
        json_text = json.dumps(sanitized_payload, indent=2, sort_keys=True)
        json_bytes = json_text.encode("utf-8")
        temp_path = resolved_path.parent / (
            resolved_path.name + ".tmp-" + str(os.getpid()) + "-" + uuid.uuid4().hex
        )
        try:
            with open(temp_path, "wb") as handle:
                handle.write(json_bytes)
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except OSError:  # noqa: S110  # fsync best-effort on all platforms
                    pass
            os.replace(temp_path, resolved_path)
            if os.name == "posix":
                try:
                    os.chmod(resolved_path, 0o600)
                except OSError:
                    pass
        except OSError as exc:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:  # noqa: BLE001, S110  # best-effort temp cleanup
                    pass
            raise RegressionGenerationError(
                message="Failed to write failure evidence artifact: " + str(exc),
                reason="os_error: " + str(exc),
                hint="check output path write permissions and filesystem availability",
            ) from exc
        finally:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:  # noqa: BLE001, S110  # best-effort temp cleanup
                    pass
        return resolved_path
