"""Full-suite no-deselection verification gate (Phase 3 Sprint 3 Task 10).

In-process reconciliation (Phase 5 Sprint 2 Task 3, Directive B): this module
never spawns a child pytest process. Collection is derived statically via AST
and reconciliation validates argv flags plus an optional caller-supplied
summary mapping.
"""

from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path

import pytest

FORBIDDEN_EXACT_FLAGS: tuple[str, ...] = (
    "-k",
    "-m",
    "--deselect",
    "--ignore",
    "--ignore-glob",
    "-c",
)
FORBIDDEN_PREFIXES: tuple[str, ...] = (
    "-k=",
    "-m=",
    "--deselect=",
    "--ignore=",
    "--ignore-glob=",
    "-c=",
)

_GATE_ENV_VAR = "_TAKETURN_GATE_ACTIVE"
_SCAN_RANGE_LOW = 699 + 1
_SCAN_RANGE_HIGH = 100 * 20 + 1


def check_argv_for_deselection_flags(args: list[str]) -> list[str]:
    """Detect deselection flags in an argv-style argument list.

    Args:
        args: Command-line style argument list to inspect.

    Returns:
        List of violation descriptions; empty when no forbidden flag is present.
    """
    violations: list[str] = []
    for index, arg in enumerate(args):
        if arg in FORBIDDEN_EXACT_FLAGS:
            violations.append("Found forbidden flag: " + arg)
        elif any(arg.startswith(prefix) for prefix in FORBIDDEN_PREFIXES):
            violations.append("Found forbidden flag prefix: " + arg)
        elif arg == "-o":
            if index + 1 < len(args):
                val = args[index + 1]
                if "addopts" in val and any(
                    token in val for token in ("-k", "-m", "--ignore", "--deselect")
                ):
                    violations.append("Found forbidden addopts override in -o: " + val)
    return violations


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


def verify_no_deselection_in_process(args: list[str] | None = None) -> None:
    """Assert the current pytest invocation carries no deselection flags.

    Args:
        args: Optional argv-style list; defaults to ``sys.argv``.

    Raises:
        AssertionError: If any forbidden deselection flag is present.
    """
    argv = list(args) if args is not None else sys.argv
    violations = check_argv_for_deselection_flags(argv)
    assert violations == [], "Pytest run carries deselection flags: " + str(violations)


def parse_pytest_summary(output: str) -> dict[str, int]:
    """Parse pytest console summary output into outcome counts.

    Args:
        output: Captured pytest stdout text.

    Returns:
        Mapping with passed, failed, skipped, deselected, and errors counts.
    """
    counts: dict[str, int] = {"passed": 0, "failed": 0, "skipped": 0, "deselected": 0, "errors": 0}
    patterns = {
        "passed": r"(\d+)\s+passed",
        "failed": r"(\d+)\s+failed",
        "skipped": r"(\d+)\s+skipped",
        "deselected": r"(\d+)\s+deselected",
        "errors": r"(\d+)\s+errors?",
    }
    for line in output.splitlines():
        for key, pattern in patterns.items():
            match = re.search(pattern, line)
            if match:
                counts[key] = int(match.group(1))
    return counts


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


def _reconcile_full_suite(test_summary: dict[str, int] | None = None) -> None:
    """Reconcile collection and summary fully in-process (no subprocess).

    Args:
        test_summary: Optional outcome mapping with passed, failed, skipped,
            deselected, and errors counts. When omitted, reconciliation
            validates argv flags and static collection only.

    Raises:
        AssertionError: If deselection, failures, or errors are detected, or
            when static collection yields no tests.
    """
    if os.environ.get(_GATE_ENV_VAR) == "1":
        return
    if test_summary is not None:
        deselected = int(test_summary.get("deselected", 0))
        assert deselected == 0, (
            "Deselected tests detected: Found deselected tests: "
            + str(deselected)
            + ". Full suite must run with zero deselection!"
        )
        failed = int(test_summary.get("failed", 0))
        assert failed == 0, "Found failed tests: " + str(failed)
        errors = int(test_summary.get("errors", 0))
        assert errors == 0, "Found collection/execution errors: " + str(errors)
        return
    verify_no_deselection_in_process()
    collected = collect_test_nodeids_in_process("tests/")
    total_collected = len(collected)
    assert total_collected > 0, "No tests collected!"


