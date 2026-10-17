"""CoreTools read and setup tools with resources (Task 5). Stdlib only."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from src.game import rules
from src.game.board import Board
from src.game.score import load_high_score
from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.schema import (
    build_achievements,
    build_high_score_info,
    build_state,
    validate_board,
    validate_path,
    validate_score,
    validate_seed,
)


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


def validate_params(spec: ToolSpec, params: object) -> dict:
    """Enforce additionalProperties:false from the spec's declared properties.

    Args:
        spec: ToolSpec being dispatched.
        params: Submitted params mapping, or None.

    Returns:
        Params mapping to hand to the handler.

    Raises:
        CoreError: INVALID_PARAMS when params is not a mapping or has unknown keys.
    """
    if params is None:
        return {}
    if not isinstance(params, Mapping):
        raise CoreError(ErrorCode.INVALID_PARAMS, spec.name + ": params not accepted")
    allowed = spec.input_schema.get("properties", {})
    for key in params:
        if key not in allowed:
            raise CoreError(ErrorCode.INVALID_PARAMS, spec.name + ": unknown parameter")
    return dict(params)


def _read_params(name: str, params: object) -> dict:
    """Accept only None for read tools, preserving legacy messages.

    Args:
        name: Tool name for the error message.
        params: Submitted params value; must be None.

    Returns:
        Empty dict when params is None.

    Raises:
        CoreError: INVALID_PARAMS with '<name>: params not accepted' otherwise.
    """
    if params is not None:
        raise CoreError(ErrorCode.INVALID_PARAMS, name + ": params not accepted")
    return {}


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
        params: Ignored; any non-empty mapping is rejected.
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
}

RESOURCES: dict[str, str] = {
    "game://state": "get_state",
    "game://achievements": "list_achievements",
}


class CoreTools:
    """Dispatcher binding a port, frame source, and one-shot seed."""

    def __init__(self, port: object, *, frame_source: object = lambda: 0) -> None:
        """Bind a port, frame source, and empty one-shot seed.

        Args:
            port: ModelPort bound to a live App.
            frame_source: Callable returning the current frame counter.
        """
        self._port = port
        self._frame_source = frame_source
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
            if not validate_seed(seed):
                raise CoreError(ErrorCode.INVALID_PARAMS, "reset: seed range")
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
        if not validate_seed(seed):
            raise CoreError(ErrorCode.INVALID_PARAMS, "set_seed: seed range")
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
        if not validate_board(board, rows, cols):
            raise CoreError(ErrorCode.INVALID_PARAMS, "load_board: board shape")
        score = clean["score"]
        if not validate_score(score):
            raise CoreError(ErrorCode.INVALID_PARAMS, "load_board: score range")
        self._port.install_run(None, board, score)
        installed = self._port.board()
        self._port._app.game_over = rules.is_game_over(Board(grid=installed))
        return build_state(self._port)

    def _do_set_high_score_path(self, params: object) -> dict:
        """Adopt a high-score file, install its value in memory, never write."""
        clean = validate_params(self._specs["set_high_score_path"], params)
        if "path" not in clean:
            raise CoreError(ErrorCode.INVALID_PARAMS, "set_high_score_path: path required")
        path = clean["path"]
        if not validate_path(path):
            raise CoreError(ErrorCode.INVALID_PARAMS, "set_high_score_path: path invalid")
        if os.path.isfile(path):
            high_score = load_high_score(path)
        else:
            high_score = 0
        self._port.set_high_score(path, high_score)
        return build_high_score_info(self._port)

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
        try:
            result = handler(self._port, params, self._frame_source)
        except TypeError:
            result = handler(self._port, self._frame_source)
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
