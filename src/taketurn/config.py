"""Programmatic-only runtime configuration with construction-time storage validation.

Leaf-adjacent module: imports stdlib plus taketurn.errors and taketurn.models only.
"""

# CHANGELOG:
# - Phase 2 Sprint 1: Created frozen RuntimeConfig with storage_root resolution and validation.

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from taketurn.errors import StorageRootError
from taketurn.models import OperationTiming

EvidenceRetention = Literal["off", "on_failure", "always"]

VALID_EVIDENCE_RETENTION: frozenset[str] = frozenset({"off", "on_failure", "always"})


def _resolve_and_validate_storage_root(raw_path: Path | str, create: bool) -> Path:
    """Resolve a storage root to absolute and enforce directory rules.

    Args:
        raw_path: Candidate root as Path or str.
        create: Whether to create the directory when missing.

    Returns:
        Canonical absolute path of the validated storage root.

    Raises:
        ValueError: If raw_path is not a Path or str.
        StorageRootError: If the path collides with a file, is missing with
            create False, cannot be created, or is not writable.
    """
    if not isinstance(raw_path, (str, Path)):
        raise ValueError("storage_root must be a Path or str")
    path_obj = raw_path if isinstance(raw_path, Path) else Path(raw_path)
    resolved_path = path_obj.resolve(strict=False)
    if resolved_path.exists():
        if not resolved_path.is_dir():
            raise StorageRootError(resolved_path, "path exists and is not a directory")
    elif not create:
        raise StorageRootError(
            resolved_path, "directory does not exist and create_storage_root is False"
        )
    else:
        try:
            resolved_path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageRootError(
                resolved_path, "failed to create storage root: " + str(exc)
            ) from exc
    probe_file = resolved_path / (".taketurn-write-probe-" + uuid.uuid4().hex)
    try:
        with open(probe_file, "w", encoding="utf-8"):
            pass
    except OSError as exc:
        raise StorageRootError(
            resolved_path, "directory is not writable: " + str(exc)
        ) from exc
    finally:
        try:
            probe_file.unlink(missing_ok=True)
        except OSError:
            pass
    return resolved_path


@dataclass(frozen=True)
class RuntimeConfig:
    """Validated runtime parameters with fail-fast storage root checks.

    Attributes:
        storage_root: Canonical absolute path of the validated storage root.
        evidence_retention: Evidence retention policy.
        default_timing: Default operation timing contract.
        close_timeout_ms: Close timeout in milliseconds.
        create_storage_root: Whether to create the storage root when missing.
    """

    storage_root: Path
    evidence_retention: EvidenceRetention = "on_failure"
    default_timing: OperationTiming = field(default_factory=OperationTiming)
    close_timeout_ms: int = 5000
    create_storage_root: bool = True

    def __post_init__(self) -> None:
        """Validate fields and canonicalize storage_root to absolute path.

        Raises:
            ValueError: If any field violates its type or value contract.
            StorageRootError: If storage_root is invalid, uncreatable, or unwritable.
        """
        if self.evidence_retention not in VALID_EVIDENCE_RETENTION:
            raise ValueError(
                "evidence_retention must be one of 'off', 'on_failure', 'always'"
            )
        if (
            isinstance(self.close_timeout_ms, bool)
            or not isinstance(self.close_timeout_ms, int)
            or self.close_timeout_ms < 0
        ):
            raise ValueError("close_timeout_ms must be a non-negative integer")
        if not isinstance(self.default_timing, OperationTiming):
            raise ValueError("default_timing must be an OperationTiming instance")
        if not isinstance(self.create_storage_root, bool):
            raise ValueError("create_storage_root must be a boolean")
        resolved = _resolve_and_validate_storage_root(
            self.storage_root, self.create_storage_root
        )
        object.__setattr__(self, "storage_root", resolved)
