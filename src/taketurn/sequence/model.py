"""Phase 6 sequence domain models: Operation, Interaction, policies, QueueAck (ADR-601).

Leaf-ish module: imports stdlib, taketurn.errors, taketurn.models and taketurn.timing only.
No load/from_dict path exists here; persistence belongs to Phase 7 (C-9).
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 5: Created frozen slotted domain models for the inert
#   sequence core (Operation, Interaction, SequenceLimits, EvidencePolicy,
#   RecordingPolicy, QueueAck) with closed verb Literals and deep-copied
#   MappingProxyType argument mappings.

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal

from taketurn.models import SessionId
from taketurn.timing import OperationTiming

JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]

WindowVerb = Literal[
    "key",
    "key_down",
    "key_up",
    "type_text",
    "hotkey",
    "click",
    "double_click",
    "move",
    "pointer_down",
    "pointer_up",
    "drag",
    "scroll",
]
ObserveVerb = Literal["screenshot", "crop"]
InstrumentVerb = Literal["call", "list_tools", "list_resources", "read"]
OperationFamily = Literal["window", "observe", "instrument", "timing"]
OperationOrigin = Literal["direct", "hold"]

WINDOW_VERBS: frozenset[str] = frozenset(
    {
        "key",
        "key_down",
        "key_up",
        "type_text",
        "hotkey",
        "click",
        "double_click",
        "move",
        "pointer_down",
        "pointer_up",
        "drag",
        "scroll",
    }
)
OBSERVE_VERBS: frozenset[str] = frozenset({"screenshot", "crop"})
INSTRUMENT_VERBS: frozenset[str] = frozenset({"call", "list_tools", "list_resources", "read"})
OPERATION_FAMILIES: frozenset[str] = frozenset({"window", "observe", "instrument", "timing"})
OPERATION_ORIGINS: frozenset[str] = frozenset({"direct", "hold"})

_OPERATION_ID_RE = re.compile(r"^op_\d{4,}$")
_INTERACTION_ID_RE = re.compile(r"^int_[0-9a-f]{12}$")


def _deep_freeze_json(value: Any) -> Any:
    """Recursively copy a JSON-compatible value, freezing mappings.

    Args:
        value: Candidate JSON value (None, bool, int, float, str, list, dict).

    Returns:
        A deep copy with every dict wrapped in MappingProxyType.

    Raises:
        ValueError: If the value is not JSON-compatible.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [_deep_freeze_json(item) for item in value]
    if isinstance(value, dict):
        return MappingProxyType({str(k): _deep_freeze_json(v) for k, v in value.items()})
    raise ValueError(f"Argument value of type {type(value).__name__} is not JSON-compatible")


def deep_freeze_json_args(raw: Mapping[str, Any]) -> Mapping[str, JsonValue]:
    """Deep-copy and freeze a recorder argument mapping (IR-H-005).

    Args:
        raw: Caller-supplied argument mapping.

    Returns:
        A MappingProxyType over deep-copied JSON-compatible values.

    Raises:
        ValueError: If any value is not JSON-compatible.
    """
    if not isinstance(raw, Mapping):
        raise ValueError("args must be a mapping")
    frozen: dict[str, JsonValue] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            raise ValueError("args keys must be strings")
        frozen[key] = _deep_freeze_json(value)
    return MappingProxyType(frozen)


def _require_int(value: Any, field_name: str, minimum: int) -> int:
    """Validate an integer field rejecting bools and out-of-range values."""
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{field_name} must be an integer >= {minimum}")
    return int(value)


@dataclass(frozen=True, slots=True)
class SequenceLimits:
    """Frozen execution bounds for one interaction."""

    max_steps: int = 256
    max_runtime_ms: int = 60000

    def __post_init__(self) -> None:
        """Validate limit values at construction time."""
        _require_int(self.max_steps, "max_steps", 1)
        _require_int(self.max_runtime_ms, "max_runtime_ms", 1)


@dataclass(frozen=True, slots=True)
class EvidencePolicy:
    """Frozen evidence retention policy."""

    retention: Literal["off", "on_failure", "always"] = "on_failure"

    def __post_init__(self) -> None:
        """Validate the retention literal at construction time."""
        if self.retention not in ("off", "on_failure", "always"):
            raise ValueError("retention must be one of 'off', 'on_failure', 'always'")


