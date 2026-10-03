"""Instance-scoped ID allocation for interactions, operations, and runs (ADR-601).

Leaf module: stdlib imports only.
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 5: Created IdAllocator producing int_<12 hex>
#   interaction ids, op_<NNNN> 1-based operation ids, and
#   run_<UTC ts>_<6 hex> run ids.
# - Phase 7 Sprint 2 Task 4: new_run_id now emits run_<16 hex>
#   (secrets.token_hex(8)) conforming to frozen v1 RUN_ID_PATTERN
#   ^run_[0-9a-f]{12,32}$ (ADR-701).

from __future__ import annotations

import secrets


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
        """Return a fresh run id of the form run_<16 hex>."""
        return f"run_{secrets.token_hex(8)}"
