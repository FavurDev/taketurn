"""Headless documentation verification suite for Task 6 (Sprint-2 capture sections).

Verifies docs/discovery/windows-platform.md per blueprint TDD Test Structure.
Filesystem/git read-only; no GUI, no probe execution.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created verification suite for the Windows platform report.

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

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

SPRINT_2_AXES = [
    "Client-Area Visual Capture (Ordinary Window)",
    "Hardware-Accelerated / Direct3D Capture",
    "Elevated-Target Focus and Input Privilege Boundary",
]

SPRINT_2_API_TOKENS = [
    "CreateCompatibleDC",
    "CreateCompatibleBitmap",
    "SelectObject",
    "BitBlt",
    "GetDIBits",
    "PrintWindow",
    "PW_RENDERFULLCONTENT",
    "Windows.Graphics.Capture",
    "CreateRestrictedToken",
    "TokenIntegrityLevel",
]

SPRINT_2_VERBATIM_LINES = [
    "CLIENT_AREA_CAPTURE: GetDC/GetClientRect + CreateCompatibleDC + CreateCompatibleBitmap + SelectObject + BitBlt + GetDIBits -> OK",
    "cost: 19.61 ms",
    "pattern verified",
    "FIXTURE_ACCELERATION: Direct3D9 HAL -> OK",
    "NVIDIA GeForce RTX 3070",
    "driver=904774158.878989452",
    "CAPTURE_BACKEND: BitBlt -> NEGATIVE_RESULT (CONTENT_MISMATCH",
    "CAPTURE_BACKEND: PrintWindow_PW_RENDERFULLCONTENT -> BLACK_FRAME_REJECTED",
    "CAPTURE_BACKEND: Windows.Graphics.Capture -> NEGATIVE_RESULT (ENVIRONMENT_LIMITED_CTYPES_ONLY",
    "WORKING_BACKEND: NONE",
    "VERDICT: NEGATIVE_RESULT_RECORDED",
    "ELEVATED_TARGET_FOCUS: ENVIRONMENT_LIMITED [API=SetForegroundWindow, RETURN=0, ERROR=1400, MODALITY=detached]",
    "ELEVATED_TARGET_FOCUS: ENVIRONMENT_LIMITED [API=SetForegroundWindow, RETURN=0, ERROR=1400, MODALITY=interactive]",
    "MODALITY: interactive",
    "ENVIRONMENT_CAVEAT: Elevated Administrator workspace session detected; non-elevated child probe spawned",
    "VERDICT: ALL_AXES_RECORDED",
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
        all(
            col in line
            for col in (
                "Capability",
                "API Selected",
                "Verdict",
                "Measured Values",
                "Limitations",
            )
        )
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


def test_doc_08_zero_pending_rows_and_populated_capture_axes():
    # Arrange
    text = _read_doc()
    # Act
    pending_count = text.upper().count("PENDING SPRINT 2")
    missing = [a for a in SPRINT_2_AXES if a not in text]
    # Assert
    assert pending_count == 0, f"found {pending_count} PENDING SPRINT 2 markers"
    assert not missing, f"missing populated axes: {missing}"


def test_doc_10_sprint_2_verbatim_probe_verdict_lines():
    # Arrange
    text = _read_doc()
    # Act
    missing = [v for v in SPRINT_2_VERBATIM_LINES if v not in text]
    # Assert
    assert not missing, f"missing verbatim lines: {missing}"


def test_doc_11_sprint_2_execution_modalities_present():
    # Arrange
    text = _read_doc()
    # Act
    checks = {
        "interactive (local console session: WinSta0)": "interactive (local console session: WinSta0)"
        in text,
        "detached modality": ("modality: detached" in text or "MODALITY: detached" in text),
        "interactive modality": ("MODALITY: interactive" in text),
    }
    missing = [k for k, v in checks.items() if not v]
    # Assert
    assert not missing, f"missing modalities: {missing}"


def test_doc_12_negative_results_prominence():
    # Arrange
    text = _read_doc()
    # Act
    for token in (
        "NEGATIVE_RESULT_RECORDED",
        "WORKING_BACKEND: NONE",
        "BLACK_FRAME_REJECTED",
        "CONTENT_MISMATCH",
    ):
        assert token in text, f"missing negative token: {token}"
    hw_lines = [ln for ln in text.splitlines() if "Hardware-Accelerated" in ln]
    # Assert
    assert hw_lines, "no Hardware-Accelerated row found"
    assert any(
        "NEGATIVE_RESULT" in ln for ln in hw_lines
    ), "Hardware-Accelerated row lacks NEGATIVE_RESULT"


def test_doc_13_hardware_accelerated_fixture_named():
    # Arrange
    text = _read_doc()
    # Act
    missing = [
        t
        for t in ("Direct3D9 HAL", "NVIDIA GeForce RTX 3070", "904774158.878989452")
        if t not in text
    ]
    # Assert
    assert not missing, f"missing fixture tokens: {missing}"


def test_doc_09_boundary_hygiene_no_src_changes():
    # Arrange
    if shutil.which("git") is None or not (ROOT / ".git").is_dir():
        pytest.skip(
            "ENVIRONMENT_LIMITED:toolchain - git repository metadata not available; boundary check requires a git checkout"
        )
    # Act
    proc = subprocess.run(
        ["git", "status", "--porcelain", "src/taketurn"],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    # Assert
    assert proc.returncode == 0, proc.stderr
    SANCTIONED_PHASE3 = (
        "src/taketurn/window/",
        "src/taketurn/capabilities.py",
        "src/taketurn/errors.py",
        "src/taketurn/py.typed",
    )
    lines = [
        ln
        for ln in proc.stdout.splitlines()
        if ln.strip() and not any(s in ln for s in SANCTIONED_PHASE3)
    ]
    assert lines == [], f"src/taketurn dirty: {proc.stdout!r}"
