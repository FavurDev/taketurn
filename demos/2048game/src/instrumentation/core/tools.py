"""CoreTools read and setup tools with resources (Task 5). Stdlib only."""

from __future__ import annotations

import inspect
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from src.game.score import load_high_score
from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.schema import (
    STATE_SCHEMA_ID,
    board_error,
    build_achievements,
    build_high_score_info,
    build_state,
    path_error,
    score_error,
    seed_error,
)
from src.instrumentation.core.simulate import handle_get_rules, handle_simulate_move


@dataclass(frozen=True)
class ToolSpec:
    """Frozen record carrying one tool's metadata and handler.

    Attributes:
        name: Tool name key used by CoreTools.call.
        description: Human-readable tool description.
        input_schema: JSON-schema dict constraining params.
        handler: Callable invoked with (port, params, frame_source).
        mutates: True for setup tools that change live state.
    """

    name: str
    description: str
    input_schema: dict
    handler: Callable[..., Any] | None
    mutates: bool
    refused_on_game_over: bool = False


def _invoke(handler: Callable[..., Any], port: object, params: object, frame_source: object) -> Any:
    """Call a handler after a pre-invocation arity check.

    Args:
        handler: Tool handler accepting (port, params, frame_source) or (port, frame_source).
        port: ModelPort bound to a live App.
        params: Validated params mapping.
        frame_source: Callable returning the current frame counter.

    Returns:
        Handler result.

    Raises:
        TypeError: When the handler arity matches neither form; surfaces naturally.
    """
    try:
        sig = inspect.signature(handler)
    except (ValueError, TypeError):
        return handler(port, params, frame_source)
    try:
        sig.bind(port, params, frame_source)
    except TypeError:
        pass
    else:
        return handler(port, params, frame_source)
    try:
        sig.bind(port, frame_source)
    except TypeError:
        return handler(port, params, frame_source)
    return handler(port, frame_source)


def validate_params(spec: ToolSpec, params: object) -> dict:
    """Enforce additionalProperties:false plus per-field schema rules.

    Args:
        spec: ToolSpec being dispatched.
        params: Submitted params mapping, or None.

    Returns:
        Params mapping to hand to the handler.

    Raises:
        CoreError: INVALID_PARAMS when params is not a mapping, has unknown keys,
            or a supplied field violates its schema rule.
    """
    name = spec.name
    if params is None:
        params = {}
    if not isinstance(params, Mapping):
        raise CoreError(ErrorCode.INVALID_PARAMS, name + ": params: expected object")
    allowed = spec.input_schema.get("properties", {})
    for key in params:
        if key not in allowed:
            raise CoreError(ErrorCode.INVALID_PARAMS, name + ": unknown parameter: " + str(key))
    if "seed" in allowed and "seed" in params:
        reason = seed_error(params["seed"])
        if reason is not None:
            raise CoreError(ErrorCode.INVALID_PARAMS, name + ": seed: " + reason)
    if "board" in allowed and "board" in params:
        reason = board_error(params["board"], 4, 4)
        if reason is not None:
            raise CoreError(ErrorCode.INVALID_PARAMS, name + ": board: " + reason)
    if "score" in allowed and "score" in params:
        reason = score_error(params["score"])
        if reason is not None:
            raise CoreError(ErrorCode.INVALID_PARAMS, name + ": score: " + reason)
    if "path" in allowed and "path" in params:
        reason = path_error(params["path"])
        if reason is not None:
            raise CoreError(ErrorCode.INVALID_PARAMS, name + ": path: " + reason)
    return dict(params)


