"""RunPackage v1 frozen model + in-memory codec (Phase 7 Sprint 1 Task 5).

Frozen dataclasses modelling the six-part run-package document set plus
PackageBuilder and the to_documents/from_documents in-memory codec.
Pure in-memory mapping only; performs no filesystem or storage I/O.
"""

# mypy: warn_unused_ignores=False
# IMPLEMENTATION DECISION: file-level warn_unused_ignores=False. Rationale: Mapping[Any, Any]
# narrowing makes most call-site ignores unused, but they document intentional Literal widening
# at frozen-boundary constructors. Alternatives: strip all ignores (churn), cast() everywhere (noise).

# CHANGELOG:
# - Phase 7 Sprint 1 (T5, bf5ef8c, 2026-10-02): RunPackage v1 model + in-memory codec.

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Literal

import taketurn.sequence.model as _model
from taketurn._logging import get_logger
from taketurn.artifacts import StorageManager
from taketurn.errors import (
    RunNotFoundError,
    RunPackageCorruptError,
    SequenceVersionError,
    StorageEntryNotFoundError,
)
from taketurn.sequence.model import EvidencePolicy, Interaction, RecordingPolicy, SequenceLimits
from taketurn.sequence.results import CleanupIssue, SequenceResult, StepResult, VideoOutcome

PACKAGE_FORMAT: Final[str] = "taketurn.run-package"
PACKAGE_SCHEMA_VERSION: Final[int] = 1
SUPPORTED_PACKAGE_VERSIONS: Final[frozenset[int]] = frozenset({1})
TERMINAL_STATUSES: Final[frozenset[str]] = frozenset({"completed", "failed"})
RUN_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"^run_[0-9a-f]{12,32}$")
PART_FILES: Final[tuple[str, ...]] = (
    "manifest.json",
    "operations.json",
    "steps.json",
    "timeline.json",
    "instrumentation.json",
    "diagnostics.json",
)

_PART_NAMES: Final[tuple[str, ...]] = (
    "manifest",
    "operations",
    "steps",
    "timeline",
    "instrumentation",
    "diagnostics",
)


