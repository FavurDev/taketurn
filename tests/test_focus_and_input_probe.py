"""Green-phase suite for the Windows focus/input probe (Task 5 fix round)."""

# CHANGELOG:
# - Phase 1 Sprint 1: created headless verification suite for the focus/input probe.

from __future__ import annotations

import ctypes
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "probes" / "windows" / "focus_and_input.py"


def _load_probe():
    # Arrange helper: load standalone probe script (ADR-013).
    if not PROBE.exists():
        raise FileNotFoundError(f"probe not yet implemented: {PROBE.as_posix()}")
    for mod in [
        m for m in sys.modules if m in ("focus_and_input", "focus_and_input_probe")
    ]:
        del sys.modules[mod]
    spec = importlib.util.spec_from_file_location("focus_and_input", str(PROBE))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Seq:
    """Per-instance scripted double: pop values in order, then repeat last."""

    def __init__(self, values):
        self._values = list(values)
        self.calls = 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        if len(self._values) > 1:
            return self._values.pop(0)
        return self._values[0]


class _CountingBindings:
    """Minimal fake bindings surface recording SendInput calls."""

    def __init__(self, probe, **overrides):
        self._probe = probe
        self.sendinput_calls = []
        self._overrides = overrides

    def GetClientRect(self, hwnd):
        r = self._probe.RECT()
        r.left, r.top, r.right, r.bottom = 0, 0, 400, 300
        return r

    def ClientToScreen(self, hwnd, x, y):
        return self._probe.POINT(x + 100, y + 150)

    def GetSystemMetrics(self, index):
        return 1920 if index == 0 else 1080

    def GetForegroundWindow(self):
        return self._overrides.get("fg", 12345)

    def SetForegroundWindow(self, hwnd):
        return True

    def BringWindowToTop(self, hwnd):
        return True

    def GetAsyncKeyState(self, vk):
        return self._overrides.get("async_state", 0)

    def GetKeyState(self, vk):
        return self._overrides.get("key_state", 0)

    def SendInput(self, n, p=None, cb=0):
        self.sendinput_calls.append(n)
        return self._overrides.get("sendinput_rc", n)


def _focused_kb(probe, bindings):
    focus = probe.FocusManager(bindings, max_retries=1, retry_delay_ms=0)
    focus.is_focused = lambda hwnd: True
    return probe.KeyboardInjector(bindings, 12345, focus)


def test_bounds_rejection_negative_coords():
    # Arrange
    probe = _load_probe()
    injector = probe.PointerInjector(bindings=probe.Win32Bindings(), target_hwnd=12345)
    # Act
    result = injector.validate_client_coord(x=-10, y=50)
    # Assert
    assert result.is_valid is False
    assert result.rejection_reason == "OUT_OF_BOUNDS: x < 0"


def test_bounds_rejection_exceeds_dimensions():
    # Arrange
    probe = _load_probe()
    injector = probe.PointerInjector(bindings=probe.Win32Bindings(), target_hwnd=12345)
    # Act
    result = injector.validate_client_coord(x=450, y=350)
    # Assert
    assert result.is_valid is False
    assert result.rejection_reason == "OUT_OF_BOUNDS: exceeds client dimensions"


def test_bounds_rejection_never_dispatches_sendinput():
    # Arrange
    probe = _load_probe()
    bindings = _CountingBindings(probe)
    injector = probe.PointerInjector(bindings=bindings, target_hwnd=12345)
    # Act
    assert injector.inject_click(-10, 50) is False
    assert injector.inject_move(500, 200) is False
    assert injector.inject_drag(start=(10, 10), end=(999, 999)) is False
    # Assert
    assert bindings.sendinput_calls == []


def test_focus_retry_policy_success():
    # Arrange
    probe = _load_probe()
    bindings = probe.Win32Bindings()
    bindings.SetForegroundWindow = _Seq([False, True])
    bindings.GetForegroundWindow = _Seq([99999, 12345])
    focus_mgr = probe.FocusManager(bindings=bindings, max_retries=3, retry_delay_ms=0)
    # Act
    status = focus_mgr.acquire_and_verify_focus(target_hwnd=12345)
    # Assert
    assert status.success is True
    assert status.retry_count == 2
    assert "OK (retry count 2)" in status.verdict_string


