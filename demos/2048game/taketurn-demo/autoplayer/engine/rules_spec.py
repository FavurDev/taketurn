"""Frozen rules specification parsed from a ``favur2048/rules/1`` payload.

Stdlib only. Holds :class:`RulesSpec`, :class:`RulesSpecMismatch`, the
canonical payload/spec constants, and :func:`require_canonical`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

_RULES_SCHEMA_ID = "favur2048/rules/1"
_REQUIRED_KEYS = (
    "schema",
    "size",
    "directions",
    "start_tiles",
    "spawn",
    "twist",
    "win_tile",
)
_CANONICAL_FIELDS = (
    "size",
    "directions",
    "spawn_cell",
    "spawn_values",
    "twist_kind",
    "twist_preview_depth",
)


class RulesSpecMismatch(Exception):
    """Typed refusal raised when a RulesSpec differs from CANONICAL_SPEC.

    Attributes:
        field: Name of the first differing canonical field.
        expected: Canonical value expected by the model.
        actual: Value supplied by the caller's spec.
    """

    def __init__(self, field: str, expected: object, actual: object) -> None:
        """Initialise the mismatch with field name and expected/actual values.

        Args:
            field: Name of the first differing canonical field.
            expected: Canonical value expected by the model.
            actual: Value supplied by the caller's spec.
        """
        self.field = field
        self.expected = expected
        self.actual = actual
        super().__init__(f"rules spec mismatch: {field}: expected {expected!r}, got {actual!r}")


def _is_strict_int(value: object) -> bool:
    """Return True iff value is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_number(value: object) -> bool:
    """Return True iff value is an int or float and not a bool."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@dataclass(frozen=True)
class RulesSpec:
    """Immutable parsed view of a ``favur2048/rules/1`` payload."""

    schema: str
    size: int
    directions: tuple[str, ...]
    start_tiles: int
    spawn_cell: str
    spawn_values: tuple[tuple[int, float], ...]
    spawn_source: str
    twist_name: str
    twist_kind: str
    twist_preview_depth: int
    twist_undo_rewinds_preview: bool
    win_tile: int

    @classmethod
    def from_payload(cls, payload: Mapping[str, object]) -> RulesSpec:
        """Parse and structurally validate a ``favur2048/rules/1`` payload.

        Structural defects raise ``ValueError``. Canonical-value differences
        parse cleanly and are checked later by :func:`require_canonical`.

        Args:
            payload: Mapping matching the ``favur2048/rules/1`` wire shape.

        Returns:
            Frozen :class:`RulesSpec` instance.

        Raises:
            ValueError: If any structural invariant is violated.
        """
        if not isinstance(payload, Mapping):
            raise ValueError("rules payload: expected object")

        schema = payload.get("schema")
        if schema != _RULES_SCHEMA_ID:
            raise ValueError(f"rules payload: unsupported schema: {schema!r}")

        for key in _REQUIRED_KEYS:
            if key not in payload:
                raise ValueError(f"rules payload: missing key: {key}")

        size = payload["size"]
        if not _is_strict_int(size):
            raise ValueError("rules payload: size: expected int")
        assert isinstance(size, int)

        start_tiles = payload["start_tiles"]
        if not _is_strict_int(start_tiles):
            raise ValueError("rules payload: start_tiles: expected int")
        assert isinstance(start_tiles, int)

        win_tile = payload["win_tile"]
        if not _is_strict_int(win_tile):
            raise ValueError("rules payload: win_tile: expected int")
        assert isinstance(win_tile, int)

        raw_directions = payload["directions"]
        if (
            not isinstance(raw_directions, (list, tuple))
            or len(raw_directions) == 0
            or not all(isinstance(d, str) for d in raw_directions)
            or len(set(raw_directions)) != len(raw_directions)
        ):
            raise ValueError("rules payload: directions: expected distinct strings")
        directions = tuple(raw_directions)

        raw_spawn = payload["spawn"]
        if not isinstance(raw_spawn, Mapping):
            raise ValueError("rules payload: spawn: expected object")

        spawn_cell = raw_spawn.get("cell")
        if not isinstance(spawn_cell, str) or not spawn_cell:
            raise ValueError("rules payload: spawn.cell: expected non-empty string")

        spawn_source = raw_spawn.get("source")
        if not isinstance(spawn_source, str) or not spawn_source:
            raise ValueError("rules payload: spawn.source: expected non-empty string")

        raw_values = raw_spawn.get("values")
        if not isinstance(raw_values, list) or len(raw_values) == 0:
            raise ValueError("rules payload: spawn.values: expected non-empty list")

        parsed_values: list[tuple[int, float]] = []
        weight_sum = 0.0
        for entry in raw_values:
            if not isinstance(entry, Mapping) or "value" not in entry or "weight" not in entry:
                raise ValueError("rules payload: spawn.values entry: expected {value, weight}")
            val = entry["value"]
            if not _is_strict_int(val) or not isinstance(val, int) or val < 2 or (val & (val - 1)):
                raise ValueError(f"rules payload: spawn value: {val!r}")
            weight = entry["weight"]
            if not _is_strict_number(weight) or not isinstance(weight, (int, float)) or weight <= 0:
                raise ValueError(f"rules payload: spawn weight: {weight!r}")
            w_float = float(weight)
            parsed_values.append((int(val), w_float))
            weight_sum += w_float

        if abs(weight_sum - 1.0) > 1e-9:
            raise ValueError("rules payload: spawn weights must sum to 1")
        spawn_values = tuple(parsed_values)

        raw_twist = payload["twist"]
        if not isinstance(raw_twist, Mapping):
            raise ValueError("rules payload: twist: expected object")

        twist_name = raw_twist.get("name")
        if not isinstance(twist_name, str) or not twist_name:
            raise ValueError("rules payload: twist.name: expected non-empty string")

        twist_kind = raw_twist.get("kind")
        if not isinstance(twist_kind, str) or not twist_kind:
            raise ValueError("rules payload: twist.kind: expected non-empty string")

        twist_preview_depth = raw_twist.get("preview_depth")
        if (
            not _is_strict_int(twist_preview_depth)
            or not isinstance(twist_preview_depth, int)
            or twist_preview_depth < 0
        ):
            raise ValueError("rules payload: twist.preview_depth: expected non-negative int")

        twist_undo_rewinds_preview = raw_twist.get("undo_rewinds_preview")
        if not isinstance(twist_undo_rewinds_preview, bool):
            raise ValueError("rules payload: twist.undo_rewinds_preview: expected bool")

        return cls(
            schema=_RULES_SCHEMA_ID,
            size=size,
            directions=directions,
            start_tiles=start_tiles,
            spawn_cell=spawn_cell,
            spawn_values=spawn_values,
            spawn_source=spawn_source,
            twist_name=twist_name,
            twist_kind=twist_kind,
            twist_preview_depth=twist_preview_depth,
            twist_undo_rewinds_preview=twist_undo_rewinds_preview,
            win_tile=win_tile,
        )


CANONICAL_RULES_PAYLOAD: dict[str, object] = {
    "schema": "favur2048/rules/1",
    "size": 4,
    "directions": ["up", "down", "left", "right"],
    "start_tiles": 2,
    "spawn": {
        "cell": "uniform_empty",
        "values": [{"value": 2, "weight": 0.9}, {"value": 4, "weight": 0.1}],
        "source": "twist",
    },
    "twist": {
        "name": "spawn preview",
        "kind": "spawn_preview",
        "preview_depth": 1,
        "undo_rewinds_preview": True,
    },
    "win_tile": 2048,
}

CANONICAL_SPEC: RulesSpec = RulesSpec.from_payload(CANONICAL_RULES_PAYLOAD)


def require_canonical(spec: RulesSpec) -> None:
    """Verify that every behaviour-relevant field of ``spec`` matches CANONICAL_SPEC.

    Args:
        spec: Parsed :class:`RulesSpec` to check.

    Raises:
        RulesSpecMismatch: If ``spec`` is not a :class:`RulesSpec` or any
            behaviour-relevant field differs from :data:`CANONICAL_SPEC`.
    """
    if not isinstance(spec, RulesSpec):
        raise RulesSpecMismatch(
            field="spec",
            expected="RulesSpec",
            actual=type(spec).__name__,
        )

    for field_name in _CANONICAL_FIELDS:
        expected = getattr(CANONICAL_SPEC, field_name)
        actual = getattr(spec, field_name)
        if actual != expected:
            raise RulesSpecMismatch(field=field_name, expected=expected, actual=actual)