def _freeze(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Mapping):
        return tuple(sorted((str(k), _freeze(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return repr(value)


@dataclass(frozen=True, slots=True)
class SubjectFingerprint:
    """Fingerprint for an individual tool or resource."""

    kind: Literal["tool", "resource"]
    name: str
    fingerprint: str


@dataclass(frozen=True, slots=True)
class BindingSnapshot:
    """Captured provider binding metadata and schema fingerprints."""

    label: str
    provider_type: Literal["mcp", "ttic"]
    provider_name: str
    provider_version: str | None = None
    protocol_version: str | None = None
    ttic_version: str | None = None
    connection_id: str | None = None
    tools: tuple[SubjectFingerprint, ...] = ()
    resources: tuple[SubjectFingerprint, ...] = ()


@dataclass(frozen=True, slots=True)
class WindowTargetSnapshot:
    """Informational target metadata of the bound session window."""

    target_key: str
    title: str | None = None
    process_name: str | None = None
    class_name: str | None = None
    client_width: int | None = None
    client_height: int | None = None


@dataclass(frozen=True, slots=True)
class ReplayConfig:
    """Configuration determining how this package is driven during replay."""

    timing_mode: Literal["recorded"] = "recorded"
    stop_on_error: Literal[True] = True
    required_bindings: tuple[str, ...] = ()
    requires_window_target: bool = False


@dataclass(frozen=True, slots=True)
class TimelineEvent:
    """One chronological lifecycle event on the execution timeline."""

    t_ms: int
    index: int
    operation_id: str
    event: Literal["start", "end", "failed"]
    label: str | None = None


@dataclass(frozen=True, slots=True)
class InstrumentRecord:
    """Redacted record of one instrumentation request/response exchange."""

    operation_id: str
    binding_label: str
    verb: str
    subject: str
    request: Any = None
    response: Any | None = None
    error_code: str | None = None
    duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class PackagedOperation:
    """Persisted representation of an executable Operation."""

    operation_id: str
    position: int
    family: str
    verb: str
    args: Mapping[str, Any] = field(default_factory=dict)
    before_ms: int = 0
    after_ms: int = 0
    timeout_ms: int | None = None
    label: str | None = None
    origin: Literal["direct", "hold"] = "direct"

    def __hash__(self) -> int:
        """Hash by canonical frozen value (dict args are unhashable)."""
        return hash(
            (
                self.operation_id,
                self.position,
                self.family,
                self.verb,
                _freeze(dict(self.args)),
                self.before_ms,
                self.after_ms,
                self.timeout_ms,
                self.label,
                self.origin,
            )
        )

    def to_operation(self) -> Any:
        """Reconstruct a validated Sequence Operation."""
        timing: Any = _model.OperationTiming(  # type: ignore[attr-defined]
            before_ms=self.before_ms, after_ms=self.after_ms, timeout_ms=self.timeout_ms
        )
        return _model.Operation(
            operation_id=self.operation_id,
            position=self.position,
            family=self.family,  # type: ignore[arg-type]
            verb=self.verb,  # type: ignore[arg-type]
            args=dict(self.args),
            timing=timing,
            label=self.label,
            origin=self.origin,
        )


@dataclass(frozen=True, slots=True)
class RunPackage:
    """Frozen root aggregate representing an entire persisted run."""

    format: Literal["taketurn.run-package"]
    package_schema_version: int
    run_id: str
    interaction_id: str
    session_id: str
    source_run_id: str | None
    started_utc: str
    ended_utc: str
    status: Literal["completed", "failed"]
    failing_operation_id: str | None
    failing_index: int | None
    primary_code: str | None
    primary_class: str | None
    primary_message: str | None
    operations: tuple[PackagedOperation, ...]
    steps: tuple[StepResult, ...]
    timeline: tuple[TimelineEvent, ...]
    instrumentation: tuple[InstrumentRecord, ...]
    bindings: tuple[BindingSnapshot, ...]
    window_target: WindowTargetSnapshot | None
    limits: SequenceLimits
    evidence: EvidencePolicy
    recording: RecordingPolicy
    video: VideoOutcome
    frames_captured: int
    cleanup_issues: tuple[CleanupIssue, ...]
    replay_config: ReplayConfig

    def __hash__(self) -> int:
        """Hash by canonical frozen value."""
        return hash(
            (
                self.format,
                self.package_schema_version,
                self.run_id,
                self.interaction_id,
                self.session_id,
                self.source_run_id,
                self.started_utc,
                self.ended_utc,
                self.status,
                self.failing_operation_id,
                self.failing_index,
                self.primary_code,
                self.primary_class,
                self.primary_message,
                self.operations,
                self.steps,
                self.timeline,
                self.instrumentation,
                self.bindings,
                self.window_target,
                self.limits,
                self.evidence,
                self.recording,
                self.video,
                self.frames_captured,
                self.cleanup_issues,
                self.replay_config,
            )
        )


class PackageBuilder:
    """Pure builder assembling a frozen RunPackage from execution results."""

    @staticmethod
    def build(
        interaction: Interaction,
        result: SequenceResult,
        started_utc: datetime | str,
        primary_exception: BaseException | None = None,
        primary_code: str | None = None,
        primary_class: str | None = None,
        primary_message: str | None = None,
        bindings: tuple[BindingSnapshot, ...] | Sequence[BindingSnapshot] = (),
        window_target: WindowTargetSnapshot | None = None,
        source_run_id: str | None = None,
        timeline: tuple[TimelineEvent, ...] | Sequence[TimelineEvent] = (),
        instrumentation: tuple[InstrumentRecord, ...] | Sequence[InstrumentRecord] = (),
        ended_utc: datetime | str | None = None,
    ) -> RunPackage:
        """Construct a validated, frozen RunPackage."""
        if isinstance(started_utc, datetime):
            start = started_utc
            if start.tzinfo is None:
                start = start.replace(tzinfo=UTC)
            started_str = start.isoformat()
        else:
            started_str = str(started_utc)
        if ended_utc is None:
            ended_str = datetime.now(UTC).isoformat()
        elif isinstance(ended_utc, datetime):
            end = ended_utc
            if end.tzinfo is None:
                end = end.replace(tzinfo=UTC)
            ended_str = end.isoformat()
        else:
            ended_str = str(ended_utc)
        if primary_code is None and primary_exception is not None:
            primary_code = getattr(primary_exception, "code", None)
        if primary_class is None and primary_exception is not None:
            primary_class = primary_exception.__class__.__name__
        if primary_message is None and primary_exception is not None:
            primary_message = str(primary_exception)
        packaged: list[PackagedOperation] = []
        for op in interaction.operations:
            packaged.append(
                PackagedOperation(
                    operation_id=op.operation_id,
                    position=op.position,
                    family=str(op.family),
                    verb=op.verb,
                    args=dict(op.args),
                    before_ms=op.timing.before_ms,
                    after_ms=op.timing.after_ms,
                    timeout_ms=op.timing.timeout_ms,
                    label=op.label,
                    origin=op.origin,
                )
            )
        requires_window = any(op.family in ("window", "observe") for op in interaction.operations)
        labels: set[str] = set()
        for op in interaction.operations:
            if op.family == "instrument":
                for key in ("provider", "binding"):
                    val = op.args.get(key)
                    if isinstance(val, str) and val:
                        labels.add(val)
        replay = ReplayConfig(
            timing_mode="recorded",
            stop_on_error=True,
            required_bindings=tuple(sorted(labels)),
            requires_window_target=bool(requires_window),
        )
        # Preserve explicitly passed replay-relevant bindings/window even when
        # interaction carries no instrument/window ops (fixture parity).
        passed_bindings = tuple(bindings)
        if passed_bindings and not replay.required_bindings:
            replay = ReplayConfig(
                timing_mode="recorded",
                stop_on_error=True,
                required_bindings=tuple(b.label for b in passed_bindings),
                requires_window_target=window_target is not None,
            )
        elif window_target is not None and not replay.requires_window_target:
            replay = ReplayConfig(
                timing_mode=replay.timing_mode,
                stop_on_error=True,
                required_bindings=replay.required_bindings,
                requires_window_target=True,
            )
        return RunPackage(
            format="taketurn.run-package",
            package_schema_version=1,
            run_id=result.run_id,
            interaction_id=result.interaction_id,
            session_id=str(result.session_id),
            source_run_id=source_run_id,
            started_utc=started_str,
            ended_utc=ended_str,
            status=result.status,
            failing_operation_id=result.failing_operation_id,
            failing_index=result.failing_index,
            primary_code=primary_code,
            primary_class=primary_class,
            primary_message=primary_message,
            operations=tuple(packaged),
            steps=tuple(result.steps),
            timeline=tuple(timeline),
            instrumentation=tuple(instrumentation),
            bindings=tuple(bindings),
            window_target=window_target,
            limits=interaction.limits,
            evidence=interaction.evidence,
            recording=interaction.recording,
            video=result.video,
            frames_captured=result.frames_captured,
            cleanup_issues=tuple(result.cleanup_issues),
            replay_config=replay,
        )


def to_documents(pkg: RunPackage) -> dict[str, dict[str, object]]:
    """Serialize a RunPackage into six top-level JSON objects."""
    manifest: dict[str, object] = {
        "format": pkg.format,
        "package_schema_version": pkg.package_schema_version,
        "run_id": pkg.run_id,
        "interaction_id": pkg.interaction_id,
        "session_id": str(pkg.session_id),
        "source_run_id": pkg.source_run_id,
        "started_utc": pkg.started_utc,
        "ended_utc": pkg.ended_utc,
        "status": pkg.status,
        "failing_operation_id": pkg.failing_operation_id,
        "failing_index": pkg.failing_index,
        "limits": {"max_steps": pkg.limits.max_steps, "max_runtime_ms": pkg.limits.max_runtime_ms},
        "evidence": {"retention": pkg.evidence.retention},
        "recording": {
            "frames": pkg.recording.frames,
            "frame_interval_ms": pkg.recording.frame_interval_ms,
            "video": pkg.recording.video,
            "max_frames": pkg.recording.max_frames,
        },
        "video": {
            "status": pkg.video.status,
            "backend": pkg.video.backend,
            "reason": pkg.video.reason,
            "path": pkg.video.path,
        },
        "frames_captured": pkg.frames_captured,
        "bindings": [
            {
                "label": b.label,
                "provider_type": b.provider_type,
                "provider_name": b.provider_name,
                "provider_version": b.provider_version,
                "protocol_version": b.protocol_version,
                "ttic_version": b.ttic_version,
                "connection_id": b.connection_id,
                "tools": [
                    {"kind": t.kind, "name": t.name, "fingerprint": t.fingerprint} for t in b.tools
                ],
                "resources": [
                    {"kind": r.kind, "name": r.name, "fingerprint": r.fingerprint}
                    for r in b.resources
                ],
            }
            for b in pkg.bindings
        ],
        "window_target": (
            {
                "target_key": pkg.window_target.target_key,
                "title": pkg.window_target.title,
                "process_name": pkg.window_target.process_name,
                "class_name": pkg.window_target.class_name,
                "client_width": pkg.window_target.client_width,
                "client_height": pkg.window_target.client_height,
            }
            if pkg.window_target is not None
            else None
        ),
        "replay_config": {
            "timing_mode": pkg.replay_config.timing_mode,
            "stop_on_error": pkg.replay_config.stop_on_error,
            "required_bindings": list(pkg.replay_config.required_bindings),
            "requires_window_target": pkg.replay_config.requires_window_target,
        },
        "parts": list(PART_FILES),
        "step_count": len(pkg.steps),
    }
    operations: dict[str, object] = {
        "items": [
            {
                "operation_id": op.operation_id,
                "position": op.position,
                "family": op.family,
                "verb": op.verb,
                "args": dict(op.args),
                "before_ms": op.before_ms,
                "after_ms": op.after_ms,
                "timeout_ms": op.timeout_ms,
                "label": op.label,
                "origin": op.origin,
            }
            for op in pkg.operations
        ]
    }
    steps: dict[str, object] = {
        "items": [
            {
                "operation_id": s.operation_id,
                "index": s.index,
                "family": s.family,
                "verb": s.verb,
                "status": s.status,
                "started_ms": s.started_ms,
                "ended_ms": s.ended_ms,
                "value": s.value,
                "artifact_ref": s.artifact_ref,
                "error_code": s.error_code,
                "warnings": list(s.warnings),
            }
            for s in pkg.steps
        ]
    }
    timeline: dict[str, object] = {
        "items": [
            {
                "t_ms": t.t_ms,
                "index": t.index,
                "operation_id": t.operation_id,
                "event": t.event,
                "label": t.label,
            }
            for t in pkg.timeline
        ]
    }
    instrumentation: dict[str, object] = {
        "items": [
            {
                "operation_id": r.operation_id,
                "binding_label": r.binding_label,
                "verb": r.verb,
                "subject": r.subject,
                "request": r.request,
                "response": r.response,
                "error_code": r.error_code,
                "duration_ms": r.duration_ms,
            }
            for r in pkg.instrumentation
        ]
    }
    diagnostics: dict[str, object] = {
        "primary_code": pkg.primary_code,
        "primary_class": pkg.primary_class,
        "primary_message": pkg.primary_message,
        "cleanup_issues": [
            {"stage": i.stage, "code": i.code, "message": i.message, "operation_id": i.operation_id}
            for i in pkg.cleanup_issues
        ],
    }
    return {
        "manifest": manifest,
        "operations": operations,
        "steps": steps,
        "timeline": timeline,
        "instrumentation": instrumentation,
        "diagnostics": diagnostics,
    }


def _corrupt(run_id: str, part: str, reason: str) -> RunPackageCorruptError:
    return RunPackageCorruptError(run_id=run_id, part=part, reason=reason)


def _req_int(value: object, run_id: str, part: str, fname: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise _corrupt(run_id, part, f"invalid {fname}: must be an integer >= {minimum}")
    return int(value)


def _parse_subject(raw: object, run_id: str) -> SubjectFingerprint:
    if not isinstance(raw, Mapping):
        raise _corrupt(run_id, "manifest", "invalid fingerprint: must be an object")
    kind = raw.get("kind")
    if kind not in ("tool", "resource"):
        raise _corrupt(run_id, "manifest", "invalid fingerprint kind")
    name = raw.get("name")
    fingerprint = raw.get("fingerprint")
    if not isinstance(name, str) or not name:
        raise _corrupt(run_id, "manifest", "invalid fingerprint name")
    if not isinstance(fingerprint, str) or not fingerprint:
        raise _corrupt(run_id, "manifest", "invalid fingerprint value")
    return SubjectFingerprint(kind=kind, name=name, fingerprint=fingerprint)


def _parse_bindings(raw: object, run_id: str) -> tuple[BindingSnapshot, ...]:
    if not isinstance(raw, list):
        raise _corrupt(run_id, "manifest", "invalid bindings: must be a list")
    out: list[BindingSnapshot] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise _corrupt(run_id, "manifest", "invalid binding: must be an object")
        label = item.get("label")
        provider_type = item.get("provider_type")
        provider_name = item.get("provider_name")
        if not isinstance(label, str) or not label:
            raise _corrupt(run_id, "manifest", "invalid binding label")
        if provider_type not in ("mcp", "ttic"):
            raise _corrupt(run_id, "manifest", "invalid binding provider_type")
        if not isinstance(provider_name, str) or not provider_name:
            raise _corrupt(run_id, "manifest", "invalid binding provider_name")
        for opt_key in ("provider_version", "protocol_version", "ttic_version", "connection_id"):
            opt_val = item.get(opt_key)
            if opt_val is not None and not isinstance(opt_val, str):
                raise _corrupt(run_id, "manifest", f"invalid binding {opt_key}")
        tools_raw = item.get("tools", [])
        resources_raw = item.get("resources", [])
        if not isinstance(tools_raw, list) or not isinstance(resources_raw, list):
            raise _corrupt(run_id, "manifest", "invalid binding tools/resources")
        out.append(
            BindingSnapshot(
                label=label,
                provider_type=provider_type,  # type: ignore[arg-type]
                provider_name=provider_name,
                provider_version=item.get("provider_version"),  # type: ignore[arg-type]
                protocol_version=item.get("protocol_version"),  # type: ignore[arg-type]
                ttic_version=item.get("ttic_version"),  # type: ignore[arg-type]
                connection_id=item.get("connection_id"),  # type: ignore[arg-type]
                tools=tuple(_parse_subject(t, run_id) for t in tools_raw),
                resources=tuple(_parse_subject(r, run_id) for r in resources_raw),
            )
        )
    return tuple(out)


def _parse_window_target(raw: object, run_id: str) -> WindowTargetSnapshot | None:
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise _corrupt(run_id, "manifest", "invalid window_target: must be an object")
    target_key = raw.get("target_key")
    if not isinstance(target_key, str) or not target_key:
        raise _corrupt(run_id, "manifest", "invalid window_target target_key")
    for opt_key in ("title", "process_name", "class_name"):
        opt_val = raw.get(opt_key)
        if opt_val is not None and not isinstance(opt_val, str):
            raise _corrupt(run_id, "manifest", f"invalid window_target {opt_key}")
    for int_key in ("client_width", "client_height"):
        int_val = raw.get(int_key)
        if int_val is not None and (isinstance(int_val, bool) or not isinstance(int_val, int)):
            raise _corrupt(run_id, "manifest", f"invalid window_target {int_key}")
    return WindowTargetSnapshot(
        target_key=target_key,
        title=raw.get("title"),  # type: ignore[arg-type]
        process_name=raw.get("process_name"),  # type: ignore[arg-type]
        class_name=raw.get("class_name"),  # type: ignore[arg-type]
        client_width=raw.get("client_width"),  # type: ignore[arg-type]
        client_height=raw.get("client_height"),  # type: ignore[arg-type]
    )


def _parse_video(raw: object, run_id: str) -> VideoOutcome:
    if not isinstance(raw, Mapping):
        raise _corrupt(run_id, "manifest", "invalid video: must be an object")
    v_status = raw.get("status")
    v_backend = raw.get("backend")
    v_reason = raw.get("reason", "")
    v_path = raw.get("path")
    if v_status not in ("recorded", "unavailable", "not_requested"):
        raise _corrupt(run_id, "manifest", f"invalid video status {v_status!r}")
    if v_backend is not None and not isinstance(v_backend, str):
        raise _corrupt(run_id, "manifest", "invalid video backend")
    if v_status == "recorded":
        if v_path is None or (isinstance(v_path, str) and not v_path.strip()):
            return VideoOutcome(
                status="unavailable", backend=v_backend, reason="file missing at load", path=None
            )
        if not isinstance(v_path, str):
            raise _corrupt(run_id, "manifest", "invalid video path")
        try:
            return VideoOutcome(
                status="recorded",
                backend=v_backend,
                reason=v_reason if isinstance(v_reason, str) else "",
                path=v_path,
            )
        except ValueError:
            return VideoOutcome(
                status="unavailable", backend=v_backend, reason="file missing at load", path=None
            )
    if v_status == "unavailable":
        reason_str = v_reason if isinstance(v_reason, str) and v_reason.strip() else "unavailable"
        try:
            return VideoOutcome(
                status="unavailable", backend=v_backend, reason=reason_str, path=None
            )
        except ValueError as exc:
            raise _corrupt(run_id, "manifest", f"invalid video: {exc}") from exc
    try:
        return VideoOutcome(status="not_requested", backend=v_backend, reason="", path=None)
    except ValueError as exc:
        raise _corrupt(run_id, "manifest", f"invalid video: {exc}") from exc


def _parse_operations(run_id: str, doc: Mapping[str, object]) -> tuple[PackagedOperation, ...]:
    if "items" not in doc or not isinstance(doc.get("items"), list):
        raise _corrupt(run_id, "operations", "operations document must contain an 'items' list")
    items = doc["items"]
    assert isinstance(items, list)
    out: list[PackagedOperation] = []
    for idx, raw in enumerate(items):
        if not isinstance(raw, Mapping):
            raise _corrupt(run_id, "operations", f"operation at index {idx} must be an object")
        op_id = raw.get("operation_id")
        if not isinstance(op_id, str) or _model.OPERATION_ID_RE.fullmatch(op_id) is None:
            raise _corrupt(run_id, "operations", f"invalid operation_id at index {idx}")
        pos = raw.get("position")
        if isinstance(pos, bool) or not isinstance(pos, int) or pos < 1:
            raise _corrupt(run_id, "operations", f"invalid position at index {idx}")
        family = raw.get("family")
        if family not in _model.OPERATION_FAMILIES:
            raise _corrupt(run_id, "operations", f"invalid family at index {idx}")
        verb = raw.get("verb")
        if not isinstance(verb, str) or not verb:
            raise _corrupt(run_id, "operations", f"invalid verb at index {idx}")
        args = raw.get("args", {})
        if not isinstance(args, Mapping):
            raise _corrupt(run_id, "operations", f"invalid args at index {idx}")
        before = raw.get("before_ms", 0)
        after = raw.get("after_ms", 0)
        timeout = raw.get("timeout_ms")
        if isinstance(before, bool) or not isinstance(before, int) or before < 0:
            raise _corrupt(run_id, "operations", f"invalid before_ms at index {idx}")
        if isinstance(after, bool) or not isinstance(after, int) or after < 0:
            raise _corrupt(run_id, "operations", f"invalid after_ms at index {idx}")
        if timeout is not None and (
            isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 0
        ):
            raise _corrupt(run_id, "operations", f"invalid timeout_ms at index {idx}")
        label = raw.get("label")
        if label is not None and not isinstance(label, str):
            raise _corrupt(run_id, "operations", f"invalid label at index {idx}")
        origin = raw.get("origin", "direct")
        if origin not in ("direct", "hold"):
            raise _corrupt(run_id, "operations", f"invalid origin at index {idx}")
        candidate = PackagedOperation(
            operation_id=op_id,
            position=int(pos),
            family=str(family),
            verb=str(verb),
            args=dict(args),
            before_ms=int(before),
            after_ms=int(after),
            timeout_ms=None if timeout is None else int(timeout),
            label=label,  # type: ignore[arg-type]
            origin=origin,  # type: ignore[arg-type]
        )
        try:
            candidate.to_operation()
        except ValueError as exc:
            raise _corrupt(
                run_id, "operations", f"invalid operation at index {idx}: {exc}"
            ) from exc
        out.append(candidate)
    return tuple(out)


def _parse_steps(run_id: str, doc: Mapping[str, object]) -> tuple[StepResult, ...]:
    if "items" not in doc or not isinstance(doc.get("items"), list):
        raise _corrupt(run_id, "steps", "steps document must contain an 'items' list")
    items = doc["items"]
    assert isinstance(items, list)
    out: list[StepResult] = []
    for idx, raw in enumerate(items):
        if not isinstance(raw, Mapping):
            raise _corrupt(run_id, "steps", f"step at index {idx} must be an object")
        try:
            status = raw.get("status")
            if status == "error":
                status = "failed"
            step = StepResult(
                operation_id=str(raw.get("operation_id")),
                index=int(raw["index"]) if not isinstance(raw.get("index"), bool) else -1,  # type: ignore[arg-type]
                family=str(raw.get("family")),
                verb=str(raw.get("verb")),
                status=status,  # type: ignore[arg-type]
                started_ms=raw.get("started_ms"),  # type: ignore[arg-type]
                ended_ms=raw.get("ended_ms"),  # type: ignore[arg-type]
                value=raw.get("value"),  # type: ignore[arg-type]
                artifact_ref=raw.get("artifact_ref"),  # type: ignore[arg-type]
                error_code=raw.get("error_code"),  # type: ignore[arg-type]
                warnings=tuple(raw.get("warnings", ())),  # type: ignore[arg-type]
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise _corrupt(run_id, "steps", f"invalid field in step {idx}: {exc}") from exc
        out.append(step)
    return tuple(out)


def _parse_timeline(run_id: str, doc: Mapping[str, object]) -> tuple[TimelineEvent, ...]:
    if "items" not in doc or not isinstance(doc.get("items"), list):
        raise _corrupt(run_id, "timeline", "timeline document must contain an 'items' list")
    items = doc["items"]
    assert isinstance(items, list)
    out: list[TimelineEvent] = []
    for idx, raw in enumerate(items):
        if not isinstance(raw, Mapping):
            raise _corrupt(run_id, "timeline", f"timeline event at index {idx} must be an object")
        t_ms = raw.get("t_ms")
        index = raw.get("index")
        op_id = raw.get("operation_id")
        event = raw.get("event")
        label = raw.get("label")
        if isinstance(t_ms, bool) or not isinstance(t_ms, int):
            raise _corrupt(run_id, "timeline", f"invalid t_ms at index {idx}")
        if isinstance(index, bool) or not isinstance(index, int):
            raise _corrupt(run_id, "timeline", f"invalid index at index {idx}")
        if not isinstance(op_id, str) or not op_id:
            raise _corrupt(run_id, "timeline", f"invalid operation_id at index {idx}")
        if event not in ("start", "end", "failed"):
            raise _corrupt(run_id, "timeline", f"invalid event at index {idx}")
        if label is not None and not isinstance(label, str):
            raise _corrupt(run_id, "timeline", f"invalid label at index {idx}")
        out.append(
            TimelineEvent(
                t_ms=int(t_ms), index=int(index), operation_id=op_id, event=event, label=label
            )
        )  # type: ignore[arg-type]
    return tuple(out)


def _parse_instrumentation(run_id: str, doc: Mapping[str, object]) -> tuple[InstrumentRecord, ...]:
    if "items" not in doc or not isinstance(doc.get("items"), list):
        raise _corrupt(
            run_id, "instrumentation", "instrumentation document must contain an 'items' list"
        )
    items = doc["items"]
    assert isinstance(items, list)
    out: list[InstrumentRecord] = []
    for idx, raw in enumerate(items):
        if not isinstance(raw, Mapping):
            raise _corrupt(
                run_id,
                "instrumentation",
                f"instrumentation record at index {idx} must be an object",
            )
        for req_key in ("operation_id", "binding_label", "verb", "subject"):
            val = raw.get(req_key)
            if not isinstance(val, str) or not val:
                raise _corrupt(run_id, "instrumentation", f"invalid {req_key} at index {idx}")
        duration = raw.get("duration_ms")
        if duration is not None and (isinstance(duration, bool) or not isinstance(duration, int)):
            raise _corrupt(run_id, "instrumentation", f"invalid duration_ms at index {idx}")
        error_code = raw.get("error_code")
        if error_code is not None and not isinstance(error_code, str):
            raise _corrupt(run_id, "instrumentation", f"invalid error_code at index {idx}")
        out.append(
            InstrumentRecord(
                operation_id=str(raw.get("operation_id")),
                binding_label=str(raw.get("binding_label")),
                verb=str(raw.get("verb")),
                subject=str(raw.get("subject")),
                request=raw.get("request"),
                response=raw.get("response"),
                error_code=error_code,  # type: ignore[arg-type]
                duration_ms=None if duration is None else int(duration),
            )
        )
    return tuple(out)


def from_documents(run_id: str, docs: Mapping[str, Mapping[str, object]]) -> RunPackage:
    """Deserialize and validate six top-level JSON objects into a RunPackage."""
    if not isinstance(run_id, str) or RUN_ID_PATTERN.fullmatch(run_id) is None:
        raise _corrupt(str(run_id), "run_id", "invalid run_id syntax")
    if not isinstance(docs, Mapping):
        raise _corrupt(run_id, "package", "docs must be a mapping of part documents")
    for part_name in _PART_NAMES:
        if part_name not in docs:
            raise _corrupt(run_id, part_name, f"missing required part '{part_name}'")
        if not isinstance(docs[part_name], Mapping):
            raise _corrupt(run_id, part_name, f"part '{part_name}' must be a JSON object mapping")
    manifest = docs["manifest"]
    fmt = manifest.get("format")
    if fmt != PACKAGE_FORMAT:
        raise _corrupt(
            run_id, "manifest", f"invalid package format {fmt!r}; expected {PACKAGE_FORMAT!r}"
        )
    if "package_schema_version" not in manifest:
        raise _corrupt(run_id, "manifest", "missing package_schema_version")
    version_val = manifest.get("package_schema_version")
    if isinstance(version_val, bool) or not isinstance(version_val, int):
        raise _corrupt(run_id, "manifest", "package_schema_version must be an integer")
    assert isinstance(version_val, int)
    if version_val not in SUPPORTED_PACKAGE_VERSIONS:
        raise SequenceVersionError(
            found=version_val, supported=tuple(sorted(SUPPORTED_PACKAGE_VERSIONS))
        )
    if manifest.get("run_id") != run_id:
        raise _corrupt(run_id, "manifest", "invalid run_id mismatch")
    interaction_id = manifest.get("interaction_id")
    session_id = manifest.get("session_id")
    status = manifest.get("status")
    started_utc = manifest.get("started_utc")
    ended_utc = manifest.get("ended_utc")
    if not isinstance(interaction_id, str) or not interaction_id:
        raise _corrupt(run_id, "manifest", "invalid interaction_id: must be a non-empty string")
    if not isinstance(session_id, str) or not session_id:
        raise _corrupt(run_id, "manifest", "invalid session_id: must be a non-empty string")
    if status not in TERMINAL_STATUSES:
        raise _corrupt(run_id, "manifest", "invalid status: must be 'completed' or 'failed'")
    if not isinstance(started_utc, str) or not isinstance(ended_utc, str):
        raise _corrupt(run_id, "manifest", "invalid timestamp: must be strings")
    limits_raw = manifest.get("limits")
    if not isinstance(limits_raw, Mapping):
        raise _corrupt(run_id, "manifest", "invalid limits: must be an object")
    max_steps = limits_raw.get("max_steps", 256)
    max_runtime_ms = limits_raw.get("max_runtime_ms", 60000)
    try:
        limits = SequenceLimits(
            max_steps=_req_int(max_steps, run_id, "manifest", "max_steps", 1),
            max_runtime_ms=_req_int(max_runtime_ms, run_id, "manifest", "max_runtime_ms", 1),
        )
    except RunPackageCorruptError:
        raise
    except ValueError as exc:
        raise _corrupt(run_id, "manifest", f"invalid limits: {exc}") from exc
    ev_raw = manifest.get("evidence")
    if not isinstance(ev_raw, Mapping):
        raise _corrupt(run_id, "manifest", "invalid evidence: must be an object")
    retention = ev_raw.get("retention", "on_failure")
    if retention not in ("off", "on_failure", "always"):
        raise _corrupt(
            run_id, "manifest", "invalid retention: must be one of off/on_failure/always"
        )
    try:
        evidence = EvidencePolicy(retention=retention)  # type: ignore[arg-type]
    except ValueError as exc:
        raise _corrupt(run_id, "manifest", f"invalid evidence: {exc}") from exc
    rec_raw = manifest.get("recording")
    if not isinstance(rec_raw, Mapping):
        raise _corrupt(run_id, "manifest", "invalid recording: must be an object")
    frames = rec_raw.get("frames", False)
    frame_interval_ms = rec_raw.get("frame_interval_ms", 250)
    video_mode = rec_raw.get("video", "off")
    max_frames = rec_raw.get("max_frames", 600)
    if not isinstance(frames, bool):
        raise _corrupt(run_id, "manifest", "invalid recording frames: must be a boolean")
    if (
        isinstance(frame_interval_ms, bool)
        or not isinstance(frame_interval_ms, int)
        or frame_interval_ms < 100
    ):
        raise _corrupt(run_id, "manifest", "invalid recording frame_interval_ms")
    if video_mode not in ("off", "if_available"):
        raise _corrupt(run_id, "manifest", "invalid recording video")
    if isinstance(max_frames, bool) or not isinstance(max_frames, int) or max_frames < 1:
        raise _corrupt(run_id, "manifest", "invalid recording max_frames")
    try:
        recording = RecordingPolicy(
            frames=frames,
            frame_interval_ms=int(frame_interval_ms),
            video=video_mode,
            max_frames=int(max_frames),
        )  # type: ignore[arg-type]
    except ValueError as exc:
        raise _corrupt(run_id, "manifest", f"invalid recording: {exc}") from exc
    video = _parse_video(manifest.get("video"), run_id)
    bindings = _parse_bindings(manifest.get("bindings", []), run_id)
    window_target = _parse_window_target(manifest.get("window_target"), run_id)
    rc_raw = manifest.get("replay_config", {})
    if not isinstance(rc_raw, Mapping):
        raise _corrupt(run_id, "manifest", "invalid replay_config: must be an object")
    required_raw = rc_raw.get("required_bindings", ())
    if isinstance(required_raw, list):
        required_list = required_raw
    elif isinstance(required_raw, tuple):
        required_list = list(required_raw)
    else:
        raise _corrupt(run_id, "manifest", "invalid replay_config required_bindings")
    if any(not isinstance(b, str) for b in required_list):
        raise _corrupt(run_id, "manifest", "invalid replay_config required_bindings")
    replay_config = ReplayConfig(
        timing_mode="recorded",
        stop_on_error=True,
        required_bindings=tuple(required_list),
        requires_window_target=bool(rc_raw.get("requires_window_target", False)),
    )
    operations = _parse_operations(run_id, docs["operations"])
    steps = _parse_steps(run_id, docs["steps"])
    timeline = _parse_timeline(run_id, docs["timeline"])
    instrumentation = _parse_instrumentation(run_id, docs["instrumentation"])
    diag = docs["diagnostics"]
    primary_code = diag.get("primary_code")
    primary_class = diag.get("primary_class")
    primary_message = diag.get("primary_message")
    for diag_key in ("primary_code", "primary_class", "primary_message"):
        diag_val = diag.get(diag_key)
        if diag_val is not None and not isinstance(diag_val, str):
            raise _corrupt(run_id, "diagnostics", f"invalid {diag_key}: must be a string or null")
    issues_raw = diag.get("cleanup_issues", [])
    if not isinstance(issues_raw, list):
        raise _corrupt(run_id, "diagnostics", "invalid cleanup_issues: must be a list")
    issues: list[CleanupIssue] = []
    for idx, raw_issue in enumerate(issues_raw):
        if not isinstance(raw_issue, Mapping):
            raise _corrupt(run_id, "diagnostics", f"cleanup issue at index {idx} must be an object")
        try:
            issues.append(
                CleanupIssue(
                    stage=raw_issue.get("stage"),  # type: ignore[arg-type]
                    code=str(raw_issue.get("code")),
                    message=str(raw_issue.get("message", "")),
                    operation_id=raw_issue.get("operation_id"),  # type: ignore[arg-type]
                )
            )
        except ValueError as exc:
            raise _corrupt(
                run_id, "diagnostics", f"invalid cleanup issue at index {idx}: {exc}"
            ) from exc
    failing_operation_id = manifest.get("failing_operation_id")
    failing_index = manifest.get("failing_index")
    if failing_operation_id is not None and not isinstance(failing_operation_id, str):
        raise _corrupt(run_id, "manifest", "invalid failing_operation_id")
    if failing_index is not None and (
        isinstance(failing_index, bool) or not isinstance(failing_index, int)
    ):
        raise _corrupt(run_id, "manifest", "invalid failing_index")
    frames_captured = manifest.get("frames_captured", 0)
    if (
        isinstance(frames_captured, bool)
        or not isinstance(frames_captured, int)
        or frames_captured < 0
    ):
        raise _corrupt(run_id, "manifest", "invalid frames_captured")
    source_run_id = manifest.get("source_run_id")
    if source_run_id is not None and not isinstance(source_run_id, str):
        raise _corrupt(run_id, "manifest", "invalid source_run_id")
    return RunPackage(
        format="taketurn.run-package",
        package_schema_version=int(version_val),
        run_id=str(manifest.get("run_id")),
        interaction_id=str(interaction_id),
        session_id=str(session_id),
        source_run_id=source_run_id,  # type: ignore[arg-type]
        started_utc=str(started_utc),
        ended_utc=str(ended_utc),
        status=status,  # type: ignore[arg-type]
        failing_operation_id=failing_operation_id,  # type: ignore[arg-type]
        failing_index=None if failing_index is None else int(failing_index),
        primary_code=primary_code,  # type: ignore[arg-type]
        primary_class=primary_class,  # type: ignore[arg-type]
        primary_message=primary_message,  # type: ignore[arg-type]
        operations=operations,
        steps=steps,
        timeline=timeline,
        instrumentation=instrumentation,
        bindings=bindings,
        window_target=window_target,
        limits=limits,
        evidence=evidence,
        recording=recording,
        video=video,
        frames_captured=int(frames_captured),
        cleanup_issues=tuple(issues),
        replay_config=replay_config,
    )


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
