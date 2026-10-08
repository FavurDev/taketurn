"""Unit suite for the failure_evidence context manager.

Covers the failure path (artifact write plus original-exception re-raise),
the pass path (no artifact, clean detach), explicit session_id attachment,
failure-summary content, detach guarantees across exit paths, write-refusal
semantics, and secret redaction in persisted artifacts.

Regression scope: TT-143.

Citations: Phase 8 Sprint 2 Task 1 (failure_evidence context manager and artifact retention, TT-143); protects against regression of suppressed test exceptions, unredacted secrets in failure artifacts, and detached session leaks.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest


class CustomFailureError(Exception):
    """Distinct failure type proving the original exception propagates."""


class OriginalError(Exception):
    """Original error used for the write-failure masking test."""


def test_failure_evidence_writes_artifact_and_reraises_original_exception(tmp_path: Path) -> None:
    """Failure path writes evidence artifact and re-raises original."""
    # Arrange
    from taketurn.regression import failure_evidence  # type: ignore[attr-defined]

    session_id = "ses_failure_test_01"
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifact_dir / "failure_artifact.json"
    # Act
    with pytest.raises(CustomFailureError) as exc_info:
        with failure_evidence(session_id=session_id, destination_path=artifact_path) as rec:
            rec.record({"step": 1, "action": "click"})
            raise CustomFailureError("Simulated failure in regression run")
    # Assert
    assert str(exc_info.value) == "Simulated failure in regression run"
    assert artifact_path.exists()
    payload: dict[str, Any] = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["session_id"] == "ses_failure_test_01"
    assert payload["message"] == "Simulated failure in regression run"
    assert any("click" in json.dumps(e) for e in payload["evidence_entries"])
    assert rec._is_attached is False  # noqa: SLF001


def test_failure_evidence_pass_path_writes_no_artifact_and_detaches(tmp_path: Path) -> None:
    """Pass path writes no artifact and detaches cleanly."""
    # Arrange
    from taketurn.regression import failure_evidence  # type: ignore[attr-defined]

    session_id = "ses_pass_test_02"
    artifact_dir = tmp_path / "pass_artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifact_dir / "must_not_exist.json"
    # Act
    with failure_evidence(session_id=session_id, destination_path=artifact_path) as rec:
        rec.record({"step": 1, "action": "verify", "status": "ok"})
    # Assert
    assert artifact_path.exists() is False
    assert rec._is_attached is False  # noqa: SLF001


def test_failure_evidence_explicit_session_id_attachment_on_entry() -> None:
    """Entry attaches recorder with explicit session_id and provenance."""
    # Arrange
    from taketurn.regression import failure_evidence  # type: ignore[attr-defined]

    session_id = "ses_explicit_attach_03"
    source_run_id = "run_source_provenance_99"
    run_id = "run_exec_42"
    # Act
    with failure_evidence(session_id=session_id, source_run_id=source_run_id, run_id=run_id) as rec:
        # Assert
        assert rec._is_attached is True  # noqa: SLF001
        assert rec._active_session_id == session_id  # noqa: SLF001
        assert rec._source_run_id == source_run_id  # noqa: SLF001
        assert rec._run_id == run_id  # noqa: SLF001


def test_failure_evidence_captures_failure_summary_content(tmp_path: Path) -> None:
    """Persisted artifact carries session_id, message, and context."""
    # Arrange
    from taketurn.regression import failure_evidence  # type: ignore[attr-defined]

    session_id = "ses_summary_04"
    dest = tmp_path / "summary.json"
    # Act
    with pytest.raises(RuntimeError):
        with failure_evidence(session_id=session_id, run_id="run_7", destination_path=dest):
            raise RuntimeError("summary boom")
    # Assert
    payload: dict[str, Any] = json.loads(dest.read_text(encoding="utf-8"))
    assert payload["session_id"] == session_id
    assert payload["message"] == "summary boom"
    assert "context" in payload


def test_failure_evidence_guarantees_detach_on_exit_paths() -> None:
    """Detach is guaranteed on return, exception, and normal exit."""
    # Arrange
    from taketurn.regression import failure_evidence  # type: ignore[attr-defined]

    box: list[Any] = []

    def _run_with_early_return() -> int:
        with failure_evidence(session_id="ses_return_04") as rec:
            box.append(rec)
            return 42

    def _run_with_exception() -> None:
        with failure_evidence(session_id="ses_exc_04") as rec:
            box.append(rec)
            raise RuntimeError("error")

    # Act & Assert
    assert _run_with_early_return() == 42
    assert box[0]._is_attached is False  # noqa: SLF001
    with pytest.raises(RuntimeError):
        _run_with_exception()
    assert box[1]._is_attached is False  # noqa: SLF001


def test_failure_evidence_rejects_empty_session_id() -> None:
    """Empty or whitespace session_id raises ValueError on entry."""
    # Arrange
    from taketurn.regression import failure_evidence  # type: ignore[attr-defined]

    invalid_sessions = ["", "   ", "	\n"]
    # Act & Assert
    for s in invalid_sessions:
        with pytest.raises(ValueError) as exc_info:
            with failure_evidence(session_id=s):
                pytest.fail("block body must not execute")
        assert "session_id must be a non-empty string" in str(exc_info.value)


def test_failure_evidence_refusal_does_not_mask_original_exception(tmp_path: Path) -> None:
    """Destination collision/missing-parent refusal preserves original error."""
    # Arrange
    from taketurn.regression import failure_evidence  # type: ignore[attr-defined]

    missing_parent = tmp_path / "no_such_dir" / "fail.json"
    with pytest.raises(OriginalError) as exc_info:
        # Act
        with failure_evidence(session_id="ses_unwritable_dest", destination_path=missing_parent):
            raise OriginalError("Original failure reason")
    # Assert
    assert str(exc_info.value) == "Original failure reason"


def test_failure_evidence_redacts_secrets_in_artifact(tmp_path: Path) -> None:
    """Secret-shaped values are redacted in the persisted artifact."""
    # Arrange
    from taketurn.regression import failure_evidence  # type: ignore[attr-defined]

    dest = tmp_path / "redacted_failure.json"
    # Act
    with pytest.raises(ValueError):
        with failure_evidence(session_id="ses_secret_redact", destination_path=dest) as rec:
            rec.record(entry={"token": "tok_secret_9999"})
            raise ValueError("Auth failure with password SuperSecretPassword123")
    # Assert
    assert dest.exists()
    content = dest.read_text(encoding="utf-8")
    assert "tok_secret_9999" not in content
    assert "SuperSecretPassword123" not in content
    assert "[REDACTED]" in content
