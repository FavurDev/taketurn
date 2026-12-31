"""Window platform adapter seam (Phase 3 Sprint 1 Task 3).

Terminal leaf: imports stdlib, taketurn.capabilities, and taketurn.window.models only.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 3: Created WindowPlatformAdapter Protocol and support types.

import enum
from collections.abc import Mapping, Sequence
from contextlib import AbstractAsyncContextManager, AbstractContextManager
from dataclasses import dataclass, field
from typing import ClassVar, Literal, Protocol, runtime_checkable

from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.errors import TakeTurnError
from taketurn.window.models import (
    Bounds,
    CapturedImage,
    MonitorInfo,
    WindowInfo,
    WindowSelector,
)


class KeyAction(enum.Enum):
    """Key press action vocabulary for adapter input dispatch.

    Members:
        PRESS: Single press-and-release key action.
        DOWN: Key-down hold action.
        UP: Key-up release action.
    """

    PRESS = "press"
    DOWN = "down"
    UP = "up"


class PointerAction(enum.Enum):
    """Pointer action vocabulary for adapter input dispatch.

    Members:
        MOVE: Move the pointer without clicking.
        DOWN: Pointer-button press action.
        UP: Pointer-button release action.
        CLICK: Single click action.
        DOUBLE_CLICK: Double click action.
        SCROLL: Scroll-wheel action.
    """

    MOVE = "move"
    DOWN = "down"
    UP = "up"
    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    SCROLL = "scroll"


@dataclass(frozen=True)
class ScreenPoint:
    """Integer screen point.

    Args:
        x: Horizontal coordinate, must be an int.
        y: Vertical coordinate, must be an int.
    """

    x: int
    y: int

    def __post_init__(self) -> None:
        if isinstance(self.x, bool) or not isinstance(self.x, int):
            raise ValueError(f"x must be an int, got {self.x!r}")
        if isinstance(self.y, bool) or not isinstance(self.y, int):
            raise ValueError(f"y must be an int, got {self.y!r}")


@dataclass(frozen=True)
class BoundsPair:
    """Client/window bounds pair with space-tag validation.

    Args:
        client: Client-area bounds, must carry CLIENT space.
        window: Window bounds, must carry SCREEN space.
    """

    client: Bounds
    window: Bounds

    def __post_init__(self) -> None:
        from taketurn.window.models import CoordinateSpace

        if self.client.space is not CoordinateSpace.CLIENT:
            raise ValueError(f"client bounds must use CLIENT space, got {self.client.space}")
        if self.window.space is not CoordinateSpace.SCREEN:
            raise ValueError(f"window bounds must use SCREEN space, got {self.window.space}")


@dataclass(frozen=True)
class AdapterCapabilityProfile:
    """Capability profile for a platform adapter.

    Args:
        platform: Host OS category.
        backend: Active subsystem/backend label, must be non-empty.
        records: Mapping of capabilities to records.
        notes: Free-form notes.
    """

    platform: Literal["windows", "linux", "macos"]
    backend: str
    records: Mapping[Capability, CapabilityRecord]
    notes: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.platform not in ("windows", "linux", "macos"):
            raise ValueError(
                f"platform must be 'windows', 'linux' or 'macos', got {self.platform!r}"
            )
        if not isinstance(self.backend, str) or not self.backend:
            raise ValueError(f"backend must be a non-empty str, got {self.backend!r}")
        if not isinstance(self.records, Mapping):
            raise ValueError(f"records must be a Mapping, got {type(self.records).__name__}")
        for key, value in self.records.items():
            if not isinstance(key, Capability):
                raise ValueError(f"records keys must be Capability, got {key!r}")
            if not isinstance(value, CapabilityRecord):
                raise ValueError(f"records values must be CapabilityRecord, got {value!r}")
        if not isinstance(self.notes, list) or any(not isinstance(n, str) for n in self.notes):
            raise ValueError(f"notes must be a list[str], got {self.notes!r}")


@runtime_checkable
class WindowPlatformAdapter(Protocol):
    """Platform adapter seam for window input and observation."""

    def capability_profile(self) -> AdapterCapabilityProfile:
        """Return the adapter honesty profile; never raises."""

    def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
        """List visible windows matching the selector.

        Args:
            selector: Optional window selector filter; None lists all windows.

        Returns:
            Visible windows matching the selector; empty when none match.

        Raises:
            CapabilityUnavailableError: TT-090 refusal where enumeration is
                unavailable on the backend (e.g. Wayland BLOCKED).
        """

    def get_bounds(self, handle: str) -> BoundsPair:
        """Return client/window bounds; raises WindowNotFoundError when stale."""

    def is_alive(self, handle: str) -> bool:
        """Report handle liveness; never raises, False when stale."""

    def is_renderable(self, handle: str) -> bool:
        """Report render readiness; never raises, False when stale."""

    def focus_once(self, handle: str) -> bool:
        """Attempt focus exactly once; never raises, no retry."""

    def send_key(self, handle: str, key: str, action: KeyAction) -> None:
        """Send one key action; no focus verification, no bounds check."""

    def send_pointer(
        self,
        handle: str,
        point: ScreenPoint,
        action: PointerAction,
        button: str | None = None,
        scroll_delta: int = 0,
    ) -> None:
        """Send one pointer action; no focus verification, no bounds check."""

    def capture_client_area(self, handle: str, region: Bounds | None = None) -> CapturedImage:
        """Capture client pixels; raises ObservationError on backend failure."""

    def dpi_scale(self, handle: str) -> float:
        """Return DPI scale; raises WindowNotFoundError when stale."""

    def monitor_of(self, handle: str) -> MonitorInfo:
        """Return owning monitor; raises WindowNotFoundError when stale."""

    def desired_error_type(self) -> type[Exception]:
        """Return the base error class desired by this adapter backend."""

    def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
        """Spawn or return a derived error class combining WindowAdapterError and origin_type."""


@dataclass(frozen=True)
class DeliveryReceipt:
    """What is known about input that was sent, from a backend that checks who received it.

    Args:
        status: ``"delivered"``; ``"released_elsewhere"`` when another window got the release of a
            key or button; ``"nothing_held"`` when there was nothing to let go of.
        evidence: ``"event_record"`` when the display server was seen handing the presses to the
            window; ``"server_state"`` when no program had asked for the event, and the server
            itself showed its effect while the window had the focus or the pointer. For a release
            alone, it is about the release.
        window: Handle of the window that the input was meant for.
        recipient_pid: Process that owns the window, or None when the window received nothing.
        steps: Number of confirmed presses, releases, moves and wheel steps.
        released_to: Process that got a release instead, when that is known.
    """

    status: str
    evidence: str
    window: str
    recipient_pid: int | None
    steps: int = 1
    released_to: int | None = None

    def to_dict(self) -> dict[str, object]:
        """Return the receipt as plain JSON types."""
        return {
            "status": self.status,
            "evidence": self.evidence,
            "window": self.window,
            "recipient_pid": self.recipient_pid,
            "steps": self.steps,
            "released_to": self.released_to,
        }


@runtime_checkable
class SharedSeatAdapter(Protocol):
    """Extra seam of a backend whose windows all share one keyboard and one pointer.

    A program that wraps such an adapter must forward these methods too. Without them TakeTurn
    refuses every action that takes more than one step, because it could not keep the steps
    together or say how many of them arrived.
    """

    def seat_sequence(self, timeout_s: float | None = None) -> AbstractAsyncContextManager[None]:
        """Hold the shared seat for a whole sequence; raises SeatBusyError after the wait."""

    def input_batch(
        self, handle: str, operation: str, keys: Sequence[str] = ()
    ) -> AbstractContextManager[None]:
        """Keep the steps of one action together; refuses it whole when a key is unknown."""

    def take_receipt(self) -> DeliveryReceipt | None:
        """Return and forget the receipt of the last action."""

    def verify_owner(self, handle: str, pid: int) -> str:
        """Return the full handle of a window that ``pid`` owns; refuses any other window."""

    def pointer_point(self, handle: str) -> ScreenPoint:
        """Return where the pointer is, counted from the corner of the window."""

    def let_go(self, handle: str) -> None:
        """Let go of every key and button that is held for a window. Never raises."""

    def capability_contract(self) -> dict[str, object]:
        """Return what this backend guarantees, as plain JSON types."""


class WindowAdapterError(TakeTurnError):
    """Adapter seam exception with transparent origin-type preservation.

    Args:
        origin: Origin exception instance being wrapped.
        message: Optional override message; defaults to
            f"{type(origin).__name__}: {str(origin)}".
    """

    code: ClassVar[str] = "TT-015"

    def __init__(self, origin: Exception, message: str = "") -> None:
        """Initialise with the origin exception and optional message override.

        Args:
            origin: Origin exception instance being wrapped.
            message: Optional override message; defaults to origin class name prefix.
        """
        self.origin: Exception = origin
        super().__init__(message if message else f"{type(origin).__name__}: {str(origin)}")


def fresh_error_type(adapter: WindowPlatformAdapter, origin: Exception) -> type[Exception]:
    """Derive an error class via the adapter accessors (Directive 25).

    Derivation flows exclusively through ``spawn_error_type``. The declared
    protocol return is ``type[Exception]``, so compliant accessors never
    return None; the dynamic ``type()`` fallback below is retained only as a
    safe guard for non-conforming protocol implementors.

    Args:
        adapter: Adapter whose spawn_error_type drives derivation.
        origin: Origin exception instance being wrapped.

    Returns:
        Adapter-spawned class, or a dynamic type() multi-inheritance
        of (WindowAdapterError, type(origin)) as fallback.
    """
    spawned = adapter.spawn_error_type(type(origin))
    if spawned is not None:
        return spawned
    return type(
        f"WindowAdapterError_{type(origin).__name__}",
        (WindowAdapterError, type(origin)),
        {},
    )


def wrap_adapter_error(adapter: WindowPlatformAdapter, origin: Exception) -> Exception:
    """Wrap an origin exception in an adapter-derived error instance.

    Args:
        adapter: Adapter whose spawn_error_type drives derivation.
        origin: Origin exception instance being wrapped.

    Returns:
        Instance of the derived error class carrying the origin.
    """
    derived_cls = fresh_error_type(adapter, origin)
    return derived_cls(origin)
