"""Gauntlet 8c1aaf8e TEST-A1: gui marker discipline on workflow 5 execution tests."""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_EXECUTION_TESTS = frozenset(
    {
        "test_workflow_5_window_execution",
        "test_workflow_5_window_execution_live_real_desktop",
        "test_workflow_5_output_contract",
        "test_workflow_5_exit_code_zero_and_clean_stderr",
        "test_workflow_5_bounded_window_lifecycle_regression",
    }
)
_STATIC_TESTS = frozenset(
    {
        "test_workflow_5_no_adapter_imports",
        "test_workflow_5_no_direct_session_registry",
    }
)


def _gui_marked(node: ast.FunctionDef) -> bool:
    # Arrange data available via AST
    for dec in node.decorator_list:
        text = ast.unparse(dec)
        if "gui" in text:
            return True
    return False


def test_workflow_5_execution_tests_carry_gui_marker() -> None:
    # Arrange
    tree = ast.parse((_REPO_ROOT / "tests" / "test_examples.py").read_text(encoding="utf-8"))
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    # Act
    missing = [
        name for name in sorted(_EXECUTION_TESTS & set(funcs)) if not _gui_marked(funcs[name])
    ]
    present = sorted(_EXECUTION_TESTS & set(funcs))
    # Assert
    assert present, "expected workflow_5 execution tests to exist"
    assert missing == [], f"execution tests missing @pytest.mark.gui: {missing}"


def test_workflow_5_static_contract_tests_remain_unmarked() -> None:
    # Arrange
    tree = ast.parse((_REPO_ROOT / "tests" / "test_examples.py").read_text(encoding="utf-8"))
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    # Act
    wrongly_marked = [
        name for name in sorted(_STATIC_TESTS & set(funcs)) if _gui_marked(funcs[name])
    ]
    # Assert
    assert (
        wrongly_marked == []
    ), f"static contract tests must not carry gui marker: {wrongly_marked}"
