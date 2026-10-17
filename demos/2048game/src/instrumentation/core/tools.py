"""CoreTools read tools and resources (Task 7). Stdlib only."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.schema import build_achievements, build_state


@dataclass(frozen=True)
class ToolSpec:
    """Frozen record carrying one tool's metadata and handler.

    Attributes:
        name: Tool name key used by CoreTools.call.
        description: Human-readable tool description.
        input_schema: JSON-schema dict constraining params (empty object).
        handler: Callable invoked with (port, frame_source).
        mutates: Always False for the read-only Task 7 tools.
    """

    name: str
    description: str
    input_schema: dict
    handler: Callable[..., Any]
    mutates: bool


def handle_get_state(port: object, frame_source: Callable[[], int]) -> dict:
    """Return the versioned State payload for the bound port."""
    return build_state(port)


def handle_list_achievements(port: object, frame_source: Callable[[], int]) -> dict:
    """Return the achievement-entry payload for the bound port."""
    return build_achievements(port)


def handle_get_ready(port: object, frame_source: Callable[[], int]) -> dict:
    """Report readiness plus the current frame counter.

    Args:
        port: ModelPort bound to a live App.
        frame_source: Callable returning the current frame counter.

    Returns:
        Dict with keys "ready" and "frame" in that order.
    """
    renderer_value = port.renderer()
    running_value = port.running()
    ready = (renderer_value is not None) and (running_value is True)
    frame_value = frame_source()
    return {"ready": ready, "frame": frame_value}


_EMPTY_SCHEMA: dict = {"type": "object", "properties": {}, "additionalProperties": False}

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
}

RESOURCES: dict[str, str] = {
    "game://state": "get_state",
    "game://achievements": "list_achievements",
}


class CoreTools:
    """Dispatcher binding a read port and frame source."""

    def __init__(self, port: object, *, frame_source: Callable[[], int] = lambda: 0) -> None:
        """Bind a read port and frame source.

        Args:
            port: ModelPort bound to a live App.
            frame_source: Callable returning the current frame counter.
        """
        self._port = port
        self._frame_source = frame_source

    def call(self, name: str, params: object) -> dict:
        """Dispatch a named read tool with bound enforcement.

        Args:
            name: Tool name key in TOOLS.
            params: Must be None; any other value is rejected.

        Returns:
            Handler result dict.

        Raises:
            CoreError: UNKNOWN_TOOL, INVALID_PARAMS, RESULT_TOO_LARGE, INTERNAL.
        """
        if name not in TOOLS:
            raise CoreError(ErrorCode.UNKNOWN_TOOL, "unknown tool: " + str(name))
        spec = TOOLS[name]
        if params is not None:
            raise CoreError(ErrorCode.INVALID_PARAMS, name + ": params not accepted")
        result = spec.handler(self._port, self._frame_source)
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
