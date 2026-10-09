"""Red-phase unit tests for EvidenceWriter builders and TT-126 path."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import Mock

from taketurn.artifacts import StorageManager
from taketurn.sequence.evidence import EvidenceRedactor, EvidenceWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.results import CleanupIssue, RunRecord, SequenceResult, StepResult


def _make_record(status: str = "completed") -> RunRecord:
    ops = (
        Operation(operation_id="op_0001", position=1, family="window", verb="click", args={"x": 1}),
        Operation(
            operation_id="op_0002", position=2, family="instrument", verb="call", args={"tool": "t"}
        ),
        Operation(
            operation_id="op_0003", position=3, family="window", verb="key", args={"key": "a"}
        ),
    )
    interaction = Interaction(
        interaction_id="int_abcdef123456",
        session_id="ses_test",
        operations=ops,
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )
    steps = (
        StepResult(
            operation_id="op_0001",
            index=0,
            family="window",
            verb="click",
            status="ok",
            started_ms=10,
            ended_ms=40,
            value="v1",
        ),
        StepResult(
            operation_id="op_0002",
            index=1,
            family="instrument",
            verb="call",
            status="ok",
            started_ms=45,
            ended_ms=110,
            value="v2",
        ),
        StepResult(
            operation_id="op_0003",
            index=2,
            family="window",
            verb="key",
            status="ok",
            started_ms=120,
            ended_ms=200,
            value="v3",
        ),
    )
    result = SequenceResult(
        interaction_id="int_abcdef123456",
        run_id="run_test_001",
        session_id="ses_test",
        status=status,
        steps=steps,
    )
    return RunRecord(
        interaction=interaction,
        result=result,
        started_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def _make_writer() -> EvidenceWriter:
    storage = Mock(spec=StorageManager)
    return EvidenceWriter(storage)


def test_manifest_serialization_structure_and_fields() -> None:
    # Arrange
    writer = _make_writer()
    record = _make_record()
    # Act
    manifest = writer._build_manifest(record)
    # Assert
    assert manifest["compatibility"] == "none-phase6-provisional"
    assert manifest["status"] == "completed"
    assert manifest["run_id"] == "run_test_001"
    assert manifest["video"]["status"] == "unavailable"


def test_timeline_offsets_monotonic_from_clock() -> None:
    # Arrange
    writer = _make_writer()
    record = _make_record()
    # Act
    timeline = writer._build_timeline(record)
    # Assert
    starts = [e["start_offset_ms"] for e in timeline]
    assert starts == sorted(starts)
    assert [e["index"] for e in timeline] == [0, 1, 2]
    for entry in timeline:
        for key in ("op_id", "index", "family", "verb", "start_offset_ms", "end_offset_ms"):
            assert key in entry


def test_steps_mapping_keyed_by_op_id() -> None:
    # Arrange
    writer = _make_writer()
    record = _make_record()
    # Act
    steps_dict = writer._build_steps(record)
    # Assert
    assert set(steps_dict) == {"op_0001", "op_0002", "op_0003"}
    for entry in steps_dict.values():
        for key in ("args", "status", "value", "artifact_ref", "warnings"):
            assert key in entry


def test_instrumentation_records_filtered_by_family() -> None:
    # Arrange
    writer = _make_writer()
    record = _make_record()
    # Act
    instr = writer._build_instrumentation(record)
    # Assert
    assert len(instr) == 1
    assert instr[0]["op_id"] == "op_0002"
    for key in ("duration_ms", "verb", "args", "result"):
        assert key in instr[0]


def test_diagnostics_document_on_failure() -> None:
    # Arrange
    writer = _make_writer()
    record = _make_record(status="failed")
    issue = CleanupIssue(stage="release_hold", code="TT-013", message="hold release error")
    object.__setattr__(record.result, "cleanup_issues", (issue,))
    object.__setattr__(record.result, "failing_operation_id", "op_0002")
    object.__setattr__(record, "primary_code", "TT-013")
    # Act
    diag = writer._build_diagnostics(record)
    # Assert
    assert diag["failing_op_id"] == "op_0002"
    assert diag["cause"]["code"] == "TT-013"
    assert len(diag["cleanup_issues"]) == 1


def test_storage_manager_failure_attaches_tt126_cleanup_issue() -> None:
    # Arrange
    storage_mock = Mock(spec=StorageManager)
    storage_mock.write_json.side_effect = OSError("Disk full")
    writer = EvidenceWriter(storage_mock)
    record = _make_record()
    # Act
    rel_dir = writer.write(record, EvidencePolicy(retention="always"))
    # Assert
    assert rel_dir is None
    assert record.result.status == "completed"
    assert len(record.result.cleanup_issues) == 1
    assert record.result.cleanup_issues[0].stage == "evidence"
    assert record.result.cleanup_issues[0].code == "TT-126"
    assert EvidenceRedactor is not None


def test_cleanup_suppressed_observations_inner_skip_warning() -> None:
    # Arrange
    import taketurn._logging as logging_seam

    storage_mock = Mock(spec=StorageManager)
    fake_entry = Mock()
    fake_entry.is_file.return_value = True
    resolved_entry = Mock()
    resolved_entry.relative_to.side_effect = ValueError("path escapes root")
    fake_entry.resolve.return_value = resolved_entry
    fake_dir = Mock()
    fake_dir.exists.return_value = True
    fake_dir.is_dir.return_value = True
    fake_dir.iterdir.return_value = [fake_entry]
    storage_mock.resolve.return_value = fake_dir
    storage_mock.list_json.return_value = []
    writer = EvidenceWriter(storage_mock)
    captured: list = []

    def _append(message) -> None:  # type: ignore[no-untyped-def]
        captured.append(message.record)

    sink_id = logging_seam.add_sink(_append)
    try:
        # Act
        writer._cleanup_suppressed_observations(run_id="run_test_skip")
    finally:
        logging_seam.remove_sink(sink_id)
    # Assert
    messages = [str(record["message"]) for record in captured]
    assert any(
        "Cleanup of observations failed for run run_test_skip: path escapes root" in m
        for m in messages
    ), f"Expected inner-skip warning, got: {messages}"
