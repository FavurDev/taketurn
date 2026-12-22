"""TD-001 behavior-pin tests for LinuxX11Adapter prototypes (Phase 1 Sprint 1).

Headless, no display, no real CDLL. Every test uses fake library recorder
doubles. Pins the DR-005/TD-002 remediated behavior of the production helpers
(_apply_x11_prototypes, _apply_xtst_prototypes, _xwindowattributes_type,
_read_window_property) and the select_adapter linux branch. DR-005.
"""

from __future__ import annotations

from typing import Any
from unittest import mock

import pytest

X11_NAMES = [
    "XOpenDisplay",
    "XCloseDisplay",
    "XDefaultRootWindow",
    "XInternAtom",
    "XGetWindowProperty",
    "XGetGeometry",
    "XGetWindowAttributes",
    "XSetInputFocus",
    "XGetInputFocus",
    "XFlush",
    "XStringToKeysym",
    "XKeysymToKeycode",
    "XDisplayWidth",
    "XDisplayHeight",
    "XGetImage",
]

XTST_NAMES = ["XTestFakeKeyEvent", "XTestFakeMotionEvent", "XTestFakeButtonEvent"]


class _Recorder:
    """Callable recorder exposing settable argtypes/restype."""

    def __init__(self) -> None:
        self.argtypes: Any = None
        self.restype: Any = None
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        handler = getattr(self, "side_effect", None)
        if callable(handler):
            return handler(*args, **kwargs)
        return 0


def _make_fake(names: list[str]) -> Any:
    lib = mock.MagicMock()
    for name in names:
        setattr(lib, name, _Recorder())
    return lib


def test_apply_x11_prototypes_sets_argtypes_and_restype_on_every_function() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _apply_x11_prototypes

    lib = _make_fake(X11_NAMES)
    # Act
    _apply_x11_prototypes(lib)
    # Assert
    for name in X11_NAMES:
        rec = getattr(lib, name)
        assert rec.argtypes is not None, name
        assert rec.restype is not None, name


def test_apply_xtst_prototypes_sets_argtypes_and_restype_on_xtest_functions() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _apply_xtst_prototypes

    lib = _make_fake(XTST_NAMES)
    # Act
    _apply_xtst_prototypes(lib)
    # Assert
    for name in XTST_NAMES:
        rec = getattr(lib, name)
        assert rec.argtypes is not None, name
        assert rec.restype is not None, name


def test_apply_x11_prototypes_is_noop_on_dummy_library() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _DummyDLL, _apply_x11_prototypes

    dummy = _DummyDLL()
    # Act
    result = _apply_x11_prototypes(dummy)
    # Assert
    assert result is None


def test_apply_x11_prototypes_skips_missing_symbol_without_raising() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _apply_x11_prototypes

    lib = _make_fake(["XOpenDisplay", "XFlush"])
    # Act
    result = _apply_x11_prototypes(lib)
    # Assert
    assert result is None
    assert getattr(lib, "XOpenDisplay").argtypes is not None
    assert getattr(lib, "XFlush").argtypes is not None


def test_xgetwindowproperty_argtypes_has_twelve_entries() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _apply_x11_prototypes

    lib = _make_fake(X11_NAMES)
    # Act
    _apply_x11_prototypes(lib)
    # Assert
    assert len(lib.XGetWindowProperty.argtypes) == 12


def test_xwindowattributes_type_is_memoised_and_stable() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _xwindowattributes_type

    # Act
    first = _xwindowattributes_type()
    second = _xwindowattributes_type()
    # Assert
    assert first is second


def test_read_window_property_passes_twelve_positional_arguments() -> None:
    # Arrange
    import ctypes as _ctypes

    from taketurn.window.adapters.linux_x11 import _read_window_property

    lib = _make_fake(X11_NAMES)
    _payload = _ctypes.create_string_buffer(b"\x07" * 64)

    def _effect(*args: Any, **kwargs: Any) -> int:
        actual_type, actual_format, nitems, bytes_after, prop_data = args[7:12]
        actual_type.value = 1
        actual_format.value = 32
        nitems.value = 2
        prop_data.value = _ctypes.addressof(_payload)
        return 0

    lib.XGetWindowProperty.side_effect = _effect  # type: ignore[attr-defined]
    # Act
    _read_window_property(lib, 1, 2, 3)
    # Assert
    assert len(lib.XGetWindowProperty.calls) == 1
    assert len(lib.XGetWindowProperty.calls[0][0]) == 12


