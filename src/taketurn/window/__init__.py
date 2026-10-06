"""TakeTurn window runtime package (Phase 3 Sprint 1 Task 3).

Public window-target helpers are re-exported here per ADR-907 / TD-GP8-11.

Private aliases (_OpDescriptor, _dict_to_observation, _parse_bounds_value,
_OP_DESCRIPTORS) are retained for one phase per ADR-907 / TD-GP8-11 and will
be removed in Phase 10.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 3: Created window package marker.
# - Phase 9 Sprint 3 Task 3: Added public window-target helper re-exports per ADR-907.

from __future__ import annotations

from taketurn.window.target._keys import format_window_target_key, parse_window_target_key
from taketurn.window.target._observation import _dict_to_observation, _parse_bounds_value
from taketurn.window.target._ops import _OpDescriptor
from taketurn.window.target._session import WindowSessionTarget

OpDescriptor = _OpDescriptor
dict_to_observation = _dict_to_observation
parse_bounds_value = _parse_bounds_value
_OP_DESCRIPTORS = WindowSessionTarget._OP_DESCRIPTORS

__all__: list[str] = [
    "OpDescriptor",
    "WindowSessionTarget",
    "dict_to_observation",
    "format_window_target_key",
    "parse_bounds_value",
    "parse_window_target_key",
]
