"""Sprint 3 module reconciliation registry (Phase 6 Sprint 3 Task 9). Stdlib only."""

from __future__ import annotations

from pathlib import Path

SPRINT_3_MODULES: tuple[str, ...] = (
    "tests/unit/test_sequence_evidence.py",
    "tests/unit/test_sequence_redaction.py",
    "tests/unit/test_sequence_recording.py",
    "tests/unit/test_spike_a_harness.py",
    "tests/unit/test_png_codec.py",
    "tests/integration/test_sequence_evidence.py",
    "tests/unit/test_demo_carrier_phase6.py",
)


def check_sprint3_modules_present(root: str = ".") -> list[str]:
    base = Path(root)
    return [m for m in SPRINT_3_MODULES if not (base / m).is_file()]


def verify_sprint3_modules_present(root: str = ".") -> None:
    missing = check_sprint3_modules_present(root)
    assert missing == [], "Sprint 3 modules missing: " + str(missing)


def collect_sprint3_nodeids(collected: list[str]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {m: [] for m in SPRINT_3_MODULES}
    for nodeid in collected:
        for module in SPRINT_3_MODULES:
            if nodeid.startswith(module + "::"):
                grouped[module].append(nodeid)
    return grouped
