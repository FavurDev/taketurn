"""SequenceStorageResolver: storage path resolution collaborator (Gauntlet 8c1aaf8e D5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class SequenceStorageResolver:
    """Resolve storage roots and run directories from runtime config."""

    def __init__(self, runtime_config: Any = None) -> None:
        """Store the runtime configuration.

        Args:
            runtime_config: Configuration carrying ``storage_root``.
        """
        self._runtime_config = runtime_config

    def resolve_storage_root(self) -> Path:
        """Resolve the absolute storage root.

        Returns:
            Absolute storage root path.
        """
        root = getattr(self._runtime_config, "storage_root", ".")
        return Path(str(root)).resolve()

    def resolve_run_dir(self, session_id: str, run_id: str) -> Path:
        """Resolve the run directory for a session/run pair.

        Args:
            session_id: Session identifier.
            run_id: Run identifier.

        Returns:
            Resolved ``<root>/runs/<session_id>/<run_id>`` path.
        """
        return self.resolve_storage_root() / "runs" / str(session_id) / str(run_id)
