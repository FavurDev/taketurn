"""Integration test for code-review record registry round-trip (TD-GP9-6)."""

from __future__ import annotations

from pathlib import Path

from taketurn.artifacts import StorageManager


def test_code_review_record_round_trip(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(storage_root=tmp_path)
    code_review_payload = {
        "review_id": "cr_test_001",
        "timestamp": "2026-10-09T00:00:00+00:00",
        "verdict": "approve",
        "findings": [{"id": "TD-GP9-5", "severity": "medium", "note": "ünïcodé ✓"}],
        "metrics": {"files": 3, "nested": {"a": [1, 2, 3]}},
    }
    rel_path = "runs/run_test_rev/code-review.json"
    # Act
    storage.write_json(rel_path, code_review_payload)
    round_tripped = storage.read_json(rel_path)
    # Assert
    assert round_tripped == code_review_payload
