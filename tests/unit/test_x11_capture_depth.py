"""Red-first regression: XGetImage plane_mask must match the queried window depth.

X_GetImage BadMatch (opcode 73) occurs when plane_mask exceeds AllPlanes for
the drawable's depth (e.g. 0xFFFFFFFF on a 24-bit window whose AllPlanes is
0xFFFFFF). The adapter must derive plane_mask from XGetGeometry depth.
"""

from __future__ import annotations

from unittest import mock

import pytest

from taketurn.window.adapters import linux_x11 as linux_x11_module


def _run_capture(monkeypatch: pytest.MonkeyPatch, depth: int) -> int:
    """Arrange a mocked X11 double; Act capture; return the plane_mask passed."""
    # Arrange
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1

    def _geometry_effect(display, window, root, x, y, width, height, border, d):
        root.value = 0
        x.value = 0
        y.value = 0
        width.value = 10
        height.value = 8
        border.value = 0
        d.value = depth
        return 1

    fake_x11.XGetGeometry.side_effect = _geometry_effect
    fake_x11.XGetImage.return_value = 12345
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    monkeypatch.setattr(linux_x11_module, "_load_xcomposite", lambda: mock.MagicMock())
    # Capture reads XImage.data (offset 16) first, then the pixel buffer.
    fake_data_ptr = (0x1000).to_bytes(8, "little")
    monkeypatch.setattr(
        "ctypes.string_at",
        mock.MagicMock(side_effect=[fake_data_ptr, b"\x00" * (10 * 8 * 4)]),
    )
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act
    adapter.capture_client_area("0x100")
    # Assert helper: extract plane_mask (7th positional arg of XGetImage)
    args = fake_x11.XGetImage.call_args[0]
    return int(args[6])


def test_capture_uses_depth_derived_plane_mask_for_24bit(monkeypatch: pytest.MonkeyPatch) -> None:
    """24-bit window must receive plane_mask 0xFFFFFF, not 0xFFFFFFFF."""
    # Arrange / Act
    mask = _run_capture(monkeypatch, 24)
    # Assert
    assert mask == 0xFFFFFF, f"Expected 0xFFFFFF for depth 24, got {mask:#x}"


def test_capture_uses_all_planes_for_32bit(monkeypatch: pytest.MonkeyPatch) -> None:
    """32-bit window keeps full 0xFFFFFFFF plane_mask."""
    # Arrange / Act
    mask = _run_capture(monkeypatch, 32)
    # Assert
    assert mask == 0xFFFFFFFF, f"Expected 0xFFFFFFFF for depth 32, got {mask:#x}"


def _run_capture_with_placement(
    monkeypatch: pytest.MonkeyPatch,
    client_w: int,
    client_h: int,
    placement: tuple[int, int, int, int] | None,
    root_w: int,
    root_h: int,
    region: tuple[int, int, int, int] | None = None,
) -> tuple[int, int, int, int]:
    """Arrange mocked geometry+placement; Act capture; return XGetImage rect."""
    # Arrange
    from taketurn.window.models import Bounds, CoordinateSpace

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1
    fake_x11.XGetWindowAttributes.return_value = 0

    def _geometry_effect(display, window, root, x, y, width, height, border, d):
        if int(window) == 99:
            root.value = 0
            x.value = 0
            y.value = 0
            width.value = root_w
            height.value = root_h
        else:
            root.value = 99
            x.value = 0
            y.value = 0
            width.value = client_w
            height.value = client_h
        border.value = 0
        d.value = 24
        return 1

    fake_x11.XGetGeometry.side_effect = _geometry_effect
    fake_x11.XGetImage.return_value = 12345
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    monkeypatch.setattr(linux_x11_module, "_load_xcomposite", lambda: mock.MagicMock())
    monkeypatch.setattr(linux_x11_module, "_read_window_geometry", lambda *a: placement)
    captured: dict[str, int] = {}

    def _fake_string_at(ptr: int, size: int) -> bytes:
        if size == 8:
            return (0x1000).to_bytes(8, "little")
        captured["size"] = size
        return b"\x00" * size

    monkeypatch.setattr("ctypes.string_at", mock.MagicMock(side_effect=_fake_string_at))
    adapter = linux_x11_module.LinuxX11Adapter()
    bounds = None
    if region is not None:
        bounds = Bounds(
            x=region[0],
            y=region[1],
            width=region[2],
            height=region[3],
            space=CoordinateSpace.CLIENT,
        )
    # Act
    adapter.capture_client_area("0x100", bounds)
    # Assert helper: extract rect args (x, y, w, h)
    args = fake_x11.XGetImage.call_args[0]
    return (int(args[2]), int(args[3]), int(args[4]), int(args[5]))


def test_capture_clamps_to_visible_intersection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Asserted clamp: 700x800 at (162,7) on 1024x768 root -> (0,0,700,761)."""
    # Arrange / Act
    rect = _run_capture_with_placement(monkeypatch, 700, 800, (700, 800, 162, 7), 1024, 768)
    # Assert
    assert rect == (0, 0, 700, 761), f"Expected clamped (0,0,700,761), got {rect}"


def test_capture_clamps_negative_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    """Negative-origin region intersects to a non-widened visible rect."""
    # Arrange / Act
    rect = _run_capture_with_placement(
        monkeypatch, 700, 800, (700, 800, 0, 0), 1024, 768, (-50, -20, 200, 100)
    )
    # Assert
    assert rect == (0, 0, 150, 80), f"Expected (0,0,150,80), got {rect}"


def test_capture_fully_off_screen_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fully off-screen window raises honest ObservationError."""
    # Arrange
    from taketurn.errors import ObservationError

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake_x11 = mock.MagicMock()
    fake_x11.XOpenDisplay.return_value = 1
    fake_x11.XGetWindowAttributes.return_value = 0

    def _geometry_effect(display, window, root, x, y, width, height, border, d):
        root.value = 99
        x.value = 0
        y.value = 0
        width.value = 700
        height.value = 800
        border.value = 0
        d.value = 24
        return 1

    def _root_effect(display, window, root, x, y, width, height, border, d):
        root.value = 0
        x.value = 0
        y.value = 0
        width.value = 1024
        height.value = 768
        border.value = 0
        d.value = 24
        return 1

    fake_x11.XGetGeometry.side_effect = [_geometry_effect, _root_effect]
    monkeypatch.setattr(linux_x11_module, "_load_x11", lambda: fake_x11)
    monkeypatch.setattr(linux_x11_module, "_load_xcomposite", lambda: mock.MagicMock())
    monkeypatch.setattr(
        linux_x11_module,
        "_read_window_geometry",
        lambda *a: (700, 800, 2000, 2000),
    )
    adapter = linux_x11_module.LinuxX11Adapter()
    # Act / Assert
    with pytest.raises(ObservationError):
        adapter.capture_client_area("0x100")


def test_plane_mask_helper_values() -> None:
    """_plane_mask_for_depth derives AllPlanes for common depths."""
    # Arrange / Act / Assert
    assert linux_x11_module._plane_mask_for_depth(24) == 0xFFFFFF
    assert linux_x11_module._plane_mask_for_depth(32) == 0xFFFFFFFF
    assert linux_x11_module._plane_mask_for_depth(0) == 0xFFFFFFFF
