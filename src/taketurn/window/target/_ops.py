"""Op descriptors, validators, and basic/input handlers for the window target.

# CHANGELOG:
# - Phase 4 Sprint 3 Task 5: Moved verbatim from window/target.py (move-only split).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, NamedTuple, cast

from taketurn.window.adapters.base import (
    KeyAction,
    PointerAction,
    ScreenPoint,
    SharedSeatAdapter,
)
from taketurn.window.delivery import input_batch
from taketurn.window.models import Bounds

from taketurn.window.target._keys import _bounds_to_dict

if TYPE_CHECKING:
    from taketurn.window.target._session import WindowSessionTarget


class _OpDescriptor(NamedTuple):
    """Operation dispatch descriptor holding a typed op handler."""

    handler: Callable[
        [WindowSessionTarget, Mapping[str, object]],
        Mapping[str, object] | Awaitable[Mapping[str, object]],
    ]
    validator: Callable[[Mapping[str, object]], None] | None = None


def _validate_key(payload: Mapping[str, object]) -> None:
    key = payload.get("key")
    if not isinstance(key, str) or not key:
        raise ValueError("key must be a non-empty string")


def _validate_type_text(payload: Mapping[str, object]) -> None:
    if not isinstance(payload.get("text"), str):
        raise ValueError("text must be a string")


def _validate_hotkey(payload: Mapping[str, object]) -> None:
    keys = payload.get("keys")
    if isinstance(keys, list):
        if len(keys) == 0:
            raise ValueError("keys must be a non-empty sequence of strings")
    elif isinstance(keys, tuple):
        if len(keys) == 0:
            raise ValueError("keys must be a non-empty sequence of strings")
    else:
        raise ValueError("keys must be a non-empty sequence of strings")


def _validate_pointer(payload: Mapping[str, object]) -> None:
    x = payload.get("x", 0)
    y = payload.get("y", 0)
    if (
        isinstance(x, bool)
        or not isinstance(x, int)
        or isinstance(y, bool)
        or not isinstance(y, int)
    ):
        raise ValueError("x and y must be integers")


def _validate_drag(payload: Mapping[str, object]) -> None:
    coords = (
        payload.get("start_x"),
        payload.get("start_y"),
        payload.get("end_x"),
        payload.get("end_y"),
    )
    for coord in coords:
        if isinstance(coord, bool) or not isinstance(coord, int):
            raise ValueError("drag coordinates must be integers")


def _validate_scroll(payload: Mapping[str, object]) -> None:
    for coord in (payload.get("x", 0), payload.get("y", 0), payload.get("delta", 0)):
        if isinstance(coord, bool) or not isinstance(coord, int):
            raise ValueError("x, y and delta must be integers")


def _handle_get_bounds(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    pair = target._adapter.get_bounds(handle=target._handle)

    return {"client": _bounds_to_dict(pair.client), "window": _bounds_to_dict(pair.window)}


def _handle_refresh_bounds(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    updated = target._registry.refresh_bounds(session_id=target._session_id)

    return {
        "client": _bounds_to_dict(updated.client_bounds),
        "window": _bounds_to_dict(updated.window_bounds),
        "decoration_dx": updated.decoration.dx,
        "decoration_dy": updated.decoration.dy,
    }


def _handle_is_alive(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    return {"alive": target._adapter.is_alive(handle=target._handle)}


def _handle_is_renderable(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    return {"renderable": target._adapter.is_renderable(handle=target._handle)}


def _handle_focus_once(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    return {"focused": target._adapter.focus_once(handle=target._handle)}


def _handle_capture_client_area(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    region = cast("Bounds | None", payload.get("region", None))

    img = target._adapter.capture_client_area(handle=target._handle, region=region)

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


def _make_key_handler(
    action: KeyAction, op_name: str
) -> Callable[[WindowSessionTarget, Mapping[str, object]], Mapping[str, object]]:
    def _handler(
        target: WindowSessionTarget, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        key = payload.get("key")
        target._adapter.send_key(handle=target._handle, key=cast(str, key), action=action)
        if action is KeyAction.DOWN:
            target._held_keys.append(cast(str, key))
        elif action is KeyAction.UP:
            try:
                target._held_keys.remove(cast(str, key))
            except ValueError:
                pass

        return {"dispatched": op_name}

    return _handler


def _handle_type_text(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    text = payload.get("text")
    with input_batch(target._adapter, target._handle, "type_text", list(cast(str, text))):
        for char in cast(str, text):
            target._adapter.send_key(handle=target._handle, key=char, action=KeyAction.PRESS)

    return {"dispatched": "type_text", "length": len(cast(str, text))}


def _handle_hotkey(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    keys = cast("list[object] | tuple[object, ...]", payload.get("keys"))
    with input_batch(target._adapter, target._handle, "hotkey", [str(key) for key in keys]):
        for key in keys:
            target._adapter.send_key(handle=target._handle, key=str(key), action=KeyAction.DOWN)

        for key in reversed(list(keys)):
            target._adapter.send_key(handle=target._handle, key=str(key), action=KeyAction.UP)

    return {"dispatched": "hotkey", "keys": list(keys)}


def _make_pointer_handler(
    action: PointerAction, op_name: str
) -> Callable[[WindowSessionTarget, Mapping[str, object]], Mapping[str, object]]:
    def _handler(
        target: WindowSessionTarget, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        x = payload.get("x", 0)

        y = payload.get("y", 0)

        pt = ScreenPoint(x=int(cast(int, x)), y=int(cast(int, y)))

        adapter = target._adapter
        if action is PointerAction.UP and "x" not in payload and "y" not in payload:
            if isinstance(adapter, SharedSeatAdapter):  # let go right where the pointer is
                pt = adapter.pointer_point(target._handle)

        button = payload.get("button", "left")

        adapter.send_pointer(handle=target._handle, point=pt, action=action, button=str(button))

        return {"dispatched": op_name}

    return _handler


def _handle_drag(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    start_x = payload.get("start_x")

    start_y = payload.get("start_y")

    end_x = payload.get("end_x")

    end_y = payload.get("end_y")

    start_pt = ScreenPoint(x=int(cast(int, start_x)), y=int(cast(int, start_y)))

    end_pt = ScreenPoint(x=int(cast(int, end_x)), y=int(cast(int, end_y)))

    button = payload.get("button", "left")

    with input_batch(target._adapter, target._handle, "drag", held_button=str(button)):
        target._adapter.send_pointer(
            handle=target._handle, point=start_pt, action=PointerAction.MOVE
        )

        target._adapter.send_pointer(
            handle=target._handle, point=start_pt, action=PointerAction.DOWN, button=str(button)
        )

        target._adapter.send_pointer(handle=target._handle, point=end_pt, action=PointerAction.MOVE)

        target._adapter.send_pointer(
            handle=target._handle, point=end_pt, action=PointerAction.UP, button=str(button)
        )

    return {"dispatched": "drag"}


def _handle_scroll(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    x = payload.get("x", 0)

    y = payload.get("y", 0)

    delta = payload.get("delta", 0)

    pt = ScreenPoint(x=int(cast(int, x)), y=int(cast(int, y)))

    target._adapter.send_pointer(
        handle=target._handle,
        point=pt,
        action=PointerAction.SCROLL,
        scroll_delta=int(cast(int, delta)),
    )

    return {"dispatched": "scroll"}
