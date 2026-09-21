"""Window session target bridging the window runtime into the session substrate.

Conforms structurally to SessionTarget without runtime inheritance.

Public interface:
    format_window_target_key: build an ADR-304 target key string.
    parse_window_target_key: decompose an ADR-304 target key.
    WindowSessionTarget: SessionTarget implementation backed by WindowRegistry.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 6: Created WindowSessionTarget with ADR-304 keys.

from __future__ import annotations

from collections.abc import Mapping
from typing import cast

from taketurn.errors import TakeTurnError
from taketurn.models import SessionId
from taketurn.window.adapters.base import (
    KeyAction,
    PointerAction,
    ScreenPoint,
    WindowPlatformAdapter,
    wrap_adapter_error,
)
from taketurn.window.models import Bounds
from taketurn.window.registry import WindowRegistry


def format_window_target_key(platform: str, pid: int, handle: str) -> str:
    """Format an ADR-304 window target key string.

    Args:
        platform: Platform name ('win32', 'linux', etc.).
        pid: Process identifier (positive int).
        handle: Platform window handle string.

    Returns:
        Formatted target key 'window:{platform}:{pid}:{handle}'.

    Raises:
        ValueError: If platform/handle are empty or pid is not positive.
    """
    if not isinstance(platform, str) or not platform:
        raise ValueError("platform must be a non-empty string")
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise ValueError("pid must be a positive integer")
    if not isinstance(handle, str) or not handle:
        raise ValueError("handle must be a non-empty string")
    return "window:" + platform + ":" + str(pid) + ":" + handle


def parse_window_target_key(target_key: str) -> tuple[str, int, str]:
    """Parse an ADR-304 window target key into components.

    Args:
        target_key: String in format 'window:{platform}:{pid}:{handle}'.

    Returns:
        Tuple of (platform, pid, handle).

    Raises:
        ValueError: If target_key does not match the ADR-304 schema.
    """
    if not isinstance(target_key, str) or not target_key:
        raise ValueError("target_key must be a non-empty string")
    parts = target_key.split(":")
    if len(parts) != 4:
        raise ValueError(
            "target_key must have format 'window:{platform}:{pid}:{handle}', got " + target_key
        )
    if parts[0] != "window":
        raise ValueError("target_key prefix must be 'window', got " + parts[0])
    _, platform, raw_pid, handle = parts
    if not platform:
        raise ValueError("target_key platform must not be empty")
    try:
        pid = int(raw_pid)
    except ValueError:
        raise ValueError("target_key pid must be an integer, got " + raw_pid) from None
    if pid <= 0:
        raise ValueError("target_key pid must be positive, got " + str(pid))
    if not handle:
        raise ValueError("target_key handle must not be empty")
    return (platform, pid, handle)


def _bounds_to_dict(bounds: Bounds) -> dict[str, object]:
    """Convert Bounds to a plain mapping."""
    return {
        "x": bounds.x,
        "y": bounds.y,
        "width": bounds.width,
        "height": bounds.height,
        "space": bounds.space.value,
    }


class WindowSessionTarget:
    """SessionTarget implementation backed by WindowRegistry and WindowPlatformAdapter.

    Conforms structurally to SessionTarget protocol without runtime inheritance.
    """

    def __init__(
        self,
        session_id: SessionId,
        platform: str,
        pid: int,
        handle: str,
        registry: WindowRegistry,
        adapter: WindowPlatformAdapter,
        required_caps: frozenset[str] | None = None,
    ) -> None:
        """Initialize target with identity components, registry, and adapter.

        Args:
            session_id: Owning session identifier; must be a non-empty string.
            platform: Platform label embedded in the ADR-304 target key.
            pid: Owning process id; must be a positive integer (bools rejected).
            handle: Window handle bound to this session.
            registry: WindowRegistry used for ownership resolution.
            adapter: WindowPlatformAdapter used for dispatch.
            required_caps: Explicit capability set, or None to derive from
                the adapter capability profile.

        Raises:
            ValueError: If any identity component or dependency is invalid.
        """
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id must be a non-empty SessionId")
        if not isinstance(platform, str) or not platform:
            raise ValueError("platform must be a non-empty string")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            raise ValueError("pid must be a positive integer")
        if not isinstance(handle, str) or not handle:
            raise ValueError("handle must be a non-empty string")
        if not isinstance(registry, WindowRegistry):
            raise ValueError("registry must be a WindowRegistry")
        if not isinstance(adapter, WindowPlatformAdapter):
            raise ValueError("adapter must conform to WindowPlatformAdapter")
        self._session_id: SessionId = session_id
        self._platform: str = platform
        self._pid: int = pid
        self._handle: str = handle
        self._registry: WindowRegistry = registry
        self._adapter: WindowPlatformAdapter = adapter
        self._required_caps: frozenset[str] | None = (
            frozenset(required_caps) if required_caps is not None else None
        )
        self._target_key: str = format_window_target_key(platform, pid, handle)
        self._released: bool = False

    def target_key(self) -> str:
        """Return ADR-304 stable target key.

        Returns:
            Cached key string in 'window:{platform}:{pid}:{handle}' form.
        """
        return self._target_key

    def required_capabilities(self) -> frozenset[str]:
        """Return derived or explicit required capabilities set.

        Returns:
            Explicit set when provided at construction, else the frozenset
            of capability values whose profile record is available.
        """
        if self._required_caps is not None:
            return self._required_caps
        profile = self._adapter.capability_profile()
        caps: set[str] = set()
        for capability, record in profile.records.items():
            if record.available is True:
                caps.add(capability.value)
        return frozenset(caps)

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        """Execute op through registry and adapter with zero-dispatch refusal.

        Supported ops: get_bounds, refresh_bounds, is_alive, is_renderable,
        focus_once, capture_client_area, key_press, key_down, key_up,
        type_text, hotkey, click, double_click, move, pointer_down,
        pointer_up, drag, scroll.

        Args:
            op: Operation name (focus, key, pointer, capture, bounds, monitor).
            payload: Operation arguments forwarded to the registry or adapter.

        Returns:
            Plain mapping result produced by the registry or adapter.

        Raises:
            RuntimeError: If the target was already released.
            WindowOwnershipError: If the session binding is missing or foreign.
            WindowNotFoundError: If the bound window no longer exists.
            ValueError: If op is not a supported operation name.
            TakeTurnError: Adapter-derived error carrying the origin.
        """
        if self._released:
            raise RuntimeError("Cannot execute operation on released WindowSessionTarget")
        self._registry.resolve(session_id=self._session_id, handle=self._handle)
        if op == "get_bounds":
            try:
                pair = self._adapter.get_bounds(handle=self._handle)
                return {
                    "client": _bounds_to_dict(pair.client),
                    "window": _bounds_to_dict(pair.window),
                }
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "refresh_bounds":
            try:
                updated = self._registry.refresh_bounds(session_id=self._session_id)
                return {
                    "client": _bounds_to_dict(updated.client_bounds),
                    "window": _bounds_to_dict(updated.window_bounds),
                    "decoration_dx": updated.decoration.dx,
                    "decoration_dy": updated.decoration.dy,
                }
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "is_alive":
            try:
                return {"alive": self._adapter.is_alive(handle=self._handle)}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "is_renderable":
            try:
                return {"renderable": self._adapter.is_renderable(handle=self._handle)}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "focus_once":
            try:
                return {"focused": self._adapter.focus_once(handle=self._handle)}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "capture_client_area":
            region = cast("Bounds | None", payload.get("region", None))
            try:
                img = self._adapter.capture_client_area(handle=self._handle, region=region)
                return {
                    "width": img.width,
                    "height": img.height,
                    "stride": img.stride,
                    "pixel_format": img.pixel_format,
                    "pixels": img.pixels,
                    "backend": img.backend,
                    "captured_at_ms": img.captured_at_ms,
                    "cost_ms": img.cost_ms,
                }
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "key_press":
            key = payload.get("key")
            if not isinstance(key, str) or not key:
                raise ValueError("key must be a non-empty string")
            try:
                self._adapter.send_key(handle=self._handle, key=key, action=KeyAction.PRESS)
                return {"dispatched": "key_press"}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "key_down":
            key = payload.get("key")
            if not isinstance(key, str) or not key:
                raise ValueError("key must be a non-empty string")
            try:
                self._adapter.send_key(handle=self._handle, key=key, action=KeyAction.DOWN)
                return {"dispatched": "key_down"}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "key_up":
            key = payload.get("key")
            if not isinstance(key, str) or not key:
                raise ValueError("key must be a non-empty string")
            try:
                self._adapter.send_key(handle=self._handle, key=key, action=KeyAction.UP)
                return {"dispatched": "key_up"}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "type_text":
            text = payload.get("text")
            if not isinstance(text, str):
                raise ValueError("text must be a string")
            try:
                for char in text:
                    self._adapter.send_key(handle=self._handle, key=char, action=KeyAction.PRESS)
                return {"dispatched": "type_text", "length": len(text)}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "hotkey":
            keys = payload.get("keys")
            if not isinstance(keys, (list, tuple)) or len(keys) == 0:
                raise ValueError("keys must be a non-empty sequence of strings")
            try:
                for key in keys:
                    self._adapter.send_key(handle=self._handle, key=str(key), action=KeyAction.DOWN)
                for key in reversed(list(keys)):
                    self._adapter.send_key(handle=self._handle, key=str(key), action=KeyAction.UP)
                return {"dispatched": "hotkey", "keys": list(keys)}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op in ("click", "double_click", "move", "pointer_down", "pointer_up"):
            x = payload.get("x", 0)
            y = payload.get("y", 0)
            if (
                isinstance(x, bool)
                or not isinstance(x, int)
                or isinstance(y, bool)
                or not isinstance(y, int)
            ):
                raise ValueError("x and y must be integers")
            pt = ScreenPoint(x=int(x), y=int(y))
            button = payload.get("button", "left")
            pointer_action = {
                "click": PointerAction.CLICK,
                "double_click": PointerAction.DOUBLE_CLICK,
                "move": PointerAction.MOVE,
                "pointer_down": PointerAction.DOWN,
                "pointer_up": PointerAction.UP,
            }[op]
            try:
                self._adapter.send_pointer(
                    handle=self._handle, point=pt, action=pointer_action, button=str(button)
                )
                return {"dispatched": op}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "drag":
            start_x = payload.get("start_x")
            start_y = payload.get("start_y")
            end_x = payload.get("end_x")
            end_y = payload.get("end_y")
            for coord in (start_x, start_y, end_x, end_y):
                if isinstance(coord, bool) or not isinstance(coord, int):
                    raise ValueError("drag coordinates must be integers")
            start_pt = ScreenPoint(x=int(cast(int, start_x)), y=int(cast(int, start_y)))
            end_pt = ScreenPoint(x=int(cast(int, end_x)), y=int(cast(int, end_y)))
            button = payload.get("button", "left")
            try:
                self._adapter.send_pointer(
                    handle=self._handle, point=start_pt, action=PointerAction.MOVE
                )
                self._adapter.send_pointer(
                    handle=self._handle,
                    point=start_pt,
                    action=PointerAction.DOWN,
                    button=str(button),
                )
                self._adapter.send_pointer(
                    handle=self._handle, point=end_pt, action=PointerAction.MOVE
                )
                self._adapter.send_pointer(
                    handle=self._handle, point=end_pt, action=PointerAction.UP, button=str(button)
                )
                return {"dispatched": "drag"}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        if op == "scroll":
            x = payload.get("x", 0)
            y = payload.get("y", 0)
            delta = payload.get("delta", 0)
            for coord in (x, y, delta):
                if isinstance(coord, bool) or not isinstance(coord, int):
                    raise ValueError("x, y and delta must be integers")
            pt = ScreenPoint(x=int(cast(int, x)), y=int(cast(int, y)))
            try:
                self._adapter.send_pointer(
                    handle=self._handle,
                    point=pt,
                    action=PointerAction.SCROLL,
                    scroll_delta=int(cast(int, delta)),
                )
                return {"dispatched": "scroll"}
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
        raise ValueError("Unsupported operation: " + op)

    async def release(self) -> None:
        """Idempotently release target holds without terminating the target process.

        Side Effects:
            Marks the target released; subsequent execute calls raise
            RuntimeError. Never terminates the target process.
        """
        if self._released:
            return None
        self._released = True
        return None
