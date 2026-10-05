"""Single canonical registry for sequence action verbs and parameter schemas.

Adding a verb requires editing this module only; sequence/model.py,
sequence/dispatch.py, regression/generator.py, and regression/emitter.py
all consume these definitions directly.
"""

from __future__ import annotations

WINDOW_VERBS: frozenset[str] = frozenset(
    {
        "key",
        "key_down",
        "key_up",
        "type_text",
        "hotkey",
        "click",
        "double_click",
        "move",
        "pointer_down",
        "pointer_up",
        "drag",
        "scroll",
    }
)
OBSERVE_VERBS: frozenset[str] = frozenset({"screenshot", "crop"})
INSTRUMENT_VERBS: frozenset[str] = frozenset({"call", "list_tools", "list_resources", "read"})
TIMING_VERBS: frozenset[str] = frozenset({"wait"})
ALL_ACTION_VERBS: frozenset[str] = frozenset(
    set(WINDOW_VERBS) | set(OBSERVE_VERBS) | set(INSTRUMENT_VERBS) | set(TIMING_VERBS)
)

WINDOW_VERB_SCHEMAS: dict[str, tuple[dict[str, type], dict[str, type]]] = {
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

OBSERVE_VERB_SCHEMAS: dict[str, tuple[dict[str, type], dict[str, type]]] = {
    "screenshot": ({}, {"label": str, "image_ref": str}),
    "crop": ({"source_op_id": str, "region": dict}, {}),
}

INSTRUMENT_VERB_SCHEMAS: dict[str, tuple[dict[str, type], dict[str, type]]] = {
    "call": ({"name": str}, {"arguments": dict, "timeout_ms": int}),
    "list_tools": ({}, {"timeout_ms": int}),
    "list_resources": ({}, {"timeout_ms": int}),
    "read": ({"uri": str}, {"timeout_ms": int}),
}


def get_canonical_verb_schema(verb: str) -> tuple[dict[str, type], dict[str, type]]:
    """Return the (required, optional) schema for a canonical action verb.

    Args:
        verb: Action verb name.

    Returns:
        Tuple of required-arg and optional-arg type mappings.

    Raises:
        KeyError: If the verb is not in the canonical registry.
    """
    for table in (WINDOW_VERB_SCHEMAS, OBSERVE_VERB_SCHEMAS, INSTRUMENT_VERB_SCHEMAS):
        if verb in table:
            return table[verb]
    raise KeyError(f"Unknown canonical verb: {verb!r}")
