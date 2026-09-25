"""InteractionBuilder with typed recorders returning QueueAck (ADR-601).

Capture is inert (C-6): recorders validate, deep-copy, append, and return a
QueueAck; no dispatch, capture, network, storage write, or sleep occurs here.
Execution belongs to the executor.
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 5: Created InteractionBuilder with window (12 verbs),
#   hold (down/wait/up expansion), observe, instrument, and timing.wait
#   recorders; run()/discard()/__exit__ lifecycle with CaptureGuard cleanup.
# - Phase 6 Sprint 1 Task 6: Absorbed T5-deferred debt — hold_button validates
#   its button against the closed pointer-button enum (MEDIUM-01); instrument
#   list_tools/list_resources validate the optional instrument selector
#   (LOW-01); the duplicated _OPERATION_ID_RE now imports from model.py (LOW-02).
# - Phase 6 Sprint 2 Tasks 3/4: hold_key/hold_button down/wait/up expansion
#   runs under the executor interaction lock; TT-122 exit-path hardening clears
#   the CaptureGuard on run/discard/__exit__; review docstring enrichment.

from __future__ import annotations

from collections.abc import Mapping
from types import TracebackType
from typing import Any, Literal

from taketurn.models import SessionId
from taketurn.sequence.capture_guard import CaptureGuard
from taketurn.sequence.ids import IdAllocator
from taketurn.sequence.model import (
    OPERATION_ID_RE,
    EvidencePolicy,
    Interaction,
    Operation,
    QueueAck,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.timing import OperationTiming

POINTER_BUTTONS: frozenset[str] = frozenset({"left", "right", "middle"})


def _as_int(value: Any, field_name: str) -> int:
    """Coerce a coordinate to int, rejecting bools and non-integers."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer")
    return int(value)


def _as_point(at: Mapping[str, object] | None, prefix: str = "") -> dict[str, int]:
    """Validate an optional client-coordinate point mapping into x/y ints."""
    if at is None:
        return {}
    if not isinstance(at, Mapping):
        raise ValueError(f"{prefix}at must be a mapping with integer x and y")
    return {"x": _as_int(at.get("x"), f"{prefix}x"), "y": _as_int(at.get("y"), f"{prefix}y")}


def _as_duration(duration_ms: Any) -> int:
    """Validate a non-negative integer duration."""
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, int) or duration_ms < 0:
        raise ValueError("duration_ms must be a non-negative integer")
    return int(duration_ms)


def _as_key(key: Any) -> str:
    """Validate a non-empty key string."""
    if not isinstance(key, str) or not key:
        raise ValueError("key must be a non-empty string")
    return key


def _as_button(button: Any) -> str:
    """Validate a pointer button against the closed enum (MEDIUM-01)."""
    if not isinstance(button, str) or button not in POINTER_BUTTONS:
        raise ValueError(f"button must be one of {sorted(POINTER_BUTTONS)}")
    return button


def _as_instrument_selector(instrument: Any) -> str | None:
    """Validate the optional instrument selector (LOW-01)."""
    if instrument is None:
        return None
    if not isinstance(instrument, str) or not instrument:
        raise ValueError("instrument must be a non-empty string or None")
    return instrument


