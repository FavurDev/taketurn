"""Gauntlet 8c1aaf8e TEST-A1: gui marker on workflow_5 execution tests (red phase)."""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]

_EXECUTION_TESTS = (
    "test_workflow_5_window_execution",
    "test_workflow_5_output_contract",
    "test_workflow_5_exit_code_zero_and_clean_stderr",
    "test_workflow_5_bounded_window_lifecycle_regression",
)

_STATIC_TESTS = (
    "test_workflow_5_no_adapter_imports",
    "test_workflow_5_no_direct_session_registry",
)


def _gui_marked(tree: ast.Module, name: str) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            for dec in node.decorator_list:
                src = ast.unparse(dec)
                if "gui" in src:
                    return True
            return False
    raise AssertionError(f"test {name} not found in tests/test_examples.py")


def test_workflow_5_execution_tests_carry_gui_marker() -> None:
    # Arrange
    path = _REPO_ROOT / "tests" / "test_examples.py"
    # Act
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    # Assert
    for name in _EXECUTION_TESTS:
        assert _gui_marked(tree, name) is True, f"{name} must carry @pytest.mark.gui (AC-1)"


def test_workflow_5_static_contract_tests_remain_unmarked() -> None:
    # Arrange
    path = _REPO_ROOT / "tests" / "test_examples.py"
    # Act
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    # Assert
    for name in _STATIC_TESTS:
        assert _gui_marked(tree, name) is False, f"{name} must stay unmarked"
