"""Red-phase integration tests for EvidenceWriter retention + secret scan."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from taketurn.artifacts import StorageManager
from taketurn.models import SessionId
from taketurn.sequence.dispatch import OperationDispatcher, RunContext
from taketurn.sequence.evidence import EvidenceWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    JsonValue,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.results import CleanupIssue, RunRecord, SequenceResult, StepResult

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _assert_valid_png(data: bytes) -> None:
    """Assert bytes are a non-empty PNG with valid IHDR dimensions."""
    assert isinstance(data, bytes)
    assert len(data) >= 24
    assert data[:8] == _PNG_MAGIC
    ihdr_len = int.from_bytes(data[8:12], "big")
    assert data[12:16] == b"IHDR"
    assert ihdr_len >= 13
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    assert width > 0
    assert height > 0


class _FailingStorageManager(StorageManager):
    """StorageManager double whose write_json raises OSError."""

    def __init__(self, storage_root: Path | str, fail_on_write: bool = True) -> None:
        # Set the flag before super().__init__: it writes layout.json via the
        # overridden write_json, which must not fail during construction.
        self._fail_on_write = False
        super().__init__(storage_root)
        self._fail_on_write = fail_on_write

    def write_json(self, relative_path: Path | str, payload: Mapping[str, object]) -> Path:
        if self._fail_on_write:
            raise OSError("Simulated storage write failure on " + str(relative_path))
        return super().write_json(relative_path, payload)


class _FakeSessions:
    """Minimal execute_async stub mirroring FakeTarget.execute(op, payload)."""

    def __init__(self, storage: StorageManager) -> None:
        self._storage = storage
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def execute_async(
        self, session_id: str, op: str, payload: Mapping[str, object], timing: Any
    ) -> Mapping[str, object]:
        self.calls.append((session_id, op, dict(payload)))
        image_ref = payload.get("image_ref")
        if isinstance(image_ref, str) and image_ref:
            target = self._storage.resolve(image_ref)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(_MINIMAL_PNG)
        return {"image_ref": payload.get("image_ref")}


def _build_record(
    run_id: str,
    status: str = "completed",
    secret_args: bool = False,
    primary_code: str | None = None,
    primary_class: str | None = None,
    primary_message: str | None = None,
    cleanup_issues: tuple[CleanupIssue, ...] = (),
) -> RunRecord:
    args2: dict[str, JsonValue] = {"tool": "t"}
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
        session_id=SessionId("ses_test"),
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
        session_id=SessionId("ses_test"),
        status=status,  # type: ignore[arg-type]
        steps=steps,
        failing_operation_id=None if status == "completed" else "op_0002",
        failing_index=None if status == "completed" else 1,
        cleanup_issues=cleanup_issues,
    )
    return RunRecord(
        interaction=interaction,
        result=result,
        started_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        primary_code=primary_code,
        primary_class=primary_class,
        primary_message=primary_message,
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


def test_observation_png_routing_and_decodability(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    sessions = _FakeSessions(storage)
    dispatcher = OperationDispatcher(sessions=sessions)  # type: ignore[arg-type]
    ctx = RunContext(session_id=SessionId("ses_test"), run_id="run_screenshot_001", results={})
    op = Operation(operation_id="op_0001", position=1, family="observe", verb="screenshot", args={})
    # Act
    outcome = asyncio.run(dispatcher.dispatch(op, ctx))
    # Assert
    expected = "runs/run_screenshot_001/observations/op_0001.png"
    assert outcome.artifact_ref == expected
    png_path = tmp_path / "runs" / "run_screenshot_001" / "observations" / "op_0001.png"
    assert png_path.exists()
    _assert_valid_png(png_path.read_bytes())
    record = _build_record("run_screenshot_001")
    steps_list = list(record.result.steps)
    steps_list[0] = StepResult(
        operation_id="op_0001",
        index=0,
        family="observe",
        verb="screenshot",
        status="ok",
        started_ms=10,
        ended_ms=40,
        artifact_ref=outcome.artifact_ref,
    )
    import dataclasses as _dc

    record2 = _dc.replace(record, result=_dc.replace(record.result, steps=tuple(steps_list)))
    EvidenceWriter(storage).write(record2, EvidencePolicy(retention="always"))
    steps_doc = json.loads(
        (tmp_path / "runs" / "run_screenshot_001" / "steps.json").read_text(encoding="utf-8")
    )
    assert steps_doc["op_0001"]["artifact_ref"] == expected


def test_mid_sequence_failure_diagnostics_retention_always(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    writer = EvidenceWriter(storage)
    record = _build_record(
        "run_fail_diag_001",
        status="failed",
        primary_code="TT-013",
        primary_class="WindowNotFoundError",
        primary_message="Target window w-123 closed",
        cleanup_issues=(
            CleanupIssue(stage="release_hold", code="TT-010", message="Simulated release error"),
        ),
    )
    # Act
    rel_dir = writer.write(record, EvidencePolicy(retention="always"))
    # Assert
    assert rel_dir == "runs/run_fail_diag_001"
    diag_path = tmp_path / rel_dir / "diagnostics.json"
    assert diag_path.exists()
    diag = json.loads(diag_path.read_text(encoding="utf-8"))
    assert diag["failing_op_id"] == "op_0002"
    assert diag["failing_index"] == 1
    assert diag["cause"]["code"] == "TT-013"
    assert diag["cause"]["class"] == "WindowNotFoundError"
    assert diag["cause"]["message"] == "Target window w-123 closed"
    assert len(diag["cleanup_issues"]) == 1
    assert diag["cleanup_issues"][0]["code"] == "TT-010"


def test_evidence_write_failure_preserves_primary_error_with_tt126(tmp_path: Path) -> None:
    # Arrange
    failing_storage = _FailingStorageManager(tmp_path, fail_on_write=True)
    writer = EvidenceWriter(failing_storage)
    record = _build_record(
        "run_storage_fail_001",
        status="failed",
        primary_code="TT-130",
        primary_class="TransportError",
        primary_message="Connection lost",
    )
    # Act
    rel_dir = writer.write(record, EvidencePolicy(retention="always"))
    # Assert
    assert rel_dir is None
    assert record.result.status == "failed"
    assert record.primary_code == "TT-130"
    assert record.primary_class == "TransportError"
    issues = [
        i for i in record.result.cleanup_issues if i.stage == "evidence" and i.code == "TT-126"
    ]
    assert len(issues) == 1
    assert "Simulated storage write failure" in issues[0].message


def test_retention_off_failed_run_leaves_no_directory(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    writer = EvidenceWriter(storage)
    record = _build_record("run_off_fail_001", status="failed")
    obs = storage.resolve("runs/run_off_fail_001/observations/op_0001.png")
    obs.parent.mkdir(parents=True, exist_ok=True)
    obs.write_bytes(_MINIMAL_PNG)
    assert obs.exists()
    # Act
    res = writer.write(record, EvidencePolicy(retention="off"))
    # Assert
    assert res is None
    assert (
        tmp_path / "runs" / "run_off_fail_001" / "observations" / "op_0001.png"
    ).exists() is False
    assert (tmp_path / "runs" / "run_off_fail_001" / "manifest.json").exists() is False
    run_dir = tmp_path / "runs" / "run_off_fail_001"
    leftover_files = [p for p in run_dir.rglob("*") if p.is_file()] if run_dir.exists() else []
    assert leftover_files == []
