"""Headless contract tests for the not-yet-existing WindowsAdapter (Task 7 RED)."""

from __future__ import annotations

import ast
import pathlib
from typing import Any

import pytest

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


@pytest.mark.windows
def test_setwindowpos_and_allowsetforegroundwindow_accept_sentinel_constants_under_real_prototypes() -> (
    None
):
    # Arrange: bind real ctypes prototypes for SetWindowPos and AllowSetForegroundWindow.
    import ctypes

    from taketurn.window.adapters import windows_types

    proto_map = {
        name: (argtypes, restype) for name, argtypes, restype in windows_types._USER32_PROTOTYPES
    }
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


# ---------------------------------------------------------------------------
# Phase 5 Sprint 1 Task 1 — Win32 prototype and input-error debt tests
# ---------------------------------------------------------------------------


def test_get_window_text_prototypes_declare_hwnd_and_int_restype() -> None:
    """GetWindowTextLengthW and GetWindowTextW declare HWND-first argtypes and c_int restype."""
    # Arrange
    import ctypes
    from ctypes import wintypes

    from taketurn.window.adapters import windows_types

    fake = _make_fake_user32()
    fake.GetWindowTextLengthW = _FakeWin32Func(return_value=0)
    fake.GetWindowTextW = _FakeWin32Func(return_value=0)

    # Act
    windows_types._apply_prototypes(fake, windows_types._USER32_PROTOTYPES)

    # Assert
    assert fake.GetWindowTextLengthW.argtypes == [wintypes.HWND]
    assert fake.GetWindowTextLengthW.argtypes[0] is wintypes.HWND
    assert fake.GetWindowTextLengthW.restype is ctypes.c_int
    assert fake.GetWindowTextW.argtypes == [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    assert fake.GetWindowTextW.argtypes[0] is wintypes.HWND
    assert fake.GetWindowTextW.restype is ctypes.c_int


def test_client_to_screen_prototype_accepts_caller_point() -> None:
    """ClientToScreen prototype accepts the caller's byref POINT and resolves coordinates."""
    # Arrange
    import ctypes
    import types
    from ctypes import wintypes

    from taketurn.window.adapters import windows_input, windows_types

    proto_map = {
        name: (argtypes, restype) for name, argtypes, restype in windows_types._USER32_PROTOTYPES
    }
    argtypes, restype = proto_map["ClientToScreen"]

    class _Point(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    functype = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

    @functype(restype, *argtypes)
    def _client_to_screen(_hwnd: Any, point_addr: Any) -> int:
        pt = ctypes.cast(point_addr, ctypes.POINTER(_Point)).contents
        pt.x += 100
        pt.y += 200
        return 1

    fake = types.SimpleNamespace(ClientToScreen=_client_to_screen)

    # Act
    result = windows_input.client_to_screen_impl(fake, hwnd=1234, x=10, y=20)

    # Assert
    assert "ClientToScreen" in proto_map
    assert len(argtypes) == 2
    assert argtypes[0] is wintypes.HWND
    assert restype is wintypes.BOOL
    assert argtypes[1] is ctypes.c_void_p
    assert result == (110, 220)
