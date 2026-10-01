"""Full-suite no-deselection verification gate (Phase 3 Sprint 3 Task 10).

Re-export facade over tests.gate (TD-515 split). All logic lives in
tests.gate.argv_guard, tests.gate.ast_scan, and tests.gate.summary_reconcile;
this module re-exports every symbol and runs the gate test entry point.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from tests.gate.argv_guard import (
    FORBIDDEN_EXACT_FLAGS,
    FORBIDDEN_PREFIXES,
    check_argv_for_deselection_flags,
    verify_no_deselection_in_process,
)
from tests.gate.ast_scan import (
    _SCAN_RANGE_HIGH,
    _SCAN_RANGE_LOW,
    _scan_source_for_violations,
    collect_test_nodeids_in_process,
    query_live_collected_tests,
)
from tests.gate.sprint2_registry import (
    SPRINT_2_MODULES,
    check_sprint2_modules_present,
    collect_sprint2_nodeids,
    verify_sprint2_modules_present,
)
from tests.gate.sprint3_registry import (
    SPRINT_3_MODULES,
    check_sprint3_modules_present,
    collect_sprint3_nodeids,
    verify_sprint3_modules_present,
)
from tests.gate.summary_reconcile import (
    _GATE_ENV_VAR,
    _reconcile_full_suite,
    parse_pytest_summary,
)

__all__ = [
    "FORBIDDEN_EXACT_FLAGS",
    "FORBIDDEN_PREFIXES",
    "check_argv_for_deselection_flags",
    "verify_no_deselection_in_process",
    "collect_test_nodeids_in_process",
    "query_live_collected_tests",
    "parse_pytest_summary",
    "_scan_source_for_violations",
    "_reconcile_full_suite",
    "_GATE_ENV_VAR",
    "_SCAN_RANGE_LOW",
    "_SCAN_RANGE_HIGH",
    "SPRINT_2_MODULES",
    "check_sprint2_modules_present",
    "collect_sprint2_nodeids",
    "verify_sprint2_modules_present",
    "SPRINT_3_MODULES",
    "check_sprint3_modules_present",
    "collect_sprint3_nodeids",
    "verify_sprint3_modules_present",
]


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
    with pytest.raises(AssertionError) as exc_info:
        gate._reconcile_full_suite(test_summary={"deselected": 1, "passed": 12})
    assert "Deselected tests detected" in str(exc_info.value)


def test_sprint2_modules_present_in_collection() -> None:
    # Arrange
    if os.environ.get(_GATE_ENV_VAR) == "1":
        return
    from tests import test_full_suite_gate as gate

    # Act
    collected = gate.query_live_collected_tests("tests/")
    grouped = gate.collect_sprint2_nodeids(collected)
    # Assert
    for module in gate.SPRINT_2_MODULES:
        assert len(grouped[module]) > 0, "Sprint 2 module not collected: " + module


def test_sprint2_registry_missing_detection(tmp_path: Path) -> None:
    # Arrange
    from tests import test_full_suite_gate as gate

    root = tmp_path
    # Act
    missing = gate.check_sprint2_modules_present(str(root))
    # Assert
    assert sorted(missing) == sorted(gate.SPRINT_2_MODULES)
    with pytest.raises(AssertionError) as exc_info:
        gate.verify_sprint2_modules_present(str(root))
    assert "Sprint 2 modules missing" in str(exc_info.value)


def test_sprint2_nodeids_grouped_non_empty() -> None:
    # Arrange
    from tests import test_full_suite_gate as gate

    collected = gate.query_live_collected_tests("tests/")
    # Act
    grouped = gate.collect_sprint2_nodeids(collected)
    # Assert
    assert sorted(grouped.keys()) == sorted(gate.SPRINT_2_MODULES)
    for module in gate.SPRINT_2_MODULES:
        assert all(n.startswith(module + "::") for n in grouped[module])


def test_sprint3_modules_present_in_collection() -> None:
    # Arrange
    if os.environ.get(_GATE_ENV_VAR) == "1":
        return
    from tests import test_full_suite_gate as gate

    # Act
    collected = gate.query_live_collected_tests("tests/")
    grouped = gate.collect_sprint3_nodeids(collected)
    # Assert
    for module in gate.SPRINT_3_MODULES:
        assert len(grouped[module]) > 0, "Sprint 3 module not collected: " + module


def test_sprint3_registry_missing_detection(tmp_path: Path) -> None:
    # Arrange
    from tests import test_full_suite_gate as gate

    root = tmp_path
    # Act
    missing = gate.check_sprint3_modules_present(str(root))
    # Assert
    assert sorted(missing) == sorted(gate.SPRINT_3_MODULES)
    with pytest.raises(AssertionError) as exc_info:
        gate.verify_sprint3_modules_present(str(root))
    assert "Sprint 3 modules missing" in str(exc_info.value)


def test_sprint3_nodeids_grouped_non_empty() -> None:
    # Arrange
    from tests import test_full_suite_gate as gate

    collected = gate.query_live_collected_tests("tests/")
    # Act
    grouped = gate.collect_sprint3_nodeids(collected)
    # Assert
    assert sorted(grouped.keys()) == sorted(gate.SPRINT_3_MODULES)
    for module in gate.SPRINT_3_MODULES:
        assert all(n.startswith(module + "::") for n in grouped[module])
