"""Unit tests for harness.runrecord (Phase 4 Sprint 2 Task 1, AC-3 and AC-5)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from harness.errors import HarnessError
from harness.runrecord import (
    RECORD_FIELD_ORDER,
    RUN_RECORD_SCHEMA,
    RunRecord,
    print_run_lines,
    write_run_record,
)

_EXPECTED_ARCHITECTURE_FIELDS = {
    "schema",
    "script",
    "clip",
    "platform",
    "run_id",
    "package_path",
    "status",
    "exit_code",
    "failure",
    "recording",
    "seed",
    "started_utc",
    "finished_utc",
    "taketurn_version",
}


def _make_record(**overrides: Any) -> RunRecord:
    """Build a complete RunRecord with deterministic literal timestamps."""
    fields: dict[str, Any] = {
        "script": "clip_02_ttic_setup",
        "clip": "02",
        "platform": "windows",
        "run_id": "run_0123456789abcdef",
        "package_path": "/tmp/pkg",
        "status": "passed",
        "exit_code": 0,
        "failure": None,
        "recording": {"requested": "video", "used": "frames", "frame_count": 12},
        "seed": 7,
        "started_utc": "2026-12-17T00:00:00Z",
        "finished_utc": "2026-12-17T00:00:10Z",
        "taketurn_version": "0.1.0",
    }
    fields.update(overrides)
    return RunRecord(**fields)


def test_to_dict_contains_every_architecture_field() -> None:
    # Arrange
    record = _make_record()
    # Act
    data = record.to_dict()
    # Assert
    assert data["schema"] == "taketurn-demo/run-record/1"
    assert data["schema"] == RUN_RECORD_SCHEMA
    assert set(data) == _EXPECTED_ARCHITECTURE_FIELDS
    assert "children" not in data


def test_to_dict_includes_children_when_set() -> None:
    # Arrange
    record = _make_record(children=("run_a", "run_b"))
    # Act
    data = record.to_dict()
    # Assert
    assert data["children"] == ["run_a", "run_b"]


def test_record_round_trips_through_json() -> None:
    # Arrange
    record = _make_record()
    # Act
    restored = RunRecord.from_dict(json.loads(json.dumps(record.to_dict())))
    # Assert
    assert restored == record


def test_write_run_record_writes_expected_path_and_content(tmp_path: Path) -> None:
    # Arrange
    record = _make_record()
    storage = tmp_path / "store"
    # Act
    path = write_run_record(record, storage)
    # Assert
    assert path == storage / "harness-records" / "run_0123456789abcdef.json"
    assert path.exists()
    assert json.loads(path.read_text(encoding="utf-8")) == record.to_dict()


def test_write_run_record_is_atomic_on_injected_replace_failure(tmp_path: Path) -> None:
    # Arrange
    record = _make_record()
    storage = tmp_path / "store"

    def _boom(_src: str, _dst: str) -> None:
        raise OSError("injected")

    # Act
    with pytest.raises(OSError, match="injected"):
        write_run_record(record, storage, replace=_boom)
    # Assert
    target = storage / "harness-records" / "run_0123456789abcdef.json"
    assert not target.exists()
    assert list((storage / "harness-records").iterdir()) == []


def test_write_run_record_never_changes_existing_status(tmp_path: Path) -> None:
    # Arrange
    storage = tmp_path / "store"
    failed_record = _make_record(status="failed", exit_code=1)
    path = write_run_record(failed_record, storage)
    passed_record = _make_record(status="passed", exit_code=0)
    # Act
    with pytest.raises(HarnessError) as excinfo:
        write_run_record(passed_record, storage)
    # Assert
    assert excinfo.value.reason == "status_immutable"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["status"] == "failed"


def test_write_run_record_same_status_is_idempotent(tmp_path: Path) -> None:
    # Arrange
    storage = tmp_path / "store"
    failed_record = _make_record(status="failed", exit_code=1)
    first_path = write_run_record(failed_record, storage)
    first_bytes = first_path.read_bytes()
    # Act
    second_path = write_run_record(failed_record, storage)
    # Assert
    assert second_path == first_path
    assert second_path.read_bytes() == first_bytes


def test_write_run_record_applies_redaction_to_failure_message(tmp_path: Path) -> None:
    # Arrange
    storage = tmp_path / "store"
    record = _make_record(
        status="failed",
        exit_code=1,
        failure={
            "step": "bind",
            "error_type": "InstrumentError",
            "message": "token=SECRET123 rejected",
        },
    )

    def _redact(text: str) -> str:
        return text.replace("SECRET123", "[REDACTED]")

    # Act
    path = write_run_record(record, storage, redact=_redact)
    # Assert
    raw_text = path.read_text(encoding="utf-8")
    assert "[REDACTED]" in raw_text
    assert "SECRET123" not in raw_text
    parsed = json.loads(raw_text)
    assert parsed["failure"]["step"] == "bind"
    assert parsed["failure"]["error_type"] == "InstrumentError"


def test_print_run_lines_emits_three_lines_in_order() -> None:
    # Arrange
    stream = io.StringIO()
    # Act
    print_run_lines(run_id="run_abc", package_path=Path("/pkg"), status="passed", stream=stream)
    # Assert
    assert stream.getvalue().splitlines() == [
        "RUN_ID=run_abc",
        f"RUN_PACKAGE={Path('/pkg')}",
        "RUN_STATUS=passed",
    ]


def test_print_run_lines_emits_none_form() -> None:
    # Arrange
    stream = io.StringIO()
    # Act
    print_run_lines(run_id=None, package_path=None, status="failed", stream=stream)
    # Assert
    assert stream.getvalue().splitlines() == [
        "RUN_ID=none",
        "RUN_PACKAGE=none",
        "RUN_STATUS=failed",
    ]


def test_print_run_lines_rejects_invalid_status() -> None:
    # Arrange
    stream = io.StringIO()
    # Act
    with pytest.raises(HarnessError) as excinfo:
        print_run_lines(run_id="r", package_path="/p", status="ok", stream=stream)
    # Assert
    assert excinfo.value.reason == "invalid_status"
    assert stream.getvalue() == ""


def test_run_record_rejects_invalid_status_and_run_id() -> None:
    # Act / Assert
    with pytest.raises(HarnessError) as bad_status:
        _make_record(status="ok")
    assert bad_status.value.reason == "invalid_record"

    with pytest.raises(HarnessError) as bad_run_id:
        _make_record(run_id="../escape")
    assert bad_run_id.value.reason == "invalid_record"


def test_run_record_rejects_malformed_failure_and_recording() -> None:
    # Act / Assert
    with pytest.raises(HarnessError) as bad_failure:
        _make_record(failure={"step": "x"})
    assert bad_failure.value.reason == "invalid_record"

    with pytest.raises(HarnessError) as bad_recording:
        _make_record(recording={"requested": "video"})
    assert bad_recording.value.reason == "invalid_record"


def test_from_dict_raises_on_missing_field() -> None:
    # Arrange
    data = _make_record().to_dict()
    del data["run_id"]
    # Act
    with pytest.raises(HarnessError) as excinfo:
        RunRecord.from_dict(data)
    # Assert
    assert excinfo.value.reason == "invalid_record"


def test_run_record_without_optional_fields_is_byte_identical_to_phase4(tmp_path: Path) -> None:
    """TEST 11 (AC-3): default RunRecord JSON is byte-identical to Phase 4 and RECORD_FIELD_ORDER is frozen."""
    # Arrange
    record = _make_record()
    expected_dict = {
        "schema": "taketurn-demo/run-record/1",
        "script": "clip_02_ttic_setup",
        "clip": "02",
        "platform": "windows",
        "run_id": "run_0123456789abcdef",
        "package_path": "/tmp/pkg",
        "status": "passed",
        "exit_code": 0,
        "failure": None,
        "recording": {"requested": "video", "used": "frames", "frame_count": 12},
        "seed": 7,
        "started_utc": "2026-12-17T00:00:00Z",
        "finished_utc": "2026-12-17T00:00:10Z",
        "taketurn_version": "0.1.0",
    }
    expected_text = json.dumps(expected_dict, indent=2) + "\n"

    # Act
    path = write_run_record(record, tmp_path)
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)

    # Assert
    assert text == expected_text
    assert set(data) == _EXPECTED_ARCHITECTURE_FIELDS
    assert "build" not in data
    assert "environment" not in data
    assert "stages" not in data
    assert "verdict" not in data
    assert data["seed"] == 7
    assert RECORD_FIELD_ORDER == (
        "schema",
        "script",
        "clip",
        "platform",
        "run_id",
        "package_path",
        "status",
        "exit_code",
        "failure",
        "recording",
        "seed",
        "started_utc",
        "finished_utc",
        "taketurn_version",
    )


def test_run_record_with_optional_fields_round_trips_through_write_and_read(tmp_path: Path) -> None:
    """TEST 12 (AC-4): build, environment, stages, verdict and seed round-trip unchanged."""
    # Arrange
    from harness.runrecord import StageResult

    stages = (
        StageResult(
            stage="shipped",
            run_id="run_aaaaaaaaaaaa",
            package_path="/tmp/a",
            verdict="green",
            detail="",
        ),
        StageResult(
            stage="patch-1",
            run_id="run_bbbbbbbbbbbb",
            package_path="/tmp/b",
            verdict="red",
            detail="Expectation failed at step 4",
        ),
    )
    record = _make_record(
        build={"build_id": "patch-1", "patch_sha256": "ab" * 32},
        environment="windows-host",
        stages=stages,
        verdict="green-then-red",
        seed=42,
    )

    # Act
    path = write_run_record(record, tmp_path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    loaded = RunRecord.from_dict(raw)

    # Assert
    assert loaded == record
    assert loaded.build == {"build_id": "patch-1", "patch_sha256": "ab" * 32}
    assert loaded.environment == "windows-host"
    assert loaded.stages == stages
    assert loaded.verdict == "green-then-red"
    assert loaded.seed == 42
    keys = list(raw.keys())
    tv_idx = keys.index("taketurn_version")
    assert keys[tv_idx + 1 :] == ["build", "environment", "stages", "verdict"]


def test_stage_result_validates_verdict_and_round_trips() -> None:
    """TEST 13 (D-11): StageResult validates verdict/required keys and round-trips through to_dict/from_dict."""
    # Arrange
    from harness.runrecord import StageResult

    stage = StageResult(
        stage="shipped",
        run_id=None,
        package_path=None,
        verdict="refused",
        detail="TT-142",
    )

    # Act
    data = stage.to_dict()
    again = StageResult.from_dict(data)

    # Assert
    assert list(data.keys()) == ["stage", "run_id", "package_path", "verdict", "detail"]
    assert again == stage

    with pytest.raises(HarnessError) as bad_verdict:
        StageResult(stage="shipped", run_id=None, package_path=None, verdict="bogus")
    assert bad_verdict.value.reason == "invalid_record"

    with pytest.raises(HarnessError) as missing_key:
        StageResult.from_dict({"stage": "shipped"})
    assert missing_key.value.reason == "invalid_record"


def test_run_record_rejects_non_integer_seed_and_accepts_none() -> None:
    """TEST 14 (D-12): RunRecord rejects bool/str seed and accepts None."""
    # Act / Assert
    with pytest.raises(HarnessError) as bool_seed:
        _make_record(seed=True)
    assert bool_seed.value.reason == "invalid_record"

    with pytest.raises(HarnessError) as str_seed:
        _make_record(seed="42")
    assert str_seed.value.reason == "invalid_record"

    assert _make_record(seed=None).to_dict()["seed"] is None


def test_run_record_rejects_malformed_optional_fields() -> None:
    """TEST 15 (D-10): malformed build, environment, stages, or verdict raises HarnessError(invalid_record)."""
    # Act / Assert
    with pytest.raises(HarnessError) as bad_build_keys:
        _make_record(build={"build_id": "shipped"})
    assert bad_build_keys.value.reason == "invalid_record"

    with pytest.raises(HarnessError) as empty_build_id:
        _make_record(build={"build_id": "", "patch_sha256": None})
    assert empty_build_id.value.reason == "invalid_record"

    with pytest.raises(HarnessError) as empty_env:
        _make_record(environment="")
    assert empty_env.value.reason == "invalid_record"

    with pytest.raises(HarnessError) as bad_stages:
        _make_record(stages=("not-a-stage",))
    assert bad_stages.value.reason == "invalid_record"

    with pytest.raises(HarnessError) as empty_verdict:
        _make_record(verdict="")
    assert empty_verdict.value.reason == "invalid_record"


def test_from_dict_ignores_absent_optional_keys_and_rejects_malformed() -> None:
    """TEST 16 (D-10): from_dict defaults absent optional keys to None and rejects malformed ones."""
    # Arrange
    base = _make_record().to_dict()

    # Act
    record = RunRecord.from_dict(base)

    # Assert
    assert record.build is None
    assert record.environment is None
    assert record.stages is None
    assert record.verdict is None

    with pytest.raises(HarnessError) as bad_stages:
        RunRecord.from_dict({**base, "stages": "nope"})
    assert bad_stages.value.reason == "invalid_record"

    with pytest.raises(HarnessError) as bad_build:
        RunRecord.from_dict({**base, "build": []})
    assert bad_build.value.reason == "invalid_record"
