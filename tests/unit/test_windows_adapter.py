"""Headless contract tests for the not-yet-existing WindowsAdapter (Task 7 RED)."""

from __future__ import annotations

import ast
import pathlib
from typing import Any

ADAPTER_PATH = (
    pathlib.Path(__file__).resolve().parents[2]
    / "src"
    / "taketurn"
    / "window"
    / "adapters"
    / "windows.py"
)
MODULE_NAME = "taketurn.window.adapters.windows"

REQUIRED_METHODS = (
    "capability_profile",
    "enumerate_windows",
    "get_bounds",
    "is_alive",
    "is_renderable",
    "focus_once",
    "send_key",
    "send_pointer",
    "capture_client_area",
    "dpi_scale",
    "monitor_of",
    "desired_error_type",
    "spawn_error_type",
)

FORBIDDEN_TOP_LEVEL = ("ctypes", "ctypes.wintypes", "user32", "gdi32", "tkinter")


def test_windows_adapter_imports_cleanly() -> None:
    # Arrange + Act
    import importlib

    module = importlib.import_module(MODULE_NAME)
    # Assert
    assert module.__name__ == MODULE_NAME
    assert getattr(module, "WindowsAdapter", None) is not None


def test_windows_adapter_lazy_platform_imports() -> None:
    # Arrange
    source = ADAPTER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act: collect top-level imports.
    top_imports: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            top_imports.append(node.module)
    joined = "\n".join(top_imports)
    # Assert: no platform library at module top level.
    for forbidden in FORBIDDEN_TOP_LEVEL:
        assert forbidden not in joined, f"top-level import of {forbidden!r} forbidden"
    assert "ctypes" in source, "lazy ctypes user32/gdi32/shcore loads expected inside functions"


def test_windows_adapter_structural_conformance() -> None:
    # Arrange
    import importlib

    module = importlib.import_module(MODULE_NAME)
    cls = getattr(module, "WindowsAdapter")
    # Act + Assert: every protocol member present.
    for name in REQUIRED_METHODS:
        assert callable(getattr(cls, name, None)), f"WindowsAdapter.{name} missing"


def test_windows_adapter_refuses_accelerated_capture_by_name() -> None:
    # Arrange
    import importlib

    from taketurn.errors import CapabilityUnavailableError

    module = importlib.import_module(MODULE_NAME)
    adapter = getattr(module, "WindowsAdapter")()
    # Act
    try:
        adapter.capture_client_area("fake-handle", accelerated=True)
    except CapabilityUnavailableError as exc:
        # Assert: refusal names capture_accelerated before dispatch.
        assert "capture_accelerated" in str(exc)
        return
    except TypeError:
        # Adapter without the accelerated kwarg cannot satisfy the refusal contract.
        raise AssertionError(
            "capture_client_area must accept an accelerated flag and refuse by name"
        )
    raise AssertionError("expected CapabilityUnavailableError naming capture_accelerated")


def test_windows_adapter_refuses_elevated_target_input_by_name() -> None:
    # Arrange
    import importlib

    from taketurn.errors import CapabilityUnavailableError

    module = importlib.import_module(MODULE_NAME)
    adapter = getattr(module, "WindowsAdapter")()
    # Act: elevated target input must refuse before dispatch.
    refused = False
    adapter_any: Any = adapter
    calls: tuple[Any, ...] = (
        lambda: adapter_any.send_key("elevated-handle", "a"),
        lambda: adapter_any.send_pointer("elevated-handle", "click"),
    )
    for call in calls:
        try:
            call()
        except CapabilityUnavailableError as exc:
            assert "elevated_target_input" in str(exc)
            refused = True
    # Assert
    assert refused, "expected CapabilityUnavailableError naming elevated_target_input"


def test_select_adapter_returns_windows_adapter_for_win32() -> None:
    # Arrange
    import importlib

    from taketurn.window.adapters import select_adapter

    module = importlib.import_module(MODULE_NAME)
    # Act
    cls = select_adapter(platform_override="win32")
    # Assert
    assert cls is getattr(module, "WindowsAdapter")


