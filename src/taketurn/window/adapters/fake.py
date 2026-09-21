"""Scriptable in-memory window platform adapter (Phase 3 Sprint 1 Task 4).

Structural conformance to WindowPlatformAdapter; no runtime inheritance,
no OS calls, no platform libraries.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 4: Created FakeWindowAdapter and FakeDispatchRecord.

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field

from taketurn.errors import InputRejectedError, WindowNotFoundError
from taketurn.window.adapters.base import (
    AdapterCapabilityProfile,
    BoundsPair,
    KeyAction,
    PointerAction,
    ScreenPoint,
    WindowAdapterError,
)
from taketurn.window.models import (
    Bounds,
    CapturedImage,
    CoordinateSpace,
    MonitorInfo,
    WindowInfo,
    WindowSelector,
)


@dataclass(frozen=True)
class FakeDispatchRecord:
    """One timestamped adapter operation record.

    Args:
        timestamp: Monotonic timestamp of the call.
        operation: Name of the method called.
        handle: Target window handle, if any.
        arguments: Mapping of call arguments.
    """

    timestamp: float
    operation: str
    handle: str | None
    arguments: Mapping[str, object] = field(default_factory=dict)


def _default_monitor() -> MonitorInfo:
    """Return the default monitor for scripted windows."""
    return MonitorInfo(
        monitor_id="m0",
        bounds=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
    )


def _default_profile() -> AdapterCapabilityProfile:
    """Return the default fake capability profile."""
    return AdapterCapabilityProfile(platform="windows", backend="fake", records={})


class FakeWindowAdapter:
    """Scriptable in-memory adapter conforming structurally to WindowPlatformAdapter."""

    def __init__(
        self,
        initial_profile: AdapterCapabilityProfile | None = None,
        initial_windows: list[WindowInfo] | None = None,
    ) -> None:
        """Initialise empty topology with optional profile and windows."""
        self._windows: dict[str, WindowInfo] = {}
        self._bounds: dict[str, BoundsPair] = {}
        self._dpi_scales: dict[str, float] = {}
        self._monitors: dict[str, MonitorInfo] = {}
        self._dispatch_log: list[FakeDispatchRecord] = []
        self._focus_refusals: set[str] = set()
        self._capture_modes: dict[str, str] = {}
        self._last_captures: dict[str, CapturedImage] = {}
        self._profile: AdapterCapabilityProfile = (
            initial_profile if initial_profile is not None else _default_profile()
        )
        self._desired_error_type: type[Exception] = WindowAdapterError
        if initial_windows:
            for info in initial_windows:
                client = Bounds(x=0, y=0, width=100, height=100, space=CoordinateSpace.CLIENT)
                window = Bounds(x=0, y=0, width=120, height=130, space=CoordinateSpace.SCREEN)
                self._windows[info.handle] = info
                self._bounds[info.handle] = BoundsPair(client=client, window=window)
                self._dpi_scales[info.handle] = 1.0
                self._monitors[info.handle] = _default_monitor()

    def _record_dispatch(self, operation: str, handle: str | None, **kwargs: object) -> None:
        """Append a timestamped dispatch record."""
        now = time.monotonic()
        self._dispatch_log.append(
            FakeDispatchRecord(
                timestamp=now,
                operation=operation,
                handle=handle,
                arguments=dict(kwargs),
            )
        )

    def dispatch_log(self) -> list[FakeDispatchRecord]:
        """Return a copy of the dispatch log.

        Returns:
            Ordered copy of recorded dispatch records.
        """
        return list(self._dispatch_log)

    def clear_dispatch_log(self) -> None:
        """Clear the dispatch log."""
        self._dispatch_log.clear()

    def add_window(
        self,
        info: WindowInfo,
        bounds: BoundsPair,
        dpi: float = 1.0,
        monitor: MonitorInfo | None = None,
    ) -> None:
        """Script a window into the topology."""
        self._windows[info.handle] = info
        self._bounds[info.handle] = bounds
        self._dpi_scales[info.handle] = dpi
        self._monitors[info.handle] = monitor if monitor is not None else _default_monitor()

    def remove_window(self, handle: str) -> None:
        """Remove a window from the topology."""
        self._windows.pop(handle, None)
        self._bounds.pop(handle, None)
        self._dpi_scales.pop(handle, None)
        self._monitors.pop(handle, None)

    def rename_window(self, handle: str, new_title: str) -> None:
        """Rename a scripted window."""
        if handle in self._windows:
            current = self._windows[handle]
            self._windows[handle] = WindowInfo(
                handle=current.handle,
                process_id=current.process_id,
                process_name=current.process_name,
                title=new_title,
                client_size=current.client_size,
                is_visible=current.is_visible,
                is_minimized=current.is_minimized,
            )

    def mutate_bounds(self, handle: str, new_bounds: BoundsPair) -> None:
        """Replace the bounds of a scripted window."""
        if handle in self._bounds:
            self._bounds[handle] = new_bounds

    def capability_profile(self) -> AdapterCapabilityProfile:
        """Return the configured capability profile."""
        self._record_dispatch("capability_profile", None)
        return self._profile

    def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
        """List scripted windows matching the selector."""
        self._record_dispatch("enumerate_windows", None, selector=selector)
        if selector is None:
            return list(self._windows.values())
        result: list[WindowInfo] = []
        for window in self._windows.values():
            if selector.handle is not None and window.handle != selector.handle:
                continue
            if selector.process_id is not None and window.process_id != selector.process_id:
                continue
            if selector.title_contains is not None and (
                window.title is None or selector.title_contains not in window.title
            ):
                continue
            if selector.process_name is not None and window.process_name != selector.process_name:
                continue
            result.append(window)
        return result

    def get_bounds(self, handle: str) -> BoundsPair:
        """Return scripted bounds; raises WindowNotFoundError when stale."""
        self._record_dispatch("get_bounds", handle)
        if handle not in self._bounds:
            raise WindowNotFoundError(handle=handle)
        return self._bounds[handle]

    def is_alive(self, handle: str) -> bool:
        """Report handle liveness; never raises."""
        self._record_dispatch("is_alive", handle)
        return handle in self._windows

    def is_renderable(self, handle: str) -> bool:
        """Report render readiness; never raises."""
        self._record_dispatch("is_renderable", handle)
        if handle not in self._windows:
            return False
        window = self._windows[handle]
        return window.is_visible and not window.is_minimized

    def focus_once(self, handle: str) -> bool:
        """Attempt focus once; False for refusals and unknown handles."""
        self._record_dispatch("focus_once", handle)
        if handle in self._focus_refusals:
            return False
        if handle not in self._windows:
            return False
        return True

    def send_key(self, handle: str, key: str, action: KeyAction) -> None:
        """Send one key action; raises on stale handle or invalid key."""
        self._record_dispatch("send_key", handle, key=key, action=action)
        if handle not in self._windows:
            raise WindowNotFoundError(handle=handle)
        if key == "INVALID_KEY":
            raise InputRejectedError(key_repr=key, reason="unmappable")

    def send_pointer(
        self,
        handle: str,
        point: ScreenPoint,
        action: PointerAction,
        button: str | None = None,
        scroll_delta: int = 0,
    ) -> None:
        """Send one pointer action; raises on stale handle."""
        self._record_dispatch(
            "send_pointer",
            handle,
            point=point,
            action=action,
            button=button,
            scroll_delta=scroll_delta,
        )
        if handle not in self._windows:
            raise WindowNotFoundError(handle=handle)

    def capture_client_area(self, handle: str, region: Bounds | None = None) -> CapturedImage:
        """Synthesize a client-area capture per the scripted mode."""
        self._record_dispatch("capture_client_area", handle, region=region)
        if handle not in self._windows:
            raise WindowNotFoundError(handle=handle)
        mode = self._capture_modes.get(handle, "NORMAL")
        bounds = self._bounds[handle]
        width = bounds.client.width
        height = bounds.client.height
        stride = width * 4
        if mode == "BLACK":
            pixels = bytes(width * height * 4)
        elif mode == "STALE" and handle in self._last_captures:
            return self._last_captures[handle]
        else:
            seed = sum(ord(c) for c in handle) + width * 31 + height * 17
            pixels = bytes(((seed + i) % 255) + 1 for i in range(width * height * 4))
        img = CapturedImage(
            width=width,
            height=height,
            stride=stride,
            pixel_format="BGRA32",
            pixels=pixels,
            backend="fake",
            captured_at_ms=int(time.monotonic() * 1000),
            cost_ms=1.0,
        )
        self._last_captures[handle] = img
        return img

    def dpi_scale(self, handle: str) -> float:
        """Return scripted DPI scale; raises WindowNotFoundError when stale."""
        self._record_dispatch("dpi_scale", handle)
        if handle not in self._dpi_scales:
            raise WindowNotFoundError(handle=handle)
        return self._dpi_scales[handle]

    def monitor_of(self, handle: str) -> MonitorInfo:
        """Return scripted monitor; raises WindowNotFoundError when stale."""
        self._record_dispatch("monitor_of", handle)
        if handle not in self._monitors:
            raise WindowNotFoundError(handle=handle)
        return self._monitors[handle]

    def desired_error_type(self) -> type[Exception]:
        """Return the base error class desired by this adapter backend.

        Note: Runtime exception wrapping flows exclusively through
        ``spawn_error_type`` per Directive 25. This accessor is
        informational only and has no derivation effect.

        Returns:
            Configured base error class.
        """
        return self._desired_error_type

    def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
        """Spawn a derived error class combining WindowAdapterError and origin_type."""
        return type(
            f"WindowAdapterError_{origin_type.__name__}",
            (WindowAdapterError, origin_type),
            {},
        )

    def script_focus_refusal(self, handle: str, refuse: bool = True) -> None:
        """Script focus refusal for a handle.

        Args:
            handle: Target window handle.
            refuse: True to refuse focus, False to clear refusal.
        """
        if refuse:
            self._focus_refusals.add(handle)
        else:
            self._focus_refusals.discard(handle)

    def script_capture_mode(self, handle: str, mode: str) -> None:
        """Script the capture synthesis mode for a handle.

        Args:
            handle: Target window handle.
            mode: One of NORMAL, BLACK, or STALE.

        Raises:
            ValueError: If mode is not a known synthesis mode.
        """
        if mode not in ("NORMAL", "BLACK", "STALE"):
            raise ValueError(f"mode must be one of ('NORMAL', 'BLACK', 'STALE'), got {mode!r}")
        self._capture_modes[handle] = mode

    def set_capability_profile(self, profile: AdapterCapabilityProfile) -> None:
        """Replace the capability profile.

        Args:
            profile: Replacement capability profile.
        """
        self._profile = profile

    def set_desired_error_type(self, err_type: type[Exception]) -> None:
        """Configure the desired base error type.

        Note: Runtime exception wrapping flows exclusively through
        ``spawn_error_type`` per Directive 25. This setter only affects
        what ``desired_error_type`` reports; it does not change derivation.

        Args:
            err_type: Base error class reported by desired_error_type.
        """
        self._desired_error_type = err_type