def _read_params(name: str, params: object) -> dict:
    """Accept None or an empty mapping for read tools.

    Args:
        name: Tool name for the error message.
        params: Submitted params value; None or a mapping.

    Returns:
        Empty dict when params is None or empty.

    Raises:
        CoreError: INVALID_PARAMS with '<name>: params: expected object' for
            non-mappings, or '<name>: unknown parameter: <first_key>' for
            non-empty mappings.
    """
    if params is None:
        return {}
    if not isinstance(params, Mapping):
        raise CoreError(ErrorCode.INVALID_PARAMS, name + ": params: expected object")
    if len(params) == 0:
        return {}
    first_key = next(iter(params))
    raise CoreError(ErrorCode.INVALID_PARAMS, name + ": unknown parameter: " + str(first_key))


def handle_get_state(port: object, params: object, frame_source: Callable[[], int]) -> dict:
    """Return the versioned State payload for the bound port."""
    _read_params("get_state", params)
    return build_state(port)


def handle_list_achievements(port: object, params: object, frame_source: Callable[[], int]) -> dict:
    """Return the achievement-entry payload for the bound port."""
    _read_params("list_achievements", params)
    return build_achievements(port)


def handle_get_ready(port: object, params: object, frame_source: Callable[[], int]) -> dict:
    """Report readiness plus the current frame counter.

    Args:
        port: ModelPort bound to a live App.
        params: Must be None or empty; any non-empty mapping is rejected.
        frame_source: Callable returning the current frame counter.

    Returns:
        Dict with keys "ready" and "frame" in that order.
    """
    _read_params("get_ready", params)
    renderer_value = port.renderer()
    running_value = port.running()
    ready = (renderer_value is not None) and (running_value is True)
    frame_value = frame_source()
    return {"ready": ready, "frame": frame_value}


def handle_get_capabilities(port: object, params: object, frame_source: Callable[[], int]) -> dict:
    """Return the schema id, tool specs, and resource names."""
    _read_params("get_capabilities", params)
    return build_capabilities()


def build_capabilities() -> dict:
    """Enumerate the capability set: schema id, tool specs, resources.

    Returns:
        Dict with keys "schema", "tools", and "resources" in that order.
    """
    tools_list = [
        {
            "name": spec.name,
            "description": spec.description,
            "input_schema": spec.input_schema,
            "mutates": spec.mutates,
        }
        for spec in TOOLS.values()
    ]
    return {"schema": STATE_SCHEMA_ID, "tools": tools_list, "resources": sorted(RESOURCES)}


TOOLS: dict[str, ToolSpec] = {
    "get_state": ToolSpec(
        name="get_state",
        description="Return the versioned 2048 State payload.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=handle_get_state,
        mutates=False,
    ),
    "list_achievements": ToolSpec(
        name="list_achievements",
        description="Return the 10 achievement entries in registry order.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=handle_list_achievements,
        mutates=False,
    ),
    "get_ready": ToolSpec(
        name="get_ready",
        description="Report readiness and the current frame counter.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=handle_get_ready,
        mutates=False,
    ),
    "reset": ToolSpec(
        name="reset",
        description="Reset the run, optionally with an explicit seed.",
        input_schema={
            "type": "object",
            "properties": {"seed": {"type": "integer"}},
            "additionalProperties": False,
        },
        handler=None,
        mutates=True,
    ),
    "load_board": ToolSpec(
        name="load_board",
        refused_on_game_over=True,
        description="Install a board and score, deriving game-over from the board.",
        input_schema={
            "type": "object",
            "properties": {
                "board": {
                    "type": "array",
                    "items": {"type": "array", "items": {"type": "integer"}},
                },
                "score": {"type": "integer"},
            },
            "required": ["board", "score"],
            "additionalProperties": False,
        },
        handler=None,
        mutates=True,
    ),
    "set_seed": ToolSpec(
        name="set_seed",
        refused_on_game_over=True,
        description="Store a seed for the next reset.",
        input_schema={
            "type": "object",
            "properties": {"seed": {"type": "integer"}},
            "required": ["seed"],
            "additionalProperties": False,
        },
        handler=None,
        mutates=True,
    ),
    "set_high_score_path": ToolSpec(
        name="set_high_score_path",
        refused_on_game_over=True,
        description="Adopt a high-score file and install its value in memory.",
        input_schema={
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        handler=None,
        mutates=True,
    ),
    "get_capabilities": ToolSpec(
        name="get_capabilities",
        description="Return the schema id, tool specs, and resource names.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=handle_get_capabilities,
        mutates=False,
    ),
    "simulate_move": ToolSpec(
        name="simulate_move",
        description="Predict a slide plus the pending twist spawn on copies; never mutates live state.",
        input_schema={
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]}
            },
            "required": ["direction"],
            "additionalProperties": False,
        },
        handler=handle_simulate_move,
        mutates=False,
        refused_on_game_over=False,
    ),
    "get_rules": ToolSpec(
        name="get_rules",
        description="Return the static 2048 rules constants.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=handle_get_rules,
        mutates=False,
        refused_on_game_over=False,
    ),
}

