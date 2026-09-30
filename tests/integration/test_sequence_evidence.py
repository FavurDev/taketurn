"""Red-phase integration tests for EvidenceWriter retention + secret scan."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from taketurn.artifacts import StorageManager
from taketurn.sequence.evidence import EvidenceWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.results import RunRecord, SequenceResult, StepResult


def _build_record(run_id: str, status: str = "completed", secret_args: bool = False) -> RunRecord:
    args2: dict = {"tool": "t"}
    if secret_args:
        args2 = {
            "token": "sec_token_planted_98765",
            "ttic": "ttic_tok_secret_54321",
            "auth": "Bearer planted_super_secret_jwt",
            "password": "planted_password_secret",
        }
    ops = (
        Operation(operation_id="op_0001", position=1, family="window", verb="click", args={"x": 1}),
        Operation(operation_id="op_0002", position=2, family="instrument", verb="call", args=args2),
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
        ),
        StepResult(
            operation_id="op_0002",
            index=1,
            family="instrument",
            verb="call",
            status="ok" if status == "completed" else "failed",
            started_ms=45,
            ended_ms=110,
            error_code=None if status == "completed" else "TT-013",
        ),
    )
    result = SequenceResult(
        interaction_id="int_abcdef123456",
        run_id=run_id,
        session_id="ses_test",
        status=status,
        steps=steps,
        failing_operation_id=None if status == "completed" else "op_0002",
        failing_index=None if status == "completed" else 1,
    )
    return RunRecord(
        interaction=interaction,
        result=result,
        started_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def test_retention_always_writes_full_evidence_set(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    writer = EvidenceWriter(storage)
    record = _build_record("run_always_001")
    # Act
    rel_path = writer.write(record, EvidencePolicy(retention="always"))
    # Assert
    assert rel_path is not None
    run_dir = tmp_path / rel_path
    for name in ("manifest.json", "timeline.json", "steps.json", "instrumentation.json"):
        assert (run_dir / name).exists(), f"missing {name}"
    timeline = json.loads((run_dir / "timeline.json").read_text(encoding="utf-8"))
    starts = [e["start_offset_ms"] for e in timeline]
    assert starts == sorted(starts)
    steps = json.loads((run_dir / "steps.json").read_text(encoding="utf-8"))
    assert set(steps) == {"op_0001", "op_0002"}


def test_retention_on_failure_success_and_failure(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    writer = EvidenceWriter(storage)
    success = _build_record("run_onfail_ok_001", status="completed")
    failure = _build_record("run_onfail_bad_001", status="failed")
    policy = EvidencePolicy(retention="on_failure")
    # Act
    res_success = writer.write(success, policy)
    res_failure = writer.write(failure, policy)
    # Assert
    assert res_success is None
    assert (tmp_path / "runs" / "run_onfail_ok_001").exists() is False
    assert res_failure is not None
    manifest = json.loads((tmp_path / res_failure / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed"
    assert manifest["failing_operation_id"] == "op_0002"


def test_retention_off_writes_nothing(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    writer = EvidenceWriter(storage)
    record = _build_record("run_off_001")
    # Act
    res = writer.write(record, EvidencePolicy(retention="off"))
    # Assert
    assert res is None
    assert (tmp_path / "runs" / "run_off_001").exists() is False


def test_planted_secret_byte_scan_finds_zero_secrets(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    writer = EvidenceWriter(storage)
    record = _build_record("run_scan_001", secret_args=True)
    secrets = [
        b"sec_token_planted_98765",
        b"ttic_tok_secret_54321",
        b"Bearer planted_super_secret_jwt",
        b"planted_password_secret",
    ]
    # Act
    writer.write(record, EvidencePolicy(retention="always"))
    run_dir = tmp_path / "runs" / "run_scan_001"
    # Assert
    hits = 0
    for path in run_dir.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for secret in secrets:
                hits += data.count(secret)
    assert hits == 0
