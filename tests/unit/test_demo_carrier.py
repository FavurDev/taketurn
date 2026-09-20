"""Demo carrier tests for Sprint 2 Task 7 (TEST 1-4).

Green-phase suite verifying demos/session_lifecycle_demo.py headlessly.
"""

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
    assert res.report_1.already_closed is False
    assert len(res.report_1.warnings) == 1
    assert res.report_1.warnings[0].handle == "demo_lock_res"
    assert res.report_2.already_closed is True
    assert res.target_alive is True
    assert res.target_release_count == 1
    assert (evidence_dir / "session_lifecycle_transcript.txt").is_file() is True
    assert (evidence_dir / "session_storage_tree.txt").is_file() is True


def test_demo_transcript_omits_tokens_and_absolute_paths(tmp_path: Path) -> None:
    # Arrange
    storage_root = tmp_path / "storage"
    evidence_dir = tmp_path / "evidence"
    # Act
    run_demo(storage_root=storage_root, output_dir=evidence_dir)
    transcript = (evidence_dir / "session_lifecycle_transcript.txt").read_text(
        encoding="utf-8"
    )
    # Assert
    assert "ses_" in transcript
    assert "secret" not in transcript.lower()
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
    assert "layout.json" in tree_text


def test_demo_main_cli_returns_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.chdir(tmp_path)
    # Act
    exit_code = main()
    # Assert
    assert exit_code == 0
