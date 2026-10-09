"""Frame capture and video-backend abstractions (ADR-609).

Frames are ordinary observe dispatches through OperationDispatcher; video is
optional via the VideoBackend Protocol with an honest NullVideoBackend.
"""

# CHANGELOG:
# - Phase 6 Sprint 3 Task 2: Created VideoAvailability, VideoBackend,
#   NullVideoBackend, and FrameRecorder with index.json generation.
# - Phase 10 Sprint 2: Structural debt remediation; no public behavior change.

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from taketurn._logging import get_logger
from taketurn.sequence.dispatch import OperationDispatcher, RunContext
from taketurn.sequence.model import JsonValue, Operation, RecordingPolicy
from taketurn.sequence.results import StepResult, VideoOutcome
from taketurn.timing import Clock

__all__ = [
    "FrameRecorder",
    "NullVideoBackend",
    "VideoAvailability",
    "VideoBackend",
    "VideoOutcome",
]


@dataclass(frozen=True, slots=True)
class VideoAvailability:
    """Capability probe outcome for a video recording backend."""

    available: bool
    backend: str | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        """Validate availability fields at construction time."""
        if not isinstance(self.available, bool):
            raise ValueError("available must be a boolean")
        if self.available:
            if self.backend is None or not str(self.backend).strip():
                raise ValueError("backend must be provided when available is True")
        else:
            if not str(self.reason).strip():
                raise ValueError("reason must be provided when available is False")


@runtime_checkable
class VideoBackend(Protocol):
    """Structural protocol for pluggable video recording backends."""

    def probe(self) -> VideoAvailability:
        """Inspect environment capability and return availability."""
        ...

    def start(self, run_dir: str) -> None:
        """Initialize video capture for the given run directory."""
        ...

    def stop(self) -> VideoOutcome:
        """Finalize capture and return the validated video outcome."""
        ...


class NullVideoBackend:
    """Honest null-object video backend (ADR-609)."""

    CADENCE_REPORT_PATH = "probes/spikes/reports/spike_a/a2_single_session.json"
    UNAVAILABLE_REASON = (
        "no reliable window-video backend without a new runtime dependency "
        "(ADR-609; cadence verdict in probes/spikes/reports/spike_a/a2_single_session.json)"
    )

    def probe(self) -> VideoAvailability:
        """Return unavailable with the ADR-609 citation."""
        return VideoAvailability(available=False, backend=None, reason=self.UNAVAILABLE_REASON)

    def start(self, run_dir: str) -> None:
        """Do nothing (no-op)."""
        _ = run_dir

    def stop(self) -> VideoOutcome:
        """Return the honest unavailable outcome."""
        return VideoOutcome(
            status="unavailable", backend=None, reason=self.UNAVAILABLE_REASON, path=None
        )


def _json_escape(text: str) -> str:
    """Escape a string for JSON output."""
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif code < 0x20:
            out.append(f"\\u{code:04x}")
        else:
            out.append(ch)
    return "".join(out)


def _to_json(value: object, indent: int = 0) -> str:
    """Render JSON-compatible values with indentation."""
    pad = " " * indent
    inner = " " * (indent + 2)
    if value is None or isinstance(value, bool):
        return "true" if value is True else ("false" if value is False else "null")
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return '"' + _json_escape(value) + '"'
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        parts: list[str] = []
        for key, item in value.items():
            parts.append(inner + '"' + _json_escape(str(key)) + '": ' + _to_json(item, indent + 2))
        return "{\n" + ",\n".join(parts) + "\n" + pad + "}"
    if isinstance(value, (list, tuple)):
        items = list(value)
        if not items:
            return "[]"
        parts2 = [inner + _to_json(item, indent + 2) for item in items]
        return "[\n" + ",\n".join(parts2) + "\n" + pad + "]"
    return '"' + _json_escape(str(value)) + '"'


