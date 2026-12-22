"""Linux-marked mocked X11 adapter test suite (Phase 3 Sprint 4 Task 2)."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from taketurn.window.adapters import linux_x11 as linux_x11_module  # type: ignore[attr-defined]

pytestmark = [
    pytest.mark.linux,
    pytest.mark.skipif(
        sys.platform != "linux",
        reason="ENVIRONMENT_LIMITED:platform - Linux X11 tests require a live Linux desktop environment (Windows host)",
    ),
]

ADAPTER_SOURCE = (
    Path(__file__).resolve().parent.parent.parent
    / "src"
    / "taketurn"
    / "window"
    / "adapters"
    / "linux_x11.py"
)

VERDICT_CONTRACT = re.compile(r"DISPLAY=:0.*xvfb-run -a|xvfb-run -a.*DISPLAY=:0", re.DOTALL)


def test_linux_x11_mocked_enumeration_returns_pid_identified_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UT-4.3: mocked _NET_CLIENT_LIST enumeration returns PID-identified windows."""
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.enumerate_client_list.return_value = [
        {"handle": "0x100", "pid": 4242, "title": "Terminal"},
        {"handle": "0x101", "pid": 4243, "title": "Text Editor"},
    ]
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows()
    # Assert
    assert len(windows) == 2
    assert windows[0].process_id == 4242
    assert windows[0].handle == "0x100"
    assert windows[0].title == "Terminal"
    assert windows[1].process_id == 4243
    assert windows[1].handle == "0x101"
    assert windows[1].title == "Text Editor"
    assert all(w.is_visible is True for w in windows)
    # TD-002: the 100x100 stub is gone; the seam must never fabricate it or pid=1.
    assert all((w.client_size.width, w.client_size.height) != (100, 100) for w in windows)
    assert all(w.process_id != 1 for w in windows)
    assert all(w.client_size.width > 0 and w.client_size.height > 0 for w in windows)


def test_linux_x11_mocked_bounds_derives_decoration_delta_from_extents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UT-4.4: mocked _NET_FRAME_EXTENTS derives window bounds from extents."""
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.get_client_rect.return_value = (100, 100, 800, 600)
    fake_x11.get_frame_extents.return_value = {"left": 12, "right": 14, "top": 32, "bottom": 8}
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    pair: Any = adapter.get_bounds("0x100")
    # Assert
    assert (pair.client.x, pair.client.y, pair.client.width, pair.client.height) == (
        100,
        100,
        800,
        600,
    )
    assert (pair.window.x, pair.window.y, pair.window.width, pair.window.height) == (
        88,
        68,
        826,
        640,
    )


def test_linux_x11_mocked_xgetimage_capture_returns_matching_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UT-4.5: mocked XGetImage capture returns matching CapturedImage."""
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1

    def _geometry_effect(display, window, root, x, y, width, height, border, depth):
        root.value = 0
        x.value = 0
        y.value = 0
        width.value = 50
        height.value = 40
        border.value = 0
        depth.value = 24
        return 1

    fake_x11.XGetGeometry.side_effect = _geometry_effect
    fake_x11.XGetImage.return_value = 99999
    fake_xcomposite = mock.MagicMock()
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    monkeypatch.setattr(linux_x11_module, "_load_xcomposite", lambda: fake_xcomposite)
    pixels = b"\x11\x22\x33\xff" * (50 * 40)
    monkeypatch.setattr("ctypes.string_at", mock.MagicMock(return_value=pixels))
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    image = adapter.capture_client_area("0x100")
    # Assert
    assert image.width == 50
    assert image.height == 40
    assert image.stride == 200
    assert image.pixel_format == "BGRA32"
    assert image.backend == "x11_xgetimage"
    assert image.pixels == pixels
    fake_x11.XCloseDisplay.assert_called_with(1)


