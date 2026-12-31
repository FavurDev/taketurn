"""WindowSessionTarget session-target class for the window runtime.

# CHANGELOG:
# - Phase 4 Sprint 3 Task 5: Moved verbatim from window/target.py (move-only split).
"""

from __future__ import annotations

from collections.abc import Awaitable, Mapping
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING

from taketurn.errors import TakeTurnError
from taketurn.models import SessionId
from taketurn.window.adapters.base import (
    KeyAction,
    PointerAction,
    WindowPlatformAdapter,
    wrap_adapter_error,
)
from taketurn.window.delivery import require_whole, shared_seat
from taketurn.window.registry import WindowRegistry

from taketurn.window.target._keys import format_window_target_key
from taketurn.window.target._observation import (
    _handle_crop_observation,
    _handle_grid_cell_bounds,
    _handle_observe,
    _validate_crop_observation,
    _validate_grid_cell_bounds,
    _validate_observe,
)
from taketurn.window.target._ops import (
    _OpDescriptor,
    _handle_capture_client_area,
    _handle_drag,
    _handle_focus_once,
    _handle_get_bounds,
    _handle_hotkey,
    _handle_is_alive,
    _handle_is_renderable,
    _handle_refresh_bounds,
    _handle_scroll,
    _handle_type_text,
    _make_key_handler,
    _make_pointer_handler,
    _validate_drag,
    _validate_hotkey,
    _validate_key,
    _validate_pointer,
    _validate_scroll,
    _validate_type_text,
)

if TYPE_CHECKING:
    from taketurn.artifacts import StorageManager
    from taketurn.window.observer import WindowObserver


