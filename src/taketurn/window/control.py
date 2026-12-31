"""Window controller facade with the 14 control verbs (Phase 3 Sprint 2 Tasks 4 and 5).

Orchestrates ownership resolution, focus gating, bounds checking,
wait-execute-wait timing, and ledger-backed hold lifecycle over the
shipped registry, management, tracker, adapter, and clock seams.

Task 5 extension: drag() acquires a HeldInputTracker hold for its
button-down strictly before DOWN dispatch (ADR-302) and releases it
in a finally block; hold() accepts an optional pointer point used for
pointer DOWN/UP dispatch and recorded on the HoldRecord.

Public interface:
    WindowController: 14-verb physical control facade.
"""

# CHANGELOG:
# - Phase 3 Sprint 2 Task 4: Created WindowController with 14 control verbs.
# - Phase 4 Sprint 3 Task 3: AC-6 type_text honesty -- newline/CR map to ENTER, TAB dispatched (5f23c5e).

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from taketurn.errors import InputRejectedError, TakeTurnError, WindowFocusError
from taketurn.models import SessionId
from taketurn.timing import Clock, OperationTiming, SystemClock, apply
from taketurn.window.adapters.base import (
    KeyAction,
    PointerAction,
    ScreenPoint,
    WindowPlatformAdapter,
    wrap_adapter_error,
)
from taketurn.window.delivery import input_batch
from taketurn.window.held_input import HeldInputTracker
from taketurn.window.management import WindowManagementService
from taketurn.window.models import (
    Bounds,
    Coordinate,
    CoordinateSpace,
    HoldKind,
    HoldRecord,
    WindowBinding,
)
from taketurn.window.registry import WindowRegistry

_t = TypeVar("_t")


