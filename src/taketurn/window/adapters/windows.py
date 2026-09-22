"""Windows Win32 adapter facade (Phase 3 Sprint 4 Task 7; split Phase 4 Sprint 1 Task 5).

Slim re-export facade over sibling submodules; every symbol delegates to
its submodule impl. All native libraries load lazily inside functions.

# CHANGELOG:
# - Phase 3 Sprint 4 Task 7: Created WindowsAdapter Win32 ctypes adapter.
# - Phase 4 Sprint 1 Task 5: Decomposed into sibling submodules; facade retained.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from taketurn.window.adapters.base import AdapterCapabilityProfile, BoundsPair
from taketurn.window.adapters.base import WindowAdapterError, WindowPlatformAdapter
from taketurn.window.models import Bounds, CapturedImage, MonitorInfo, WindowInfo, WindowSelector

from . import windows_bounds as _bounds
from . import windows_capture as _capture
from . import windows_enumeration as _enum
from . import windows_input as _input
from . import windows_types as _types

_BACKEND = "win32_gdi"


class _DummyDLL(_types._DummyDLL):
    """Fallback when a native library cannot load; every call raises OSError."""


def _load_user32() -> Any:
    """Load user32 lazily; return _DummyDLL off Windows."""
    return _types._load_user32()


def _load_gdi32() -> Any:
    """Load gdi32 lazily; return _DummyDLL off Windows."""
    return _types._load_gdi32()


def _is_elevated_handle(handle: object) -> bool:
    """Check whether a handle names an elevated target (ADR-306 refusal marker)."""
    return _types._is_elevated_handle(handle)


def _refuse_elevated(operation: str) -> None:
    """Raise CapabilityUnavailableError naming elevated_target_input."""
    return _types._refuse_elevated(operation)


def _is_accelerated_request(kwargs: Mapping[str, Any]) -> bool:
    """Check whether kwargs request an accelerated capture surface."""
    return _types._is_accelerated_request(kwargs)


def _refuse_accelerated(operation: str) -> None:
    """Raise CapabilityUnavailableError naming capture_accelerated."""
    return _types._refuse_accelerated(operation)


def _parse_hwnd(handle: object) -> int:
    """Parse a window handle string to an HWND integer."""
    return _types._parse_hwnd(handle)


def _not_found(handle: object, reason: str) -> Any:
    """Build a WindowNotFoundError matching the taketurn.errors contract."""
    return _types._not_found(handle, reason)


def _rejected(operation: str, handle: object | None, reason: str) -> Any:
    """Build an InputRejectedError matching the taketurn.errors contract."""
    return _types._rejected(operation, handle, reason)


def _coerce_point(point: object) -> tuple[int, int]:
    """Coerce a point-like value to an (x, y) integer pair."""
    return _types._coerce_point(point)


def _coerce_key_action(action: object) -> Any:
    """Coerce an action-like value to KeyAction, defaulting to PRESS."""
    return _types._coerce_key_action(action)


def _coerce_pointer_action(action: object) -> Any:
    """Coerce an action-like value to PointerAction, defaulting to CLICK."""
    return _types._coerce_pointer_action(action)


class WindowsAdapter:
    """Windows Win32 adapter over lazy guarded ctypes.

    Structural implementation of the WindowPlatformAdapter Protocol.
    Stateless: holds no window handle between calls. Never-raise methods
    (is_alive, is_renderable, focus_once) return False on failure; fallible
    methods raise typed taketurn.errors.
    """

    def capability_profile(self) -> AdapterCapabilityProfile:
        """Return the adapter honesty profile; never raises."""
        return _enum.build_windows_capability_profile()

    def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
        """List visible windows matching the selector."""
        return _enum.enumerate_windows_impl(selector)

    def _matches(self, info: WindowInfo, selector: WindowSelector | None) -> bool:
        """Check whether a window matches the selector."""
        return _enum.match_window_selector(info, selector)

    def get_bounds(self, handle: str) -> BoundsPair:
        """Return client and window bounds for a handle."""
        return _bounds.get_bounds_impl(handle)

    def is_alive(self, handle: str) -> bool:
        """Check whether a handle names a live window; never raises."""
        return _bounds.is_alive_impl(handle)

    def is_renderable(self, handle: str) -> bool:
        """Check whether a window is visible and not iconic; never raises."""
        return _bounds.is_renderable_impl(handle)

    def focus_once(self, handle: str) -> bool:
        """Attempt a single foreground focus; never raises (GetAncestor root resolution lives in the impl)."""
        return _input.focus_once_impl(handle)

    def send_key(self, handle: str, key: str = "", action: object = None, **kwargs: Any) -> None:
        """Send one key action via SendInput."""
        return _input.send_key_impl(handle, key, action, self.focus_once, **kwargs)

    def _send_key_input(self, user32: Any, key: str, action: Any) -> None:
        """Dispatch key INPUT records via SendInput."""
        return _input._send_key_input_impl(user32, key, action)

    def _resolve_vk(self, user32: Any, key: str) -> int | None:
        """Resolve a key name to a virtual-key code."""
        return _input.resolve_vk(user32, key)

    def send_pointer(
        self,
        handle: str,
        point: object = None,
        action: object = None,
        button: str = "left",
        scroll_delta: int = 0,
        **kwargs: Any,
    ) -> None:
        """Send one pointer action via SendInput with pre-dispatch bounds check."""
        return _input.send_pointer_impl(
            handle, point, action, button, scroll_delta, self.get_bounds, self.focus_once, **kwargs
        )

    def _client_to_screen(self, user32: Any, hwnd: int, x: int, y: int) -> tuple[int, int]:
        """Convert a client point to screen coordinates."""
        return _input.client_to_screen_impl(user32, hwnd, x, y)

    def _send_mouse_input(
        self, user32: Any, x: int, y: int, action: Any, button: str, scroll_delta: int
    ) -> None:
        """Dispatch mouse INPUT records via SendInput."""
        return _input._send_mouse_input_impl(user32, x, y, action, button, scroll_delta)

    def capture_client_area(
        self, handle: str, region: Bounds | None = None, **kwargs: Any
    ) -> CapturedImage:
        """Capture the client area via the GDI BitBlt chain."""
        return _capture.capture_client_area_impl(handle, region, self.get_bounds, **kwargs)

    def _capture_gdi(self, hwnd: int, handle: str, region: Bounds | None) -> tuple[bytes, int, int]:
        """Run the GDI capture chain and return raw BGRA32 bytes."""
        return _capture.capture_gdi_impl(hwnd, handle, region, self.get_bounds)

    def dpi_scale(self, handle: str) -> float:
        """Return the DPI scale for a window; 1.0 when unavailable."""
        return _bounds.dpi_scale_impl(handle)

    def monitor_of(self, handle: str) -> MonitorInfo:
        """Return the owning monitor for a window."""
        return _bounds.monitor_of_impl(handle, self.dpi_scale)

    def desired_error_type(self) -> type[Exception]:
        """Return the base error class desired by this adapter backend."""
        return WindowAdapterError

    def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
        """Spawn a derived error class combining WindowAdapterError and origin."""
        return type(
            f"WindowsAdapterError_{origin_type.__name__}",
            (WindowAdapterError, origin_type),
            {},
        )


def _assert_protocol_shape() -> None:
    """Reference the protocol so structural drift is caught at import time."""
    _ = WindowPlatformAdapter
