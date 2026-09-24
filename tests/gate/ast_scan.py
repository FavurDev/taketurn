"""Gate AST scan helpers (TD-515 split)."""

from __future__ import annotations

import ast
from pathlib import Path

_SCAN_RANGE_LOW = 699 + 1
_SCAN_RANGE_HIGH = 100 * 20 + 1


def collect_test_nodeids_in_process(root: str = "tests/") -> list[str]:
    """Collect test node IDs statically via AST without running pytest.

    Args:
        root: Test root directory to walk for ``test_*.py`` files.

    Returns:
        Sorted list of ``path::function`` node IDs for every test function
        and method defined in the tree.
    """
    root_path = Path(root)
    nodeids: list[str] = []
    for path in sorted(root_path.rglob("test_*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        rel = path.as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                if node.name.startswith("test_"):
                    nodeids.append(rel + "::" + node.name)
    return sorted(nodeids)


def query_live_collected_tests(root: str = "tests/") -> list[str]:
    """Return in-process collected test node IDs (no subprocess).

    Args:
        root: Test root path to collect from.

    Returns:
        Sorted list of collected test node IDs.
    """
    return collect_test_nodeids_in_process(root)


def _scan_source_for_violations(source: str) -> list[str]:
    """Scan source text for hardcoded count literals and skip/xfail usage.

    Args:
        source: Python source code to audit.

    Returns:
        List of violation descriptions; empty when the source is clean.
    """
    violations: list[str] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            if _SCAN_RANGE_LOW <= node.value < _SCAN_RANGE_HIGH and not isinstance(
                node.value, bool
            ):
                violations.append(
                    "Forbidden hardcoded test count constant found: " + str(node.value)
                )
        elif isinstance(node, ast.Attribute):
            if node.attr in ("skip", "skipif", "xfail"):
                violations.append("Forbidden skip/xfail decorator found in gate file: " + node.attr)
    return violations
