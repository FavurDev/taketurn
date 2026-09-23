"""Leave-it-green transient cleanup test (TEST 9)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent


def test_clean_working_tree_and_transient_cleanup() -> None:
    # Arrange
    tmp_dir = ROOT / ".tmp_b3verify"
    # Act
    exists = tmp_dir.exists()
    # Assert
    assert not exists, ".tmp_b3verify transient directory must not exist"