# IMPLEMENTATION DECISION: Duck-typing fallback alongside the runtime Protocol
# isinstance check. Rationale: On Python 3.12+, isinstance() against a
# runtime-checkable Protocol uses static attribute lookup, which rejects
# fully functional dynamic proxies (e.g. __getattr__-delegating adapters and
# unittest.mock doubles used by the Gauntlet 9d99f518 facade attach tests)
# even though every protocol method resolves at call time. Alternatives:
# isinstance-only (rejects valid dynamic adapters on 3.12+), dropping
# validation entirely (loses the loud-refusal contract for None/ints).
# NOTE (Gauntlet 9d99f518 review): when the duck-typing path accepts an
# adapter that isinstance rejects, callers should log the fallback with
# missing-attribute names so non-conforming targets stay visible.
_ADAPTER_PROTOCOL_METHODS: tuple[str, ...] = (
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


# Operations that only read what is known about the window, and so need no turn on the seat.
_READING_OPS: frozenset[str] = frozenset(
    {
        "get_bounds",
        "refresh_bounds",
        "is_alive",
        "is_renderable",
        "crop_observation",
        "grid_cell_bounds",
    }
)


def _is_duck_type_adapter(adapter: object) -> bool:
    """Return True when the adapter exposes every WindowPlatformAdapter method."""
    return all(callable(getattr(adapter, name, None)) for name in _ADAPTER_PROTOCOL_METHODS)


class WindowSessionTarget:
    """SessionTarget implementation backed by WindowRegistry and WindowPlatformAdapter."""

    _OP_DESCRIPTORS = {
        "get_bounds": _OpDescriptor(handler=_handle_get_bounds),
        "refresh_bounds": _OpDescriptor(handler=_handle_refresh_bounds),
        "is_alive": _OpDescriptor(handler=_handle_is_alive),
        "is_renderable": _OpDescriptor(handler=_handle_is_renderable),
        "focus_once": _OpDescriptor(handler=_handle_focus_once),
        "capture_client_area": _OpDescriptor(handler=_handle_capture_client_area),
        "key_press": _OpDescriptor(
            handler=_make_key_handler(KeyAction.PRESS, "key_press"), validator=_validate_key
        ),
        "key_down": _OpDescriptor(
            handler=_make_key_handler(KeyAction.DOWN, "key_down"), validator=_validate_key
        ),
        "key_up": _OpDescriptor(
            handler=_make_key_handler(KeyAction.UP, "key_up"), validator=_validate_key
        ),
        "type_text": _OpDescriptor(handler=_handle_type_text, validator=_validate_type_text),
        "hotkey": _OpDescriptor(handler=_handle_hotkey, validator=_validate_hotkey),
        "click": _OpDescriptor(
            handler=_make_pointer_handler(PointerAction.CLICK, "click"), validator=_validate_pointer
        ),
        "double_click": _OpDescriptor(
            handler=_make_pointer_handler(PointerAction.DOUBLE_CLICK, "double_click"),
            validator=_validate_pointer,
        ),
        "move": _OpDescriptor(
            handler=_make_pointer_handler(PointerAction.MOVE, "move"), validator=_validate_pointer
        ),
        "pointer_down": _OpDescriptor(
            handler=_make_pointer_handler(PointerAction.DOWN, "pointer_down"),
            validator=_validate_pointer,
        ),
        "pointer_up": _OpDescriptor(
            handler=_make_pointer_handler(PointerAction.UP, "pointer_up"),
            validator=_validate_pointer,
        ),
        "drag": _OpDescriptor(handler=_handle_drag, validator=_validate_drag),
        "scroll": _OpDescriptor(handler=_handle_scroll, validator=_validate_scroll),
        "observe": _OpDescriptor(handler=_handle_observe, validator=_validate_observe),
        "crop_observation": _OpDescriptor(
            handler=_handle_crop_observation, validator=_validate_crop_observation
        ),
        "grid_cell_bounds": _OpDescriptor(
            handler=_handle_grid_cell_bounds, validator=_validate_grid_cell_bounds
        ),
    }

    def __init__(
        self,
        session_id: SessionId,
        platform: str,
        pid: int,
        handle: str,
        registry: WindowRegistry,
        adapter: WindowPlatformAdapter,
        required_caps: frozenset[str] | None = None,
        observer: WindowObserver | None = None,
        storage_manager: StorageManager | None = None,
    ) -> None:
        """Initialize target with identity components, registry, and adapter."""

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

        if not isinstance(adapter, WindowPlatformAdapter) and not _is_duck_type_adapter(adapter):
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

        self._held_keys: list[str] = []

        self._observer: WindowObserver | None = observer

        self._storage_manager: StorageManager | None = storage_manager

    def get_observer(self) -> WindowObserver:
        """Return the injected or lazily constructed WindowObserver instance."""
        if self._observer is not None:
            return self._observer
        if self._storage_manager is None:
            raise RuntimeError("WindowObserver requires an injected observer or storage_manager")
        from taketurn.window.management import WindowManagementService
        from taketurn.window.observer import WindowObserver

        management = WindowManagementService(self._registry, self._adapter)
        self._observer = WindowObserver(
            registry=self._registry,
            management=management,
            adapter=self._adapter,
            storage_manager=self._storage_manager,
        )
        return self._observer

    def target_key(self) -> str:
        """Return ADR-304 stable target key."""

        return self._target_key

    def required_capabilities(self) -> frozenset[str]:
        """Return derived or explicit required capabilities set."""

        if self._required_caps is not None:
            return self._required_caps

        profile = self._adapter.capability_profile()

        caps: set[str] = set()

        for capability, record in profile.records.items():
            if record.available is True:
                caps.add(capability.value)

        return frozenset(caps)

    async def _dispatch_op(
        self, descriptor: _OpDescriptor, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        """Execute an op handler under the TT-015 exception wrapping boundary."""
        try:
            result = descriptor.handler(self, payload)
            if isinstance(result, Awaitable):
                return await result
            return result
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        """Execute op through registry and adapter with zero-dispatch refusal."""
        if self._released:
            raise RuntimeError("Cannot execute operation on released WindowSessionTarget")
        self._registry.resolve(session_id=self._session_id, handle=self._handle)
        descriptor = self._OP_DESCRIPTORS.get(op)
        if descriptor is None:
            raise ValueError("Unsupported operation: " + op)
        if descriptor.validator is not None:
            descriptor.validator(payload)
        seat = shared_seat(self._adapter)
        if seat is None or op in _READING_OPS:
            return await self._dispatch_op(descriptor, payload)
        async with seat.seat_sequence():
            seat.take_receipt()
            if op == "observe":  # the picture and the bounds noted next to it belong together
                self._registry.refresh_bounds(self._session_id)
            result = await self._dispatch_op(descriptor, payload)
            receipt = seat.take_receipt()
        return result if receipt is None else {**result, "delivery": receipt.to_dict()}

    def hold_shared_seat(
        self, operation: str, timeout_s: float
    ) -> AbstractAsyncContextManager[None] | None:
        """Return a hold on the shared keyboard and pointer, or None when there is no such seat.

        Args:
            operation: Operation label for a refusal.
            timeout_s: Longest wait for the seat.

        Raises:
            CapabilityUnavailableError: If the adapter is wrapped in a way that hides the seat.
        """
        seat = require_whole(self._adapter, operation)
        return None if seat is None else seat.seat_sequence(timeout_s)

    @property
    def types_any_case(self) -> bool:
        """Return True when the adapter holds Shift by itself for the characters that need it."""
        return shared_seat(self._adapter) is not None

    async def release(self) -> None:
        """Idempotently release target holds without terminating the target process."""

        if self._released:
            return None

        self._released = True

        held = list(reversed(self._held_keys))
        self._held_keys.clear()
        seat = shared_seat(self._adapter)
        if seat is not None:
            seat.let_go(self._handle)
            return None
        first_error: Exception | None = None
        for key in held:
            try:
                self._adapter.send_key(handle=self._handle, key=key, action=KeyAction.UP)
            # Intentional best-effort sweep: release every held key, preserve first error.
            except Exception as exc:
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error

        return None
