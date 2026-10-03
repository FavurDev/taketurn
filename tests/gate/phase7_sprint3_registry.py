"""Phase 7 Sprint 3 module reconciliation registry. Stdlib only."""

from __future__ import annotations

from pathlib import Path

PHASE7_SPRINT3_SOURCE_MODULES: tuple[str, ...] = (
    "src/taketurn/sequence/compat.py",
    "src/taketurn/sequence/replay.py",
)

PHASE7_SPRINT3_TEST_MODULES: tuple[str, ...] = (
    "tests/unit/test_compat_checker.py",
    "tests/unit/test_replay.py",
    "tests/unit/test_runs_facade_replay.py",
    "tests/unit/test_runs_facade_signature.py",
    "tests/unit/test_sequence_scope_guards.py",
    "tests/integration/test_replay_headless.py",
    "tests/integration/test_schema_drift_refusal.py",
)

PHASE7_SPRINT3_FIXTURES: tuple[str, ...] = ()


def check_phase7_sprint3_modules_present(root: str = ".") -> list[str]:
    base = Path(root)
    all_modules = (
        PHASE7_SPRINT3_SOURCE_MODULES + PHASE7_SPRINT3_TEST_MODULES + PHASE7_SPRINT3_FIXTURES
    )
    return [m for m in all_modules if not (base / m).is_file()]


def verify_phase7_sprint3_modules_present(root: str = ".") -> None:
    missing = check_phase7_sprint3_modules_present(root)
    assert missing == [], "Phase 7 Sprint 3 modules missing: " + str(missing)


def collect_phase7_sprint3_nodeids(collected: list[str]) -> dict[str, list[str]]:
    all_modules = PHASE7_SPRINT3_SOURCE_MODULES + PHASE7_SPRINT3_TEST_MODULES
    grouped: dict[str, list[str]] = {m: [] for m in all_modules}
    for nodeid in collected:
        for module in all_modules:
            if nodeid.startswith(module + "::"):
                grouped[module].append(nodeid)
    return grouped
