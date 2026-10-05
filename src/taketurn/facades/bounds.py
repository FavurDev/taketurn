"""Public bounds helpers shared by the facade namespaces (Gauntlet 2431d1eb R7b).

Promotes the former private converters to public helpers with unchanged
logic: parse_bounds builds a Bounds value from a raw mapping, and
bounds_to_dict serializes a Bounds value back to plain types. They live
here (outside the frozen window substrate) so the hash-pinned
window/models.py stays byte-identical.
"""

from __future__ import annotations

from collections.abc import Mapping

from taketurn.window.models import Bounds, CoordinateSpace


def _require_int_coord(value: object, name: str) -> int:
    """Return value if it is an exact int (bools rejected), else raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("bounds coordinates must be integers, got " + name)
    return value


def parse_bounds(raw: object) -> Bounds:
    """Parse a raw bounds mapping into a Bounds value.

    Args:
        raw: Mapping with x, y, width, height, and space keys,
            or an existing Bounds instance returned unchanged.

    Returns:
        Parsed Bounds instance.
    """
    if isinstance(raw, Bounds):
        return raw
    if not isinstance(raw, Mapping):
        raise ValueError("bounds must be a mapping or Bounds instance")
    space_raw = raw.get("space", CoordinateSpace.CLIENT.value)
    space = CoordinateSpace(str(space_raw))
    data = raw
    return Bounds(
        x=_require_int_coord(data["x"], "x"),
        y=_require_int_coord(data["y"], "y"),
        width=_require_int_coord(data["width"], "width"),
        height=_require_int_coord(data["height"], "height"),
        space=space,
    )


def bounds_to_dict(bounds: Bounds) -> dict[str, object]:
    """Serialize a Bounds value to plain types.

    Args:
        bounds: Bounds instance to serialize.

    Returns:
        Plain-types mapping of the bounds.
    """
    return {
        "x": bounds.x,
        "y": bounds.y,
        "width": bounds.width,
        "height": bounds.height,
        "space": bounds.space.value,
    }
