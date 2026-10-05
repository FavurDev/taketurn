"""Validate-before-write regression test generator (Phase 8 Sprint 1 Task 4).

Raises:
    RunNotEligibleError: If the run cannot be used for generation (TT-151).
    ExpectationStepMissingError: If an expectation or binding is missing (TT-152).
    UnsupportedOperationError: If an operation cannot be emitted (TT-153).
    OutputPathRefusedError: If the output path is disallowed (TT-154).
    RegressionGenerationError: If emission or the atomic write fails (TT-150).
"""

# CHANGELOG:
# - Phase 8 Sprint 1 Task 4: Created RegressionGenerator with refuse-before-write pipeline and atomic write.

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal

from taketurn.artifacts import StorageManager
from taketurn.errors import (
    ExpectationStepMissingError,
    OutputPathRefusedError,
    RegressionGenerationError,
    RunNotEligibleError,
    RunNotFoundError,
    RunPackageCorruptError,
    SequenceVersionError,
    UnsupportedOperationError,
)
from taketurn.regression.emitter import (
    EmittableStep,
    GenerationSpec,
    ProvenanceEntry,
    TargetSpec,
    WindowTarget,
    emit_module,
)
from taketurn.regression.expectations import ExpectationSet
from taketurn.sequence.catalog import RunCatalog
from taketurn.sequence.verbs import (
    INSTRUMENT_VERBS as _CANON_INSTRUMENT_VERBS,
    OBSERVE_VERBS as _CANON_OBSERVE_VERBS,
    TIMING_VERBS as _CANON_TIMING_VERBS,
    WINDOW_VERBS as _CANON_WINDOW_VERBS,
)
from taketurn.sequence.package import RunPackage

__all__ = ["GenerationResult", "RegressionGenerator"]

_WINDOW_VERBS = frozenset(_CANON_WINDOW_VERBS)
_OBSERVE_VERBS = frozenset(_CANON_OBSERVE_VERBS)
_INSTRUMENT_VERBS = frozenset(_CANON_INSTRUMENT_VERBS)
_TIMING_VERBS = frozenset(_CANON_TIMING_VERBS)


@dataclass(frozen=True, slots=True)
class GenerationResult:
    """Immutable projection of a generated regression test module."""

    output_path: Path
    run_id: str
    test_name: str
    source: str
    step_count: int
    expectation_count: int


