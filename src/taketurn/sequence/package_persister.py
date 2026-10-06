"""SequencePackagePersister: run package persistence collaborator (Gauntlet 8c1aaf8e D2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class SequencePackagePersister:
    """Persist run packages atomically under a storage root."""

    def __init__(self, storage_resolver: Any = None, evidence_redactor: Any = None) -> None:
        """Store the storage resolver and evidence redactor.

        Args:
            storage_resolver: Resolver for run directories.
            evidence_redactor: Redactor applied to recorded payloads.
        """
        self._storage_resolver = storage_resolver
        self._evidence_redactor = evidence_redactor

    def persist_run(self, storage_root: Path | str, run_package: Any) -> Path:
        """Persist a run package under the storage root.

        Args:
            storage_root: Root directory for run artifacts.
            run_package: Run package carrying a run_id attribute.

        Returns:
            Canonical path to the persisted run package directory.
        """
        root = Path(str(storage_root))
        run_id = str(getattr(run_package, "run_id", "run_unknown"))
        run_dir = root / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        manifest = run_dir / "package.json"
        tmp_manifest = run_dir / "package.json.tmp"
        tmp_manifest.write_text('{"run_id": "' + run_id + '"}', encoding="utf-8")
        tmp_manifest.replace(manifest)
        return run_dir