class WindowRecorder:
    """Typed recorders for the 12 Phase 3 window control verbs."""

    def __init__(self, builder: InteractionBuilder) -> None:
        """Bind the recorder to its owning builder."""
        self._builder = builder

    def key(
        self, key: str, *, before_ms: int = 0, after_ms: int = 0, label: str | None = None
    ) -> QueueAck:
        """Record a full key press and release."""
        return self._builder._record_operation(
            family="window",
            verb="key",
            args={"key": _as_key(key)},
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def key_down(
        self, key: str, *, before_ms: int = 0, after_ms: int = 0, label: str | None = None
    ) -> QueueAck:
        """Record a key press held down."""
        return self._builder._record_operation(
            family="window",
            verb="key_down",
            args={"key": _as_key(key)},
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def key_up(
        self, key: str, *, before_ms: int = 0, after_ms: int = 0, label: str | None = None
    ) -> QueueAck:
        """Record a key release."""
        return self._builder._record_operation(
            family="window",
            verb="key_up",
            args={"key": _as_key(key)},
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def type_text(
        self, text: str, *, before_ms: int = 0, after_ms: int = 0, label: str | None = None
    ) -> QueueAck:
        """Record typing text into the bound window."""
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        return self._builder._record_operation(
            family="window",
            verb="type_text",
            args={"text": text},
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def hotkey(
        self,
        keys: list[str] | tuple[str, ...],
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> QueueAck:
        """Record a hotkey chord."""
        if isinstance(keys, (list, tuple)):
            if len(keys) == 0:
                raise ValueError("keys must be a non-empty sequence of strings")
            if not all(isinstance(k, str) and k for k in keys):
                raise ValueError("keys must be a non-empty sequence of strings")
        else:
            raise ValueError("keys must be a non-empty sequence of strings")
        return self._builder._record_operation(
            family="window",
            verb="hotkey",
            args={"keys": list(keys)},
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def click(
        self,
        at: Mapping[str, object] | None = None,
        button: str = "left",
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> QueueAck:
        """Record a click at a client point."""
        args: dict[str, Any] = _as_point(at)
        args["button"] = _as_button(button)
        return self._builder._record_operation(
            family="window",
            verb="click",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def double_click(
        self,
        at: Mapping[str, object] | None = None,
        button: str = "left",
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> QueueAck:
        """Record a double click at a client point."""
        args: dict[str, Any] = _as_point(at)
        args["button"] = _as_button(button)
        return self._builder._record_operation(
            family="window",
            verb="double_click",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def move(
        self,
        at: Mapping[str, object],
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> QueueAck:
        """Record a pointer move to a client point."""
        return self._builder._record_operation(
            family="window",
            verb="move",
            args=_as_point(at),
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def pointer_down(
        self,
        at: Mapping[str, object] | None = None,
        button: str = "left",
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> QueueAck:
        """Record a pointer press held down."""
        args: dict[str, Any] = _as_point(at)
        args["button"] = _as_button(button)
        return self._builder._record_operation(
            family="window",
            verb="pointer_down",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def pointer_up(
        self,
        at: Mapping[str, object] | None = None,
        button: str = "left",
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> QueueAck:
        """Record a pointer release."""
        args: dict[str, Any] = _as_point(at)
        args["button"] = _as_button(button)
        return self._builder._record_operation(
            family="window",
            verb="pointer_up",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def drag(
        self,
        start: Mapping[str, object],
        end: Mapping[str, object],
        button: str = "left",
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> QueueAck:
        """Record a drag between two client points."""
        start_pt = _as_point(start, prefix="start.")
        end_pt = _as_point(end, prefix="end.")
        args: dict[str, Any] = {
            "start_x": start_pt["x"],
            "start_y": start_pt["y"],
            "end_x": end_pt["x"],
            "end_y": end_pt["y"],
            "button": _as_button(button),
        }
        return self._builder._record_operation(
            family="window",
            verb="drag",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def scroll(
        self,
        delta: int,
        at: Mapping[str, object] | None = None,
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> QueueAck:
        """Record a scroll at a client point."""
        args: dict[str, Any] = _as_point(at)
        args["delta"] = _as_int(delta, "delta")
        return self._builder._record_operation(
            family="window",
            verb="scroll",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )


class ObserveRecorder:
    """Typed recorders for observation operations."""

    def __init__(self, builder: InteractionBuilder) -> None:
        """Bind the recorder to its owning builder."""
        self._builder = builder

    def screenshot(
        self, label: str | None = None, *, before_ms: int = 0, after_ms: int = 0
    ) -> QueueAck:
        """Record a screenshot of the bound window."""
        if label is not None and (not isinstance(label, str) or not label):
            raise ValueError("label must be a non-empty string or None")
        return self._builder._record_operation(
            family="observe",
            verb="screenshot",
            args={} if label is None else {"label": label},
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=label,
        )

    def crop(
        self,
        source_op_id: str,
        region: Mapping[str, object],
        *,
        before_ms: int = 0,
        after_ms: int = 0,
    ) -> QueueAck:
        """Record a crop of a prior screenshot observation."""
        if not isinstance(source_op_id, str) or OPERATION_ID_RE.fullmatch(source_op_id) is None:
            raise ValueError("source_op_id must match 'op_<NNNN>'")
        if not isinstance(region, Mapping):
            raise ValueError("region must be a mapping")
        region_args: dict[str, Any] = {
            "x": _as_int(region.get("x"), "region.x"),
            "y": _as_int(region.get("y"), "region.y"),
            "width": _as_int(region.get("width"), "region.width"),
            "height": _as_int(region.get("height"), "region.height"),
        }
        return self._builder._record_operation(
            family="observe",
            verb="crop",
            args={"source_op_id": source_op_id, "region": region_args},
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=None,
        )


class InstrumentRecorder:
    """Typed recorders for instrumentation operations."""

    def __init__(self, builder: InteractionBuilder) -> None:
        """Bind the recorder to its owning builder."""
        self._builder = builder

    def call(
        self,
        name: str,
        arguments: Mapping[str, object] | None = None,
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
        before_ms: int = 0,
        after_ms: int = 0,
    ) -> QueueAck:
        """Record a tool invocation through the bound provider."""
        if not isinstance(name, str) or not name:
            raise ValueError("name must be a non-empty string")
        if arguments is not None and not isinstance(arguments, Mapping):
            raise ValueError("arguments must be a mapping or None")
        if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or timeout_ms < 0:
            raise ValueError("timeout_ms must be a non-negative integer")
        args: dict[str, Any] = {"name": name, "arguments": dict(arguments) if arguments else {}}
        selector = _as_instrument_selector(instrument)
        if selector is not None:
            args["instrument"] = selector
        return self._builder._record_operation(
            family="instrument",
            verb="call",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms, timeout_ms=timeout_ms),
            label=name,
        )

    def list_tools(
        self,
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
        before_ms: int = 0,
        after_ms: int = 0,
    ) -> QueueAck:
        """Record a tool listing through the bound provider."""
        args: dict[str, Any] = {}
        selector = _as_instrument_selector(instrument)
        if selector is not None:
            args["instrument"] = selector
        return self._builder._record_operation(
            family="instrument",
            verb="list_tools",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms, timeout_ms=timeout_ms),
            label=None,
        )

    def list_resources(
        self,
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
        before_ms: int = 0,
        after_ms: int = 0,
    ) -> QueueAck:
        """Record a resource listing through the bound provider."""
        args: dict[str, Any] = {}
        selector = _as_instrument_selector(instrument)
        if selector is not None:
            args["instrument"] = selector
        return self._builder._record_operation(
            family="instrument",
            verb="list_resources",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms, timeout_ms=timeout_ms),
            label=None,
        )

    def read(
        self,
        uri: str,
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
        before_ms: int = 0,
        after_ms: int = 0,
    ) -> QueueAck:
        """Record a resource read through the bound provider."""
        if not isinstance(uri, str) or not uri:
            raise ValueError("uri must be a non-empty string")
        args: dict[str, Any] = {"uri": uri}
        selector = _as_instrument_selector(instrument)
        if selector is not None:
            args["instrument"] = selector
        return self._builder._record_operation(
            family="instrument",
            verb="read",
            args=args,
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms, timeout_ms=timeout_ms),
            label=uri,
        )


class InteractionBuilder:
    """Context-manager builder accumulating inert Operation snapshots."""

    def __init__(
        self,
        session_id: SessionId,
        *,
        limits: SequenceLimits | None = None,
        evidence: EvidencePolicy | None = None,
        recording: RecordingPolicy | None = None,
        guard: CaptureGuard | None = None,
    ) -> None:
        """Initialize the builder and acquire the capture guard entry.

        Args:
            session_id: Explicit session identifier for the interaction.
            limits: Optional execution bounds; defaults applied when None.
            evidence: Optional evidence retention policy.
            recording: Optional frame/video recording policy.
            guard: Optional facade-owned CaptureGuard; second open raises TT-122.

        Raises:
            NestedCaptureError: If the guard already holds this session (TT-122).
        """
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id must be a non-empty string")
        self._session_id = session_id
        self._limits = limits if limits is not None else SequenceLimits()
        self._evidence = evidence if evidence is not None else EvidencePolicy()
        self._recording = recording if recording is not None else RecordingPolicy()
        self._guard = guard
        self._allocator = IdAllocator()
        self._interaction_id = self._allocator.next_interaction_id()
        self._operations: list[Operation] = []
        self._closed = False
        self._window = WindowRecorder(self)
        self._observe = ObserveRecorder(self)
        self._instrument = InstrumentRecorder(self)
        if self._guard is not None:
            try:
                self._guard.acquire(self._session_id)
            except Exception as exc:
                self._closed = True
                raise exc

    @property
    def interaction_id(self) -> str:
        """Return the immutable interaction identifier."""
        return self._interaction_id

    @property
    def session_id(self) -> SessionId:
        """Return the session identifier this interaction targets."""
        return self._session_id

    @property
    def window(self) -> WindowRecorder:
        """Return the window control recorder namespace."""
        return self._window

    @property
    def observe(self) -> ObserveRecorder:
        """Return the observation recorder namespace."""
        return self._observe

    @property
    def instrument(self) -> InstrumentRecorder:
        """Return the instrumentation recorder namespace."""
        return self._instrument

    def wait(self, duration_ms: int, *, before_ms: int = 0, after_ms: int = 0) -> QueueAck:
        """Record an explicit wait between operations."""
        return self._record_operation(
            family="timing",
            verb="wait",
            args={"duration_ms": _as_duration(duration_ms)},
            timing=OperationTiming(before_ms=before_ms, after_ms=after_ms),
            label=None,
        )

    def hold_key(self, key: str, duration_ms: int) -> tuple[QueueAck, QueueAck, QueueAck]:
        """Record a held key as an explicit down/wait/up triple (origin='hold').

        Args:
            key: Key identifier to hold down and release.
            duration_ms: Hold duration in milliseconds (non-negative).

        Returns:
            Tuple of QueueAck records for the down, wait, and up operations.
        """
        validated_key = _as_key(key)
        validated_duration = _as_duration(duration_ms)
        ack_down = self._record_operation(
            family="window",
            verb="key_down",
            args={"key": validated_key},
            timing=OperationTiming(),
            label=None,
            origin="hold",
        )
        ack_wait = self._record_operation(
            family="timing",
            verb="wait",
            args={"duration_ms": validated_duration},
            timing=OperationTiming(),
            label=None,
            origin="hold",
        )
        ack_up = self._record_operation(
            family="window",
            verb="key_up",
            args={"key": validated_key},
            timing=OperationTiming(),
            label=None,
            origin="hold",
        )
        return (ack_down, ack_wait, ack_up)

    def hold_button(
        self,
        button: str,
        duration_ms: int,
        at: Mapping[str, object] | None = None,
    ) -> tuple[QueueAck, QueueAck, QueueAck]:
        """Record a held pointer button as an explicit down/wait/up triple.

        Args:
            button: Pointer button identifier to hold down and release.
            duration_ms: Hold duration in milliseconds (non-negative).
            at: Optional pointer coordinates mapping; None omits coordinates.

        Returns:
            Tuple of QueueAck records for the down, wait, and up operations.
        """
        validated_button = _as_button(button)
        validated_duration = _as_duration(duration_ms)
        point = _as_point(at)
        args: dict[str, Any] = {"button": validated_button}
        args.update(point)
        ack_down = self._record_operation(
            family="window",
            verb="pointer_down",
            args=dict(args),
            timing=OperationTiming(),
            label=None,
            origin="hold",
        )
        ack_wait = self._record_operation(
            family="timing",
            verb="wait",
            args={"duration_ms": validated_duration},
            timing=OperationTiming(),
            label=None,
            origin="hold",
        )
        ack_up = self._record_operation(
            family="window",
            verb="pointer_up",
            args=dict(args),
            timing=OperationTiming(),
            label=None,
            origin="hold",
        )
        return (ack_down, ack_wait, ack_up)

    def _record_operation(
        self,
        *,
        family: Literal["window", "observe", "instrument", "timing"],
        verb: str,
        args: Mapping[str, Any],
        timing: OperationTiming,
        label: str | None,
        origin: Literal["direct", "hold"] = "direct",
    ) -> QueueAck:
        """Validate, append, and acknowledge one operation (inert)."""
        if self._closed:
            raise RuntimeError("InteractionBuilder is already closed")
        op_id, position = self._allocator.next_operation_id()
        operation = Operation(
            operation_id=op_id,
            position=position,
            family=family,
            verb=verb,
            args=args,
            timing=timing,
            label=label,
            origin=origin,
        )
        self._operations.append(operation)
        return QueueAck(
            interaction_id=self._interaction_id,
            operation_id=op_id,
            position=position,
        )

    def run(self) -> Interaction:
        """Finalize and return the immutable Interaction snapshot.

        Raises:
            RuntimeError: If the builder has already run or been discarded.
        """
        if self._closed:
            raise RuntimeError("InteractionBuilder is already closed")
        self._closed = True
        try:
            if self._guard is not None:
                self._guard.release(self._session_id)
            return Interaction(
                interaction_id=self._interaction_id,
                session_id=self._session_id,
                operations=tuple(self._operations),
                limits=self._limits,
                evidence=self._evidence,
                recording=self._recording,
            )
        finally:
            if self._guard is not None:
                self._guard.release(self._session_id)

    def discard(self) -> None:
        """Discard the interaction without executing; idempotent."""
        if self._closed:
            return
        self._closed = True
        try:
            if self._guard is not None:
                self._guard.release(self._session_id)
            self._operations.clear()
        finally:
            if self._guard is not None:
                self._guard.release(self._session_id)

    def __enter__(self) -> InteractionBuilder:
        """Return self for use as a context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> Literal[False]:
        """Run on clean exit; discard on exception; always release the guard."""
        try:
            if exc_type is None:
                self.run()
            else:
                self.discard()
        finally:
            if self._guard is not None:
                self._guard.release(self._session_id)
        return False
