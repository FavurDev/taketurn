"""OperationDispatcher: the only place an Operation becomes an effect (ADR-604).

Closed match on (family, verb). Every arm calls a service that already exists:
window and observe ops through SessionRegistry.execute_async with ZERO timing,
instrument ops through InstrumentService methods with op.timeout_ms, and
timing.wait through the injected Clock. Unmapped pairs raise TT-124.
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 6: Created OperationDispatcher over the existing
#   SessionRegistry / InstrumentService / Clock substrate with zero timing
#   passed to services (the executor applies timing once, ADR-605). Crop
#   dispatch resolves its source observation from the RunContext's prior
#   results (design §9.5 result-referencing seam).
# - Phase 6 Sprint 3 Task 5: Default observe.screenshot image_ref routing to
#   runs/<run_id>/observations/<op_id>.png when op.args omits image_ref.

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from taketurn.errors import InvalidOperationError
from taketurn.sequence.model import JsonValue, Operation

if TYPE_CHECKING:
    from taketurn.instrument.service import InstrumentService
    from taketurn.models import SessionId
    from taketurn.session import SessionRegistry
    from taketurn.timing import Clock

_DEFAULT_INSTRUMENT_TIMEOUT_MS = 5000

# IMPLEMENTATION DECISION: closed window verb allowlist + typed per-verb schemas
# derived from WindowRecorder in builder.py (the authoritative 12-verb surface,
# matching WINDOW_VERBS in model.py). Rationale: dispatch is the only place an
# Operation becomes an effect, so unmapped verbs / extra keys / wrong types must
# raise TT-124 here, before SessionRegistry.execute_async. Alternatives:
# validating in the model (insufficient — raw Operations can bypass
# __post_init__) or in the executor (too late — wrong layer).
# Each entry maps verb -> (required args, optional args) with expected types.
_WINDOW_VERB_SCHEMAS: dict[str, tuple[dict[str, type], dict[str, type]]] = {
    "key": ({"key": str}, {}),
    "key_down": ({"key": str}, {}),
    "key_up": ({"key": str}, {}),
    "type_text": ({"text": str}, {}),
    "hotkey": ({"keys": list}, {}),
    "click": ({}, {"x": int, "y": int, "button": str}),
    "double_click": ({}, {"x": int, "y": int, "button": str}),
    "move": ({"x": int, "y": int}, {}),
    "pointer_down": ({}, {"x": int, "y": int, "button": str}),
    "pointer_up": ({}, {"x": int, "y": int, "button": str}),
    "drag": (
        {"start_x": int, "start_y": int, "end_x": int, "end_y": int},
        {"button": str},
    ),
    "scroll": ({"delta": int}, {"x": int, "y": int}),
}


def _window_arg_matches(value: Any, expected: type) -> bool:
    """Check a window arg value against its expected schema type."""
    if expected is int:
        return isinstance(value, int) and not isinstance(value, bool)
    if expected is list:
        return isinstance(value, (list, tuple))
    return isinstance(value, expected)


@dataclass(frozen=True)
class RunContext:
    """Per-run dispatch context: session, run id, and prior step results."""

    session_id: SessionId
    run_id: str
    results: Mapping[str, JsonValue | None]


@dataclass(frozen=True)
class DispatchOutcome:
    """Result projection of one dispatched operation."""

    value: JsonValue | None
    artifact_ref: str | None = None


class OperationDispatcher:
    """Closed family/verb dispatch over the existing service substrate."""

    def __init__(
        self,
        sessions: SessionRegistry,
        instrument: InstrumentService | None = None,
        clock: Clock | None = None,
    ) -> None:
        """Store the substrate handles.

        Args:
            sessions: SessionRegistry providing execute_async dispatch.
            instrument: Optional InstrumentService for instrument operations.
            clock: Optional Clock for timing.wait dispatch.
        """
        self._sessions = sessions
        self._instrument = instrument
        self._clock = clock

    async def dispatch(self, op: Operation, ctx: RunContext) -> DispatchOutcome:
        """Dispatch one operation through the closed (family, verb) match.

        Args:
            op: Captured operation to dispatch.
            ctx: Run context carrying the session, run id, and prior results.

        Returns:
            DispatchOutcome with the service's JSON-compatible result projection.

        Raises:
            InvalidOperationError: For an unmapped (family, verb) pair (TT-124).
            TakeTurnError: The service's typed error, unchanged.
        """
        family = op.family
        verb = op.verb
        if family == "window":
            return await self._dispatch_window(op, ctx, verb)
        if family == "observe":
            return await self._dispatch_observe(op, ctx, verb)
        if family == "instrument":
            return await self._dispatch_instrument(op, ctx, verb)
        if family == "timing" and verb == "wait":
            if self._clock is None:
                raise InvalidOperationError(
                    "timing.wait dispatch requires an injected Clock",
                    operation_id=op.operation_id,
                    family=family,
                    verb=verb,
                )
            duration = op.args.get("duration_ms")
            if not isinstance(duration, int) or isinstance(duration, bool):
                raise InvalidOperationError(
                    "timing.wait requires an integer duration_ms",
                    operation_id=op.operation_id,
                    family=family,
                    verb=verb,
                )
            await self._clock.sleep_ms(duration)
            return DispatchOutcome(value=None)
        raise InvalidOperationError(
            f"unmapped (family, verb) pair ({family!r}, {verb!r})",
            operation_id=op.operation_id,
            family=family,
            verb=verb,
        )

    async def _dispatch_window(self, op: Operation, ctx: RunContext, verb: str) -> DispatchOutcome:
        """Dispatch a window verb through SessionRegistry.execute_async with zero timing."""
        schema = _WINDOW_VERB_SCHEMAS.get(verb)
        if schema is None:
            raise InvalidOperationError(
                f"Window operation verb '{verb}' is not supported",
                operation_id=op.operation_id,
                family="window",
                verb=verb,
            )
        required, optional = schema
        op_args = dict(op.args)
        allowed = set(required) | set(optional)
        for key in op_args:
            if key not in allowed:
                raise InvalidOperationError(
                    f"Unexpected argument '{key}' for window verb '{verb}'",
                    operation_id=op.operation_id,
                    family="window",
                    verb=verb,
                )
        for req_key, req_type in required.items():
            if req_key not in op_args:
                raise InvalidOperationError(
                    f"Missing required argument '{req_key}' for window verb '{verb}'",
                    operation_id=op.operation_id,
                    family="window",
                    verb=verb,
                )
        for key, value in op_args.items():
            expected = required.get(key, optional.get(key))
            assert expected is not None
            if not _window_arg_matches(value, expected):
                raise InvalidOperationError(
                    f"Argument '{key}' for window verb '{verb}' must be of type {expected.__name__}",
                    operation_id=op.operation_id,
                    family="window",
                    verb=verb,
                )
        if verb == "type_text":
            return await self._dispatch_type_text(op, ctx)
        target_op = "key_press" if verb == "key" else verb
        payload = dict(op_args)
        result = await self._sessions.execute_async(ctx.session_id, target_op, payload, None)
        return DispatchOutcome(value=_as_json_value(result))

    async def _dispatch_type_text(self, op: Operation, ctx: RunContext) -> DispatchOutcome:
        """Expand type_text into shift-aware key presses (frozen VkKeyScan drops shift).

        The frozen adapter resolves single chars via ``VkKeyScanW & 0xFF``,
        discarding the shift modifier, so an uppercase char typed as a bare
        ``type_text`` arrives lowercase. Expanding here (non-frozen) preserves
        case without touching frozen substrate: uppercase ASCII letters are
        wrapped in an explicit Shift hold around the lowercase key press.
        """
        text = op.args.get("text")
        needs_shift = isinstance(text, str) and any(
            len(c) == 1 and c.isalpha() and c.isupper() and c.isascii() for c in text
        )
        if not needs_shift:
            # Fast path: no shift-dependent chars, so the frozen per-char
            # path is case-faithful; forward verbatim (op-stream contract).
            result = await self._sessions.execute_async(
                ctx.session_id, "type_text", dict(op.args), None
            )
            return DispatchOutcome(value=_as_json_value(result))
        # Type narrowing only: needs_shift true implies text is str; assert
        # narrows JsonValue|None to str for the shift-expansion below.
        # IMPLEMENTATION DECISION: assert over cast. Rationale: zero runtime
        # change in practice (unreachable for non-str), fails loudly if
        # invariant ever violated. Alternatives: cast() (silent), typed local.
        assert isinstance(text, str)
        length = 0
        index = 0
        while index < len(text):
            char = text[index]
            if len(char) == 1 and char.isalpha() and char.isupper() and char.isascii():
                end = index
                while (
                    end < len(text)
                    and len(text[end]) == 1
                    and text[end].isalpha()
                    and text[end].isupper()
                    and text[end].isascii()
                ):
                    end += 1
                await self._sessions.execute_async(
                    ctx.session_id, "key_down", {"key": "shift"}, None
                )
                try:
                    for upper in text[index:end]:
                        await self._sessions.execute_async(
                            ctx.session_id, "key_press", {"key": upper.lower()}, None
                        )
                finally:
                    await self._sessions.execute_async(
                        ctx.session_id, "key_up", {"key": "shift"}, None
                    )
                length += end - index
                index = end
            else:
                await self._sessions.execute_async(ctx.session_id, "key_press", {"key": char}, None)
                length += 1
                index += 1
        return DispatchOutcome(value={"dispatched": "type_text", "length": length})

    async def _dispatch_observe(self, op: Operation, ctx: RunContext, verb: str) -> DispatchOutcome:
        """Dispatch observe.screenshot / observe.crop with zero timing."""
        if verb == "screenshot":
            payload: dict[str, object] = {"inline_bytes": False}
            label = op.args.get("label")
            if label is not None:
                payload["label"] = label
            image_ref = op.args.get("image_ref")
            if isinstance(image_ref, str) and image_ref:
                payload["image_ref"] = image_ref
            else:
                payload["image_ref"] = (
                    "runs/" + ctx.run_id + "/observations/" + op.operation_id + ".png"
                )
            detect_stale = op.args.get("detect_stale")
            if isinstance(detect_stale, bool):
                payload["detect_stale"] = detect_stale
            result = await self._sessions.execute_async(ctx.session_id, "observe", payload, None)
            artifact = result.get("image_ref")
            return DispatchOutcome(
                value=_as_json_value(result),
                artifact_ref=str(artifact) if isinstance(artifact, str) else None,
            )
        if verb == "crop":
            source_op_id = op.args.get("source_op_id")
            region = op.args.get("region")
            if not isinstance(source_op_id, str) or not isinstance(region, dict):
                raise InvalidOperationError(
                    "crop requires a string source_op_id and a region mapping",
                    operation_id=op.operation_id,
                    family=op.family,
                    verb=verb,
                )
            prior = ctx.results.get(source_op_id)
            if not isinstance(prior, dict):
                raise InvalidOperationError(
                    f"crop source_op_id {source_op_id!r} has no prior observe result",
                    operation_id=op.operation_id,
                    family=op.family,
                    verb=verb,
                )
            payload = {"observation": prior, "region": dict(region)}
            result = await self._sessions.execute_async(
                ctx.session_id, "crop_observation", payload, None
            )
            return DispatchOutcome(value=_as_json_value(result))
        raise InvalidOperationError(
            f"unmapped observe verb {verb!r}",
            operation_id=op.operation_id,
            family=op.family,
            verb=verb,
        )

    async def _dispatch_instrument(
        self, op: Operation, ctx: RunContext, verb: str
    ) -> DispatchOutcome:
        """Dispatch instrument verbs through InstrumentService with op.timeout_ms."""
        if self._instrument is None:
            raise InvalidOperationError(
                "instrument dispatch requires an injected InstrumentService",
                operation_id=op.operation_id,
                family=op.family,
                verb=verb,
            )
        timeout_ms = (
            op.timing.timeout_ms
            if op.timing.timeout_ms is not None
            else _DEFAULT_INSTRUMENT_TIMEOUT_MS
        )
        instrument_kind = op.args.get("instrument")
        instrument_arg: str | None = instrument_kind if isinstance(instrument_kind, str) else None
        if verb == "call":
            name = op.args.get("name")
            arguments = op.args.get("arguments")
            if not isinstance(name, str) or not isinstance(arguments, Mapping):
                raise InvalidOperationError(
                    "instrument.call requires a string name and an arguments mapping",
                    operation_id=op.operation_id,
                    family=op.family,
                    verb=verb,
                )
            result = await self._instrument.call(
                ctx.session_id, name, arguments, instrument=instrument_arg, timeout_ms=timeout_ms
            )
            return DispatchOutcome(value=_projection(result))
        if verb == "list_tools":
            tools = await self._instrument.list_tools(
                ctx.session_id, instrument=instrument_arg, timeout_ms=timeout_ms
            )
            return DispatchOutcome(value=[_projection(d) for d in tools])
        if verb == "list_resources":
            resources = await self._instrument.list_resources(
                ctx.session_id, instrument=instrument_arg, timeout_ms=timeout_ms
            )
            return DispatchOutcome(value=[_projection(d) for d in resources])
        if verb == "read":
            uri = op.args.get("uri")
            if not isinstance(uri, str):
                raise InvalidOperationError(
                    "instrument.read requires a string uri",
                    operation_id=op.operation_id,
                    family=op.family,
                    verb=verb,
                )
            content = await self._instrument.read(
                ctx.session_id, uri, instrument=instrument_arg, timeout_ms=timeout_ms
            )
            return DispatchOutcome(value=_projection(content))
        raise InvalidOperationError(
            f"unmapped instrument verb {verb!r}",
            operation_id=op.operation_id,
            family=op.family,
            verb=verb,
        )


def _as_json_value(value: Any) -> JsonValue:
    """Coerce a service result mapping into a JSON-compatible value."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _as_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_as_json_value(v) for v in value]
    return str(value)


def _projection(result: Any) -> JsonValue:
    """Project a normalized instrument model into a JSON-compatible value."""
    if hasattr(result, "to_dict"):
        return _as_json_value(result.to_dict())
    return _as_json_value(result)
