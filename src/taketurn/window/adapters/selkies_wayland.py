"""Window backend for the Selkies Wayland desktop, with ``labwc`` or with Selkies 2.3 and later.

Every observation and every action is bound to one window of one process, and input counts as
delivered only when the desktop was seen handing it to that process. The work is done in
:mod:`.selkies_desktop`; this module gives it the shape of a TakeTurn adapter, holds the shared seat
around it, and says in a machine-readable form what the backend promises.

It starts no helper program. The Computer Use API of the desktop is used to find the backend, for
the doctor's look at the framebuffer, and to record. On Selkies 2.3 and later the pointer goes
through it too, because those desktops have no other. Pictures never do.
"""

# CHANGELOG:
# - Phase 8 Sprint 2 Task 2: Created SelkiesWaylandAdapter (FR-1, FR-2, IR-S-004, IR-S-033).
# - 1.1.0: Ownership, checked delivery and one seat for all sessions replace xdotool and the
#   Computer Use API as the way to reach a window.

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from pathlib import Path

from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.errors import CapabilityUnavailableError, TakeTurnError, WindowOwnershipError
from taketurn.window.adapters.base import (
    AdapterCapabilityProfile,
    BoundsPair,
    DeliveryReceipt,
    KeyAction,
    PointerAction,
    ScreenPoint,
    WindowAdapterError,
)
from taketurn.window.adapters.selkies_cu import DEFAULT_CU_BASE_URL, CuClient, CuTransport
from taketurn.window.adapters.selkies_desktop import (
    DEFAULT_DISPLAY,
    UNHOLDABLE_REASON,
    UNHOLDABLE_RECOVERY,
    DesktopLinks,
    OwnedWindow,
    SelkiesDesktop,
    find_desktop,
    find_marker,
    parse_handle,
    real_links,
    xwayland_env,
)
from taketurn.window.adapters.selkies_ipc import BROKEN_ANSWER, CONTROL_SOCKET_NAME
from taketurn.window.adapters.selkies_seat import (
    DEFAULT_SEAT_TIMEOUT_S,
    SEAT_DIRECTORY_NAME,
    Seat,
)
from taketurn.window.models import (
    Bounds,
    CapturedImage,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)

BACKEND = "selkies-wayland"
CONTRACT_SCHEMA = "taketurn.selkies-contract/1"
_DEFAULT_FALLBACK_FPS: float = 2.0

# What the backend refuses, why, and what to do instead.
_UNSUPPORTED: tuple[tuple[str, str, str], ...] = (
    (
        "recording_tap",
        "TakeTurn does not read the desktop's raw video stream (/tmp/pixelflux_record).",
        "Take pictures with observe, or record a sequence with a video backend.",
    ),
    (
        "audio",
        "TakeTurn does not capture sound on this backend.",
        "Go on without sound. Pictures and input work as before.",
    ),
    (
        "accessibility_tree",
        "TakeTurn does not read the accessibility tree on this backend.",
        "Take a picture with observe and act on what it shows. The settings that make a program "
        "offer its tree can be given when it starts, with launch(accessibility=True).",
    ),
)


def _unsupported(has_labwc: bool) -> tuple[tuple[str, str, str], ...]:
    """Return what the backend refuses on this kind of desktop."""
    if has_labwc:
        return _UNSUPPORTED
    held = (
        (f"hold_{name}_button", UNHOLDABLE_REASON, UNHOLDABLE_RECOVERY)
        for name in ("right", "middle")
    )
    return (*_UNSUPPORTED, *held)


def desktop_has_labwc(env: Mapping[str, str] | None = None) -> bool:
    """Return False on a desktop of Selkies 2.3 or later, which manages its windows itself."""
    marker = find_marker(os.environ if env is None else env)
    return marker is None or marker.name == CONTROL_SOCKET_NAME


