"""Unit tests for lifecycle_spec constants (UT-9.1.x)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 1: Created lifecycle spec unit tests.
import ast
import os
from pathlib import Path

from taketurn.regression import lifecycle_spec as spec


def test_all_seven_rows_present() -> None:
    langs = [str(r["language"]) for r in spec.LIFECYCLE_ROWS]
    assert langs == ["csharp", "cpp", "python", "typescript", "java", "go", "rust"]
    for row in spec.LIFECYCLE_ROWS:
        assert tuple(row["launch"])  # type: ignore[index]
        assert str(row["fixture_dir"])
        assert str(row["toolchain"])


def test_invalid_params_code_alignment() -> None:
    assert spec.EXPECTED_ERROR_CODE_INVALID_PARAMS == -32602
    for row in spec.LIFECYCLE_ROWS:
        lang = str(row["language"])
        expected = spec.ERROR_CODE_OVERRIDES.get(lang, spec.EXPECTED_ERROR_CODE_INVALID_PARAMS)
        assert row["expected_error_code"] == expected == -32602


def test_default_profile_stable_when_unset() -> None:
    assert spec.DEFAULT_PROFILE == "baseline"
    assert spec.TAKETURN_FIXTURE_PROFILE == "TAKETURN_FIXTURE_PROFILE"
    assert os.environ.get(spec.TAKETURN_FIXTURE_PROFILE, spec.DEFAULT_PROFILE) == "baseline"


def test_stdlib_only() -> None:
    tree = ast.parse(Path(spec.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        assert not isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ), "constants only"
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise AssertionError("no imports allowed in constants module")
