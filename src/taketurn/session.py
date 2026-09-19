"""SessionTarget protocol — the seam between a session and its target.

Terminal-leaf rule: a target never calls back into SessionRegistry,
ConcurrencyCoordinator, or StorageManager. Context flows in via payload.
Never-terminate rule: release() releases TakeTurn-owned holds only; it
never kills, restarts, or closes the target itself, and is idempotent.
"""

# CHANGELOG:
# - Phase 2 Sprint 2 Task 1: Defined SessionTarget protocol (contract only).

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, runtime_checkable


@runtime_checkable
class SessionTarget(Protocol):
    """Protocol between a session and the thing it acts on."""

    def target_key(self) -> str:
        """Return opaque stable identity; non-empty for target lifetime.

        Terminal-leaf rule: never calls back into the registry,
        coordinator, or storage. Equal strings mean same target.
        """
        ...

    def required_capabilities(self) -> frozenset[str]:
        """Return required capability names; empty set means no gating."""
        ...

    async def execute(
        self, op: str, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        """Execute op with payload; terminal leaf, context via payload only."""
        ...

    async def release(self) -> None:
        """Release TakeTurn-owned holds only.

        Never-terminate rule: never kills, restarts, or closes the target
        itself. Idempotent: repeated calls change nothing further.
        """
        ...