def test_read_window_property_returns_none_on_nonzero_status() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _read_window_property

    lib = _make_fake(X11_NAMES)
    lib.XGetWindowProperty.side_effect = lambda *a, **k: 1  # type: ignore[attr-defined]
    # Act
    result = _read_window_property(lib, 1, 2, 3)
    # Assert
    assert result is None


def test_read_window_property_returns_none_when_property_absent() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _read_window_property

    lib = _make_fake(X11_NAMES)

    def _effect(*args: Any, **kwargs: Any) -> int:
        actual_type, actual_format, nitems, bytes_after, prop_data = args[7:12]
        actual_type.value = 0
        actual_format.value = 0
        nitems.value = 0
        prop_data.value = None
        return 0

    lib.XGetWindowProperty.side_effect = _effect  # type: ignore[attr-defined]
    # Act
    result = _read_window_property(lib, 1, 2, 3)
    # Assert
    assert result is None


def test_enumerate_windows_uses_twelve_arg_property_call(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    from taketurn.window.adapters import linux_x11 as mod

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    fake = mock.MagicMock()
    fake.XOpenDisplay.return_value = 1
    fake.XDefaultRootWindow.return_value = 10
    fake.XInternAtom.return_value = 20

    # DR-005/TD-002: _build_window_info gates each window on _read_window_geometry,
    # which fills real ctypes out-params (root,x,y,w,h,border,depth = args[2:9]).
    # A bare MagicMock leaves width at 0 so the window is skipped before its pid
    # read; fill positive geometry (same shape as the _geom helper below).
    def _geom(*args: Any, **kwargs: Any) -> int:
        _root, x, y, w, h, _border, _depth = args[2:9]
        x.value = 100
        y.value = 100
        w.value = 800
        h.value = 600
        return 1

    fake.XGetGeometry.side_effect = _geom
    monkeypatch.setattr(mod, "_load_x11", lambda: fake)
    adapter = mod.LinuxX11Adapter()
    monkeypatch.setattr(
        mod, "_read_window_property_with_format", mock.MagicMock(return_value=(b"\x01" * 8, 32))
    )
    # Act
    result = adapter.enumerate_windows()
    # Assert
    # Remediated enumerate_windows performs 1 _NET_CLIENT_LIST read plus, per
    # window, a title read and a pid read. With 2 windows and title present,
    # that is 1 + 2*2 = 5 property reads. DR-005 / TD-002.
    assert mod._read_window_property_with_format.call_count == 5  # type: ignore[attr-defined]
    assert len(result) == 2


def test_get_bounds_decodes_frame_extents_and_geometry(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    from taketurn.window.adapters import linux_x11 as mod

    monkeypatch.setattr("sys.platform", "linux")
    adapter = mod.LinuxX11Adapter()
    extents = b"".join(int(2).to_bytes(4, "little") for _ in range(4))
    monkeypatch.setattr(mod, "_read_window_property", mock.MagicMock(return_value=extents))
    fake = mock.MagicMock()
    fake.get_client_rect = None
    fake.get_frame_extents = None

    def _geom(*args: Any, **kwargs: Any) -> int:
        root, x, y, w, h, border, depth = args[2:9]
        x.value = 100
        y.value = 100
        w.value = 800
        h.value = 600
        return 1

    fake.XGetGeometry.side_effect = _geom
    fake.XOpenDisplay.return_value = 1
    fake.XInternAtom.return_value = 20
    fake.XCloseDisplay.return_value = 1
    monkeypatch.setattr(mod, "_load_x11", lambda: fake)
    # Act
    pair = adapter.get_bounds("0x100")
    # Assert
    assert pair.client.width == 800
    assert pair.client.height == 600
    assert pair.window.width == 804
    assert pair.window.height == 604
    assert pair.window.x == 100 - 2
    assert pair.window.y == 100 - 2


def test_select_adapter_returns_linux_x11_adapter_on_linux() -> None:
    # Arrange
    from taketurn.window.adapters import select_adapter
    from taketurn.window.adapters.linux_x11 import LinuxX11Adapter

    # Act
    result = select_adapter(platform_override="linux")
    # Assert
    assert result is LinuxX11Adapter


def test_select_adapter_returns_linux_x11_adapter_for_linux2() -> None:
    # Arrange
    from taketurn.window.adapters import select_adapter
    from taketurn.window.adapters.linux_x11 import LinuxX11Adapter

    # Act
    result = select_adapter(platform_override="linux2")
    # Assert
    assert result is LinuxX11Adapter


def test_select_adapter_unknown_platform_raises_taketurn_error() -> None:
    # Arrange
    from taketurn.errors import TakeTurnError
    from taketurn.window.adapters import select_adapter

    # Act / Assert
    with pytest.raises(TakeTurnError):
        select_adapter(platform_override="darwin")


def test_fake_window_adapter_remains_importable() -> None:
    # Arrange
    # Act
    from taketurn.window.adapters.fake import FakeWindowAdapter

    adapter = FakeWindowAdapter()
    # Assert
    assert adapter is not None


def test_no_real_cdll_or_display_is_touched() -> None:
    # Arrange
    import ctypes

    # Act
    with mock.patch.object(ctypes, "CDLL", side_effect=AssertionError("real CDLL must not load")):
        import taketurn.window.adapters.linux_x11 as mod

        adapter = mod.LinuxX11Adapter()
    # Assert
    assert adapter is not None


def test_mock_helper_dispatch_preserved() -> None:
    # Arrange
    from taketurn.window.adapters import linux_x11 as mod

    # Act
    adapter = mod.LinuxX11Adapter()
    names = [n for n in ("enumerate_windows", "get_bounds", "capture") if hasattr(adapter, n)]
    # Assert
    assert names, "LinuxX11Adapter exposes no mock-dispatch entry points"
    for n in names:
        assert callable(getattr(adapter, n)), n


def test_apply_xtst_prototypes_is_noop_on_dummy_library() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _DummyDLL, _apply_xtst_prototypes

    dummy = _DummyDLL()
    # Act
    result = _apply_xtst_prototypes(dummy)
    # Assert
    assert result is None


def test_apply_xtst_prototypes_skips_missing_symbol_without_raising() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _apply_xtst_prototypes

    lib = _make_fake(["XTestFakeKeyEvent"])
    # Act
    result = _apply_xtst_prototypes(lib)
    # Assert
    assert result is None
    assert getattr(lib, "XTestFakeKeyEvent").argtypes is not None


def test_apply_x11_prototypes_is_idempotent() -> None:
    # Arrange
    from taketurn.window.adapters.linux_x11 import _apply_x11_prototypes

    lib = _make_fake(X11_NAMES)
    # Act
    _apply_x11_prototypes(lib)
    first = list(lib.XGetWindowProperty.argtypes)
    _apply_x11_prototypes(lib)
    # Assert
    assert list(lib.XGetWindowProperty.argtypes) == first


def test_select_adapter_win32_path_unchanged() -> None:
    # Arrange
    from taketurn.window.adapters import select_adapter
    from taketurn.window.adapters.windows import WindowsAdapter

    # Act
    result = select_adapter(platform_override="win32")
    # Assert
    assert result is WindowsAdapter


def test_read_window_property_returns_full_long_expanded_payload_for_format32_nitems2() -> None:
    # Arrange — XGetWindowProperty returns c_long elements (8 bytes on LP64, 4 on LLP64)
    # carrying 32-bit values; _read_window_property normalizes each item to 4-byte uint32
    # so callers unpack 4-byte items uniformly across platforms (linux_x11.py:474-497).
    import ctypes as _ctypes
    import struct as _struct

    from taketurn.window.adapters.linux_x11 import _read_window_property

    item_size = _ctypes.sizeof(_ctypes.c_long)
    xid_a = 0x1A00009
    xid_b = 0x0C01234
    raw = xid_a.to_bytes(item_size, "little") + xid_b.to_bytes(item_size, "little")
    expected = _struct.pack("@2I", xid_a, xid_b)
    _payload = _ctypes.create_string_buffer(raw)

    lib = _make_fake(X11_NAMES)

    def _effect(*args: Any, **kwargs: Any) -> int:
        actual_type, actual_format, nitems, _bytes_after, prop_data = args[7:12]
        actual_type.value = 1
        actual_format.value = 32
        nitems.value = 2
        prop_data.value = _ctypes.addressof(_payload)
        return 0

    lib.XGetWindowProperty.side_effect = _effect  # type: ignore[attr-defined]
    # Act
    result = _read_window_property(lib, 1, 2, 3)
    # Assert
    assert result is not None
    assert len(result) == 8, f"Expected 8 normalized bytes, got {len(result)}"
    assert result == expected