RESOURCES: dict[str, str] = {
    "game://state": "get_state",
    "game://achievements": "list_achievements",
}


class CoreTools:
    """Dispatcher binding a port, frame source, one-shot seed, and optional default seed.

    The default seed is passed to ``install_run`` by ``load_board`` when no
    one-shot seed is pending.
    """

    def __init__(
        self,
        port: object,
        *,
        frame_source: object = lambda: 0,
        default_seed: int | None = None,
    ) -> None:
        """Bind a port, frame source, optional default seed, and empty one-shot seed.

        Args:
            port: ModelPort bound to a live App.
            frame_source: Callable returning the current frame counter.
            default_seed: Optional seed passed to ``install_run`` by ``load_board``.
        """
        self._port = port
        self._frame_source = frame_source
        self._default_seed: int | None = default_seed
        self._pending_seed: int | None = None
        self._specs: dict[str, ToolSpec] = dict(TOOLS)
        self._specs["reset"] = replace(TOOLS["reset"], handler=lambda p, pr, fs: self._do_reset(pr))
        self._specs["load_board"] = replace(
            TOOLS["load_board"], handler=lambda p, pr, fs: self._do_load_board(pr)
        )
        self._specs["set_seed"] = replace(
            TOOLS["set_seed"], handler=lambda p, pr, fs: self._do_set_seed(pr)
        )
        self._specs["set_high_score_path"] = replace(
            TOOLS["set_high_score_path"], handler=lambda p, pr, fs: self._do_set_high_score_path(pr)
        )

    def _do_reset(self, params: object) -> dict:
        """Reset the run using explicit, stored, or no seed; always consume stored."""
        clean = validate_params(self._specs["reset"], params)
        if "seed" in clean:
            seed = clean["seed"]
            reason = seed_error(seed)
            if reason is not None:
                raise CoreError(ErrorCode.INVALID_PARAMS, "reset: seed: " + reason)
        elif self._pending_seed is not None:
            seed = self._pending_seed
        else:
            seed = None
        self._pending_seed = None
        self._port.install_run(seed, None, None)
        return build_state(self._port)

    def _do_set_seed(self, params: object) -> dict:
        """Store a seed for one-shot use by the next reset."""
        clean = validate_params(self._specs["set_seed"], params)
        if "seed" not in clean:
            raise CoreError(ErrorCode.INVALID_PARAMS, "set_seed: seed required")
        seed = clean["seed"]
        reason = seed_error(seed)
        if reason is not None:
            raise CoreError(ErrorCode.INVALID_PARAMS, "set_seed: seed: " + reason)
        self._pending_seed = seed
        return {"seed": seed, "pending": True}

    def _do_load_board(self, params: object) -> dict:
        """Install a caller-supplied board and score."""
        clean = validate_params(self._specs["load_board"], params)
        if "board" not in clean or "score" not in clean:
            raise CoreError(ErrorCode.INVALID_PARAMS, "load_board: board and score required")
        live = self._port.board()
        rows = len(live)
        cols = len(live[0])
        board = clean["board"]
        reason = board_error(board, rows, cols)
        if reason is not None:
            raise CoreError(ErrorCode.INVALID_PARAMS, "load_board: board: " + reason)
        score = clean["score"]
        reason = score_error(score)
        if reason is not None:
            raise CoreError(ErrorCode.INVALID_PARAMS, "load_board: score: " + reason)
        self._port.install_run(self._default_seed, board, score)
        return build_state(self._port)

    def _do_set_high_score_path(self, params: object) -> dict:
        """Adopt a high-score file, install its value in memory, never write."""
        clean = validate_params(self._specs["set_high_score_path"], params)
        if "path" not in clean:
            raise CoreError(ErrorCode.INVALID_PARAMS, "set_high_score_path: path required")
        path = clean["path"]
        reason = path_error(path)
        if reason is not None:
            raise CoreError(ErrorCode.INVALID_PARAMS, "set_high_score_path: path: " + reason)
        if os.path.isfile(path):
            high_score = load_high_score(path)
        else:
            high_score = 0
        self._port.set_high_score(path, high_score)
        return build_high_score_info(self._port)

    def refused_on_game_over_names(self) -> frozenset[str]:
        """Return names of tools refused while the game is over."""
        return frozenset(
            name
            for name, spec in self._specs.items()
            if bool(getattr(spec, "refused_on_game_over", False))
        )

    @property
    def port(self) -> object:
        """Return the bound ModelPort (public accessor for policy probes)."""
        return self._port

    def game_over(self) -> bool:
        """Return the live game-over flag via the bound port.

        Fails closed: when the bound port's game_over probe is absent or raises,
        raises CoreError(ErrorCode.INTERNAL, ...) instead of returning False or
        letting the raw exception escape.
        """
        method = getattr(self._port, "game_over", None)
        if not callable(method):
            raise CoreError(ErrorCode.INTERNAL, "game_over: probe unavailable")
        try:
            return bool(method())
        except CoreError:
            raise
        except Exception as exc:
            raise CoreError(ErrorCode.INTERNAL, "game_over: " + type(exc).__name__) from exc

    def call(self, name: str, params: object = None) -> dict:
        """Dispatch a named tool with bound enforcement.

        Args:
            name: Tool name key in TOOLS.
            params: Params mapping or None.

        Returns:
            Handler result dict.

        Raises:
            CoreError: UNKNOWN_TOOL, INVALID_PARAMS, RESULT_TOO_LARGE, INTERNAL.
        """
        spec = self._specs.get(name)
        if spec is None:
            spec = TOOLS.get(name)
        if spec is None:
            raise CoreError(ErrorCode.UNKNOWN_TOOL, "unknown tool: " + str(name))
        handler = spec.handler
        if handler is None:
            raise CoreError(ErrorCode.INTERNAL, "unbound handler: " + str(name))
        if spec.mutates or spec.input_schema.get("properties"):
            validated = validate_params(spec, params)
        else:
            validated = _read_params(name, params)
        result = _invoke(handler, self._port, validated, self._frame_source)
        encode_bounded(result)
        return result

    def read_resource(self, uri: str) -> dict:
        """Return a resource envelope byte-equal to the matching tool result.

        Args:
            uri: Resource URI key in RESOURCES.

        Returns:
            Dict with keys "uri", "mimeType", "text" in that order.

        Raises:
            CoreError: UNKNOWN_RESOURCE or propagated bound errors.
        """
        if uri not in RESOURCES:
            raise CoreError(ErrorCode.UNKNOWN_RESOURCE, "unknown resource: " + str(uri))
        tool_name = RESOURCES[uri]
        result = self.call(tool_name, None)
        encoded_bytes = encode_bounded(result)
        text = encoded_bytes.decode("utf-8")
        return {"uri": uri, "mimeType": "application/json", "text": text}
