"""Headless documentation verification suite for Sprint 3 Task 5 Linux report.

Verifies docs/discovery/linux-platform.md per blueprint Unit 2.
Filesystem/git read-only; no GUI, no probe execution.
"""

# CHANGELOG:
# - Phase 1 Sprint 3 (2026-09-18): created headless suite verifying Linux platform report.

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOC_PATH = ROOT / "docs" / "discovery" / "linux-platform.md"
README_PATH = ROOT / "probes" / "README.md"

AXES = [
    "Window Enumeration",
    "Window Identity Stability",
    "Client and Window Bounds",
    "Coordinate Conversion",
    "Scaling and DPI",
    "Multi-Monitor Topology",
    "Foreground & Focus",
    "Keyboard Input Injection",
    "Pointer Input Injection",
    "Pointer Bounds Rejection",
    "Held-Input Cleanup",
    "Capture (Ordinary Window)",
    "Capture Cost & Content",
]

API_TOKENS = [
    "libX11",
    "_NET_CLIENT_LIST",
    "_NET_WM_PID",
    "XGetGeometry",
    "TranslateCoordinates",
    "Xft.dpi",
    "XRandR",
    "XSetInputFocus",
    "XTestFakeKeyEvent",
    "XTestFakeButtonEvent",
    "XGetWindowAttributes",
    "XQueryKeymap",
    "XGetImage",
    "xdg-desktop-portal",
    "Xvfb",
]

VERBATIM_VERDICTS = [
    "AXIS: TOP_LEVEL_ENUMERATION | SESSION: x11 | API: libX11.so.6 / _NET_CLIENT_LIST | VERDICT: OK | LIMITATIONS: none | ENV: native_linux",
    "AXIS: IDENTITY_STABILITY | SESSION: x11 | API: libX11.so.6 / _NET_WM_PID | VERDICT: OK | LIMITATIONS: none | ENV: native_linux",
    "BOUNDS: Xlib.XGetGeometry / _NET_FRAME_EXTENTS -> OK",
    "COORDINATE_ROUNDTRIP: Client-to-screen-to-client via TranslateCoordinates -> OK (delta 0 px, tolerance 0 px)",
    "SCALING_FACTOR: X11 Xft.dpi -> OK",
    "MULTI_MONITOR: X11 XRandR -> OK",
    "FOCUS_MANAGEMENT: session=x11 backend=XSetInputFocus verdict=ALLOWED limitations=none env=interactive_x11",
    "KEYBOARD_INJECTION: session=x11 backend=XTestFakeKeyEvent verdict=ALLOWED limitations=none env=interactive_x11",
    "POINTER_INJECTION: session=x11 backend=XTestFakeButtonEvent verdict=ALLOWED limitations=none env=interactive_x11",
    "BOUNDS_REJECTION: session=x11 backend=XGetWindowAttributes verdict=ALLOWED limitations=none env=interactive_x11",
    "HELD_INPUT_CLEANUP: session=x11 backend=XQueryKeymap verdict=ALLOWED limitations=none env=interactive_x11",
    "CAPTURE_VERDICT: axis=client_area_capture session=x11 api=XGetImage verdict=OK cost=",
]

MATRIX_ENVIRONMENTS = ["X11 Desktop", "Wayland Desktop", "Headless CI"]

CAPABILITIES_FIELDS = [
    "platform",
    "backend",
    "can_enumerate_windows",
    "can_inject_keyboard",
    "can_inject_pointer",
    "can_capture_client_area",
    "can_capture_accelerated",
    "can_record_video",
    "supports_multi_monitor",
    "is_dpi_aware",
    "notes",
]


def _read_doc() -> str:
    """Read the Linux platform report text."""
    # Arrange helper: raises FileNotFoundError while doc absent (red phase).
    return DOC_PATH.read_text(encoding="utf-8")


def _matrix_rows(text: str) -> list[str]:
    """Return pipe-table body rows excluding the header row."""
    lines = [ln for ln in text.splitlines() if ln.lstrip().startswith("|") and "---" not in ln]
    # Skip header row; remaining pipe rows include capability + matrix rows.
    return lines[1:] if lines else []


def test_doc_01_document_exists_and_non_empty():
    # Arrange
    path = DOC_PATH
    # Act
    assert path.exists(), f"missing doc: {path}"
    size = path.stat().st_size
    # Assert
    assert size > 2000, f"doc too small: {size} bytes"


