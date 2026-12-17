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