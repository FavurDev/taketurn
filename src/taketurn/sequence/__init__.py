"""TakeTurn sequence core package: typed interaction recording (ADR-601).

Public re-exports for the inert capture surface (builder, model, ids,
capture guard). Execution lives in sibling modules (dispatch, executor,
compensate, results); evidence and recording land in a later phase.
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 5: Created the sequence package surface exporting
#   InteractionBuilder, QueueAck, Interaction, Operation, policies,
#   CaptureGuard, and IdAllocator.

from taketurn.sequence.builder import (
    InstrumentRecorder,
    InteractionBuilder,
    ObserveRecorder,
    WindowRecorder,
)
from taketurn.sequence.capture_guard import CaptureGuard
from taketurn.sequence.ids import IdAllocator
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    JsonValue,
    Operation,
    QueueAck,
    RecordingPolicy,
    SequenceLimits,
)

__all__: list[str] = [
    "CaptureGuard",
    "EvidencePolicy",
    "IdAllocator",
    "InstrumentRecorder",
    "Interaction",
    "InteractionBuilder",
    "JsonValue",
    "ObserveRecorder",
    "Operation",
    "QueueAck",
    "RecordingPolicy",
    "SequenceLimits",
    "WindowRecorder",
]
