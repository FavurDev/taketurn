"""Run catalog inspection over persisted run packages (Phase 7 Sprint 2 Task 9).

Read-only queries over stored RunPackage v1 run packages beneath ``runs/``
using an injected :class:`StorageManager`. This module never mutates stored
packages. Split out of ``sequence.package`` per TD-SP7S2-001 so the in-memory
codec stays pure (no logger/storage imports).

# CHANGELOG:
# - Phase 7 Sprint 2 (T9, remediation): RunSummary + RunCatalog moved verbatim from sequence.package.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from taketurn._logging import get_logger
from taketurn.artifacts import StorageManager
from taketurn.errors import (
    RunNotFoundError,
    RunPackageCorruptError,
    SequenceVersionError,
    StorageEntryNotFoundError,
)
from taketurn.sequence.package import (
    PACKAGE_FORMAT,
    RUN_ID_PATTERN,
    SUPPORTED_PACKAGE_VERSIONS,
    TERMINAL_STATUSES,
    RunPackage,
    from_documents,
)

__all__: Final[tuple[str, ...]] = ("RunCatalog", "RunSummary")


@dataclass(frozen=True, slots=True)
class RunSummary:
    """Immutable projection of a stored run package's metadata for listing.

    Args:
        run_id: Unique run identifier matching ``RUN_ID_PATTERN``.
        interaction_id: Identifier of the executed interaction.
        status: Terminal outcome of the sequence execution.
        started_utc: ISO-8601 UTC timestamp captured at run start.
        package_schema_version: Schema version integer (1 for v1).
        source_run_id: Source run ID for replays; None for primary runs.
        step_count: Number of recorded steps in the run (>= 0).
    """

    run_id: str
    interaction_id: str
    status: Literal["completed", "failed"]
    started_utc: str
    package_schema_version: int
    source_run_id: str | None
    step_count: int


class RunCatalog:
    """Read-only inspection over persisted run packages beneath ``runs/``.

    Holds only the injected :class:`StorageManager`; performs disk queries
    on demand with zero in-memory cache and zero module-level mutable state.
    """

    def __init__(self, storage: StorageManager) -> None:
        """Bind the catalog to a containment-checked storage manager.

        Args:
            storage: StorageManager owning the ``runs/<run_id>/`` layout.

        Raises:
            TypeError: If storage is not a StorageManager instance.
        """
        if not isinstance(storage, StorageManager):
            raise TypeError("storage must be a StorageManager instance")
        self._storage: StorageManager = storage

    def list(self) -> tuple[RunSummary, ...]:
        """Enumerate committed run packages as sorted summaries.

        Returns:
            RunSummary records sorted ascending by ``(started_utc, run_id)``.

        Raises:
            No error is raised for corrupt, foreign, or manifest-less
            directories; each is skipped with exactly one WARNING log.
        """
        runs_dir = self._storage.resolve("runs")
        if not runs_dir.exists() or not runs_dir.is_dir():
            return ()
        logger = get_logger()
        summaries: list[RunSummary] = []
        for entry in runs_dir.iterdir():
            if not entry.is_dir():
                continue
            dir_name = entry.name
            manifest_rel = f"runs/{dir_name}/manifest.json"
            try:
                manifest_doc = self._storage.read_json(manifest_rel)
            except StorageEntryNotFoundError:
                logger.warning(f"Skipping run directory lacking manifest: {dir_name}")
                continue
            except ValueError as exc:
                logger.warning(
                    f"Skipping run directory with malformed manifest JSON: {dir_name}: {exc}"
                )
                continue
            except Exception as exc:
                logger.warning(f"Skipping unreadable run directory: {dir_name}: {exc}")
                continue
            if not isinstance(manifest_doc, Mapping):
                logger.warning(f"Skipping manifest that is not a JSON object: {dir_name}")
                continue
            if manifest_doc.get("format") != PACKAGE_FORMAT:
                logger.warning(f"Skipping foreign package format: {dir_name}")
                continue
            ver_val = manifest_doc.get("package_schema_version")
            if isinstance(ver_val, bool) or not isinstance(ver_val, int):
                logger.warning(f"Skipping unsupported package version: {dir_name}")
                continue
            if ver_val not in SUPPORTED_PACKAGE_VERSIONS:
                logger.warning(f"Skipping unsupported package version: {dir_name}")
                continue
            manifest_run_id = manifest_doc.get("run_id")
            if (
                not isinstance(manifest_run_id, str)
                or RUN_ID_PATTERN.fullmatch(manifest_run_id) is None
            ):
                logger.warning(f"Skipping invalid run_id syntax in manifest: {dir_name}")
                continue
            interaction_id = manifest_doc.get("interaction_id")
            status = manifest_doc.get("status")
            started_utc = manifest_doc.get("started_utc")
            if (
                not isinstance(interaction_id, str)
                or not interaction_id
                or not isinstance(started_utc, str)
                or not started_utc
            ):
                logger.warning(f"Skipping manifest with missing required fields: {dir_name}")
                continue
            if status == "completed":
                status_val: Literal["completed", "failed"] = "completed"
            elif status == "failed":
                status_val = "failed"
            else:
                logger.warning(f"Skipping manifest with invalid status: {dir_name}: {status!r}")
                continue
            assert status_val in TERMINAL_STATUSES
            source_run_id = manifest_doc.get("source_run_id")
            if source_run_id is not None and not isinstance(source_run_id, str):
                logger.warning(f"Skipping manifest with invalid source_run_id: {dir_name}")
                continue
            step_count_raw = manifest_doc.get("step_count")
            if (
                isinstance(step_count_raw, int)
                and not isinstance(step_count_raw, bool)
                and step_count_raw >= 0
            ):
                step_count = int(step_count_raw)
            else:
                step_count = 0
            source_run_id_str: str | None = (
                source_run_id if isinstance(source_run_id, str) else None
            )
            summaries.append(
                RunSummary(
                    run_id=manifest_run_id,
                    interaction_id=interaction_id,
                    status=status_val,
                    started_utc=started_utc,
                    package_schema_version=int(ver_val),
                    source_run_id=source_run_id_str,
                    step_count=step_count,
                )
            )
        summaries.sort(key=lambda item: (item.started_utc, item.run_id))
        return tuple(summaries)

    def load(self, run_id: str) -> RunPackage:
        """Load and validate a complete run package by run ID.

        Args:
            run_id: Run identifier matching ``RUN_ID_PATTERN``.

        Returns:
            Fully validated RunPackage.

        Raises:
            RunNotFoundError: If run_id fails regex validation (TT-145) or
                the run directory is absent (TT-145).
            RunPackageCorruptError: If the manifest is missing (TT-144,
                ``part="manifest"``, ``reason="manifest_missing"``), any part
                is missing or holds invalid JSON (TT-144), or deserialization
                fails (TT-144).
            SequenceVersionError: If the package schema version is
                unsupported (TT-140).
        """
        if not isinstance(run_id, str) or RUN_ID_PATTERN.fullmatch(run_id) is None:
            raise RunNotFoundError(run_id=run_id if isinstance(run_id, str) else str(run_id))
        run_rel_dir = f"runs/{run_id}"
        run_dir_path = self._storage.resolve(run_rel_dir)
        if not run_dir_path.exists() or not run_dir_path.is_dir():
            raise RunNotFoundError(run_id=run_id)
        manifest_rel = f"{run_rel_dir}/manifest.json"
        try:
            manifest_doc = self._storage.read_json(manifest_rel)
        except StorageEntryNotFoundError:
            raise RunPackageCorruptError(
                run_id=run_id, part="manifest", reason="manifest_missing"
            ) from None
        except ValueError as exc:
            raise RunPackageCorruptError(
                run_id=run_id, part="manifest", reason=f"invalid JSON in manifest: {exc}"
            ) from exc
        docs: dict[str, Mapping[str, object]] = {"manifest": manifest_doc}
        for part_name in ("operations", "steps", "timeline", "instrumentation", "diagnostics"):
            part_rel = f"{run_rel_dir}/{part_name}.json"
            try:
                part_doc = self._storage.read_json(part_rel)
            except StorageEntryNotFoundError:
                raise RunPackageCorruptError(
                    run_id=run_id, part=part_name, reason=f"missing required part '{part_name}'"
                ) from None
            except ValueError as exc:
                raise RunPackageCorruptError(
                    run_id=run_id,
                    part=part_name,
                    reason=f"invalid JSON in part '{part_name}': {exc}",
                ) from exc
            docs[part_name] = part_doc
        try:
            return from_documents(run_id, docs)
        except RunPackageCorruptError:
            raise
        except SequenceVersionError:
            raise
        except Exception as exc:
            raise RunPackageCorruptError(
                run_id=run_id, part="package", reason=f"package deserialization failed: {exc}"
            ) from exc
