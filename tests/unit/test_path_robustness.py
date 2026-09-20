"""Path-robustness regression test (Phase 2 Sprint 2 Task 8, Test Case 8).

Verifies the polished test files pass when pytest runs from a working
directory outside the repository root (root-relative anchoring).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_path_robustness_from_alternate_cwd(tmp_path: Path) -> None:
    # Arrange
    repo_root = Path(__file__).resolve().parents[2]
    config_target = str(
        repo_root / "tests" / "unit" / "test_config.py::test_no_ambient_env_reads"
    )
    errors_target = str(
        repo_root
        / "tests"
        / "unit"
        / "test_errors.py::test_errors_module_is_leaf_no_taketurn_imports"
    )
    # Act
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", config_target, errors_target],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=str(tmp_path),
    )
    # Assert
    assert result.returncode == 0, result.stdout + result.stderr
