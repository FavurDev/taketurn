"""Sequence evidence persistence and secret redaction boundary.

Owns post-execution evidence authoring under ``runs/<run_id>/`` via
:class:`taketurn.artifacts.StorageManager`. No load/deserialization path
exists here per Constraint C-9.

Also provides :class:`RunPackageWriter` (Phase 7 Sprint 2 Task 2):
manifest-last RunPackage v1 persistence with every document redacted
through :class:`EvidenceRedactor` before any write.
"""

# CHANGELOG:
# - Phase 7 Sprint 2 Task 2 (676723d): RunPackageWriter manifest-last persist with EvidenceRedactor redaction.
# - Phase 10 Sprint 2: Structural debt remediation; no public behavior change.

from __future__ import annotations

import re
import secrets
from collections.abc import Mapping
from dataclasses import fields
from dataclasses import is_dataclass
from typing import Any

from taketurn._logging import _redact_value, get_logger
from taketurn.artifacts import StorageManager
from taketurn.errors import EvidenceWriteError, StorageContainmentError
from taketurn.sequence.model import EvidencePolicy
from taketurn.sequence.package import RunPackage, to_documents
from taketurn.sequence.results import CleanupIssue, RunRecord


def _json_escape(text: str) -> str:
    """Escape a string for JSON encoding (no json module import per scope guard)."""
    out: list[str] = []
    for char in text:
        code = ord(char)
        if char == '"':
            out.append('\\"')
        elif char == "\\":
            out.append("\\\\")
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\x09":
            out.append("\\t")
        elif char == "\x08":
            out.append("\\b")
        elif char == "\x0c":
            out.append("\\f")
        elif code < 0x20:
            out.append("\\u%04x" % code)
        else:
            out.append(char)
    return "".join(out)


def _to_json_text(payload: Any) -> str:
    """Serialize a redacted JSON-compatible payload to JSON text."""
    if payload is None:
        return "null"
    if payload is True:
        return "true"
    if payload is False:
        return "false"
    if isinstance(payload, int) and not isinstance(payload, bool):
        return str(payload)
    if isinstance(payload, float):
        if payload != payload or payload in (float("inf"), float("-inf")):
            return "null"
        return repr(payload)
    if isinstance(payload, str):
        return '"' + _json_escape(payload) + '"'
    if isinstance(payload, Mapping):
        parts = ['"' + _json_escape(str(k)) + '": ' + _to_json_text(v) for k, v in payload.items()]
        return "{" + ", ".join(parts) + "}"
    if isinstance(payload, (list, tuple)):
        return "[" + ", ".join(_to_json_text(item) for item in payload) + "]"
    return '"' + _json_escape(str(payload)) + '"'


SENSITIVE_KEY_PATTERN = re.compile(
    r"(?i)token|secret|password|authorization|credential|api[_-]?key|cookie|bearer"
)
MAX_PAYLOAD_BYTES = 262144
TRUNCATION_MARKER = "[TRUNCATED: payload exceeded 256 KiB]"
REDACTED = "[REDACTED]"
PROCESSING_ERROR = "[REDACTED_DUE_TO_PROCESSING_ERROR]"


class EvidenceRedactor:
    """Pure, total transformer redacting secrets and truncating oversized payloads."""

    @staticmethod
    def redact(value: Any) -> Any:
        """Redact secrets from an arbitrary value without mutating the input.

        Args:
            value: Arbitrary runtime value to sanitize.

        Returns:
            Sanitized value with secrets masked and large payloads truncated.
        """
        try:
            if value is None or isinstance(value, bool):
                return value
            if isinstance(value, (int, float)):
                return value
            if isinstance(value, str):
                encoded = value.encode("utf-8")
                if len(encoded) > MAX_PAYLOAD_BYTES:
                    # IMPLEMENTATION DECISION: redact-before-truncate. Rationale: slicing the
                    # raw value first leaks a secret prefix into the persisted preview
                    # (HIGH-001). Alternatives: truncate-then-redact (rejected, leaks).
                    redacted = _redact_value(value)
                    if not isinstance(redacted, str):
                        redacted = str(redacted)
                    return {
                        "truncated": True,
                        "original_bytes": len(encoded),
                        "preview": redacted[:1024] + TRUNCATION_MARKER,
                    }
                return _redact_value(value)
            if isinstance(value, (bytes, bytearray)):
                total = len(value)
                if total > MAX_PAYLOAD_BYTES:
                    return {"truncated": True, "original_bytes": total}
                return {"type": "bytes", "length": total}
            if isinstance(value, Mapping):
                sanitized: dict[str, Any] = {}
                for key, item in value.items():
                    try:
                        key_str = key if isinstance(key, str) else str(key)
                    except Exception:
                        return PROCESSING_ERROR
                    if SENSITIVE_KEY_PATTERN.search(key_str):
                        sanitized[key_str] = REDACTED
                    else:
                        sanitized[key_str] = EvidenceRedactor.redact(item)
                return sanitized
            if isinstance(value, (list, tuple, set, frozenset)):
                sanitized_list = [EvidenceRedactor.redact(item) for item in value]
                if isinstance(value, tuple):
                    return tuple(sanitized_list)
                return sanitized_list
            if is_dataclass(value) and not isinstance(value, type):
                try:
                    attr_map = {f.name: getattr(value, f.name) for f in fields(value)}
                except Exception:
                    return PROCESSING_ERROR
                return EvidenceRedactor.redact(attr_map)
            if hasattr(value, "__dict__"):
                try:
                    d = object.__getattribute__(value, "__dict__")
                    if not isinstance(d, Mapping):
                        return PROCESSING_ERROR
                    return EvidenceRedactor.redact(dict(d))
                except Exception:
                    return PROCESSING_ERROR
            return _redact_value(value) if isinstance(value, str) else str(value)
        except Exception:
            return PROCESSING_ERROR


