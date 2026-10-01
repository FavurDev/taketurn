"""Gate summary reconciliation helpers (TD-515 split)."""

from __future__ import annotations

import os
import re

from tests.gate.argv_guard import verify_no_deselection_in_process
from tests.gate.ast_scan import collect_test_nodeids_in_process
from tests.gate.sprint2_registry import (
    SPRINT_2_MODULES,
    collect_sprint2_nodeids,
    verify_sprint2_modules_present,
)
from tests.gate.sprint3_registry import (
    SPRINT_3_MODULES,
    collect_sprint3_nodeids,
    verify_sprint3_modules_present,
)

_GATE_ENV_VAR = "_TAKETURN_GATE_ACTIVE"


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
    verify_sprint2_modules_present(".")
    verify_sprint3_modules_present(".")
    collected = collect_test_nodeids_in_process("tests/")
    total_collected = len(collected)
    assert total_collected > 0, "No tests collected!"
    grouped = collect_sprint2_nodeids(collected)
    for module in SPRINT_2_MODULES:
        assert len(grouped[module]) > 0, "Sprint 2 module not collected: " + module
    grouped3 = collect_sprint3_nodeids(collected)
    for module in SPRINT_3_MODULES:
        assert len(grouped3[module]) > 0, "Sprint 3 module not collected: " + module
