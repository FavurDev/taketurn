"""Red-phase regression suite for TD-515 gate split and TD-517 import fix."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest


def test_gate_module_decomposition_structure() -> None:
    # Arrange
    # Act
    import tests.gate as gate
    import tests.gate.argv_guard as argv_guard
    import tests.gate.ast_scan as ast_scan
    import tests.gate.summary_reconcile as summary_reconcile

    # Assert
    for name in (
        "FORBIDDEN_EXACT_FLAGS",
        "FORBIDDEN_PREFIXES",
        "check_argv_for_deselection_flags",
        "verify_no_deselection_in_process",
    ):
        assert hasattr(argv_guard, name), name
    for name in (
        "_SCAN_RANGE_LOW",
        "_SCAN_RANGE_HIGH",
        "collect_test_nodeids_in_process",
        "query_live_collected_tests",
        "_scan_source_for_violations",
    ):
        assert hasattr(ast_scan, name), name
    for name in ("_GATE_ENV_VAR", "parse_pytest_summary", "_reconcile_full_suite"):
        assert hasattr(summary_reconcile, name), name
    assert argv_guard.__package__ == "tests.gate"
    assert callable(gate.check_argv_for_deselection_flags)


def test_argv_deselection_guard_matrix() -> None:
    # Arrange
    from tests.gate.argv_guard import check_argv_for_deselection_flags

    flags = ["-k", "-m", "--deselect", "--ignore", "--ignore-glob", "-c"]
    prefixed = [
        "-k=test_foo",
        "-m=unit",
        "--deselect=tests/foo.py",
        "--ignore=tests/integration/",
        "--ignore-glob=*_slow.py",
        "-c=custom.ini",
    ]
    # Act / Assert
    for f in flags + prefixed:
        assert len(check_argv_for_deselection_flags(["pytest", f])) >= 1, f


def test_planted_addopts_override_detected() -> None:
    # Arrange
    from tests.gate.argv_guard import check_argv_for_deselection_flags

    planted = ["pytest", "tests/", "-o", "addopts=-k test_seam --deselect=tests/bar.py"]
    # Act
    violations = check_argv_for_deselection_flags(planted)
    # Assert
    assert len(violations) >= 1
    assert any("Found forbidden addopts override in -o" in v for v in violations)


def test_planted_deselection_refusal() -> None:
    # Arrange
    from tests.gate.argv_guard import verify_no_deselection_in_process

    planted = ["pytest", "-k", "test_should_be_skipped"]
    # Act
    with pytest.raises(AssertionError) as exc_info:
        verify_no_deselection_in_process(args=planted)
    # Assert
    assert "Pytest run carries deselection flags" in str(exc_info.value)
    assert "-k" in str(exc_info.value)


def test_clean_argv_passes() -> None:
    # Arrange
    from tests.gate.argv_guard import (
        check_argv_for_deselection_flags,
        verify_no_deselection_in_process,
    )

    clean = ["pytest", "tests/", "-v", "--tb=short", "--durations=10"]
    # Act
    violations = check_argv_for_deselection_flags(clean)
    result = verify_no_deselection_in_process(clean)
    # Assert
    assert violations == []
    assert result is None


def _call_name(node: ast.Call) -> str:
    """Resolve the dotted call name of an AST call node."""
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id + "." + func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _is_pytest_arg(node: ast.AST) -> bool:
    """Return True when an AST node carries a pytest argument value."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return "pytest" in node.value
    if isinstance(node, ast.List | ast.Tuple):
        return any(
            isinstance(e, ast.Constant) and isinstance(e.value, str) and "pytest" in e.value
            for e in node.elts
        )
    return False


def _audit_snippet(source: str) -> list[str]:
    """Audit a source snippet for forbidden nested-pytest call patterns."""
    tree = ast.parse(source)
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        if name in (
            "subprocess.run",
            "subprocess.Popen",
            "subprocess.call",
            "subprocess.check_call",
            "subprocess.check_output",
            "os.system",
            "os.popen",
        ):
            if any(_is_pytest_arg(a) for a in node.args):
                violations.append("Forbidden child pytest subprocess: " + name)
        elif name == "pytest.main":
            violations.append("Forbidden pytest.main re-entry")
    return violations