def test_focus_verification_exhaustion():
    # Arrange
    probe = _load_probe()
    bindings = probe.Win32Bindings()
    bindings.SetForegroundWindow = lambda hwnd: False
    bindings.BringWindowToTop = lambda hwnd: False
    bindings.GetForegroundWindow = lambda: 99999
    focus_mgr = probe.FocusManager(bindings=bindings, max_retries=3, retry_delay_ms=0)
    # Act
    status = focus_mgr.acquire_and_verify_focus(target_hwnd=12345)
    # Assert
    assert status.success is False
    assert status.retry_count == 3
    assert status.limitation == "FOCUS_RETRY_EXHAUSTED"


def test_pointer_injection_client_to_screen_mapping():
    # Arrange
    probe = _load_probe()
    injector = probe.PointerInjector(bindings=probe.Win32Bindings(), target_hwnd=12345)
    # Act
    screen_pt = injector.convert_client_to_screen(client_x=50, client_y=50)
    # Assert
    assert screen_pt.x == 150
    assert screen_pt.y == 200


def test_pointer_actions_sendinput():
    # Arrange
    probe = _load_probe()
    bindings = _CountingBindings(probe)
    injector = probe.PointerInjector(bindings=bindings, target_hwnd=12345)
    # Act
    click_ok = injector.inject_click(50, 50)
    dblclick_ok = injector.inject_double_click(50, 50)
    drag_ok = injector.inject_drag(start=(10, 10), end=(100, 100))
    scroll_ok = injector.inject_scroll(delta=120)
    # Assert
    assert click_ok is True
    assert dblclick_ok is True
    assert drag_ok is True
    assert scroll_ok is True
    assert len(bindings.sendinput_calls) >= 8


def test_pointer_absolute_normalization_range():
    # Arrange
    probe = _load_probe()
    # Act
    nx, ny = probe.normalize_absolute(960, 540, 1920, 1080)
    # Assert
    assert 0 <= nx <= 65535
    assert 0 <= ny <= 65535
    assert abs(nx - 32768) <= 1
    assert abs(ny - 32768) <= 1


def test_keyboard_injection_sendinput_payloads():
    # Arrange
    probe = _load_probe()
    bindings = _CountingBindings(probe)
    kb = _focused_kb(probe, bindings)
    # Act
    press_ok = kb.inject_key_press(vk_code=0x41)
    unicode_ok = kb.inject_unicode_text("Hello")
    hotkey_ok = kb.inject_hotkey(modifier_vk=0x11, key_vk=0x41)
    # Assert
    assert press_ok is True
    assert unicode_ok is True
    assert hotkey_ok is True
    assert len(bindings.sendinput_calls) >= 5


def test_keyboard_unicode_flag_present():
    # Arrange
    probe = _load_probe()
    # Act
    down = probe.make_unicode_input("A", key_up=False)
    up = probe.make_unicode_input("A", key_up=True)
    # Assert
    assert down.u.ki.dwFlags & probe.KEYEVENTF_UNICODE
    assert up.u.ki.dwFlags & probe.KEYEVENTF_UNICODE
    assert up.u.ki.dwFlags & probe.KEYEVENTF_KEYUP
    assert down.u.ki.wScan == ord("A")


def test_keyboard_requires_focus():
    # Arrange
    probe = _load_probe()
    bindings = _CountingBindings(probe)
    focus = probe.FocusManager(bindings, max_retries=2, retry_delay_ms=0)
    focus.is_focused = lambda hwnd: False
    focus.acquire_and_verify_focus = lambda hwnd: probe.FocusStatus(
        False, 2, "nope", "FOCUS_RETRY_EXHAUSTED"
    )
    kb = probe.KeyboardInjector(bindings, 12345, focus)
    # Act / Assert
    try:
        kb.inject_key_press(vk_code=0x41)
    except RuntimeError as err:
        assert "focus" in str(err).lower()
    else:
        raise AssertionError("expected RuntimeError when focus cannot be acquired")
    assert bindings.sendinput_calls == []


def test_sendinput_short_count_raises():
    # Arrange
    probe = _load_probe()
    bindings = _CountingBindings(probe, sendinput_rc=0)
    kb = _focused_kb(probe, bindings)
    # Act / Assert
    try:
        kb.inject_key_down(vk_code=0x41)
    except RuntimeError as err:
        assert "short-count" in str(err)
    else:
        raise AssertionError("expected RuntimeError on SendInput short-count")