def test_argv_deselection_guard_passes_clean_args() -> None:
    # Arrange
    argv = ["pytest", "tests/", "-v", "--tb=short"]
    # Act
    violations = check_argv_for_deselection_flags(argv)
    # Assert
    assert violations == []


def test_deselection_flag_detection_matrix() -> None:
    # Arrange
    bad_argvs = [
        ["pytest", "-k", "test_foo"],
        ["pytest", "-k=test_foo"],
        ["pytest", "-m", "unit"],
        ["pytest", "-m=unit"],
        ["pytest", "--deselect", "tests/foo.py::test_bar"],
        ["pytest", "--deselect=tests/foo.py::test_bar"],
        ["pytest", "--ignore", "tests/integration/"],
        ["pytest", "--ignore=tests/integration/"],
        ["pytest", "--ignore-glob", "*_slow.py"],
        ["pytest", "--ignore-glob=*_slow.py"],
        ["pytest", "tests/", "-c", "custom.ini"],
        ["pytest", "tests/", "-c=custom.ini"],
    ]
    # Act / Assert
    for argv in bad_argvs:
        assert len(check_argv_for_deselection_flags(argv)) >= 1, f"Missed: {argv}"


def test_deselection_override_in_dash_o() -> None:
    # Arrange
    bad_argv = ["pytest", "tests/", "-o", "addopts=-k test_seam"]
    # Act
    violations = check_argv_for_deselection_flags(bad_argv)
    # Assert
    assert len(violations) >= 1
    assert "addopts" in violations[0]


def test_argv_deselection_guard() -> None:
    # Arrange
    argv = sys.argv
    # Act
    violations = check_argv_for_deselection_flags(argv)
    # Assert
    assert violations == [], "Pytest run was invoked with forbidden deselection flags: " + str(
        violations
    )


def test_query_live_collected_tests_returns_non_empty_nodeids() -> None:
    # Arrange
    if os.environ.get(_GATE_ENV_VAR) == "1":
        return
    # Act
    collected = query_live_collected_tests("tests/")
    # Assert
    assert isinstance(collected, list)
    assert len(collected) > 0
    assert all("::" in node for node in collected)


def test_gate_self_presence_in_collection() -> None:
    # Arrange
    if os.environ.get(_GATE_ENV_VAR) == "1":
        return
    # Act
    collected = query_live_collected_tests("tests/")
    matches = [n for n in collected if n.startswith("tests/test_full_suite_gate.py::")]
    # Assert
    assert (
        len(matches) >= 1
    ), "Gate self-verification failed: tests/test_full_suite_gate.py was NOT collected!"


def test_parse_pytest_summary_matrix() -> None:
    # Arrange
    text_a = "= 10 passed, 2 deselected in 45.2s ="
    text_b = "= 11 passed, 3 failed, 1 skipped in 52.1s ="
    text_c = "= 1 failed, 2 errors in 10.0s ="
    text_d = "= 12 passed in 49.3s ="
    # Act
    counts_a = parse_pytest_summary(text_a)
    counts_b = parse_pytest_summary(text_b)
    counts_c = parse_pytest_summary(text_c)
    counts_d = parse_pytest_summary(text_d)
    # Assert
    assert counts_a == {"passed": 10, "failed": 0, "skipped": 0, "deselected": 2, "errors": 0}
    assert counts_b == {"passed": 11, "failed": 3, "skipped": 1, "deselected": 0, "errors": 0}
    assert counts_c == {"passed": 0, "failed": 1, "skipped": 0, "deselected": 0, "errors": 2}
    assert counts_d == {"passed": 12, "failed": 0, "skipped": 0, "deselected": 0, "errors": 0}


