"""Red-phase headless suite for the Linux focus/input/held-cleanup probe (Sprint 3 Task 3)."""

# CHANGELOG:
# - Phase 1 Sprint 3 (2026-09-18): created headless suite for Linux focus/input/held-cleanup probe.

from __future__ import annotations

import ast
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "probes" / "linux" / "focus_and_input.py"

SCHEMA_RE = re.compile(
    r"^([A-Z_]+): session=(x11|wayland|headless) backend=([A-Za-z0-9_/ ]+)"
    r" verdict=(ALLOWED|BLOCKED|UNSUPPORTED|ENVIRONMENT_LIMITED)"
    r" limitations=(.+) env=([A-Za-z0-9_-]+)$"
)


def _load_probe():
    # Arrange helper: load standalone probe script (ADR-013).
    if not PROBE.exists():
        raise FileNotFoundError(f"probe not yet implemented: {PROBE.as_posix()}")
    for mod in [m for m in sys.modules if m in ("linux_focus_and_input",)]:
        del sys.modules[mod]
    spec = importlib.util.spec_from_file_location("linux_focus_and_input", str(PROBE))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _RecordingBindings:
    """Recording fake of LinuxBindings surface."""

    def __init__(self, probe, geometry=(400, 300), focus_seq=None, keymap=None):
        self._probe = probe
        self.geometry = geometry
        self.motion_calls: list[tuple] = []
        self._focus_seq = list(focus_seq) if focus_seq else [555]
        self._keymap = keymap if keymap is not None else bytes(32)
        self.focus_window = 555

    def XOpenDisplay(self, name=None):
        # Arrange helper.
        return 1001

    def XCloseDisplay(self, display):
        # Arrange helper.
        return 0

    def XSetInputFocus(self, display, focus, revert_to, time_val):
        # Arrange helper.
        self.focus_window = focus
        return 1

    def XGetInputFocus(self, display):
        # Arrange helper.
        if len(self._focus_seq) > 1:
            return (self._focus_seq.pop(0), 1)
        return (self._focus_seq[0], 1)

    def XGetWindowAttributes(self, display, window):
        # Arrange helper.
        return self.geometry

    def XQueryKeymap(self, display):
        # Arrange helper.
        return self._keymap

    def XTestFakeKeyEvent(self, display, keycode, is_press, delay):
        # Arrange helper.
        return 1

    def XTestFakeButtonEvent(self, display, button, is_press, delay):
        # Arrange helper.
        return 1

    def XTestFakeMotionEvent(self, display, screen, x, y, delay):
        # Arrange helper.
        self.motion_calls.append((screen, x, y, delay))
        return 1

    def XFlush(self, display):
        # Arrange helper.
        return 1