def test_send_mouse_input_has_no_drag_reference_ut_4_16() -> None:
    # Arrange
    source = ADAPTER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act: collect DRAG tokens and PointerAction.DRAG attribute access.
    drag_tokens = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "DRAG"]
    drag_attrs = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "DRAG"]
    # Assert: reconciled dispatch has no DRAG vocabulary at all.
    assert drag_tokens == [], "windows.py must contain no DRAG reference"
    assert drag_attrs == [], "windows.py must not access PointerAction.DRAG"
    assert "DRAG" not in source, "windows.py source must contain no DRAG token"


def test_focus_once_resolves_root_via_get_ancestor_ut_4_15() -> None:
    # Arrange
    source = ADAPTER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act: isolate the focus_once source segment.
    focus_node = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "focus_once"
    )
    segment = ast.get_source_segment(source, focus_node) or ""
    # Assert: foreground comparison resolves root ancestors via GetAncestor.
    assert "GetAncestor" in segment, "focus_once must resolve root HWNDs via GetAncestor"


def test_focus_once_child_hwnd_matches_foreground_root_ut_4_15() -> None:
    # Arrange
    import importlib
    from unittest import mock

    module = importlib.import_module(MODULE_NAME)
    adapter = getattr(module, "WindowsAdapter")()
    fake_user32 = mock.MagicMock()
    fake_user32.GetForegroundWindow.return_value = 1001
    fake_user32.GetAncestor.side_effect = lambda hwnd, _flag: 1001
    # Act (TD-405: focus path loads user32 via windows_input._types directly,
    # so the mock targets that seam instead of the facade re-export).
    input_module = importlib.import_module("taketurn.window.adapters.windows_input")
    with mock.patch.object(input_module._types, "_load_user32", return_value=fake_user32):
        result = adapter.focus_once("2002")
    # Assert: child HWND whose root equals the foreground root is foreground.
    assert result is True


