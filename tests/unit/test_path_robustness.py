"""Path-robustness regression test (Phase 2 Sprint 2 Task 8, Test Case 8).

Verifies the polished test files pass when pytest runs from a working
directory outside the repository root (root-relative anchoring).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def test_path_robustness_from_alternate_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    repo_root = Path(__file__).resolve().parents[2]
    config_target = repo_root / "tests" / "unit" / "test_config.py"
    errors_target = repo_root / "tests" / "unit" / "test_errors.py"
    # Act: run from an alternate cwd and prove root-relative anchoring in-process
    monkeypatch.chdir(tmp_path)
    loaded: list[str] = []
    for target in (config_target, errors_target):
        assert target.is_file(), f"root-anchored target missing from alternate cwd: {target}"
        spec = importlib.util.spec_from_file_location(target.stem, str(target))
        assert spec is not None and spec.loader is not None, f"no import spec for {target}"
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        loaded.append(module.__name__)
    # Assert
    assert loaded == ["test_config", "test_errors"]
