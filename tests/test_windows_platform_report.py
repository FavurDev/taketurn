"""Red-phase headless documentation verification suite for Task 8 (Step 2).

Verifies docs/discovery/windows-platform.md per blueprint TDD Test Structure.
Filesystem/git read-only; no GUI, no probe execution.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created verification suite for the Windows platform report.

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC_PATH = ROOT / "docs" / "discovery" / "windows-platform.md"

AXES = [
    "Window Enumeration",
    "Window Identity Stability",
    "Client and Window Bounds",
    "Coordinate Conversion",
    "DPI Scaling and Awareness",
    "Multi-Monitor Topology",
    "Foreground and Focus Management",
    "Keyboard Input Injection",
    "Pointer Input Injection",
    "Held-Input Cleanup",
]

API_TOKENS = [
    "EnumWindows",
    "IsWindowVisible",
    "SetWindowTextW",
    "GetWindowThreadProcessId",
    "IsWindow",
    "GetClientRect",
    "GetWindowRect",
    "ClientToScreen",
    "ScreenToClient",
    "MapWindowPoints",
    "SetProcessDpiAwarenessContext",
    "GetDpiForWindow",
    "EnumDisplayMonitors",
    "GetMonitorInfoW",
    "SetForegroundWindow",
    "BringWindowToTop",
    "GetForegroundWindow",
    "INPUT_KEYBOARD",
    "INPUT_MOUSE",
    "GetAsyncKeyState",
    "GetKeyState",
]

VERBATIM_LINES = [
    "ENUMERATION: EnumWindows -> OK",
    "IDENTITY_STABILITY: Process ID match across title change -> OK",
    "RESTART_DISTINCTION: New process after restart -> OK",
    "BOUNDS: GetClientRect / GetWindowRect -> OK",
    "COORDINATE_ROUNDTRIP: Client-to-screen-to-client via MapWindowPoints -> OK",
    "DPI_AWARENESS: GetDpiForWindow -> OK",
    "MULTI_MONITOR: EnumDisplayMonitors -> OK",
    "FOCUS_MANAGEMENT: SetForegroundWindow / BringWindowToTop ->",
    "KEYBOARD_INJECTION: SendInput",
    "POINTER_INJECTION: SendInput",
    "BOUNDS_REJECTION: Pointer coordinate outside client bounds -> REJECTED_BEFORE_DISPATCH",
    "HELD_INPUT_CLEANUP: Abrupt process exit mid-hold ->",
]

PENDING_AXES = [
    "Client-area visual capture",
    "Hardware-accelerated",
    "Elevated-target interaction",
]


def _read_doc() -> str:
    # Arrange helper: raises FileNotFoundError while doc absent (red phase).
    return DOC_PATH.read_text(encoding="utf-8")


def test_doc_01_document_exists_and_non_empty():
    # Arrange
    path = DOC_PATH
    # Act
    assert path.exists(), f"missing doc: {path}"
    size = path.stat().st_size
    # Assert
    assert size > 1000, f"doc too small: {size} bytes"


def test_doc_02_capability_table_header_schema():
    # Arrange
    text = _read_doc()
    # Act
    found = any(
        all(col in line for col in ("Capability", "API Selected", "Verdict", "Measured Values", "Limitations"))
        and line.lstrip().startswith("|")
        for line in text.splitlines()
    )
    # Assert
    assert found, "capability table header schema row missing"


def test_doc_03_all_ten_axes_present():
    # Arrange
    text = _read_doc()
    # Act
    missing = [a for a in AXES if a not in text]
    # Assert
    assert not missing, f"missing axes: {missing}"


def test_doc_04_concrete_apis_named_per_axis():
    # Arrange
    text = _read_doc()
    # Act
    missing = [t for t in API_TOKENS if t not in text]
    # Assert
    assert not missing, f"missing API tokens: {missing}"
    assert "TBD" not in text, "doc contains TBD placeholder"


def test_doc_05_verbatim_probe_verdict_lines_present():
    # Arrange
    text = _read_doc()
    # Act
    missing = [v for v in VERBATIM_LINES if v not in text]
    # Assert
    assert not missing, f"missing verbatim lines: {missing}"


def test_doc_06_negative_results_stated_as_limitations():
    # Arrange
    text = _read_doc()
    # Act
    rows = [ln for ln in text.splitlines() if ln.lstrip().startswith("|") and "---" not in ln][1:]
    empty = [r for r in rows if r.count("|") >= 5 and not r.rsplit("|", 2)[-2].strip()]
    lowered = text.lower()
    # Assert
    assert rows, "no capability table rows found"
    assert not empty, f"rows with empty Limitations: {empty}"
    assert "works" not in lowered or "limitation" in lowered


def test_doc_07_environment_caveats_and_divergence():
    # Arrange
    text = _read_doc()
    upper = text.upper()
    # Act
    checks = {
        "UIPI": "UIPI" in upper,
        "Notepad PID sharing": ("NOTEPAD" in upper and "PID" in upper),
        "focus retry": ("RETRY" in upper and "FOCUS" in upper),
        "FOCUS_RETRY_EXHAUSTED": "FOCUS_RETRY_EXHAUSTED" in text,
        "BLOCKED": "BLOCKED" in text,
        "STUCK": "STUCK" in text,
    }
    missing = [k for k, v in checks.items() if not v]
    # Assert
    assert not missing, f"missing caveats: {missing}"


def test_doc_08_pending_capture_axes_marked():
    # Arrange
    text = _read_doc()
    upper = text.upper()
    # Act
    assert upper.count("PENDING SPRINT 2") >= 3, "need >=3 PENDING SPRINT 2 markers"
    missing = [a.lower() for a in PENDING_AXES if a.lower() not in text.lower()]
    # Assert
    assert not missing, f"missing pending axes: {missing}"


def test_doc_09_boundary_hygiene_no_src_changes():
    # Arrange
    # Act
    proc = subprocess.run(
        ["git", "status", "--porcelain", "src/taketurn"],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    # Assert
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "", f"src/taketurn dirty: {proc.stdout!r}"