def test_ast_scan_flags_planted_subprocess() -> None:
    # Arrange
    snippets = [
        'import subprocess\nsubprocess.run(["pytest", "tests/"])\n',
        'import subprocess\nsubprocess.Popen("pytest", shell=True)\n',
        'import pytest\npytest.main(["tests/"])\n',
    ]
    # Act
    results = [_audit_snippet(s) for s in snippets]
    # Assert
    for violations in results:
        assert len(violations) >= 1


def test_ast_scan_flags_count_constants() -> None:
    # Arrange
    from tests.gate.ast_scan import _scan_source_for_violations

    # Act
    low = _scan_source_for_violations("x = 700\n")
    mid = _scan_source_for_violations("x = 1500\n")
    high = _scan_source_for_violations("x = 2000\n")
    clean = _scan_source_for_violations("x = 42\n")
    # Assert
    assert any("Forbidden hardcoded test count constant found" in v for v in low)
    assert any("Forbidden hardcoded test count constant found" in v for v in mid)
    assert any("Forbidden hardcoded test count constant found" in v for v in high)
    assert clean == []


def test_ast_scan_flags_skip_xfail() -> None:
    # Arrange
    from tests.gate.ast_scan import _scan_source_for_violations

    snippets = [
        '@pytest.mark.skip(reason="test")\ndef test_a(): pass\n',
        "@pytest.mark.xfail\ndef test_b(): pass\n",
        '@pytest.mark.skipif(True, reason="x")\ndef test_c(): pass\n',
    ]
    # Act
    results = [_scan_source_for_violations(s) for s in snippets]
    # Assert
    for violations in results:
        assert any("Forbidden skip/xfail decorator found in gate file" in v for v in violations)


def test_summary_parsing_metrics() -> None:
    # Arrange
    from tests.gate.summary_reconcile import parse_pytest_summary

    output = "===== 120 passed, 3 skipped, 4 deselected, 2 failed, 1 error in 12.34s =====\n"
    # Act
    counts = parse_pytest_summary(output)
    # Assert
    assert counts == {"passed": 120, "failed": 2, "skipped": 3, "deselected": 4, "errors": 1}


def test_reconciliation_raises_on_bad_summaries() -> None:
    # Arrange
    from tests.gate.summary_reconcile import _reconcile_full_suite

    # Act / Assert
    with pytest.raises(AssertionError) as e1:
        _reconcile_full_suite(
            {"passed": 100, "failed": 0, "skipped": 0, "deselected": 5, "errors": 0}
        )
    assert "Found deselected tests: 5" in str(e1.value)
    with pytest.raises(AssertionError) as e2:
        _reconcile_full_suite(
            {"passed": 100, "failed": 2, "skipped": 0, "deselected": 0, "errors": 0}
        )
    assert "Found failed tests: 2" in str(e2.value)
    with pytest.raises(AssertionError) as e3:
        _reconcile_full_suite(
            {"passed": 100, "failed": 0, "skipped": 0, "deselected": 0, "errors": 1}
        )
    assert "Found collection/execution errors: 1" in str(e3.value)


def test_static_nodeid_collection() -> None:
    # Arrange
    from tests.gate.ast_scan import collect_test_nodeids_in_process

    # Act
    nodeids = collect_test_nodeids_in_process("tests/")
    # Assert
    assert isinstance(nodeids, list)
    assert len(nodeids) > 1000
    assert all("::test_" in n for n in nodeids)
    assert (
        "tests/test_full_suite_gate.py::test_full_suite_gate_in_process_reconciliation_live"
        in nodeids
    )


def test_no_dynamic_pytest_import_in_gate() -> None:
    # Arrange
    source = Path("tests/test_full_suite_gate.py").read_text(encoding="utf-8")
    # Act
    tree = ast.parse(source)
    dynamic = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "__import__"
        and any(isinstance(a, ast.Constant) and a.value == "pytest" for a in n.args)
    ]
    has_top_level = any(
        isinstance(n, ast.Import) and any(a.name == "pytest" for a in n.names) for n in tree.body
    )
    # Assert
    assert dynamic == []
    assert '__import__("pytest")' not in source
    assert has_top_level