class EvidenceWriter:
    """Post-execution evidence authoring via StorageManager."""

    def __init__(self, storage: StorageManager) -> None:
        """Store the StorageManager handle.

        Args:
            storage: Containment-checked storage boundary.
        """
        self._storage = storage

    def write(self, record: RunRecord, policy: EvidencePolicy) -> str | None:
        """Evaluate retention and persist redacted evidence documents.

        Args:
            record: Immutable run record to persist.
            policy: Retention policy controlling whether anything is written.

        Returns:
            Relative run directory (``runs/<run_id>``) when written, else None.
        """
        interaction = record.interaction
        result = record.result
        _ = interaction
        run_id = result.run_id
        is_failure = result.status == "failed" or len(result.cleanup_issues) > 0
        run_rel_dir = "runs/" + run_id

        if policy.retention == "off":
            self._cleanup_suppressed_observations(run_id)
            return None
        if policy.retention == "on_failure" and not is_failure:
            self._cleanup_suppressed_observations(run_id)
            return None

        try:
            manifest = EvidenceRedactor.redact(self._build_manifest(record))
            self._storage.write_json(run_rel_dir + "/manifest.json", manifest)
            timeline = EvidenceRedactor.redact(self._build_timeline(record))
            self._write_list_json(run_rel_dir + "/timeline.json", timeline)
            steps = EvidenceRedactor.redact(self._build_steps(record))
            self._storage.write_json(run_rel_dir + "/steps.json", steps)
            instr = EvidenceRedactor.redact(self._build_instrumentation(record))
            self._write_list_json(run_rel_dir + "/instrumentation.json", instr)
            if is_failure:
                diag = EvidenceRedactor.redact(self._build_diagnostics(record))
                self._storage.write_json(run_rel_dir + "/diagnostics.json", diag)
            return run_rel_dir
        except (OSError, Exception) as storage_err:
            get_logger().warning(
                "Failed to write evidence for run " + run_id + ": " + str(storage_err)
            )
            issue = CleanupIssue(
                stage="evidence",
                code="TT-126",
                message="Evidence write failed for run '" + run_id + "': " + str(storage_err),
            )
            existing = list(result.cleanup_issues)
            existing.append(issue)
            object.__setattr__(result, "cleanup_issues", tuple(existing))
            return None

    def _write_list_json(self, relative_path: str, payload: list[Any]) -> None:
        """Persist a list payload as JSON via a containment-checked path.

        Justified exception to StorageManager.write_json (MEDIUM-001): write_json
        only accepts Mapping payloads, while timeline/instrumentation documents
        are JSON arrays, so it cannot express this write. Atomicity is preserved
        via same-directory temp-file write plus atomic Path.replace through the
        containment-checked resolve() path (no direct absolute paths).
        """
        target = self._storage.resolve(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.parent / (target.name + ".tmp-" + secrets.token_hex(8))
        try:
            tmp.write_text(_to_json_text(payload), encoding="utf-8")
            tmp.replace(target)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError as exc:
                get_logger().warning(f"Temporary evidence file unlink failed: {exc}")

    def _build_manifest(self, record: RunRecord) -> dict[str, Any]:
        """Build the manifest payload for a run."""
        interaction = record.interaction
        result = record.result
        return {
            "run_id": result.run_id,
            "interaction_id": interaction.interaction_id,
            "session_id": interaction.session_id,
            "status": result.status,
            "failing_operation_id": result.failing_operation_id,
            "failing_index": result.failing_index,
            "started_utc": record.started_utc.isoformat(),
            "limits": {
                "max_steps": interaction.limits.max_steps,
                "max_runtime_ms": interaction.limits.max_runtime_ms,
            },
            "evidence_policy": {"retention": interaction.evidence.retention},
            "recording_policy": {
                "frames": interaction.recording.frames,
                "frame_interval_ms": interaction.recording.frame_interval_ms,
                "video": interaction.recording.video,
                "max_frames": interaction.recording.max_frames,
            },
            "video": {
                "status": "unavailable",
                "backend": None,
                "reason": "no video backend configured in phase 6",
                "path": None,
            },
            "compatibility": "none-phase6-provisional",
            "taketurn_version": "0.1.0",
        }

    def _build_timeline(self, record: RunRecord) -> list[dict[str, Any]]:
        """Build timeline events sorted by index."""
        ops_by_id = {op.operation_id: op for op in record.interaction.operations}
        events: list[dict[str, Any]] = []
        for step in record.result.steps:
            op = ops_by_id.get(step.operation_id)
            label = op.label if op is not None else None
            events.append(
                {
                    "op_id": step.operation_id,
                    "index": step.index,
                    "family": step.family,
                    "verb": step.verb,
                    "label": label,
                    "start_offset_ms": step.started_ms,
                    "end_offset_ms": step.ended_ms,
                    "status": step.status,
                }
            )
        events.sort(key=lambda e: e["index"])
        return events

    def _build_steps(self, record: RunRecord) -> dict[str, Any]:
        """Build the steps mapping keyed by operation id."""
        ops_by_id = {op.operation_id: op for op in record.interaction.operations}
        steps_dict: dict[str, Any] = {}
        for step in record.result.steps:
            op = ops_by_id.get(step.operation_id)
            args = dict(op.args) if op is not None else {}
            steps_dict[step.operation_id] = {
                "operation_id": step.operation_id,
                "index": step.index,
                "family": step.family,
                "verb": step.verb,
                "status": step.status,
                "started_ms": step.started_ms,
                "ended_ms": step.ended_ms,
                "args": args,
                "value": step.value,
                "artifact_ref": step.artifact_ref,
                "error_code": step.error_code,
                "warnings": list(step.warnings),
            }
        return steps_dict

    def _build_instrumentation(self, record: RunRecord) -> list[dict[str, Any]]:
        """Build instrumentation records for instrument-family steps."""
        ops_by_id = {op.operation_id: op for op in record.interaction.operations}
        records: list[dict[str, Any]] = []
        for step in record.result.steps:
            if step.family == "instrument":
                op = ops_by_id.get(step.operation_id)
                args = dict(op.args) if op is not None else {}
                if step.ended_ms is not None and step.started_ms is not None:
                    duration = step.ended_ms - step.started_ms
                else:
                    duration = None
                records.append(
                    {
                        "op_id": step.operation_id,
                        "index": step.index,
                        "verb": step.verb,
                        "status": step.status,
                        "duration_ms": duration,
                        "args": args,
                        "result": step.value,
                        "error_code": step.error_code,
                    }
                )
        return records

    def _build_diagnostics(self, record: RunRecord) -> dict[str, Any]:
        """Build the diagnostics payload for failures."""
        result = record.result
        issues: list[dict[str, Any]] = []
        for issue in result.cleanup_issues:
            issues.append(
                {
                    "stage": issue.stage,
                    "code": issue.code,
                    "message": issue.message,
                    "operation_id": issue.operation_id,
                }
            )
        return {
            "failing_op_id": result.failing_operation_id,
            "failing_index": result.failing_index,
            "cause": {
                "code": record.primary_code,
                "class": record.primary_class,
                "message": record.primary_message,
            },
            "cleanup_issues": issues,
        }

    def _cleanup_suppressed_observations(self, run_id: str) -> None:
        """Purge suppressed observation artifacts without raising.

        Args:
            run_id: Run identifier whose suppressed observations are purged.
        """
        obs_dir = "runs/" + run_id + "/observations"
        try:
            self._storage.list_json(obs_dir)
            resolved_obs = self._storage.resolve(obs_dir)
            if resolved_obs.exists() and resolved_obs.is_dir():
                root = self._storage.storage_root.resolve(strict=False)
                for entry in resolved_obs.iterdir():
                    if entry.is_file():
                        try:
                            rel_path = entry.resolve(strict=False).relative_to(root).as_posix()
                        except ValueError as exc:
                            get_logger().warning(
                                f"Cleanup of observations failed for run {run_id}: {exc}"
                            )
                            continue
                        try:
                            self._storage.delete(rel_path)
                        except Exception as exc:
                            get_logger().warning(
                                f"Cleanup of observations failed for run {run_id}: {exc}"
                            )
                            continue
        except Exception as exc:
            get_logger().warning(f"Cleanup of observations failed for run {run_id}: {exc}")


class RunPackageWriter:
    """Storage persistence engine for RunPackage v1 models."""

    def __init__(self, storage: StorageManager) -> None:
        """Initialize writer with containment-checked storage manager.

        Args:
            storage: Containment-checked storage boundary.
        """
        self._storage = storage

    def write(self, pkg: RunPackage, policy: EvidencePolicy) -> str | None:
        """Evaluate retention and persist redacted RunPackage documents.

        Args:
            pkg: Frozen RunPackage instance to persist.
            policy: Retention policy controlling whether package is persisted.

        Returns:
            Relative run directory (``runs/<run_id>``) when written, else None.

        Raises:
            EvidenceWriteError: If any storage write or containment check fails.
        """
        run_rel_dir = "runs/" + pkg.run_id
        if policy.retention == "off":
            self._cleanup_suppressed_observations(pkg.run_id)
            return None
        if policy.retention == "on_failure" and pkg.status != "failed":
            self._cleanup_suppressed_observations(pkg.run_id)
            return None
        docs = to_documents(pkg)
        redacted: dict[str, dict[str, object]] = {}
        for doc_name, doc_content in docs.items():
            sanitized = EvidenceRedactor.redact(doc_content)
            if isinstance(sanitized, Mapping):
                redacted[doc_name] = dict(sanitized)
            else:
                redacted[doc_name] = {"value": sanitized}
        written_paths: list[str] = []
        try:
            parts_order = ("operations", "steps", "timeline", "instrumentation", "diagnostics")
            for part_name in parts_order:
                if part_name in redacted:
                    part_rel_path = run_rel_dir + "/" + part_name + ".json"
                    self._storage.write_json(part_rel_path, redacted[part_name])
                    written_paths.append(part_rel_path)
            manifest_rel_path = run_rel_dir + "/manifest.json"
            self._storage.write_json(manifest_rel_path, redacted["manifest"])
            written_paths.append(manifest_rel_path)
            return run_rel_dir
        except (OSError, StorageContainmentError) as storage_err:
            for written_path in written_paths:
                try:
                    self._storage.delete(written_path)
                except Exception as cleanup_err:
                    get_logger().warning(
                        "Failed to clean up partial package file "
                        + written_path
                        + ": "
                        + str(cleanup_err)
                    )
            try:
                resolved_dir = self._storage.resolve(run_rel_dir)
                if (
                    resolved_dir.exists()
                    and resolved_dir.is_dir()
                    and not any(resolved_dir.iterdir())
                ):
                    resolved_dir.rmdir()
            except Exception as dir_err:
                get_logger().warning(
                    "Failed to remove empty run directory " + run_rel_dir + ": " + str(dir_err)
                )
            raise EvidenceWriteError(
                reason=str(storage_err), run_id=pkg.run_id, path=run_rel_dir
            ) from storage_err

    def _cleanup_suppressed_observations(self, run_id: str) -> None:
        """Purge suppressed observation artifacts without raising.

        Args:
            run_id: Run identifier whose observations should be purged.
        """
        obs_dir = "runs/" + run_id + "/observations"
        try:
            resolved_obs = self._storage.resolve(obs_dir)
            if resolved_obs.exists() and resolved_obs.is_dir():
                root = self._storage.storage_root.resolve(strict=False)
                for entry in resolved_obs.iterdir():
                    if entry.is_file():
                        try:
                            rel_path = entry.resolve(strict=False).relative_to(root).as_posix()
                        except ValueError:
                            continue
                        try:
                            self._storage.delete(rel_path)
                        except Exception as exc:
                            # IMPLEMENTATION DECISION: log-and-continue per-file purge
                            # failures. Rationale: ADR-003 never-silent cleanup requires
                            # every cleanup failure to surface as a WARNING; skipping
                            # silently would hide evidence-purge gaps. Alternatives:
                            # fail-fast (rejected, cleanup must not raise).
                            get_logger().warning(
                                f"Cleanup of observations file failed for run {run_id}: {exc}"
                            )
        except Exception as exc:
            get_logger().warning(
                f"Cleanup of observations directory failed for run {run_id}: {exc}"
            )
