"""TakeTurn window runtime package (Phase 3 Sprint 1 Task 3).

Public window-target helpers are re-exported here per ADR-907 / TD-GP8-11.

Private helpers are re-exported under public names via import-as bindings
(no module-level assignments, per the no-mutable-globals audit); the legacy
``_OP_DESCRIPTORS`` table resolves lazily through module ``__getattr__``.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 3: Created window package marker.
# - Phase 9 Sprint 3 Task 3: Added public window-target helper re-exports per ADR-907.
# - Phase 10 Sprint 1 Task 3: Removed module-level alias assignments (D-9);
#   public names are import-as bindings and _OP_DESCRIPTORS is lazy via __getattr__.

from __future__ import annotations

from typing import Any

from taketurn.window.target._keys import format_window_target_key, parse_window_target_key
from taketurn.window.target._observation import (
    _dict_to_observation,  # noqa: F401  # legacy getattr identity (D-9/test_8)
    _dict_to_observation as dict_to_observation,
    _parse_bounds_value,  # noqa: F401  # legacy getattr identity (D-9/test_8)
    _parse_bounds_value as parse_bounds_value,
)
from taketurn.window.target._ops import (
    _OpDescriptor,  # noqa: F401  # legacy getattr identity (D-9/test_8)
    _OpDescriptor as OpDescriptor,
)
from taketurn.window.target._session import WindowSessionTarget

__all__: list[str] = [
    "OpDescriptor",
    "WindowSessionTarget",
    "dict_to_observation",
    "format_window_target_key",
    "parse_bounds_value",
    "parse_window_target_key",
]


def __getattr__(name: str) -> Any:
    """Resolve legacy private window-target attributes lazily.

    Args:
        name: Attribute name requested on the package.

    Returns:
        The resolved legacy object for a known name.

    Raises:
        AttributeError: If the requested name is not a known legacy alias.
    """
    if name == "_OP_DESCRIPTORS":
        return WindowSessionTarget._OP_DESCRIPTORS
    if name == "_OpDescriptor":
        return OpDescriptor
    if name == "_dict_to_observation":
        return dict_to_observation
    if name == "_parse_bounds_value":
        return parse_bounds_value
    raise AttributeError("module 'taketurn.window' has no attribute '" + name + "'")
