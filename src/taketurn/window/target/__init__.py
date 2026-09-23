"""Window session target package (Phase 4 Sprint 3 Task 5).

Slim re-export facade over sibling submodules; every symbol delegates to
its submodule impl. Storage, observer, and management services stay lazy.

# CHANGELOG:
# - Phase 4 Sprint 3 Task 5: Decomposed window/target.py into a package; facade retained.
"""

from __future__ import annotations

from typing import Any

from taketurn.window.target._keys import format_window_target_key, parse_window_target_key
from taketurn.window.target._session import WindowSessionTarget

__all__: list[str] = [
    "WindowSessionTarget",
    "format_window_target_key",
    "parse_window_target_key",
]


def __getattr__(name: str) -> Any:
    """Delegate legacy private access to the session-target descriptor table.

    The pre-split single module exposed its private helpers (``_OpDescriptor``,
    ``_dict_to_observation``, ``_parse_bounds_value``) as module attributes, and
    pre-existing tests address them via ``taketurn.window.target``. The bridge
    below keeps those paths resolving after the move-only split; imports stay
    lazy (function-local) so the package keeps no eager heavyweight imports.

    Args:
        name: Attribute name requested on the package.

    Returns:
        The resolved legacy private object for a known name.

    Raises:
        AttributeError: If the requested name is not a known legacy alias.
    """
    if name == "_OP_DESCRIPTORS":
        return WindowSessionTarget._OP_DESCRIPTORS
    if name == "_OpDescriptor":
        from taketurn.window.target._ops import _OpDescriptor

        return _OpDescriptor
    if name == "_dict_to_observation":
        from taketurn.window.target._observation import _dict_to_observation

        return _dict_to_observation
    if name == "_parse_bounds_value":
        from taketurn.window.target._observation import _parse_bounds_value

        return _parse_bounds_value
    raise AttributeError("module 'taketurn.window.target' has no attribute '" + name + "'")
