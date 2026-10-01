"""Gate verification helpers package (TD-515 split)."""

from __future__ import annotations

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
    "_scan_source_for_violations",
    "parse_pytest_summary",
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
