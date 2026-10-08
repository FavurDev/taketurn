"""Red-phase TDD suite for FailureSummary and FailureEvidenceRecorder (Phase 8 Sprint 2 Task 1, TEST 1..8).

Regression scope: TT-144.

Citations: Phase 8 Sprint 2 Task 1 (FailureSummary and FailureEvidenceRecorder schema contract, TT-144); protects against regression of invalid failure artifact schemas and unhandled record failures.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from taketurn.errors import (
    OutputPathRefusedError,
    RegressionGenerationError,
    RuntimeConflictError,
)
from taketurn.regression.failures import FailureEvidenceRecorder, FailureSummary


def test_failure_summary_explicit_session_id_and_message_construction() -> None:
    # Arrange
    session_id = "ses_0123456789abcdef0123456789abcdef"
    message = "Expectation violated at step 2"
    context: dict[str, Any] = {"op": "click", "target": "button_submit"}
    # Act
    summary = FailureSummary(session_id=session_id, message=message, context=context)
    # Assert
    assert summary.session_id == "ses_0123456789abcdef0123456789abcdef"
    assert summary.message == "Expectation violated at step 2"
    assert summary.context["op"] == "click"
    assert summary.schema == "tt-regression-failure/1"
    assert summary.failed_step is None
    assert summary.observations == ()


def test_recorder_redacts_secret_shaped_context_in_written_artifacts(tmp_path: Path) -> None:
    # Arrange
    recorder = FailureEvidenceRecorder()
    secret_token = "tok_live_abcdef1234567890"
    bearer_header = "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    raw_context: dict[str, Any] = {
        "auth_header": bearer_header,
        "api_key": secret_token,
        "username": "valid_user",
    }
    summary = FailureSummary(
        session_id="ses_test_redaction", message="Auth failure", context=raw_context
    )
    artifact_file = tmp_path / "failure_redacted.json"
    # Act
    recorder.attach(session_id="ses_test_redaction")
    recorder.record(entry=raw_context, step_index=1)
    recorder.write_evidence(destination_path=artifact_file, summary=summary)
    # Assert
    assert artifact_file.exists()
    saved_data: dict[str, Any] = json.loads(artifact_file.read_text(encoding="utf-8"))
    assert saved_data["context"]["api_key"] == "[REDACTED]"
    assert saved_data["context"]["auth_header"] == "[REDACTED]"
    assert saved_data["context"]["username"] == "valid_user"
    raw_text = artifact_file.read_text(encoding="utf-8")
    assert "tok_live_" not in raw_text
    assert "eyJhbG" not in raw_text


def test_write_evidence_refuses_when_target_already_exists(tmp_path: Path) -> None:
    # Arrange
    recorder = FailureEvidenceRecorder()
    collision_file = tmp_path / "existing_failure.json"
    collision_file.write_text("PRE-EXISTING CONTENT", encoding="utf-8")
    summary = FailureSummary(session_id="ses_collision", message="New failure", context={})
    # Act + Assert
    with pytest.raises(OutputPathRefusedError) as exc_info:
        recorder.write_evidence(destination_path=collision_file, summary=summary)
    assert exc_info.value.code == "TT-154"
    assert isinstance(exc_info.value, RegressionGenerationError)
    assert "target_exists" in exc_info.value.reason or "target_exists" in exc_info.value.message
    assert collision_file.read_text(encoding="utf-8") == "PRE-EXISTING CONTENT"
    assert len([f for f in tmp_path.iterdir() if ".tmp-" in f.name]) == 0


def test_recorder_lifecycle_attach_record_detach_transitions() -> None:
    # Arrange
    recorder = FailureEvidenceRecorder()
    # Act + Assert
    with pytest.raises(RuntimeError):
        recorder.record({"step": 1})
    recorder.attach("ses_lifecycle_1", source_run_id="run_src", run_id="run_exec")
    recorder.record({"event": "click"}, step_index=0)
    recorder.detach()
    assert recorder._is_attached is False
    with pytest.raises(RuntimeError):
        recorder.record({"event": "after_detach"})
    recorder.attach("ses_lifecycle_2")


def test_write_evidence_atomic_replacement_and_cleanup_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    recorder = FailureEvidenceRecorder()
    target_path = tmp_path / "atomic_failure.json"
    summary = FailureSummary(session_id="ses_atomic", message="Atomic failure", context={})

    def _failing_replace(src: object, dst: object) -> None:
        raise OSError("Disk full")

    monkeypatch.setattr(os, "replace", _failing_replace)
    # Act + Assert
    with pytest.raises(RegressionGenerationError):
        recorder.write_evidence(destination_path=target_path, summary=summary)
    assert not target_path.exists()
    assert len([f for f in tmp_path.iterdir() if ".tmp-" in f.name]) == 0


def test_record_without_attach_raises_runtime_error() -> None:
    # Arrange
    recorder = FailureEvidenceRecorder()
    # Act + Assert
    with pytest.raises(RuntimeError) as exc_info:
        recorder.record({"diagnostic": "early_event"})
    assert "not attached" in str(exc_info.value)


def test_attach_while_already_attached_raises_runtime_conflict_error() -> None:
    # Arrange
    recorder = FailureEvidenceRecorder()
    recorder.attach("ses_active_1")
    # Act + Assert
    with pytest.raises(RuntimeConflictError) as exc_info:
        recorder.attach("ses_active_2")
    assert exc_info.value.code == "TT-110"


def test_failure_summary_to_dict_serialization_fidelity() -> None:
    # Arrange
    summary = FailureSummary(
        session_id="ses_to_dict",
        message="Failure message",
        context={"key": "val"},
        failed_step=3,
        expectation="status==succeeded",
        observations=("obs1.png", "obs2.png"),
    )
    # Act
    dict_repr = summary.to_dict()
    # Assert
    assert dict_repr["schema"] == "tt-regression-failure/1"
    assert dict_repr["session_id"] == "ses_to_dict"
    assert dict_repr["failed_step"] == 3
    assert isinstance(dict_repr["observations"], list)
    assert dict_repr["observations"] == ["obs1.png", "obs2.png"]