def test_windows_input_send_key_dispatch_equivalence_td_404() -> None:
    # Arrange
    import ast
    import pathlib

    path = pathlib.Path("src/taketurn/window/adapters/windows_input.py")
    # Act
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = [
        n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    source = path.read_text(encoding="utf-8")
    # Assert
    assert "send_key_impl" in names
    assert "_send_key_input_impl" in names
    assert "SendInput" in source


def test_windows_input_send_pointer_dispatch_equivalence_td_405() -> None:
    # Arrange
    import ast
    import pathlib

    path = pathlib.Path("src/taketurn/window/adapters/windows_input.py")
    # Act
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = [
        n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    source = path.read_text(encoding="utf-8")
    # Assert
    assert "send_pointer_impl" in names
    assert "_send_mouse_input_impl" in names
    assert "SendInput" in source


def test_windows_input_focus_acquisition_order_td_406() -> None:
    # Arrange
    import ast
    import pathlib

    path = pathlib.Path("src/taketurn/window/adapters/windows_input.py")
    # Act
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = [
        n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    # Assert
    assert "focus_once_impl" in names
    assert "send_key_impl" in names
    assert "send_pointer_impl" in names


def test_send_key_input_populates_wscan_for_alphanumeric_key() -> None:
    """_send_key_input_impl populates wScan via MapVirtualKeyW so SDL2 accepts alphanumeric keys."""
    # Arrange
    from unittest import mock

    from taketurn.window.adapters import windows_input
    from taketurn.window.adapters.base import KeyAction

    user32 = mock.MagicMock()
    user32.VkKeyScanW.return_value = 0x55
    user32.MapVirtualKeyW.side_effect = lambda vk, map_type: 0x16 if (vk == 0x55 and map_type == 4) else 0
    captured: list[tuple[int, int, int]] = []

    def _capture(_u32: Any, record: Any, _op: str, _handle: Any) -> None:
        ki = record.u.ki
        captured.append((int(ki.wVk), int(ki.wScan), int(ki.dwFlags)))

    # Act
    with mock.patch.object(windows_input, "_emit_input", side_effect=_capture):
        windows_input._send_key_input_impl(user32, "u", KeyAction.PRESS)

    # Assert
    assert captured == [(0x55, 0x16, 0x0000), (0x55, 0x16, 0x0002)]


def test_send_key_input_sets_extended_flag_for_arrow_key() -> None:
    """_send_key_input_impl sets KEYEVENTF_EXTENDEDKEY for arrow keys even when MapVirtualKeyW omits 0xE0."""
    # Arrange
    from unittest import mock

    from taketurn.window.adapters import windows_input
    from taketurn.window.adapters.base import KeyAction

    user32 = mock.MagicMock()
    user32.MapVirtualKeyW.side_effect = lambda vk, map_type: 0x004B if (vk == 0x25 and map_type == 4) else 0
    captured: list[tuple[int, int, int]] = []

    def _capture(_u32: Any, record: Any, _op: str, _handle: Any) -> None:
        ki = record.u.ki
        captured.append((int(ki.wVk), int(ki.wScan), int(ki.dwFlags)))

    # Act
    with mock.patch.object(windows_input, "_emit_input", side_effect=_capture):
        windows_input._send_key_input_impl(user32, "left", KeyAction.PRESS)

    # Assert
    assert captured == [(0x25, 0x4B, 0x0001), (0x25, 0x4B, 0x0003)]


# ---------------------------------------------------------------------------
# Gauntlet 166eeb33.1.2 — behavioural Win32 prototype and 64-bit HWND tests
# ---------------------------------------------------------------------------


class _FakeWin32Func:
    """Plain callable stand-in for a ctypes Win32 function recording calls and prototypes."""

    def __init__(self, return_value: Any = 0, side_effect: Any = None) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.return_value = return_value
        self.side_effect = side_effect
        self.argtypes: Any = None
        self.restype: Any = None

    def __call__(self, *args: Any) -> Any:
        self.calls.append(args)
        if self.side_effect is not None:
            return self.side_effect(*args)
        return self.return_value


def _make_fake_user32(
    *,
    fg_return: Any = 0,
    ancestor_side_effect: Any = None,
    fg_side_effect: Any = None,
) -> Any:
    """Build a fake user32 namespace with callable Win32 recorders."""

    class _FakeUser32:
        pass

    u32 = _FakeUser32()
    u32.GetForegroundWindow = _FakeWin32Func(return_value=fg_return, side_effect=fg_side_effect)
    u32.GetAncestor = _FakeWin32Func(return_value=0, side_effect=ancestor_side_effect)
    u32.GetWindowThreadProcessId = _FakeWin32Func(return_value=42)
    u32.AllowSetForegroundWindow = _FakeWin32Func(return_value=1)
    u32.ShowWindow = _FakeWin32Func(return_value=1)
    u32.SetWindowPos = _FakeWin32Func(return_value=1)
    u32.AttachThreadInput = _FakeWin32Func(return_value=1)
    u32.BringWindowToTop = _FakeWin32Func(return_value=1)
    u32.SetForegroundWindow = _FakeWin32Func(return_value=1)
    u32.SetActiveWindow = _FakeWin32Func(return_value=1)
    u32.SetFocus = _FakeWin32Func(return_value=1)
    u32.SwitchToThisWindow = _FakeWin32Func(return_value=None)
    u32.SendInput = _FakeWin32Func(return_value=1)
    u32.SystemParametersInfoW = _FakeWin32Func(return_value=1)
    u32.keybd_event = _FakeWin32Func(return_value=None)
    return u32


def test_apply_prototypes_sets_argtypes_and_restype() -> None:
    # Arrange
    from ctypes import wintypes

    from taketurn.window.adapters import windows_types

    fake = _make_fake_user32()
    # Act
    windows_types._apply_prototypes(fake, windows_types._USER32_PROTOTYPES)
    # Assert
    assert fake.GetForegroundWindow.argtypes == []
    assert fake.GetForegroundWindow.restype is wintypes.HWND
    assert fake.GetAncestor.argtypes == [wintypes.HWND, wintypes.UINT]
    assert fake.GetAncestor.restype is wintypes.HWND
    assert fake.SendInput.restype is wintypes.UINT


def test_apply_prototypes_skips_missing_functions_and_dummy_dll() -> None:
    # Arrange
    from ctypes import wintypes

    from taketurn.window.adapters import windows_types

    class _PartialLib:
        def __init__(self) -> None:
            self.GetForegroundWindow = _FakeWin32Func(return_value=0)

    partial = _PartialLib()
    dummy = windows_types._DummyDLL()
    # Act
    windows_types._apply_prototypes(partial, windows_types._USER32_PROTOTYPES)
    windows_types._apply_prototypes(dummy, windows_types._USER32_PROTOTYPES)
    # Assert
    assert partial.GetForegroundWindow.restype is wintypes.HWND
    assert isinstance(dummy, windows_types._DummyDLL)


def test_apply_prototypes_is_idempotent() -> None:
    # Arrange
    from taketurn.window.adapters import windows_types

    fake = _make_fake_user32()
    # Act
    windows_types._apply_prototypes(fake, windows_types._USER32_PROTOTYPES)
    first_argtypes = fake.GetAncestor.argtypes
    first_restype = fake.GetAncestor.restype
    windows_types._apply_prototypes(fake, windows_types._USER32_PROTOTYPES)
    # Assert
    assert fake.GetAncestor.argtypes == first_argtypes
    assert fake.GetAncestor.restype is first_restype


def test_parse_hwnd_accepts_64_bit_value() -> None:
    # Arrange
    from taketurn.window.adapters import windows_types

    hwnd = (2**32) + 0x3039
    # Act
    parsed = windows_types._parse_hwnd(str(hwnd))
    # Assert
    assert parsed == hwnd


def test_focus_once_passes_64_bit_hwnd_to_getancestor_without_truncation(monkeypatch: Any) -> None:
    # Arrange
    import ctypes
    import time

    from taketurn.window.adapters import windows_input, windows_types

    hwnd = (2**32) + 0x3039
    fg_calls = {"n": 0}

    def _fg_side_effect() -> int:
        fg_calls["n"] += 1
        return 0 if fg_calls["n"] <= 2 else hwnd

    fake_u32 = _make_fake_user32(
        fg_side_effect=_fg_side_effect,
        ancestor_side_effect=lambda h, _flag: hwnd if h == hwnd else 0,
    )

    class _FakeKernel32:
        GetCurrentThreadId = _FakeWin32Func(return_value=7)

    monkeypatch.setattr(windows_types, "_load_user32", lambda: fake_u32)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: _FakeKernel32(), raising=False)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    # Act
    result = windows_input.focus_once_impl(str(hwnd))
    # Assert
    assert result is True
    assert fake_u32.GetAncestor.calls
    for call_hwnd, _flag in fake_u32.GetAncestor.calls:
        assert call_hwnd == hwnd


def test_focus_once_does_not_call_systemparametersinfo_or_keybd_event(monkeypatch: Any) -> None:
    # Arrange
    import ctypes
    import time

    from taketurn.window.adapters import windows_input, windows_types

    hwnd = 0x12345
    fg_calls = {"n": 0}

    def _fg_side_effect() -> int:
        fg_calls["n"] += 1
        return 0 if fg_calls["n"] <= 2 else hwnd

    fake_u32 = _make_fake_user32(
        fg_side_effect=_fg_side_effect,
        ancestor_side_effect=lambda h, _flag: h,
    )

    class _FakeKernel32:
        GetCurrentThreadId = _FakeWin32Func(return_value=7)

    monkeypatch.setattr(windows_types, "_load_user32", lambda: fake_u32)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: _FakeKernel32(), raising=False)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    # Act
    windows_input.focus_once_impl(str(hwnd))
    # Assert
    assert fake_u32.SystemParametersInfoW.calls == []
    assert fake_u32.keybd_event.calls == []


def test_focus_once_handles_none_hwnd_returns(monkeypatch: Any) -> None:
    # Arrange
    import ctypes
    import time

    from taketurn.window.adapters import windows_input, windows_types

    hwnd = 0x12345
    fake_u32 = _make_fake_user32(
        fg_return=None,
        ancestor_side_effect=lambda _h, _flag: None,
    )

    class _FakeKernel32:
        GetCurrentThreadId = _FakeWin32Func(return_value=7)

    monkeypatch.setattr(windows_types, "_load_user32", lambda: fake_u32)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_kw: _FakeKernel32(), raising=False)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    # Act
    result = windows_input.focus_once_impl(str(hwnd))
    # Assert
    assert isinstance(result, bool)
    assert result is False


