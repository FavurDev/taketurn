"""Instance-scoped ID allocation for interactions, operations, and runs (ADR-601).

Leaf module: stdlib imports only.
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 5: Created IdAllocator producing int_<12 hex>
#   interaction ids, op_<NNNN> 1-based operation ids, and
#   run_<UTC ts>_<6 hex> run ids.

from __future__ import annotations

import secrets
from datetime import datetime, timezone


class IdAllocator:
    """Instance-scoped generator for interaction, operation, and run identifiers."""

    def __init__(self) -> None:
        """Initialize the 1-based operation position counter."""
        self._next_op_position: int = 1

    def next_interaction_id(self) -> str:
        """Return a fresh interaction id of the form int_<12 hex>."""
        return f"int_{secrets.token_hex(6)}"

    def next_operation_id(self) -> tuple[str, int]:
        """Return the next (op_id, position) pair, 1-based and zero-padded.

        Returns:
            Tuple of the formatted op_<NNNN> id and its integer position.
        """
        position = self._next_op_position
        self._next_op_position += 1
        return f"op_{position:04d}", position

    def new_run_id(self) -> str:
        """Return a fresh run id of the form run_<UTC yyyymmddTHHMMSSZ>_<6 hex>."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return f"run_{stamp}_{secrets.token_hex(3)}"