# --- G1: session detection matrix ---
def test_session_detection_wayland_display():
    # Arrange
    probe = _load_probe()
    # Act
    session, _ = probe.detect_session_type(
        {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": "", "XDG_SESSION_TYPE": ""}
    )
    # Assert
    assert session == "wayland"


def test_session_detection_display_x11():
    # Arrange
    probe = _load_probe()
    # Act
    session, _ = probe.detect_session_type(
        {"WAYLAND_DISPLAY": "", "DISPLAY": ":0", "XDG_SESSION_TYPE": ""}
    )
    # Assert
    assert session == "x11"


def test_session_detection_xdg_session_type():
    # Arrange
    probe = _load_probe()
    # Act
    session, _ = probe.detect_session_type(
        {"WAYLAND_DISPLAY": "", "DISPLAY": "", "XDG_SESSION_TYPE": "wayland"}
    )
    # Assert
    assert session == "wayland"


def test_session_detection_headless():
    # Arrange
    probe = _load_probe()
    # Act
    session, _ = probe.detect_session_type(
        {"WAYLAND_DISPLAY": "", "DISPLAY": "", "XDG_SESSION_TYPE": ""}
    )
    # Assert
    assert session == "headless"


# --- G2: verdict definiteness + schema ---
def test_verdict_derivation_mutually_exclusive_taxonomy():
    # Arrange
    probe = _load_probe()
    allowed = {"ALLOWED", "BLOCKED", "UNSUPPORTED", "ENVIRONMENT_LIMITED"}
    # Act / Assert
    for session in ("x11", "wayland", "headless"):
        for axis in (
            "FOCUS_MANAGEMENT",
            "KEYBOARD_INJECTION",
            "POINTER_INJECTION",
            "BOUNDS_REJECTION",
        ):
            for success in (True, False):
                v = probe.derive_verdict(axis, session, success, "XSetInputFocus")
                assert v["verdict"] in allowed


def test_wayland_definite_blocked_verdicts():
    # Arrange
    probe = _load_probe()
    # Act / Assert
    for axis in ("FOCUS_MANAGEMENT", "KEYBOARD_INJECTION", "POINTER_INJECTION"):
        v = probe.derive_verdict(
            axis, "wayland", False, "Wayland compositor security policy"
        )
        assert v["verdict"] == "BLOCKED"
        assert "compositor" in v["limitations"].lower()


def test_verdict_schema_regex_contract():
    # Arrange
    probe = _load_probe()
    record = probe.derive_verdict("FOCUS_MANAGEMENT", "x11", True, "XSetInputFocus")
    # Act
    line = probe.format_verdict_line(record)
    # Assert
    assert SCHEMA_RE.match(line), f"schema mismatch: {line}"


# --- G3: bounds validation ---
def test_validate_client_bounds_valid_coords():
    # Arrange
    probe = _load_probe()
    # Act / Assert
    for x, y in ((0, 0), (100, 100), (399, 299)):
        ok, reason = probe.validate_client_bounds(x, y, 400, 300)
        assert (ok, reason) == (True, "WITHIN_BOUNDS")


def test_validate_client_bounds_negative_coords():
    # Arrange
    probe = _load_probe()
    # Act / Assert
    for x, y in ((-1, 50), (50, -1)):
        ok, reason = probe.validate_client_bounds(x, y, 400, 300)
        assert ok is False
        assert "< 0" in reason


def test_validate_client_bounds_exceeds_dimensions():
    # Arrange
    probe = _load_probe()
    # Act / Assert
    for x, y in ((400, 150), (200, 300)):
        ok, reason = probe.validate_client_bounds(x, y, 400, 300)
        assert ok is False
        assert "exceeds" in reason.lower()


def test_pointer_injector_rejects_before_dispatch():
    # Arrange
    probe = _load_probe()
    bindings = _RecordingBindings(probe)
    injector = probe.LinuxPointerInjector(bindings, 555, "x11")
    # Act / Assert
    try:
        injector.inject_move(500, 500)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for out-of-bounds")
    assert bindings.motion_calls == []


# --- G4: focus retry policy ---
def test_focus_manager_immediate_success():
    # Arrange
    probe = _load_probe()
    bindings = _RecordingBindings(probe, focus_seq=[777])
    mgr = probe.LinuxFocusManager(bindings, "x11", max_retries=5, retry_delay_ms=0)
    # Act
    success, count, _ = mgr.acquire_and_verify_focus(777)
    # Assert
    assert success is True
    assert count == 1


def test_focus_manager_retry_success():
    # Arrange
    probe = _load_probe()
    bindings = _RecordingBindings(probe, focus_seq=[111, 222, 777])
    mgr = probe.LinuxFocusManager(bindings, "x11", max_retries=5, retry_delay_ms=0)
    # Act
    success, count, _ = mgr.acquire_and_verify_focus(777)
    # Assert
    assert success is True
    assert count == 3


def test_focus_manager_retry_exhausted():
    # Arrange
    probe = _load_probe()
    bindings = _RecordingBindings(probe, focus_seq=[999])
    mgr = probe.LinuxFocusManager(bindings, "x11", max_retries=3, retry_delay_ms=0)
    # Act
    success, count, msg = mgr.acquire_and_verify_focus(777)
    # Assert
    assert success is False
    assert count == 3
    assert "FOCUS_RETRY_EXHAUSTED" in msg


# --- G5: held-input ---
def test_held_input_cleanup_released_state():
    # Arrange
    probe = _load_probe()
    # Act
    verdict, msg = probe.derive_cleanup_verdict(True)
    # Assert
    assert verdict == "ALLOWED"
    assert msg.startswith("OK")


def test_held_input_cleanup_stuck_state():
    # Arrange
    probe = _load_probe()
    # Act
    verdict, msg = probe.derive_cleanup_verdict(False)
    # Assert
    assert verdict == "BLOCKED"
    assert "STUCK" in msg


def test_held_input_runner_invocation():
    # Arrange
    probe = _load_probe()
    bindings = _RecordingBindings(probe)
    cleaner = probe.LinuxHeldInputCleaner(bindings, "x11")
    seen: list[list[str]] = []

    def runner(cmd):
        # Arrange helper.
        seen.append(cmd)
        return 0

    # Act
    cleaner.verify_held_cleanup(38, runner=runner)
    # Assert
    assert seen and any("--subprocess-worker-key" in c for c in seen[0])


# --- G6: honesty + ADR-013 ---
def test_environment_limited_on_headless_or_windows(capsys):
    # Arrange
    probe = _load_probe()
    # Act
    rc = probe.run_probe([])
    out = capsys.readouterr().out
    # Assert
    assert rc == 0
    assert "ENVIRONMENT_LIMITED" in out
    assert "RE_RUN_INSTRUCTION" in out


def test_adr013_clean_import_boundaries():
    # Arrange
    src = PROBE.read_text(encoding="utf-8")
    tree = ast.parse(src)
    # Act
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imports.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module.split(".")[0])
    # Assert
    assert "src" not in imports
    assert "probes" not in imports
    assert "taketurn" not in imports
    allowed = {"sys", "os", "ctypes", "subprocess", "time", "typing", "__future__"}
    assert imports <= allowed, f"non-stdlib imports: {imports - allowed}"


def test_cli_argument_validation(capsys):
    # Arrange
    probe = _load_probe()
    # Act
    rc = probe.run_probe(["--invalid-flag"])
    out = capsys.readouterr().out + capsys.readouterr().out
    # Assert
    assert rc != 0 or "usage" in out.lower()