def test_resolve_scan_and_flags_extended_keys_unchanged() -> None:
    # Arrange
    from taketurn.window.adapters import windows_input

    class _FakeUser32:
        MapVirtualKeyW = _FakeWin32Func(side_effect=lambda vk, _mt: 0x4B if vk == 0x25 else 0)

    # Act
    scan, flags = windows_input._resolve_scan_and_flags(_FakeUser32(), 0x25)
    # Assert
    assert (scan, flags) == (0x4B, 0x0001)


def test_client_to_screen_prototype_uses_c_void_p_for_point_param() -> None:
    # Arrange
    import ctypes
    from ctypes import wintypes

    from taketurn.window.adapters import windows_types

    class _FakeUser32:
        ClientToScreen = _FakeWin32Func(return_value=1)

    fake = _FakeUser32()
    # Act
    windows_types._apply_prototypes(fake, windows_types._USER32_PROTOTYPES)
    # Assert
    assert fake.ClientToScreen.argtypes == [wintypes.HWND, ctypes.c_void_p]
    assert fake.ClientToScreen.restype is wintypes.BOOL


def test_window_text_prototypes_are_set_by_user32_prototypes() -> None:
    # Arrange
    import ctypes
    from ctypes import wintypes

    from taketurn.window.adapters import windows_types

    class _FakeUser32:
        GetWindowTextLengthW = _FakeWin32Func(return_value=5)
        GetWindowTextW = _FakeWin32Func(return_value=5)

    fake = _FakeUser32()
    # Act
    windows_types._apply_prototypes(fake, windows_types._USER32_PROTOTYPES)
    # Assert
    assert fake.GetWindowTextLengthW.argtypes == [wintypes.HWND]
    assert fake.GetWindowTextLengthW.restype is ctypes.c_int
    assert fake.GetWindowTextW.argtypes == [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    assert fake.GetWindowTextW.restype is ctypes.c_int


def test_resolve_vk_uses_wchar_compatible_with_real_vkkeyscanw_prototype() -> None:
    # Arrange: bind a real ctypes prototype from windows_types._USER32_PROTOTYPES.
    import ctypes

    import pytest

    from taketurn.window.adapters import windows_input, windows_types

    proto_map = {name: (argtypes, restype) for name, argtypes, restype in windows_types._USER32_PROTOTYPES}
    argtypes, restype = proto_map["VkKeyScanW"]
    functype = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    received: list[str] = []

    @functype(restype, *argtypes)
    def _vk_key_scan_w(ch: str) -> int:
        received.append(ch)
        return ord(ch.upper())

    class _RealProtoUser32:
        VkKeyScanW = _vk_key_scan_w

    # Act
    vk_u = windows_input.resolve_vk(_RealProtoUser32(), "u")
    vk_r = windows_input.resolve_vk(_RealProtoUser32(), "r")

    # Assert: single-char strings pass real WCHAR conversion; int raises ArgumentError/TypeError.
    assert vk_u == ord("U")
    assert vk_r == ord("R")
    assert received == ["u", "r"]
    with pytest.raises((ctypes.ArgumentError, TypeError)):
        _vk_key_scan_w(ord("u"))


def test_setwindowpos_and_allowsetforegroundwindow_accept_sentinel_constants_under_real_prototypes() -> None:
    # Arrange: bind real ctypes prototypes for SetWindowPos and AllowSetForegroundWindow.
    import ctypes

    from taketurn.window.adapters import windows_types

    proto_map = {name: (argtypes, restype) for name, argtypes, restype in windows_types._USER32_PROTOTYPES}
    functype = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

    swp_args, swp_res = proto_map["SetWindowPos"]
    swp_calls: list[tuple[Any, ...]] = []

    @functype(swp_res, *swp_args)
    def _set_window_pos(*args: Any) -> int:
        swp_calls.append(args)
        return 1

    asfw_args, asfw_res = proto_map["AllowSetForegroundWindow"]
    asfw_calls: list[int] = []

    @functype(asfw_res, *asfw_args)
    def _allow_set_fg(pid: int) -> int:
        asfw_calls.append(pid)
        return 1

    # Act: exercise the exact sentinel constants used in focus_once_impl (-1, -2, -1).
    hwnd = (2**32) + 0x1234
    res_topmost = _set_window_pos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    res_notopmost = _set_window_pos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    res_asfw = _allow_set_fg(-1)

    # Assert
    assert res_topmost == 1
    assert res_notopmost == 1
    assert res_asfw == 1
    assert len(swp_calls) == 2
    assert asfw_calls == [0xFFFFFFFF]