@dataclass(frozen=True, slots=True)
class RecordingPolicy:
    """Frozen frame/video recording policy."""

    frames: bool = False
    frame_interval_ms: int = 250
    video: Literal["off", "if_available"] = "off"
    max_frames: int = 600

    def __post_init__(self) -> None:
        """Validate recording fields at construction time."""
        if not isinstance(self.frames, bool):
            raise ValueError("frames must be a boolean")
        _require_int(self.frame_interval_ms, "frame_interval_ms", 100)
        if self.video not in ("off", "if_available"):
            raise ValueError("video must be one of 'off', 'if_available'")
        _require_int(self.max_frames, "max_frames", 1)


@dataclass(frozen=True, slots=True)
class QueueAck:
    """Queue acknowledgement returned by every recorder call."""

    interaction_id: str
    operation_id: str
    position: int
    queued: Literal[True] = True

    def __post_init__(self) -> None:
        """Validate acknowledgement fields at construction time."""
        if self.queued is not True:
            raise ValueError("queued must be True")
        if not isinstance(self.interaction_id, str) or not self.interaction_id:
            raise ValueError("interaction_id must be a non-empty string")
        if not isinstance(self.operation_id, str) or not self.operation_id:
            raise ValueError("operation_id must be a non-empty string")
        _require_int(self.position, "position", 1)


@dataclass(frozen=True, slots=True)
class Operation:
    """One captured, not-yet-executed step (IR-H-001/004/005/006)."""

    operation_id: str
    position: int
    family: OperationFamily
    verb: str
    args: Mapping[str, JsonValue]
    timing: OperationTiming = field(default_factory=OperationTiming)
    label: str | None = None
    origin: OperationOrigin = "direct"

    def __post_init__(self) -> None:
        """Validate identifiers, family/verb closure, and freeze args."""
        if (
            not isinstance(self.operation_id, str)
            or _OPERATION_ID_RE.fullmatch(self.operation_id) is None
        ):
            raise ValueError("operation_id must match 'op_<NNNN>' with at least 4 digits")
        _require_int(self.position, "position", 1)
        if self.family not in OPERATION_FAMILIES:
            raise ValueError(
                f"family must be one of {sorted(OPERATION_FAMILIES)}, got {self.family!r}"
            )
        allowed = {
            "window": WINDOW_VERBS,
            "observe": OBSERVE_VERBS,
            "instrument": INSTRUMENT_VERBS,
            "timing": frozenset({"wait"}),
        }[self.family]
        if self.verb not in allowed:
            raise ValueError(f"verb {self.verb!r} is not valid for family {self.family!r}")
        if self.origin not in OPERATION_ORIGINS:
            raise ValueError("origin must be one of 'direct', 'hold'")
        if not isinstance(self.args, Mapping):
            raise ValueError("args must be a mapping")
        object.__setattr__(self, "args", deep_freeze_json_args(self.args))


@dataclass(frozen=True, slots=True)
class Interaction:
    """Frozen interaction snapshot handed to the executor at run() time."""

    interaction_id: str
    session_id: SessionId
    operations: tuple[Operation, ...]
    limits: SequenceLimits = field(default_factory=SequenceLimits)
    evidence: EvidencePolicy = field(default_factory=EvidencePolicy)
    recording: RecordingPolicy = field(default_factory=RecordingPolicy)

    def __post_init__(self) -> None:
        """Validate identifiers and operation tuple at construction time."""
        if (
            not isinstance(self.interaction_id, str)
            or _INTERACTION_ID_RE.fullmatch(self.interaction_id) is None
        ):
            raise ValueError("interaction_id must match 'int_<12 hex>'")
        if not isinstance(self.session_id, str) or not self.session_id:
            raise ValueError("session_id must be a non-empty string")
        if not isinstance(self.operations, tuple) or not all(
            isinstance(op, Operation) for op in self.operations
        ):
            raise ValueError("operations must be a tuple of Operation instances")
