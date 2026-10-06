"""FT-9.4.1 real-engine functional test for the Phase 9 transcript tool.

Invokes tools.capture_phase9_transcript.main in-process with the default
real runners (real lifecycle engine over LIFECYCLE_ROWS plus the real
workflow_9 reference integration). Never spawns pytest as a subprocess.
"""

# CHANGELOG: Phase 9 Sprint 4 - FT-9.4.1 real-engine functional test for the transcript tool (commits 52b5662/0fabad6).

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.contract]


def _load_transcript_tool() -> Any:
    return importlib.import_module("tools.capture_phase9_transcript")


def test_ft_941_real_engine_execution_and_transcript_integrity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    tool = _load_transcript_tool()
    destination_path = tmp_path / "lifecycle-transcript.json"
    assert not destination_path.exists()
    # Act
    exit_code = tool.main(["--output", str(destination_path)])
    # Assert
    assert exit_code == 0
    assert destination_path.exists()
    transcript_data = json.loads(destination_path.read_text(encoding="utf-8"))
    assert transcript_data["schema"] == "taketurn.phase9.transcript/1"
    assert transcript_data["generated_by"] == "tools/capture_phase9_transcript.py"
    assert transcript_data["workflow_9"]["exit_code"] == 0
    assert transcript_data["workflow_9"]["run_id"] is not None
    assert len(str(transcript_data["workflow_9"]["run_id"]).strip()) > 0
    assert len(transcript_data["rows"]) == 7
    observed_languages = [row["language"] for row in transcript_data["rows"]]
    assert observed_languages == ["csharp", "cpp", "python", "typescript", "java", "go", "rust"]
    python_row = next(row for row in transcript_data["rows"] if row["language"] == "python")
    assert python_row["status"] == "PASS"
    assert len(python_row["steps"]) == 7
    for step in python_row["steps"]:
        assert step["ok"] is True
    allowed = {"PASS", "ENVIRONMENT_LIMITED", "FAIL"}
    for row in transcript_data["rows"]:
        assert row["status"] in allowed
        if row["status"] == "ENVIRONMENT_LIMITED":
            assert len(str(row.get("reason", "")).strip()) > 0
            assert row["steps"] == []
        if row["status"] == "PASS":
            assert len(row["steps"]) == 7
        if row["status"] == "FAIL":
            assert len(str(row.get("reason", "")).strip()) > 0
    stdout = capsys.readouterr().out
    assert "python: PASS" in stdout
    assert "workflow_9: exit_code=0, run_id=" in stdout
    assert f"run_id={transcript_data['workflow_9']['run_id']}" in stdout
    for row in transcript_data["rows"]:
        assert f"{row['language']}: {row['status']}" in stdout