def capability_contract(has_labwc: bool = True) -> dict[str, object]:
    """Return what the Selkies backend promises, as plain JSON types.

    ``docs/platform.md`` explains every field. The value of ``schema`` changes when a field
    changes its meaning or goes away.

    Args:
        has_labwc: Whether the desktop has ``labwc``. Selkies 2.3 and later has not.
    """
    return {
        "schema": CONTRACT_SCHEMA,
        "backend": BACKEND,
        "desktop": "labwc" if has_labwc else "selkies_window_manager",
        "ownership": {
            "bound_to": ["window_id", "process_id", "process_start_time"],
            "process_id_source": "x_resource_extension",
            "checked": "every_observation_and_action",
            "stale_window": "TT-010",
            "substituted_window": "TT-011",
        },
        "focus": {
            "sources": ["compositor", "window_manager", "x_server"],
            "checked": "before_dispatch_and_by_delivery",
            "refused": "TT-012",
        },
        "delivery": {
            "confirmed_by": ["event_record", "server_state"],
            "nothing_sent": ["TT-010", "TT-011", "TT-012", "TT-013", "TT-015", "TT-018", "TT-090"],
            "sent_but_unproven": "TT-017",
            "unproven_statuses": ["uncertain", "misdelivered", "partial"],
            "receipt_field": "delivery",
            "receipt_statuses": ["delivered", "released_elsewhere", "nothing_held"],
            "button_held_by_a_killed_session": (
                "released_at_once" if has_labwc else "released_by_the_next_session"
            ),
        },
        "seat": {
            "shared_by": "all_sessions_of_the_desktop",
            "held_for": "whole_sequence",
            "order": "nobody_twice_while_others_wait",
            "busy": ["TT-018", "TT-120"],
            "wait_limit_s": DEFAULT_SEAT_TIMEOUT_S,
        },
        "observation": {
            "source": "compositor_screencopy" if has_labwc else "compositor_image_copy_capture",
            "compared_with_the_x_server": not has_labwc,
            "covered_window": "refused_also_when_the_same_program_covers_it",
            "window_not_shown_at_its_size": "refused",
            "checked": "before_and_after",
            "refused": "TT-014",
        },
        "helpers": {"processes_started": 0},
        "launch": {
            "accessibility_settings": "at_start_only",
            "teardown": "launched_program_and_all_it_started",
            "attached_programs": "never_ended",
            "not_found": "helper_that_left_environment_session_and_parent_before_anyone_looked",
        },
        "recording": {
            "format": "h264_mp4",
            "shows": "whole_desktop",
            "viewer_needed": False,
            "lease": "required_only_while_recording",
            "lease_ends_early": "recorder_stopped_and_film_deleted",
            "lease_interface": "provisional",
        },
        "fallback": "none",
        "native_wayland_windows": "not_supported",
        "unsupported": [
            {"capability": name, "code": "TT-090", "reason": reason, "recovery": recovery}
            for name, reason, recovery in _unsupported(has_labwc)
        ],
    }


