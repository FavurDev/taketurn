"""Regression package surface (Phase 8 Sprint 1 marker; Sprint 2 Task 2).

Exposes the failure_evidence context manager plus the FailureSummary
and FailureEvidenceRecorder re-exports alongside the Sprint 1
emitter, expectations, and generator surface.
"""

# CHANGELOG:
# - Phase 8 Sprint 1 Task 2: Created regression package marker re-exporting emitter, expectations, and generator.
# - Phase 8 Sprint 2 Task 2: Added failure_evidence context manager with FailureSummary/FailureEvidenceRecorder re-exports.

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from taketurn._logging import REDACTION_MASK
from taketurn.artifacts import StorageManager
from taketurn.regression.emitter import FactoryTarget, InstrumentTarget, TargetSpec, WindowTarget
from taketurn.regression.expectations import (
    Expectation,
    ExpectationSet,
    ObservationExpectation,
    StepStatusExpectation,
    StructuredFieldExpectation,
    resolve_pointer,
)
from taketurn.regression.failures import FailureEvidenceRecorder, FailureSummary
from taketurn.regression.generator import GenerationResult, RegressionGenerator

_logger = logging.getLogger(__name__)

# General secret shape the shared redactor does not cover: a credential
# value following the word "password" in free text (e.g. exception messages).
_PASSWORD_VALUE_PATTERN = re.compile(r"(?i)\bpassword\s*[:=]?\s*\S+")


@contextmanager
def failure_evidence(
    session_id: str,
    *,
    source_run_id: str = "",
    run_id: str = "",
    storage: StorageManager | None = None,
    destination_path: Path | str | None = None,
) -> Iterator[FailureEvidenceRecorder]:
    """Manage a FailureEvidenceRecorder lifecycle for an execution session.

    Args:
        session_id: Explicit TakeTurn session identifier.
        source_run_id: Provenance run identifier.
        run_id: Execution run identifier.
        storage: Optional storage manager for default destination resolution.
        destination_path: Explicit artifact destination; resolved by default when None.

    Yields:
        Attached FailureEvidenceRecorder for the session.

    Raises:
        ValueError: If session_id is empty or whitespace.
        BaseException: Re-raises the original with-body exception unmodified.
    """
    recorder = FailureEvidenceRecorder(storage)
    recorder.attach(session_id=session_id, source_run_id=source_run_id, run_id=run_id)
    try:
        yield recorder
    except BaseException as original_exc:
        diag_context: dict[str, Any] = {
            "session_id": session_id,
            "run_id": run_id,
            "source_run_id": source_run_id,
        }
        raw_message = str(original_exc)
        sanitized_message = _PASSWORD_VALUE_PATTERN.sub("password " + REDACTION_MASK, raw_message)
        failure_summary = FailureSummary(
            session_id=session_id,
            message=sanitized_message,
            context=diag_context,
            source_run_id=source_run_id,
            run_id=run_id,
        )
        if destination_path is not None:
            resolved_dest = Path(destination_path)
        elif storage is not None:
            name = run_id or session_id
            resolved_dest = storage.resolve("regression/failures/" + name + ".json")
        else:
            resolved_dest = Path("failure_evidence_" + session_id + ".json")
        try:
            recorder.write_evidence(resolved_dest, failure_summary)
        except Exception as write_err:  # noqa: BLE001 - write failure must never mask the original
            _logger.warning("writing failure evidence failed: %s", write_err)
        raise
    finally:
        recorder.detach()


__all__ = [
    "Expectation",
    "ExpectationSet",
    "FactoryTarget",
    "FailureEvidenceRecorder",
    "FailureSummary",
    "GenerationResult",
    "InstrumentTarget",
    "ObservationExpectation",
    "RegressionGenerator",
    "StepStatusExpectation",
    "StructuredFieldExpectation",
    "TargetSpec",
    "WindowTarget",
    "failure_evidence",
    "resolve_pointer",
]