class RegressionGenerator:
    """Orchestrate resolution, validation, emission, and atomic write."""

    _WINDOW_VERBS = tuple(_CANON_WINDOW_VERBS)
    _OBSERVE_VERBS = tuple(_CANON_OBSERVE_VERBS)
    _INSTRUMENT_VERBS = tuple(_CANON_INSTRUMENT_VERBS)
    _TIMING_VERBS = tuple(_CANON_TIMING_VERBS)

    def __init__(self, catalog: RunCatalog, storage: StorageManager | None = None) -> None:
        """Bind the generator to injected dependencies without I/O.

        Args:
            catalog: Read-only run catalog used to resolve run packages.
            storage: Storage manager for runs-root containment checks.

        Raises:
            TypeError: If catalog or storage has an unexpected type.
        """
        if not isinstance(catalog, RunCatalog):
            raise TypeError("catalog must be a RunCatalog instance")
        if storage is not None:
            if not isinstance(storage, StorageManager):
                raise TypeError("storage must be a StorageManager instance")
            self._storage: StorageManager = storage
        else:
            self._storage = catalog._storage  # noqa: SLF001  # private access required by pseudocode
        self._catalog: RunCatalog = catalog

    def _resolve_run(self, run: str | RunPackage) -> RunPackage:
        """Resolve a run ID or package into a validated RunPackage.

        Args:
            run: Run identifier to load or in-memory package to use as given.

        Returns:
            The resolved run package.

        Raises:
            RunNotEligibleError: If the run is unknown, unloadable, or invalid.
        """
        if isinstance(run, RunPackage):
            return run
        if isinstance(run, str):
            try:
                return self._catalog.load(run)
            except RunNotFoundError as exc:
                raise RunNotEligibleError(reason="not_found", run_id=run) from exc
            except RunPackageCorruptError as exc:
                raise RunNotEligibleError(reason="unloadable", run_id=run) from exc
            except SequenceVersionError as exc:
                raise RunNotEligibleError(reason="unloadable", run_id=run) from exc
            except Exception as exc:
                raise RunNotEligibleError(reason="unloadable", run_id=run) from exc
        raise RunNotEligibleError(reason="invalid_argument", run_id=str(run))

    def _check_eligibility(self, pkg: RunPackage) -> None:
        """Enforce completed status, non-empty steps, and emittable verbs.

        Args:
            pkg: Recorded run package to check.

        Raises:
            RunNotEligibleError: If status is not completed or steps are empty.
            UnsupportedOperationError: If any verb or family is not emittable.
        """
        if pkg.status != "completed":
            raise RunNotEligibleError(
                reason="status",
                run_id=pkg.run_id,
                hint="only completed runs can be used for regression generation",
            )
        if len(pkg.steps) == 0 and len(pkg.operations) == 0:
            raise RunNotEligibleError(
                reason="no_steps",
                run_id=pkg.run_id,
                hint="the run contains zero operations; record a run with operations",
            )
        allowed = {
            "window": self._WINDOW_VERBS,
            "observe": self._OBSERVE_VERBS,
            "instrument": self._INSTRUMENT_VERBS,
            "timing": self._TIMING_VERBS,
        }
        for op in pkg.operations:
            verbs = allowed.get(op.family)
            if verbs is None:
                raise UnsupportedOperationError(
                    reason="unsupported_family", position=op.position, verb=op.family
                )
            if op.verb not in verbs:
                raise UnsupportedOperationError(
                    reason="unsupported_verb", position=op.position, verb=op.verb
                )

    def _validate_targets(self, pkg: RunPackage, targets: tuple[TargetSpec, ...]) -> None:
        """Verify every recorded binding maps to a caller-supplied TargetSpec.

        Args:
            pkg: Recorded run package carrying bindings.
            targets: Caller-supplied target specifications.

        Raises:
            ExpectationStepMissingError: If any binding is unmapped or duplicated (TT-152).
        """
        seen_refs: set[str] = set()
        for target in targets:
            if target.binding_ref in seen_refs:
                raise ExpectationStepMissingError(
                    reason="duplicate binding target",
                    binding_ref=target.binding_ref,
                    hint="caller must supply each binding reference at most once",
                )
            seen_refs.add(target.binding_ref)
        targets_by_ref = {target.binding_ref for target in targets}
        for binding in pkg.bindings:
            if binding.label not in targets_by_ref:
                raise ExpectationStepMissingError(
                    reason="binding_missing",
                    binding_ref=binding.label,
                    hint="caller must supply TargetSpec for each binding recorded in run package",
                )
        if pkg.window_target is not None and pkg.window_target.target_key not in targets_by_ref:
            if not any(isinstance(target, WindowTarget) for target in targets):
                raise ExpectationStepMissingError(
                    reason="binding_missing",
                    binding_ref=pkg.window_target.target_key,
                    hint="caller must supply WindowTarget for recorded window interaction",
                )

    def _build_spec(
        self,
        pkg: RunPackage,
        expectations: ExpectationSet,
        targets: tuple[TargetSpec, ...],
        session_mode: str,
    ) -> GenerationSpec:
        """Convert a verified package into an emitter GenerationSpec.

        Args:
            pkg: Verified run package.
            expectations: Validated expectation set.
            targets: Caller-supplied target specifications.
            session_mode: Session lifecycle mode rendered into the module.

        Returns:
            Deterministic generation specification for the emitter.
        """
        emittable_steps: list[EmittableStep] = []
        for op in pkg.operations:
            sorted_args = tuple((key, op.args[key]) for key in sorted(op.args.keys(), key=str))
            binding_ref = op.args.get("binding") or op.args.get("provider")
            ref: str | None = binding_ref if isinstance(binding_ref, str) else None
            emittable_steps.append(
                EmittableStep(
                    position=op.position,
                    family=op.family,
                    verb=op.verb,
                    binding_ref=ref,
                    args=sorted_args,
                    before_ms=op.before_ms,
                    after_ms=op.after_ms,
                    timeout_ms=op.timeout_ms,
                    origin=op.origin,
                )
            )
        provenance_entries: list[ProvenanceEntry] = []
        for binding in sorted(pkg.bindings, key=lambda b: b.label):
            tool_fp = binding.tools[0].fingerprint if len(binding.tools) > 0 else None
            resource_fp = binding.resources[0].fingerprint if len(binding.resources) > 0 else None
            window_size: tuple[int, int] | None = None
            wt = pkg.window_target
            if wt is not None and wt.client_width is not None and wt.client_height is not None:
                window_size = (wt.client_width, wt.client_height)
            provenance_entries.append(
                ProvenanceEntry(
                    binding_ref=binding.label,
                    kind=binding.provider_type,
                    tool_fingerprint=tool_fp,
                    resource_fingerprint=resource_fp,
                    window_client_size=window_size,
                )
            )
        if pkg.window_target is not None:
            wt = pkg.window_target
            wt_size: tuple[int, int] | None = None
            if wt.client_width is not None and wt.client_height is not None:
                wt_size = (wt.client_width, wt.client_height)
            provenance_entries.append(
                ProvenanceEntry(
                    binding_ref=wt.target_key,
                    kind="window",
                    tool_fingerprint=None,
                    resource_fingerprint=None,
                    window_client_size=wt_size,
                )
            )
        sorted_targets = tuple(sorted(targets, key=lambda t: t.binding_ref))
        sanitized_run_id = re.sub(r"[^0-9A-Za-z]", "_", pkg.run_id)
        test_name = "test_regression_" + sanitized_run_id
        return GenerationSpec(
            run_id=pkg.run_id,
            interaction_id=pkg.interaction_id,
            package_schema_version=str(pkg.package_schema_version),
            provenance=tuple(provenance_entries),
            steps=tuple(emittable_steps),
            expectations=expectations.items,
            targets=sorted_targets,
            session_mode=session_mode,
            test_name=test_name,
        )

    def _check_output_path(self, output_path: str | os.PathLike[str]) -> Path:
        """Validate destination path constraints before any write.

        Args:
            output_path: Caller-selected destination path.

        Returns:
            Normalized resolved destination path.

        Raises:
            OutputPathRefusedError: If suffix, parent, or containment fails.
        """
        path = Path(output_path).resolve()
        if path.suffix != ".py":
            raise OutputPathRefusedError(
                reason="suffix_not_py",
                path=path,
                hint="specify a target file path ending with the .py extension",
            )
        if not path.parent.exists() or not path.parent.is_dir():
            raise OutputPathRefusedError(
                reason="parent_dir_missing",
                path=path,
                hint="create the destination parent directory before generating tests",
            )
        runs_dir = self._storage.resolve("runs").resolve()
        try:
            path.relative_to(runs_dir)
            raise OutputPathRefusedError(
                reason="inside_runs_root",
                path=path,
                hint="choose an output path outside the TakeTurn run storage directory",
            )
        except ValueError:
            pass
        return path

    @contextmanager
    def _atomic_write(self, path: Path) -> Iterator[BinaryIO]:
        """Yield a binary handle to a pid-tagged temp file, committing atomically.

        Args:
            path: Resolved destination path.

        Yields:
            Binary handle to the temp file for the caller to write.

        Raises:
            RegressionGenerationError: If opening, syncing, or replacing fails (TT-150).
        """
        temp_path = path.parent / (path.name + ".tmp-" + str(os.getpid()))
        handle: BinaryIO | None = None
        try:
            handle = open(temp_path, "wb")
            yield handle
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
            handle.close()
            handle = None
            os.replace(temp_path, path)
        except OSError as exc:
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass
                handle = None
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass
            raise RegressionGenerationError(
                message="Failed to write regression test module: " + str(exc),
                reason="os_error: " + str(exc),
                hint="check output path write permissions and filesystem availability",
            ) from exc
        finally:
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass

    def _write_atomic(self, path: Path, source: str) -> None:
        """Write source atomically via temp file plus os.replace.

        Args:
            path: Resolved destination path.
            source: LF-only module source text.

        Raises:
            RegressionGenerationError: If writing or replacing fails (TT-150).
        """
        with self._atomic_write(path) as binary_handle:
            binary_handle.write(source.encode("utf-8"))

    def generate(
        self,
        run: str | RunPackage,
        *,
        expectations: ExpectationSet,
        targets: tuple[TargetSpec, ...],
        output_path: str | os.PathLike[str],
        session_mode: Literal["create", "attach"] = "create",
    ) -> GenerationResult:
        """Execute the refuse-before-write pipeline and write the module.

        Args:
            run: Run identifier to load or in-memory package to use as given.
            expectations: Caller-selected assertions validated against the package.
            targets: Caller-selected target specs mapping each recorded binding.
            output_path: Destination path for the generated pytest module.
            session_mode: Target session lifecycle mode.

        Returns:
            GenerationResult describing the written module.

        Raises:
            RunNotEligibleError: For ineligible runs or empty expectations.
            ExpectationStepMissingError: For invalid expectations or bindings.
            UnsupportedOperationError: For non-emittable operations.
            OutputPathRefusedError: For disallowed output paths.
            RegressionGenerationError: For syntax or write failures.
        """
        pkg = self._resolve_run(run)
        self._check_eligibility(pkg)
        expectations.validate(pkg)
        self._validate_targets(pkg, targets)
        spec = self._build_spec(pkg, expectations, targets, session_mode)
        source = emit_module(spec)
        try:
            compile(source, "<regression_" + pkg.run_id + ">", "exec")
        except SyntaxError as exc:
            raise RegressionGenerationError(
                message="Emitted regression source failed syntax compilation: " + str(exc),
                reason="syntax_error: " + str(exc),
                hint="generator produced invalid Python syntax; check emitter configuration",
            ) from exc
        dest_path = self._check_output_path(output_path)
        self._write_atomic(dest_path, source)
        return GenerationResult(
            output_path=dest_path,
            run_id=pkg.run_id,
            test_name=spec.test_name,
            source=source,
            step_count=len(pkg.steps),
            expectation_count=len(expectations.items),
        )
