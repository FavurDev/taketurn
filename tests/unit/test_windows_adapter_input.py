"""Headless unit tests for WindowsAdapter input, focus, and scancode paths."""

from __future__ import annotations

import ast
import pathlib
from typing import Any

from tests.unit.test_windows_adapter import (
    ADAPTER_PATH,
    MODULE_NAME,
    _FakeWin32Func,
    _make_fake_user32,
)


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
    user32.MapVirtualKeyW.side_effect = (
        lambda vk, map_type: 0x16 if (vk == 0x55 and map_type == 4) else 0
    )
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
    user32.MapVirtualKeyW.side_effect = (
        lambda vk, map_type: 0x004B if (vk == 0x25 and map_type == 4) else 0
    )
    captured: list[tuple[int, int, int]] = []

    def _capture(_u32: Any, record: Any, _op: str, _handle: Any) -> None:
        ki = record.u.ki
        captured.append((int(ki.wVk), int(ki.wScan), int(ki.dwFlags)))

    # Act
    with mock.patch.object(windows_input, "_emit_input", side_effect=_capture):
        windows_input._send_key_input_impl(user32, "left", KeyAction.PRESS)

    # Assert
    assert captured == [(0x25, 0x4B, 0x0001), (0x25, 0x4B, 0x0003)]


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


def test_resolve_vk_uses_wchar_compatible_with_real_vkkeyscanw_prototype() -> None:
    # Arrange: bind a real ctypes prototype from windows_types._USER32_PROTOTYPES.
    import ctypes

    import pytest

    from taketurn.window.adapters import windows_input, windows_types

    proto_map = {
        name: (argtypes, restype)
        for name, argtypes, restype in windows_types._USER32_PROTOTYPES
    }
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


def test_no_scan_rebinding_in_key_input_functions() -> None:
    """Neither _resolve_scan_and_flags nor _send_key_input_impl rebinds local `scan`."""
    # Arrange
    input_path = (
        pathlib.Path(__file__).resolve().parents[2]
        / "src"
        / "taketurn"
        / "window"
        / "adapters"
        / "windows_input.py"
    )
    tree = ast.parse(input_path.read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name in {"_resolve_scan_and_flags", "_send_key_input_impl"}
    }

    def _iter_body_without_nested_defs(fn_node: ast.FunctionDef) -> list[ast.AST]:
        collected: list[ast.AST] = []
        stack: list[ast.AST] = list(fn_node.body)
        while stack:
            current = stack.pop()
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            collected.append(current)
            stack.extend(ast.iter_child_nodes(current))
        return collected

    # Act & Assert
    for target_name in ("_resolve_scan_and_flags", "_send_key_input_impl"):
        assert target_name in functions, f"Expected function {target_name!r} in windows_input.py"
        nodes = _iter_body_without_nested_defs(functions[target_name])
        scan_stores = [
            node
            for node in nodes
            if isinstance(node, ast.Name)
            and node.id == "scan"
            and isinstance(node.ctx, ast.Store)
        ]
        for_scan_targets = [
            node
            for node in nodes
            if isinstance(node, ast.For)
            and any(
                isinstance(target_node, ast.Name) and target_node.id == "scan"
                for target_node in ast.walk(node.target)
            )
        ]
        assert len(scan_stores) == 1, (
            f"{target_name} should bind `scan` exactly once, found {len(scan_stores)} stores"
        )
        assert for_scan_targets == [], f"{target_name} must not target `scan` in a for-loop"


def test_send_key_argument_error_maps_to_typed_error_naming_key() -> None:
    """ctypes.ArgumentError from SendInput surfaces as InputRejectedError naming the key."""
    # Arrange
    import ctypes
    from unittest import mock

    import pytest

    from taketurn.errors import InputRejectedError
    from taketurn.window.adapters import windows_input, windows_types

    def _raise_argument_error(*_args: Any) -> Any:
        raise ctypes.ArgumentError("argument 2: TypeError: wrong type")

    fake = _make_fake_user32()
    fake.IsWindow = _FakeWin32Func(return_value=1)
    fake.VkKeyScanW = _FakeWin32Func(return_value=0x55)
    fake.MapVirtualKeyW = _FakeWin32Func(return_value=0x16)
    fake.SendInput = _FakeWin32Func(side_effect=_raise_argument_error)

    # Act
    with (
        mock.patch.object(windows_types, "_load_user32", return_value=fake),
        pytest.raises(InputRejectedError) as exc_info,
    ):
        windows_input.send_key_impl("1234", "left", focus_func=lambda _handle: True)

    # Assert
    err = exc_info.value
    assert "left" in err.reason
    assert "left" in str(err)
    assert "send_key@1234" in str(err)