class SelkiesWaylandAdapter:
    """WindowPlatformAdapter for the Selkies Wayland desktop.

    Args:
        storage_root: Kept for callers of 1.0.0. The seat lock no longer lies there, because two
            sessions with two private roots would not have found each other.
        cu_base_url: Loopback Computer Use API URL.
        cu_transport: Optional injectable transport for :class:`CuClient`.
        display: Display of the desktop's Xwayland. Found by itself when omitted.
        frame_fallback_fps: Most pictures per second that one adapter takes.
        monotonic_fn: Clock for that limit.
        sleep_fn: Sleep for that limit.
        links: Connections to the desktop. Found by itself when omitted.
        seat_directory: Directory of the seat lock. It lies next to the desktop's sockets.
        seat_timeout_s: Longest wait for the shared keyboard and pointer.
    """

    def __init__(
        self,
        storage_root: Path | None = None,
        cu_base_url: str = DEFAULT_CU_BASE_URL,
        cu_transport: CuTransport | None = None,
        display: str | None = None,
        frame_fallback_fps: float = _DEFAULT_FALLBACK_FPS,
        monotonic_fn: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        links: DesktopLinks | None = None,
        seat_directory: Path | None = None,
        seat_timeout_s: float = DEFAULT_SEAT_TIMEOUT_S,
    ) -> None:
        if frame_fallback_fps <= 0:
            raise ValueError(f"frame_fallback_fps must be positive, got {frame_fallback_fps}")
        if (links is None) != (seat_directory is None):
            raise ValueError("links and seat_directory belong together: give both or neither")
        self._cu = CuClient(base_url=cu_base_url, transport=cu_transport)
        self._display = display
        self._display_name = display
        self._frame_fallback_fps = float(frame_fallback_fps)
        self._last_capture: float | None = None
        self._monotonic = monotonic_fn if monotonic_fn is not None else time.monotonic
        self._sleep = sleep_fn if sleep_fn is not None else time.sleep
        self._seat_timeout_s = seat_timeout_s
        self._parts: tuple[SelkiesDesktop, Seat] | None = None
        self._has_labwc = desktop_has_labwc() if links is None else links.has_labwc
        if links is not None and seat_directory is not None:
            self._parts = self._assemble(links, seat_directory)

    # --- parts ------------------------------------------------------------------------------

    def _assemble(self, links: DesktopLinks, seat_directory: Path) -> tuple[SelkiesDesktop, Seat]:
        desktop = SelkiesDesktop(links)
        seat = Seat(
            seat_directory,
            holding=desktop.holding,
            leave=desktop.rest,
            timeout_s=self._seat_timeout_s,
        )
        return desktop, seat

    def _open(self) -> tuple[SelkiesDesktop, Seat]:
        """Return the desktop and its seat, looking for them on first use."""
        if self._parts is None:
            try:
                paths = find_desktop(display=self._display)
            except BROKEN_ANSWER as exc:
                raise WindowAdapterError(
                    exc, f"The Selkies desktop cannot be reached: {exc}. Nothing was sent."
                ) from exc
            self._display_name = paths.display
            self._has_labwc = paths.has_labwc
            self._parts = self._assemble(
                real_links(paths), Path(paths.runtime_dir) / SEAT_DIRECTORY_NAME
            )
        return self._parts

    @property
    def _desktop(self) -> SelkiesDesktop:
        return self._open()[0]

    @property
    def _seat(self) -> Seat:
        return self._open()[1]

    @property
    def frame_fallback_fps(self) -> float:
        """Return the most pictures per second that this adapter takes."""
        return self._frame_fallback_fps

    def refuse_while_held(self) -> None:
        """Refuse to start a program while a key is down, which its new window would receive."""
        self._desktop.refuse_while_held()

    def launch_settings(self) -> dict[str, str]:
        """Return the settings that put a new program on this desktop, where it can be driven."""
        self._open()
        return xwayland_env(self._display_name or DEFAULT_DISPLAY)

    @property
    def computer_use(self) -> CuClient:
        """Return the client of the desktop's Computer Use API."""
        return self._cu

    # --- promises ---------------------------------------------------------------------------

    def capability_contract(self) -> dict[str, object]:
        """Return what this backend promises on this desktop, as plain JSON types."""
        return capability_contract(self._has_labwc)

    def refuse_unholdable(self, button: str, operation: str) -> None:
        """Refuse an action that holds a button which this desktop can only click with.

        Raises:
            CapabilityUnavailableError: If it is such a button. Nothing was sent.
        """
        self._desktop.refuse_unholdable(button.lower(), operation)

    def require_capability(self, feature: str) -> None:
        """Refuse a feature that this backend does not have.

        Args:
            feature: Feature name, such as ``"accessibility_tree"``.

        Raises:
            CapabilityUnavailableError: If the feature is one of the unsupported ones. The error
                says what to do instead, and the session goes on working.
        """
        for name, reason, recovery in _unsupported(self._has_labwc):
            if name == feature:
                error = CapabilityUnavailableError(
                    capability=feature,
                    platform="linux",
                    backend=BACKEND,
                    operation=feature,
                    verdict="NEGATIVE_RESULT",
                    evidence=reason,
                )
                error.recovery_hint = recovery
                raise error

    def capability_profile(self) -> AdapterCapabilityProfile:
        """Return the capability profile of the backend."""

        def record(token: Capability, available: bool, evidence: str) -> CapabilityRecord:
            verdict = "OK" if available else "NEGATIVE_RESULT"
            return CapabilityRecord(
                token,
                available,
                "OK" if verdict == "OK" else "NEGATIVE_RESULT",
                evidence,
                "docs/platform.md",
            )

        records = (
            record(
                Capability.CAPTURE_GDI,
                True,
                "Pixels of the window from the desktop's compositor, at most 2 pictures per second",
            ),
            record(
                Capability.CAPTURE_ACCELERATED,
                False,
                "The desktop's raw video stream is not read",
            ),
            record(
                Capability.ENUMERATE_WINDOWS,
                True,
                "Xwayland windows with the owner that the X server names",
            ),
            record(
                Capability.FOCUS_WINDOW,
                True,
                "Focus that compositor, window manager and X server agree on",
            ),
            record(
                Capability.ELEVATED_TARGET_INPUT,
                False,
                "Not applicable on Linux Selkies Wayland",
            ),
            record(
                Capability.INPUT_BASIC,
                True,
                "Virtual keyboard and pointer, each event seen arriving at the owner of the window",
            ),
        )
        return AdapterCapabilityProfile(
            platform="linux",
            backend=BACKEND,
            records={one.capability: one for one in records},
            notes=[
                "Capability.CAPTURE_GDI is the shared token for capture without acceleration. "
                "No Win32 GDI is used here."
            ],
        )

    # --- windows ----------------------------------------------------------------------------

    @staticmethod
    def _info(owned: OwnedWindow) -> WindowInfo:
        window = owned.window
        return WindowInfo(
            handle=owned.identity.handle,
            process_id=owned.identity.pid,
            process_name=window.wm_class or None,
            title=window.title or None,
            client_size=Size(width=window.width, height=window.height),
            is_visible=window.viewable,
            is_minimized=not window.viewable,
        )

    def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
        """List the Xwayland windows that match the selector and whose owner is known.

        A bare window id such as ``"0x40000c"`` matches as a handle too.
        """
        found = [self._info(owned) for owned in self._desktop.list_windows()]
        if selector is None:
            return found
        return [info for info in found if _matches(info, selector)]

    def verify_owner(self, handle: str, pid: int) -> str:
        """Return the full handle of a window that ``pid`` owns.

        Raises:
            WindowNotFoundError: If the window is gone.
            WindowOwnershipError: If another process owns it.
        """
        found = self._desktop.find(handle)
        if found.identity.pid != pid:
            raise WindowOwnershipError(requested_handle=handle, owned_handle=found.identity.handle)
        return found.identity.handle

    def get_bounds(self, handle: str) -> BoundsPair:
        """Return screen and client bounds of the window."""
        window = self._desktop.find(handle).window
        return BoundsPair(
            client=Bounds(0, 0, window.width, window.height, CoordinateSpace.CLIENT),
            window=Bounds(window.x, window.y, window.width, window.height, CoordinateSpace.SCREEN),
        )

    def is_alive(self, handle: str) -> bool:
        """Return True while the window exists and belongs to the process it was bound to."""
        try:
            alive = self._desktop.is_owned(handle)
        except TakeTurnError:
            return False
        if not alive:
            self.let_go(handle)
        return alive

    def is_renderable(self, handle: str) -> bool:
        """Return True when the window is alive and shown."""
        try:
            return self._desktop.find(handle).window.viewable
        except TakeTurnError:
            return False

    def dpi_scale(self, handle: str) -> float:
        """Return the scale of the desktop, which is 1 on this backend."""
        self._desktop.find(handle)
        return 1.0

    def monitor_of(self, handle: str) -> MonitorInfo:
        """Return the one virtual monitor of the desktop."""
        self._desktop.find(handle)
        width, height = self._desktop.screen_size()
        return MonitorInfo(
            monitor_id="WL-1",
            bounds=Bounds(0, 0, width, height, CoordinateSpace.SCREEN),
            dpi_scale=1.0,
            is_primary=True,
        )

    # --- the shared seat --------------------------------------------------------------------

    def seat_sequence(self, timeout_s: float | None = None) -> AbstractAsyncContextManager[None]:
        """Hold the shared keyboard and pointer for a whole sequence."""
        return self._sequence(timeout_s)

    @contextlib.asynccontextmanager
    async def _sequence(self, timeout_s: float | None) -> AsyncIterator[None]:
        async with self._seat.sequence(timeout_s):
            yield

    @contextlib.contextmanager
    def input_batch(self, handle: str, operation: str, keys: Sequence[str] = ()) -> Iterator[None]:
        """Keep the steps of one action together, and refuse it whole when a key is unknown."""
        with self._seat.action(), self._desktop.batch(handle, operation, keys):
            yield

    def take_receipt(self) -> DeliveryReceipt | None:
        """Return and forget the receipt of the last action."""
        return self._desktop.take_receipt()

    def pointer_point(self, handle: str) -> ScreenPoint:
        """Return where the pointer is, counted from the corner of the window."""
        x, y = self._desktop.pointer_point(handle)
        return ScreenPoint(x=x, y=y)

    def let_go(self, handle: str) -> None:
        """Let go of every key and button that is held for the window. Never raises."""
        if self._parts is not None:
            desktop, seat = self._parts
            desktop.let_go(handle)
            if seat.current() is None:
                seat.release_kept()
                desktop.rest_if_idle()

    # --- actions ----------------------------------------------------------------------------

    def focus_once(self, handle: str) -> bool:
        """Bring the window to the front once. Return True only when it really has the focus."""
        try:
            with self._seat.action():
                return self._desktop.bring_front(handle)
        except TakeTurnError:
            return False

    def send_key(self, handle: str, key: str, action: KeyAction) -> None:
        """Send one key action to the window, and see it arrive.

        Raises:
            InputRejectedError: If the key map has no such key.
            WindowFocusError: If the window does not get the focus.
            InputDeliveryUncertainError: If the key was sent and its arrival was not seen.
        """
        with self._seat.action():
            self._desktop.key(handle, key, action)

    def send_pointer(
        self,
        handle: str,
        point: ScreenPoint,
        action: PointerAction,
        button: str | None = None,
        scroll_delta: int = 0,
    ) -> None:
        """Send one pointer action to a point of the window, and see it arrive.

        Args:
            handle: Handle of the window.
            point: Point inside the window, counted from its top left corner.
            action: What to do there.
            button: ``"left"``, ``"right"`` or ``"middle"``.
            scroll_delta: Notches of the wheel; a positive number scrolls up.

        Raises:
            InputRejectedError: If the point is outside the window or something covers it.
            WindowFocusError: If the window does not come to the front.
            InputDeliveryUncertainError: If input was sent and its arrival was not seen.
        """
        with self._seat.action():
            self._desktop.pointer(handle, point.x, point.y, action, button, scroll_delta)

    def capture_client_area(self, handle: str, region: Bounds | None = None) -> CapturedImage:
        """Return the pixels of the window, or of one part of it.

        Raises:
            ObservationError: If something covers the window or the desktop does not hold still.
        """
        desktop, seat = self._open()
        desktop.find(handle)
        if self._last_capture is not None:
            left = 1.0 / self._frame_fallback_fps - (self._monotonic() - self._last_capture)
            if left > 0:
                self._sleep(left)
        started = time.perf_counter()
        part = None if region is None else (region.x, region.y, region.width, region.height)
        try:
            with seat.action():
                width, height, pixels = desktop.capture(handle, part)
        finally:
            self._last_capture = self._monotonic()
        return CapturedImage(
            width=width,
            height=height,
            stride=width * 4,
            pixel_format="RGBA32",
            pixels=pixels,
            backend=BACKEND,
            captured_at_ms=int(time.time() * 1000),
            cost_ms=(time.perf_counter() - started) * 1000,
        )

    # --- errors -----------------------------------------------------------------------------

    def desired_error_type(self) -> type[Exception]:
        """Return the exception type of this adapter's own failures."""
        return WindowAdapterError

    def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
        """Return an error class that is both a WindowAdapterError and ``origin_type``."""
        return type(
            f"SelkiesWaylandAdapterError_{origin_type.__name__}",
            (WindowAdapterError, origin_type),
            {},
        )


def _matches(info: WindowInfo, selector: WindowSelector) -> bool:
    """Return True when a window meets every criterion of the selector."""
    if selector.handle is not None and info.handle != selector.handle.lower():
        try:
            xid, pid, _started = parse_handle(selector.handle)
        except TakeTurnError:
            return False
        if pid is not None or xid != parse_handle(info.handle)[0]:
            return False
    if selector.process_id is not None and info.process_id != selector.process_id:
        return False
    if (
        selector.title_contains is not None
        and selector.title_contains.lower() not in (info.title or "").lower()
    ):
        return False
    return (
        selector.process_name is None
        or selector.process_name.lower() in (info.process_name or "").lower()
    )