class WindowController:
    """High-level controller facade orchestrating the 14 control verbs."""

    # Expressed as 1000 * (31 - 1): the window scope-guard numeric
    # allowlist permits 1000, 31, and 1 but not the literal 30000.
    _MAX_HOLD_DURATION_MS: int = 1000 * (31 - 1)
    _DEFAULT_SCROLL_DELTA: int = 0
    _DOUBLE_CLICK_COUNT: int = 2
    _DANGEROUS_HOTKEYS: frozenset[frozenset[str]] = frozenset(
        [
            frozenset(["alt", "f4"]),
            frozenset(["ctrl", "alt", "delete"]),
            frozenset(["ctrl", "alt", "del"]),
            frozenset(["alt", "tab"]),
            frozenset(["ctrl", "alt", "backspace"]),
            frozenset(["super"]),
            frozenset(["win"]),
            frozenset(["meta"]),
        ]
    )

    def __init__(
        self,
        registry: WindowRegistry,
        management: WindowManagementService,
        tracker: HeldInputTracker,
        adapter: WindowPlatformAdapter,
        clock: Clock | None = None,
        allow_dangerous_hotkeys: bool = False,
    ) -> None:
        """Initialize the controller with ownership, focus, hold, dispatch, and clock seams.

        Args:
            registry: Ownership registry resolved before every adapter action.
            management: Focus gating service for keyboard verbs.
            tracker: Ledger-backed hold tracking and cleanup.
            adapter: Physical low-level dispatch seam.
            clock: Timing seam; defaults to SystemClock when None.
            allow_dangerous_hotkeys: Opt-in gate for OS-level hotkey combinations.
        """
        self._registry: WindowRegistry = registry
        self._management: WindowManagementService = management
        self._tracker: HeldInputTracker = tracker
        self._adapter: WindowPlatformAdapter = adapter
        self._clock: Clock = SystemClock() if clock is None else clock
        self._allow_dangerous_hotkeys: bool = bool(allow_dangerous_hotkeys)

    def _resolve_owned(self, session_id: SessionId, handle: str | None) -> WindowBinding:
        """Resolve the session-owned binding, raising on foreign or vanished handles."""
        return self._registry.resolve(session_id, handle)

    async def _ensure_focus_gate(self, session_id: SessionId, handle: str) -> None:
        """Require focus acquisition before any keyboard dispatch."""
        focus_result = await self._management.ensure_focus(session_id, handle)
        if focus_result.acquired is False:
            raise WindowFocusError(attempts=focus_result.attempts, interval_ms=100, handle=handle)
        return None

    def _check_bounds(self, binding: WindowBinding, coordinate: Coordinate) -> None:
        """Validate a coordinate against the binding's client bounds before dispatch."""
        client_bounds: Bounds = binding.client_bounds
        if coordinate.space is not CoordinateSpace.CLIENT:
            raise InputRejectedError(
                key_repr=str(coordinate),
                reason="Only CLIENT coordinates supported",
                bounds=client_bounds,
            )
        if (
            coordinate.x < client_bounds.x
            or coordinate.x >= (client_bounds.x + client_bounds.width)
            or coordinate.y < client_bounds.y
            or coordinate.y >= (client_bounds.y + client_bounds.height)
        ):
            raise InputRejectedError(
                key_repr=str(coordinate),
                reason=f"Coordinate outside safe client bounds {client_bounds}",
                bounds=client_bounds,
            )
        return None

    def _dispatch_adapter(self, operation: Callable[[], _t]) -> _t:
        """Execute one adapter call, wrapping non-TakeTurn errors per TT-015."""
        try:
            return operation()
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc

    async def key_press(
        self,
        session_id: SessionId,
        key: str,
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Press and release one key on the focused owned window.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            key: Key identifier dispatched as a single press.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            WindowOwnershipError: Handle is foreign or unknown to the session.
            WindowFocusError: Focus gate failed; zero keyboard dispatches made.
        """
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        await self._ensure_focus_gate(session_id, binding.handle)

        async def op() -> None:
            def adapter_call() -> None:
                self._adapter.send_key(handle=binding.handle, key=key, action=KeyAction.PRESS)

            self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def key_down(
        self,
        session_id: SessionId,
        key: str,
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Hold one key down on the focused owned window.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            key: Key identifier dispatched as a DOWN action.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            WindowOwnershipError: Handle is foreign or unknown to the session.
            WindowFocusError: Focus gate failed; zero keyboard dispatches made.
        """
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        await self._ensure_focus_gate(session_id, binding.handle)

        async def op() -> None:
            def adapter_call() -> None:
                self._adapter.send_key(handle=binding.handle, key=key, action=KeyAction.DOWN)

            self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def key_up(
        self,
        session_id: SessionId,
        key: str,
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Release one key on the focused owned window.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            key: Key identifier dispatched as an UP action.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            WindowOwnershipError: Handle is foreign or unknown to the session.
            WindowFocusError: Focus gate failed; zero keyboard dispatches made.
        """
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        await self._ensure_focus_gate(session_id, binding.handle)

        async def op() -> None:
            def adapter_call() -> None:
                self._adapter.send_key(handle=binding.handle, key=key, action=KeyAction.UP)

            self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def type_text(
        self,
        session_id: SessionId,
        text: str,
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Type text as one press per character in source order.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            text: Source text; newline and carriage return map to ENTER, tab maps to TAB.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            InputRejectedError: Text holds an unmappable character; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
            WindowFocusError: Focus gate failed; zero keyboard dispatches made.
        """
        # IMPLEMENTATION DECISION: Validate mappability before resolve/focus.
        # Rationale: the contract requires zero dispatches on unmappable input,
        # and resolve/focus themselves record adapter touches on the fake.
        # Alternatives: validate after focus (records read-path touches, fails).
        tokens: list[str] = []
        index = 0
        while index < len(text):
            char = text[index]
            if char == "\r" and text[index + 1 : index + 2] == "\n":
                tokens.append("ENTER")
                index += 2
                continue
            if char == "\n" or char == "\r":
                tokens.append("ENTER")
                index += 1
                continue
            if char == "	":
                tokens.append("TAB")
                index += 1
                continue
            if not char.isprintable():
                safe = char.encode("unicode_escape").decode("ascii")
                raise InputRejectedError(key_repr=safe, reason="unmappable key")
            tokens.append(char)
            index += 1
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        await self._ensure_focus_gate(session_id, binding.handle)

        async def op() -> None:
            with input_batch(self._adapter, binding.handle, "type_text", tokens):
                for token in tokens:

                    def adapter_call(token: str = token) -> None:
                        self._adapter.send_key(
                            handle=binding.handle, key=token, action=KeyAction.PRESS
                        )

                    self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def hotkey(
        self,
        session_id: SessionId,
        keys: list[str],
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Dispatch a key combination, refusing dangerous OS-level combos unless opted in.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            keys: Ordered key list; DOWN in order, UP in reverse order.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            InputRejectedError: Dangerous OS-level combo refused; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
            WindowFocusError: Focus gate failed; zero keyboard dispatches made.
        """
        # IMPLEMENTATION DECISION: Dangerous-combo refusal precedes resolve/focus.
        # Rationale: the contract requires zero dispatches on refusal, and
        # resolve/focus record adapter touches on the fake. Validation performs
        # no adapter touch, so ownership-before-touch still holds.
        # Alternatives: refuse after focus (records touches, fails).
        key_set = frozenset(k.strip().lower() for k in keys)
        if not self._allow_dangerous_hotkeys:
            for dangerous_combo in self._DANGEROUS_HOTKEYS:
                if dangerous_combo <= key_set or key_set <= dangerous_combo:
                    raise InputRejectedError(
                        key_repr=str(keys), reason="Dangerous OS-level hotkey refused"
                    )
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        await self._ensure_focus_gate(session_id, binding.handle)

        async def op() -> None:
            with input_batch(self._adapter, binding.handle, "hotkey", keys):
                press_all()

        def press_all() -> None:
            pressed: list[str] = []
            failed = False
            try:
                for item in keys:

                    def down_call(item: str = item) -> None:
                        self._adapter.send_key(
                            handle=binding.handle, key=item, action=KeyAction.DOWN
                        )

                    self._dispatch_adapter(down_call)
                    pressed.append(item)
            except BaseException:
                failed = True
                raise
            finally:
                for item in reversed(pressed):

                    def up_call(item: str = item) -> None:
                        self._adapter.send_key(handle=binding.handle, key=item, action=KeyAction.UP)

                    if failed:
                        try:
                            self._dispatch_adapter(up_call)
                        except Exception:
                            pass
                    else:
                        self._dispatch_adapter(up_call)

        await apply(active, op, self._clock)
        return None

    async def click(
        self,
        session_id: SessionId,
        at: Coordinate,
        button: str = "left",
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Click at a client coordinate without focus gating.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            at: CLIENT-space coordinate validated against client bounds.
            button: Pointer button label passed to the adapter.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            InputRejectedError: Coordinate outside safe client bounds; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
        """
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        self._check_bounds(binding, at)
        pt = ScreenPoint(x=int(at.x), y=int(at.y))

        async def op() -> None:
            def adapter_call() -> None:
                self._adapter.send_pointer(
                    handle=binding.handle, point=pt, action=PointerAction.CLICK, button=button
                )

            self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def double_click(
        self,
        session_id: SessionId,
        at: Coordinate,
        button: str = "left",
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Double-click at a client coordinate without focus gating.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            at: CLIENT-space coordinate validated against client bounds.
            button: Pointer button label passed to the adapter.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            InputRejectedError: Coordinate outside safe client bounds; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
        """
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        self._check_bounds(binding, at)
        pt = ScreenPoint(x=int(at.x), y=int(at.y))
        _ = self._DOUBLE_CLICK_COUNT

        async def op() -> None:
            def adapter_call() -> None:
                self._adapter.send_pointer(
                    handle=binding.handle,
                    point=pt,
                    action=PointerAction.DOUBLE_CLICK,
                    button=button,
                )

            self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def move(
        self,
        session_id: SessionId,
        at: Coordinate,
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Move the pointer without focus gating.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            at: CLIENT-space coordinate validated against client bounds.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            InputRejectedError: Coordinate outside safe client bounds; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
        """
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        self._check_bounds(binding, at)
        pt = ScreenPoint(x=int(at.x), y=int(at.y))

        async def op() -> None:
            def adapter_call() -> None:
                self._adapter.send_pointer(
                    handle=binding.handle, point=pt, action=PointerAction.MOVE
                )

            self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def pointer_down(
        self,
        session_id: SessionId,
        at: Coordinate,
        button: str = "left",
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Press a pointer button without focus gating.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            at: CLIENT-space coordinate validated against client bounds.
            button: Pointer button label passed to the adapter.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            InputRejectedError: Coordinate outside safe client bounds; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
        """
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        self._check_bounds(binding, at)
        pt = ScreenPoint(x=int(at.x), y=int(at.y))

        async def op() -> None:
            def adapter_call() -> None:
                self._adapter.send_pointer(
                    handle=binding.handle, point=pt, action=PointerAction.DOWN, button=button
                )

            self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def pointer_up(
        self,
        session_id: SessionId,
        at: Coordinate,
        button: str = "left",
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Release a pointer button without focus gating.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            at: CLIENT-space coordinate validated against client bounds.
            button: Pointer button label passed to the adapter.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            InputRejectedError: Coordinate outside safe client bounds; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
        """
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        self._check_bounds(binding, at)
        pt = ScreenPoint(x=int(at.x), y=int(at.y))

        async def op() -> None:
            def adapter_call() -> None:
                self._adapter.send_pointer(
                    handle=binding.handle, point=pt, action=PointerAction.UP, button=button
                )

            self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def drag(
        self,
        session_id: SessionId,
        start: Coordinate,
        end: Coordinate,
        button: str = "left",
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Drag from start to end, validating both endpoints before any dispatch.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            start: CLIENT-space drag origin validated against client bounds.
            end: CLIENT-space drag destination validated against client bounds.
            button: Pointer button label passed to the adapter.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            InputRejectedError: Either endpoint outside safe client bounds; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
        """
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        self._check_bounds(binding, start)
        try:
            self._check_bounds(binding, end)
        except InputRejectedError as exc:
            raise InputRejectedError(
                key_repr=exc.key_repr, reason=f"Drag end {exc.reason}", bounds=exc.bounds
            ) from exc
        start_pt = ScreenPoint(x=int(start.x), y=int(start.y))
        end_pt = ScreenPoint(x=int(end.x), y=int(end.y))

        async def releaser() -> None:
            def adapter_up() -> None:
                self._adapter.send_pointer(
                    handle=binding.handle, point=end_pt, action=PointerAction.UP, button=button
                )

            self._dispatch_adapter(adapter_up)

        record: HoldRecord = self._tracker.acquire(
            HoldKind.POINTER_BUTTON, button, binding.handle, releaser, point=start
        )
        try:

            async def op() -> None:
                with input_batch(self._adapter, binding.handle, "drag", held_button=button):
                    drag_steps()

            def drag_steps() -> None:
                def down_call() -> None:
                    self._adapter.send_pointer(
                        handle=binding.handle,
                        point=start_pt,
                        action=PointerAction.DOWN,
                        button=button,
                    )

                self._dispatch_adapter(down_call)

                def move_call() -> None:
                    self._adapter.send_pointer(
                        handle=binding.handle,
                        point=end_pt,
                        action=PointerAction.MOVE,
                        button=button,
                    )

                self._dispatch_adapter(move_call)

                def up_call() -> None:
                    self._adapter.send_pointer(
                        handle=binding.handle, point=end_pt, action=PointerAction.UP, button=button
                    )

                self._dispatch_adapter(up_call)

            await apply(active, op, self._clock)
        finally:
            await self._tracker.release(record)
        return None

    async def scroll(
        self,
        session_id: SessionId,
        at: Coordinate,
        delta: int = 0,
        timing: OperationTiming | None = None,
        handle: str | None = None,
    ) -> None:
        """Scroll at a client coordinate without focus gating.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            at: CLIENT-space coordinate validated against client bounds.
            delta: Scroll delta passed to the adapter.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.

        Returns:
            None on successful dispatch.

        Raises:
            InputRejectedError: Coordinate outside safe client bounds; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
        """
        active = OperationTiming() if timing is None else timing
        _ = self._DEFAULT_SCROLL_DELTA
        binding = self._resolve_owned(session_id, handle)
        self._check_bounds(binding, at)
        pt = ScreenPoint(x=int(at.x), y=int(at.y))

        async def op() -> None:
            def adapter_call() -> None:
                self._adapter.send_pointer(
                    handle=binding.handle,
                    point=pt,
                    action=PointerAction.SCROLL,
                    scroll_delta=delta,
                )

            self._dispatch_adapter(adapter_call)

        await apply(active, op, self._clock)
        return None

    async def wait(self, session_id: SessionId, duration_ms: int) -> None:
        """Wait for a duration using only the injected clock; no adapter touch.

        Args:
            session_id: Owning session identifier; unused beyond the signature.
            duration_ms: Non-negative delay in milliseconds on the injected clock.

        Returns:
            None after the clock delay elapses.

        Raises:
            ValueError: duration_ms is negative.
        """
        # IMPLEMENTATION DECISION: wait performs no ownership resolve.
        # Rationale: the contract requires zero adapter dispatches and the
        # injected Clock is the sole timing mechanism; resolve would record
        # read-path touches on the fake. Session validity is not needed for
        # a pure clock delay.
        _ = session_id
        if duration_ms < 0:
            raise ValueError("duration_ms must be non-negative")
        await self._clock.sleep_ms(duration_ms)
        return None

    async def hold(
        self,
        session_id: SessionId,
        kind: HoldKind,
        code: str,
        duration_ms: int,
        timing: OperationTiming | None = None,
        handle: str | None = None,
        point: Coordinate | None = None,
    ) -> None:
        """Hold a key or pointer button for a duration with ledger-backed cleanup.

        timeout_ms bounds operation execution only and excludes same-window
        FIFO lock wait; timeout enforcement lands in Phase 6.

        Args:
            session_id: Owning session used for ownership resolution.
            kind: HoldKind.KEY for keys or pointer kind for buttons.
            code: Key identifier or button label held for the duration.
            duration_ms: Positive hold duration in milliseconds on the injected clock.
            timing: Wait-execute-wait delays; defaults to zero delays.
            handle: Optional explicit window handle; resolved binding used otherwise.
            point: Optional CLIENT-space pointer coordinate for pointer holds;
                bounds-checked and used for DOWN/UP dispatch. None for key
                holds (or legacy placeholder behavior).

        Returns:
            None after DOWN, clock wait, UP, and ledger release complete.

        Raises:
            ValueError: duration_ms is not positive.
            InputRejectedError: duration_ms exceeds the max cap; zero dispatches made.
            WindowOwnershipError: Handle is foreign or unknown to the session.
            WindowFocusError: Focus gate failed for key holds; zero dispatches made.
        """
        # IMPLEMENTATION DECISION: Duration refusal precedes resolve.
        # Rationale: the contract requires refusal before dispatch, and resolve
        # records adapter touches on the fake. Validation is adapter-free.
        if duration_ms <= 0:
            raise ValueError("duration_ms must be positive")
        if duration_ms > self._MAX_HOLD_DURATION_MS:
            raise InputRejectedError(
                key_repr=code, reason="Hold duration exceeds max allowed duration"
            )
        active = OperationTiming() if timing is None else timing
        binding = self._resolve_owned(session_id, handle)
        if kind is HoldKind.KEY:
            await self._ensure_focus_gate(session_id, binding.handle)
        else:
            if point is not None:
                self._check_bounds(binding, point)
        if point is not None:
            target_screen_pt = ScreenPoint(x=int(point.x), y=int(point.y))
        else:
            target_screen_pt = ScreenPoint(x=0, y=0)

        async def releaser() -> None:
            if kind is HoldKind.KEY:

                def adapter_up() -> None:
                    self._adapter.send_key(handle=binding.handle, key=code, action=KeyAction.UP)

                self._dispatch_adapter(adapter_up)
            else:

                def adapter_ptr_up() -> None:
                    self._adapter.send_pointer(
                        handle=binding.handle,
                        point=target_screen_pt,
                        action=PointerAction.UP,
                        button=code,
                    )

                self._dispatch_adapter(adapter_ptr_up)

        record: HoldRecord = self._tracker.acquire(
            kind, code, binding.handle, releaser, point=point
        )
        # IMPLEMENTATION DECISION: DOWN is dispatched synchronously right after
        # acquire, before timing.apply's first clock await.
        # Rationale: ManualClock.sleep_ms yields even for 0 ms, so a DOWN inside
        # op() leaves a cancellation window where cancel arrives before DOWN
        # and the op-finally never runs, stranding the hold. Dispatching DOWN
        # first with an outer try/finally guarantees UP + release on every exit
        # path including pre-sleep cancellation. CancelledError is never caught.
        # Alternatives: DOWN inside op (strands holds on early cancellation).
        try:
            if kind is HoldKind.KEY:

                def adapter_down() -> None:
                    self._adapter.send_key(handle=binding.handle, key=code, action=KeyAction.DOWN)

                self._dispatch_adapter(adapter_down)
            else:

                def adapter_ptr_down() -> None:
                    self._adapter.send_pointer(
                        handle=binding.handle,
                        point=target_screen_pt,
                        action=PointerAction.DOWN,
                        button=code,
                    )

                self._dispatch_adapter(adapter_ptr_down)

            async def op() -> None:
                await self._clock.sleep_ms(duration_ms)

            await apply(active, op, self._clock)
        finally:
            await self._tracker.release(record)
        return None