def test_doc_02_matrix_header_and_columns_present():
    # Arrange
    text = _read_doc()
    # Act
    found = any(
        all(col in line for col in ("Capability Axis", "X11", "Wayland", "Headless"))
        and line.lstrip().startswith("|")
        for line in text.splitlines()
    )
    # Assert
    assert found, "matrix table header with X11/Wayland/Headless columns missing"


def test_doc_03_all_capability_axes_in_matrix():
    # Arrange
    text = _read_doc()
    # Act
    missing = [a for a in AXES if a not in text]
    # Assert
    assert not missing, f"missing axes: {missing}"


def test_doc_04_no_blank_cells_in_matrix():
    # Arrange
    text = _read_doc()
    # Act
    rows = _matrix_rows(text)
    assert rows, "no matrix rows found"
    bad = []
    for r in rows:
        cells = [c.strip() for c in r.strip().strip("|").split("|")]
        # Matrix rows have >= 4 cells (axis + 3 envs); check env cells non-empty + taxonomy.
        if len(cells) >= 4:
            for cell in cells[1:4]:
                low = cell.lower()
                if not cell or not low.startswith(("supported", "unsupported", "conditional")):
                    bad.append(r)
                    break
    # Assert
    assert not bad, f"rows with blank/non-taxonomy cells: {bad}"


def test_doc_05_verbatim_probe_verdict_lines_present():
    # Arrange
    text = _read_doc()
    # Act
    missing = [v for v in VERBATIM_VERDICTS if v not in text]
    # Assert
    assert not missing, f"missing verbatim lines: {missing}"


def test_doc_06_execution_modalities_and_re_run_instructions():
    # Arrange
    text = _read_doc()
    # Act
    checks = {
        "ENVIRONMENT_LIMITED": "ENVIRONMENT_LIMITED" in text,
        "DISPLAY=:0": "DISPLAY=:0" in text,
        "WAYLAND_DISPLAY": "WAYLAND_DISPLAY" in text,
        "Xvfb": "Xvfb" in text,
    }
    missing = [k for k, v in checks.items() if not v]
    # Assert
    assert not missing, f"missing modality markers: {missing}"


def test_doc_07_negative_entries_have_explicit_rationale():
    # Arrange
    text = _read_doc()
    # Act
    rows = _matrix_rows(text)
    bare = [r for r in rows if r.strip().lower() in ("| unsupported |", "| conditional |")]
    # Assert
    assert rows, "no table rows found"
    assert not bare, f"bare negative cells: {bare}"
    assert "works" not in text.lower() or "limitation" in text.lower()


def test_doc_08_concrete_apis_named_per_axis():
    # Arrange
    text = _read_doc()
    # Act
    missing = [t for t in API_TOKENS if t not in text]
    # Assert
    assert not missing, f"missing API tokens: {missing}"
    assert "TBD" not in text, "doc contains TBD placeholder"
    assert "TODO" not in text, "doc contains TODO placeholder"


def test_doc_09_environment_limitations_distinguished_from_platform():
    # Arrange
    text = _read_doc()
    upper = text.upper()
    # Act
    has_env = "ENVIRONMENT_LIMITED" in text and "WINDOWS" in upper
    has_platform = "WAYLAND" in upper and ("ISOLATION" in upper or "BLOCKED" in text)
    # Assert
    assert has_env, "missing Windows host environment-limitation section"
    assert has_platform, "missing Wayland platform-restriction distinction"


def test_doc_10_v1_support_boundary_maps_to_platform_capabilities():
    # Arrange
    text = _read_doc()
    # Act
    missing = [f for f in CAPABILITIES_FIELDS if f not in text]
    # Assert
    assert not missing, f"missing capability fields: {missing}"


def test_doc_11_probes_readme_contains_all_four_linux_probes():
    # Arrange
    text = README_PATH.read_text(encoding="utf-8")
    # Act
    missing = [
        p
        for p in (
            "enumerate_windows.py",
            "bounds_and_scaling.py",
            "focus_and_input.py",
            "capture.py",
        )
        if p not in text
    ]
    # Assert
    assert not missing, f"missing probe entries: {missing}"
    assert "poetry run python probes/linux/" in text


def test_doc_12_boundary_hygiene_no_src_changes():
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