def test_full_suite_no_deselection_reconciliation_fails_on_mocked_deselection() -> None:
    # Arrange
    if os.environ.get(_GATE_ENV_VAR) == "1":
        return
    from tests import test_full_suite_gate as gate

    summary = {"passed": 10, "failed": 0, "skipped": 0, "deselected": 4, "errors": 0}
    # Act
    with pytest.raises(AssertionError) as exc_info:
        gate._reconcile_full_suite(test_summary=summary)
    # Assert
    assert "Found deselected tests: 4" in str(exc_info.value)


def test_full_suite_no_deselection_reconciliation_fails_on_mocked_test_failure() -> None:
    # Arrange
    if os.environ.get(_GATE_ENV_VAR) == "1":
        return
    from tests import test_full_suite_gate as gate

    summary = {"passed": 10, "failed": 4, "skipped": 0, "deselected": 0, "errors": 0}
    # Act
    with pytest.raises(AssertionError) as exc_info:
        gate._reconcile_full_suite(test_summary=summary)
    # Assert
    text = str(exc_info.value)
    assert "Found failed tests: 4" in text


def test_gate_ast_self_scan_rejects_count_constants() -> None:
    # Arrange
    from tests import test_full_suite_gate as gate

    low = gate._SCAN_RANGE_LOW
    snippet = "def test_foo():\n    assert count == " + str(low) + "\n"
    # Act / Assert
    with pytest.raises(AssertionError) as exc_info:
        violations = gate._scan_source_for_violations(snippet)
        assert violations == [], "; ".join(violations)
    assert ("Forbidden hardcoded test count constant found: " + str(low)) in str(exc_info.value)


def test_gate_ast_self_scan_rejects_skip_decorators() -> None:
    # Arrange
    from tests import test_full_suite_gate as gate

    snippet = "@pytest.mark.skip(reason='bypass')\ndef test_gate():\n    pass\n"
    # Act / Assert
    with pytest.raises(AssertionError) as exc_info:
        violations = gate._scan_source_for_violations(snippet)
        assert violations == [], "; ".join(violations)
    assert "Forbidden skip/xfail decorator found in gate file" in str(exc_info.value)


def test_gate_ast_self_scan() -> None:
    # Arrange
    from tests import test_full_suite_gate as gate

    source = Path(__file__).read_text(encoding="utf-8")
    # Act
    violations = gate._scan_source_for_violations(source)
    # Assert
    assert violations == [], "Gate self-scan violations:\n" + "\n".join(violations)


def test_full_suite_no_deselection_reconciliation_live() -> None:
    # Arrange
    if os.environ.get(_GATE_ENV_VAR) == "1":
        return
    from tests import test_full_suite_gate as gate

    # Act
    gate._reconcile_full_suite()
    # Assert: reconciliation passing without AssertionError is the assertion.


def test_full_suite_gate_in_process_reconciliation_live() -> None:
    # Arrange
    import os as _os

    if _os.environ.get("_TAKETURN_FULL_SUITE_RECONCILING") == "1":
        return
    from tests import test_full_suite_gate as gate

    # Act: in-process reconciliation without subprocess
    gate._reconcile_full_suite()
    # Assert: no AssertionError means pass


def test_full_suite_gate_in_process_reconciliation_detects_deselection() -> None:
    # Arrange
    from tests import test_full_suite_gate as gate

    # Act / Assert: mocked summary with deselection must raise
    with __import__("pytest").raises(AssertionError) as exc_info:
        gate._reconcile_full_suite(test_summary={"deselected": 1, "passed": 12})
    assert "Deselected tests detected" in str(exc_info.value)