def test_linux_x11_capture_buffer_read_failure_raises_observation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Edge: pixel-buffer read failure raises ObservationError, never a black frame."""
    # Arrange
    from taketurn.errors import ObservationError

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1

    def _geometry_effect(display, window, root, x, y, width, height, border, depth):
        root.value = 0
        x.value = 0
        y.value = 0
        width.value = 10
        height.value = 10
        border.value = 0
        depth.value = 24
        return 1

    fake_x11.XGetGeometry.side_effect = _geometry_effect
    fake_x11.XGetImage.return_value = 12345
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    monkeypatch.setattr(linux_x11_module, "_load_xcomposite", lambda: mock.MagicMock())
    monkeypatch.setattr("ctypes.string_at", mock.MagicMock(side_effect=OSError("read failed")))
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act / Assert
    with pytest.raises(ObservationError) as exc_info:
        adapter.capture_client_area("0x100")
    assert "x11_xgetimage" in str(exc_info.value)
    assert "pixel buffer read failure" in str(exc_info.value).lower()


def test_linux_x11_ast_imports_are_lazy_and_guarded() -> None:
    """UT-4.2 (housed): no top-level CDLL loads; ctypes only inside functions."""
    # Arrange
    tree = ast.parse(ADAPTER_SOURCE.read_text(encoding="utf-8"), filename=str(ADAPTER_SOURCE))
    # Act
    top_level_loads = [
        node
        for node in tree.body
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr in ("CDLL", "LoadLibrary")
    ]
    ctypes_nodes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "ctypes"
    ]
    inside = {
        id(node)
        for func in [
            n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        for node in ast.walk(func)
    }
    stray = [n for n in ctypes_nodes if id(n) not in inside]
    # Assert
    assert not top_level_loads
    assert not stray


def test_linux_x11_environment_limited_verdict_matches_regex_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UT-4.6 (housed): no X server yields ENVIRONMENT_LIMITED verdict with re-run hints."""
    # Arrange
    from taketurn.errors import ObservationError

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    with pytest.raises(ObservationError) as exc_info:
        adapter.capture_client_area("0x100")
    # Assert
    message = str(exc_info.value)
    assert "ENVIRONMENT_LIMITED" in message
    assert VERDICT_CONTRACT.search(message) is not None
    assert "DISPLAY=:0" in message
    assert "xvfb-run -a" in message


def test_linux_x11_wayland_enumeration_refusal_without_x11_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UT-4.8: Wayland session refuses enumeration with zero X11 calls."""
    # Arrange
    from taketurn.capabilities import Capability
    from taketurn.errors import CapabilityUnavailableError

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    fake_lib = mock.MagicMock()
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_lib)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        adapter.enumerate_windows()
    # Assert
    assert exc_info.value.capability is Capability.ENUMERATE_WINDOWS
    fake_lib.XOpenDisplay.assert_not_called()


def test_linux_x11_td002_title_resolution_prefers_net_wm_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TD-002 (linux-marked): title resolves from _NET_WM_NAME via mocked ctypes."""
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_lib = mock.MagicMock()
    fake_lib.enumerate_client_list.return_value = [
        {"handle": "77", "pid": 321, "title": "Favur 2048", "size": (700, 800)}
    ]
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_lib)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows()
    # Assert
    assert len(windows) == 1
    assert windows[0].title == "Favur 2048"
    assert windows[0].title != windows[0].handle
    # MOCK BOUNDARY: seam double only; ctypes.CDLL never reached.


def test_linux_x11_td002_real_shaped_records_never_stub_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TD-002 (linux-marked): seam records carry real shapes, never 100x100/pid=1."""
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_lib = mock.MagicMock()
    fake_lib.enumerate_client_list.return_value = [
        {"handle": "78", "pid": 999, "title": "Favur 2048", "size": (640, 480)}
    ]
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_lib)
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    windows = adapter.enumerate_windows()
    # Assert
    assert len(windows) == 1
    assert (windows[0].client_size.width, windows[0].client_size.height) == (640, 480)
    assert windows[0].process_id == 999
    assert windows[0].process_id != 1
    # MOCK BOUNDARY: seam double only; ctypes.CDLL never reached.