class FrameRecorder:
    """Capture boundary/interval frames as ordinary observe dispatches."""

    def __init__(
        self,
        dispatcher: OperationDispatcher,
        run_context: RunContext,
        policy: RecordingPolicy,
        clock: Clock,
        storage_root: str | Path | None = None,
    ) -> None:
        """Store handles and initialize frame tracking state."""
        self._dispatcher = dispatcher
        self._run_context = run_context
        self._policy = policy
        self._clock = clock
        self._storage_root: Path | None = Path(storage_root) if storage_root is not None else None
        self._sequence = 0
        self._recorded_frames: list[dict[str, JsonValue]] = []
        self._skipped_frames: list[dict[str, JsonValue]] = []
        self._warnings: list[str] = []
        self._frame_steps: list[StepResult] = []
        self._last_interval_ms = -1
        self._frames_rel_dir = "runs/" + run_context.run_id + "/frames"

    @property
    def recorded_frames(self) -> list[dict[str, JsonValue]]:
        """Return a copy of recorded frame entries."""
        return list(self._recorded_frames)

    @property
    def skipped_frames(self) -> list[dict[str, JsonValue]]:
        """Return a copy of skipped frame entries."""
        return list(self._skipped_frames)

    @property
    def warnings(self) -> list[str]:
        """Return a copy of frame warnings."""
        return list(self._warnings)

    @property
    def frame_steps(self) -> list[StepResult]:
        """Return a copy of frame StepResults."""
        return list(self._frame_steps)

    async def capture_boundary(self, offset_ms: int) -> str | None:
        """Capture one boundary frame via an observe dispatch.

        Never raises: dispatch failures become skipped-frame warnings.
        """
        if not self._policy.frames:
            return None
        if len(self._recorded_frames) + len(self._skipped_frames) >= self._policy.max_frames:
            self._sequence += 1
            entry: dict[str, JsonValue] = {
                "sequence": self._sequence,
                "offset_ms": offset_ms,
                "reason": "max_frames cap exceeded",
            }
            self._skipped_frames.append(entry)
            self._warnings.append(
                "Frame "
                + str(self._sequence)
                + " skipped: max_frames cap of "
                + str(self._policy.max_frames)
                + " reached"
            )
            return None
        self._sequence += 1
        artifact_ref = (
            self._frames_rel_dir
            + "/frame_"
            + f"{self._sequence:06d}"
            + "_"
            + str(offset_ms)
            + ".png"
        )
        op_id = "op_" + str(9000 + self._sequence).zfill(4)
        args: dict[str, JsonValue] = {
            "inline_bytes": False,
            "detect_stale": False,
            "image_ref": artifact_ref,
        }
        op = Operation(
            operation_id=op_id,
            position=self._sequence,
            family="observe",
            verb="screenshot",
            args=args,
            origin="direct",
        )
        try:
            outcome = await self._dispatcher.dispatch(op, self._run_context)
            resolved = outcome.artifact_ref if outcome.artifact_ref is not None else artifact_ref
            record: dict[str, JsonValue] = {
                "sequence": self._sequence,
                "offset_ms": offset_ms,
                "artifact_ref": resolved,
            }
            self._recorded_frames.append(record)
            self._frame_steps.append(
                StepResult(
                    operation_id=op_id,
                    index=self._sequence,
                    family="observe",
                    verb="screenshot",
                    status="ok",
                    started_ms=offset_ms,
                    ended_ms=offset_ms,
                    artifact_ref=resolved,
                )
            )
            return resolved
        except Exception as exc:
            get_logger().warning(f"Frame capture skipped: {type(exc).__name__}: {exc}")
            error_reason = type(exc).__name__ + ": " + str(exc)
            skipped: dict[str, JsonValue] = {
                "sequence": self._sequence,
                "offset_ms": offset_ms,
                "reason": error_reason,
            }
            self._skipped_frames.append(skipped)
            self._warnings.append(
                "Frame " + str(self._sequence) + " capture skipped due to error: " + error_reason
            )
            return None

    async def maybe_capture_interval(self, current_offset_ms: int) -> str | None:
        """Capture at most one frame per effective interval."""
        if not self._policy.frames:
            return None
        effective = self._policy.frame_interval_ms if self._policy.frame_interval_ms >= 100 else 100
        if self._last_interval_ms < 0 or (current_offset_ms - self._last_interval_ms) >= effective:
            self._last_interval_ms = current_offset_ms
            return await self.capture_boundary(current_offset_ms)
        return None

    def finalize_index(self) -> str | None:
        """Write frames/index.json and return its relative path."""
        if not self._policy.frames:
            return None
        index: dict[str, object] = {
            "run_id": self._run_context.run_id,
            "total_frames_captured": len(self._recorded_frames),
            "total_frames_skipped": len(self._skipped_frames),
            "max_frames": self._policy.max_frames,
            "frame_interval_ms": self._policy.frame_interval_ms,
            "frames": list(self._recorded_frames),
            "skipped_frames": list(self._skipped_frames),
            "warnings": list(self._warnings),
        }
        rel_path = self._frames_rel_dir + "/index.json"
        if self._storage_root is not None:
            target = self._storage_root / self._frames_rel_dir / "index.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_to_json(index, 0) + "\n", encoding="utf-8")
        return rel_path