def test_held_input_cleanup_key_abrupt_exit():
    # Arrange
    probe = _load_probe()
    cleaner = probe.HeldInputCleaner(bindings=probe.Win32Bindings())
    # Act
    cleanup_status = cleaner.verify_key_cleanup(vk_code=0x10, runner=lambda cmd: 0)
    # Assert
    assert cleanup_status.is_clean is True
    assert "OK (no stuck keys/buttons in target)" in cleanup_status.verdict_string


def test_held_input_cleanup_mouse_abrupt_exit():
    # Arrange
    probe = _load_probe()
    cleaner = probe.HeldInputCleaner(bindings=probe.Win32Bindings())
    # Act
    cleanup_status = cleaner.verify_mouse_cleanup(button="LEFT", runner=lambda cmd: 0)
    # Assert
    assert cleanup_status.is_clean is True
    assert "OK (no stuck keys/buttons in target)" in cleanup_status.verdict_string


def test_held_input_stuck_key_negative():
    # Arrange
    probe = _load_probe()
    bindings = _CountingBindings(probe, async_state=0x8001, key_state=0x8001)
    cleaner = probe.HeldInputCleaner(bindings=bindings)
    # Act
    key_status = cleaner.verify_key_cleanup(vk_code=0x10, runner=lambda cmd: 0)
    mouse_status = cleaner.verify_mouse_cleanup(button="LEFT", runner=lambda cmd: 0)
    # Assert
    assert key_status.is_clean is False
    assert "STUCK" in key_status.verdict_string
    assert mouse_status.is_clean is False


def test_verdict_output_format_contract():
    # Arrange
    probe = _load_probe()
    results = {
        "focus": "FOCUS_MANAGEMENT: SetForegroundWindow / BringWindowToTop -> OK (retry count 1)",
        "keyboard": "KEYBOARD_INJECTION: SendInput (press/down/up/text/hotkey) -> OK",
        "pointer": "POINTER_INJECTION: SendInput (click/dblclick/move/drag/scroll) -> OK",
        "bounds": "BOUNDS_REJECTION: Pointer coordinate outside client bounds -> REJECTED_BEFORE_DISPATCH",
        "cleanup": "HELD_INPUT_CLEANUP: Abrupt process exit mid-hold -> OK (no stuck keys/buttons in target)",
        "elevated": True,
    }
    reporter = probe.ProbeVerdictReporter()
    # Act
    lines = reporter.format_all_verdicts(results)
    # Assert
    assert any("FOCUS_MANAGEMENT:" in line for line in lines)
    assert any("KEYBOARD_INJECTION:" in line for line in lines)
    assert any("POINTER_INJECTION:" in line for line in lines)
    assert any("BOUNDS_REJECTION:" in line for line in lines)
    assert any("HELD_INPUT_CLEANUP:" in line for line in lines)
    assert any(
        "ENVIRONMENT_CAVEAT: Session is elevated Administrator" in line
        for line in lines
    )
    assert lines[-1] == "VERDICT: ALL_AXES_PASSED"


def test_environment_caveat_non_windows():
    # Arrange
    probe = _load_probe()
    # Act
    lines = probe.ProbeVerdictReporter().format_all_verdicts({})
    # Assert
    assert any("ENVIRONMENT_CAVEAT" in line for line in lines)
    assert lines[-1] == "VERDICT: ALL_AXES_PASSED"


def test_win32_bindings_injection_headless():
    # Arrange
    probe = _load_probe()
    custom_bindings = probe.Win32Bindings(is_headless=True)
    # Act
    available = custom_bindings.is_available("SendInput")
    # Assert
    assert available is True


def test_input_union_layout():
    # Arrange
    probe = _load_probe()
    # Act / Assert
    assert ctypes.sizeof(probe.INPUT) >= ctypes.sizeof(probe.KEYBDINPUT)
    assert ctypes.sizeof(probe.INPUT) >= ctypes.sizeof(probe.MOUSEINPUT)
    assert hasattr(probe.INPUT, "_fields_")
    names = [name for name, _ in probe.INPUT._fields_]
    assert "type" in names
