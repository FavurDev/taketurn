"""Red-phase TDD suite for policy-scan rule e (Phase 10 Sprint 3 Task 2).

TEST-RULE-E-01..04 per the approved pseudocode TDD Test Structure. Exercises
the AST checker check_eager_mcp_import imported from
tests.unit.test_phase10_policy_scan against synthetic source trees. These
tests MUST FAIL (ImportError) until rule e is implemented in the suite.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tests.unit.test_phase10_policy_scan import (
    SNIPPET_EAGER_MCP_IMPORT,
    SNIPPET_LAZY_MCP_IMPORT,
    SNIPPET_OTHER_MODULE_EAGER_MCP,
    check_eager_mcp_import,
    run_structural_policy_scan,
)


def _parse(source: str) -> tuple[ast.AST, list[str]]:
    tree = ast.parse(source)
    return tree, source.splitlines()


def test_rule_e_01_flags_eager_module_level_mcp_import() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_EAGER_MCP_IMPORT)
    # Act
    violations = check_eager_mcp_import(tree, "src/taketurn/instrument/providers/mcp.py", lines)
    # Assert
    assert len(violations) == 1
    assert violations[0].rule == "eager-mcp-import"
    assert violations[0].line == 1


def test_rule_e_02_passes_function_local_lazy_mcp_import() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_LAZY_MCP_IMPORT)
    # Act
    violations = check_eager_mcp_import(tree, "src/taketurn/instrument/providers/mcp.py", lines)
    # Assert
    assert violations == []


def test_rule_e_03_flags_eager_mcp_import_in_non_provider_module() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_OTHER_MODULE_EAGER_MCP)
    # Act
    violations = check_eager_mcp_import(tree, "src/taketurn/sequence/executor.py", lines)
    # Assert
    assert len(violations) == 1
    assert violations[0].rule == "eager-mcp-import"


def test_rule_e_04_full_tree_structural_scan_passes_with_zero_violations() -> None:
    # Arrange
    root = Path(__file__).resolve().parents[2]
    src_dir = root / "src" / "taketurn"
    assert src_dir.exists()
    # Act
    violations = run_structural_policy_scan(repo_root=root)
    # Assert
    assert violations == []
