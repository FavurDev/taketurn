"""Demo carrier tests for Sprint 3 Task 7 (TEST 1-6, red phase).

Headless suite verifying the extended two-session timed demo carrier.
Expected to FAIL red until demos/session_lifecycle_demo.py is extended.
"""

# CHANGELOG:
# - Sprint 3 fix cycle: ruff format applied (reflow only, no logic changes).

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest

from demos.session_lifecycle_demo import main, run_demo


def test_demo_carrier_runs_headlessly_and_emits_valid_result(tmp_path: Path) -> None:
    # Arrange
    storage_root = tmp_path / "storage"
    evidence_dir = tmp_path / "evidence"
    # Act
    res = run_demo(storage_root=storage_root, output_dir=evidence_dir)
    # Assert
    assert res.session_id.startswith("ses_") is True
    assert res.session_id_2.startswith("ses_") is True
    assert res.session_id != res.session_id_2
    assert res.report_1.already_closed is False
    assert len(res.report_1.warnings) == 1
    assert res.report_1.warnings[0].handle == "demo_lock_res"
    assert res.report_2.already_closed is True
    assert res.target_alive is True
    assert res.target_release_count == 2
    assert (evidence_dir / "session_lifecycle_transcript.txt").is_file() is True
    assert (evidence_dir / "session_storage_tree.txt").is_file() is True


def test_demo_transcript_omits_tokens_and_absolute_paths(tmp_path: Path) -> None:
    # Arrange
    storage_root = tmp_path / "storage"
    evidence_dir = tmp_path / "evidence"
    # Act
    res = run_demo(storage_root=storage_root, output_dir=evidence_dir)
    transcript = (evidence_dir / "session_lifecycle_transcript.txt").read_text(
        encoding="utf-8"
    )
    # Assert
    assert res.session_id in transcript
    assert res.session_id_2 in transcript
    assert "secret" not in transcript.lower()
    assert "token" not in transcript.lower()
    assert str(tmp_path) not in transcript


def test_demo_storage_tree_contains_expected_session_json(tmp_path: Path) -> None:
    # Arrange
    storage_root = tmp_path / "storage"
    evidence_dir = tmp_path / "evidence"
    # Act
    res = run_demo(storage_root=storage_root, output_dir=evidence_dir)
    tree_text = (evidence_dir / "session_storage_tree.txt").read_text(encoding="utf-8")
    # Assert
    assert f"sessions/{res.session_id}.json" in tree_text
    assert f"sessions/{res.session_id_2}.json" in tree_text
    assert "layout.json" in tree_text


def test_demo_carrier_deterministic_transcript_structure(tmp_path: Path) -> None:
    # Arrange
    storage_1 = tmp_path / "storage_1"
    evidence_1 = tmp_path / "evidence_1"
    storage_2 = tmp_path / "storage_2"
    evidence_2 = tmp_path / "evidence_2"
    # Act
    res_1 = run_demo(storage_root=storage_1, output_dir=evidence_1)
    res_2 = run_demo(storage_root=storage_2, output_dir=evidence_2)
    # Assert
    assert len(res_1.transcript) == len(res_2.transcript)
    for line_1, line_2 in zip(res_1.transcript, res_2.transcript):
        norm_1 = line_1.replace(res_1.session_id, "SES_A").replace(
            res_1.session_id_2, "SES_B"
        )
        norm_2 = line_2.replace(res_2.session_id, "SES_A").replace(
            res_2.session_id_2, "SES_B"
        )
        assert norm_1 == norm_2


def test_demo_transcript_reflects_timed_execution_and_isolation(
    tmp_path: Path,
) -> None:
    # Arrange
    storage_root = tmp_path / "storage"
    # Act
    res = run_demo(storage_root=storage_root, output_dir=None)
    # Assert
    assert any(
        "[TIMING] Configured OperationTiming(before_ms=5, after_ms=5)" in line
        for line in res.transcript
    )
    assert any(
        "[EXECUTE 1] Status=ok, op=process_task, call_index=1, "
        "before_ms=5, after_ms=5" in line
        for line in res.transcript
    )
    assert any(
        "[EXECUTE 2] Status=ok, op=secondary_task, call_index=1, "
        "before_ms=5, after_ms=5" in line
        for line in res.transcript
    )
    assert any(
        "[LIST_ACTIVE POST-CLOSE 1] Active count=1" in line for line in res.transcript
    )
    assert any(
        "[EXECUTE 2 CONTINUATION] Status=ok, op=continue_task, call_index=2" in line
        for line in res.transcript
    )


def test_demo_main_cli_returns_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.chdir(tmp_path)
    # Act
    exit_code = main()
    # Assert
    assert exit_code == 0
