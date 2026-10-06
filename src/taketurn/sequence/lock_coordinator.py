"""SequenceLockCoordinator: FIFO lock key derivation collaborator (Gauntlet 8c1aaf8e D4)."""

from __future__ import annotations

from typing import Any


class SequenceLockCoordinator:
    """Derive interaction FIFO lock keys and acquire concurrency locks."""

    def __init__(self, concurrency_coordinator: Any = None) -> None:
        """Store the concurrency coordinator.

        Args:
            concurrency_coordinator: Coordinator providing lock contexts.
        """
        self._concurrency_coordinator = concurrency_coordinator

    def derive_lock_key(self, session_id: str, window_id: str | None = None) -> str:
        """Derive the FIFO lock key for a session/window pair.

        Args:
            session_id: Session identifier.
            window_id: Optional window identifier.

        Returns:
            "window:<id>" when window_id is non-empty, else "session:<id>".
        """
        if isinstance(window_id, str) and window_id.strip():
            return "window:" + window_id
        return "session:" + str(session_id)

    def get_lock(self, session_id: str, window_id: str | None = None) -> Any:
        """Acquire the lock context for a session/window pair.

        Args:
            session_id: Session identifier.
            window_id: Optional window identifier.

        Returns:
            Lock context manager from the concurrency coordinator.
        """
        key = self.derive_lock_key(session_id, window_id)
        target_lock = getattr(self._concurrency_coordinator, "target_lock", None)
        if callable(target_lock):
            return target_lock(key)
        return None
