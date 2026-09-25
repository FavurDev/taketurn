"""Sprint 2 module reconciliation registry (Phase 6 Sprint 2 Task 11). Stdlib only."""

from __future__ import annotations

from pathlib import Path

SPRINT_2_MODULES: tuple[str, ...] = (
    "tests/integration/test_sequence_concurrency.py",
    "tests/unit/test_sequence_limits.py",
    "tests/unit/test_demo_carrier_phase6.py",
)


def check_sprint2_modules_present(root: str = ".") -> list[str]:
    base = Path(root)
    return [m for m in SPRINT_2_MODULES if not (base / m).is_file()]


def verify_sprint2_modules_present(root: str = ".") -> None:
    missing = check_sprint2_modules_present(root)
    assert missing == [], "Sprint 2 modules missing: " + str(missing)


def collect_sprint2_nodeids(collected: list[str]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {m: [] for m in SPRINT_2_MODULES}
    for nodeid in collected:
        for module in SPRINT_2_MODULES:
            if nodeid.startswith(module + "::"):
                grouped[module].append(nodeid)
    return grouped
