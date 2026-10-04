"""TDD RED-phase unit tests for RunPackageWriter (Phase 7 Sprint 2 Task 2, UT-7.2.1-7.2.9)."""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from taketurn.artifacts import StorageManager
from taketurn.errors import EvidenceWriteError, RunPackageCorruptError, StorageContainmentError
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import (
    BindingSnapshot,
    InstrumentRecord,
    PackageBuilder,
    RunPackage,
    SubjectFingerprint,
    TimelineEvent,
    from_documents,
)
from taketurn.sequence.results import SequenceResult, StepResult

_RUN_ID = "run_abcdef123456"
_INTERACTION_ID = "int_abcdef123456"
_SESSION_ID = "ses_testphase7s2"
_STARTED = "2026-10-02T12:00:00+00:00"
_ENDED = "2026-10-02T12:00:05+00:00"


def _ops(secret: bool = False) -> tuple[Operation, ...]:
    args0: dict[str, Any] = {"x": 10, "y": 20}
    if secret:
        args0 = {
            "token": "secret_token_12345",
            "password": "super_secret_pw",
            "label": "normal_val",
        }
    return (
        Operation(operation_id="op_0001", position=1, family="window", verb="click", args=args0),
        Operation(operation_id="op_0002", position=2, family="observe", verb="screenshot", args={}),
        Operation(
            operation_id="op_0003",
            position=3,
            family="instrument",
            verb="call",
            args={"provider": "mcp:fs", "tool": "read_file"},
        ),
    )


def _interaction(ops: tuple[Operation, ...] | None = None) -> Interaction:
    return Interaction(
        interaction_id=_INTERACTION_ID,
        session_id=_SESSION_ID,  # type: ignore[arg-type]
        operations=ops if ops is not None else _ops(),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )


def _steps(failed: bool = False) -> tuple[StepResult, ...]:
    s1 = StepResult(
        operation_id="op_0002",
        index=1,
        family="observe",
        verb="screenshot",
        status="ok",
        started_ms=45,
        ended_ms=110,
    )
    if not failed:
        return (
            StepResult(
                operation_id="op_0001",
                index=0,
                family="window",
                verb="click",
                status="ok",
                started_ms=10,
                ended_ms=40,
            ),
            s1,
            StepResult(
                operation_id="op_0003",
                index=2,
                family="instrument",
                verb="call",
                status="ok",
                started_ms=120,
                ended_ms=200,
            ),
        )
    return (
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
            family="observe",
            verb="screenshot",
            status="failed",
            started_ms=45,
            ended_ms=110,
            error_code="TT-122",
        ),
    )


def _result(status: str = "completed", run_id: str = _RUN_ID) -> SequenceResult:
    failed = status == "failed"
    steps = _steps(failed=failed)
    return SequenceResult(
        interaction_id=_INTERACTION_ID,
        run_id=run_id,
        session_id=_SESSION_ID,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        steps=steps,
        failing_operation_id="op_0002" if failed else None,
        failing_index=1 if failed else None,
    )


def _package(status: str = "completed", secret: bool = False) -> RunPackage:
    return PackageBuilder.build(
        _interaction(_ops(secret=secret)),
        _result(status=status),
        _STARTED,
        ended_utc=_ENDED,
    )


def _binding_package() -> RunPackage:
    binding = BindingSnapshot(
        label="mcp:fs",
        provider_type="mcp",
        provider_name="fs",
        tools=(SubjectFingerprint(kind="tool", name="read_file", fingerprint="sha256:abcd1234"),),
        resources=(
            SubjectFingerprint(
                kind="resource", name="file:///etc/hosts", fingerprint="sha256:1234abcd"
            ),
        ),
    )
    return PackageBuilder.build(
        _interaction(), _result(), _STARTED, ended_utc=_ENDED, bindings=(binding,)
    )


def _secret_package() -> RunPackage:
    instr = (
        InstrumentRecord(
            operation_id="op_0003",
            binding_label="mcp:fs",
            verb="call",
            subject="read_file",
            request={"bearer": "tok_xyz"},
            response={"authorization": "Basic abc"},
        ),
    )
    return PackageBuilder.build(
        _interaction(_ops(secret=True)),
        _result(),
        _STARTED,
        ended_utc=_ENDED,
        instrumentation=instr,
    )


def _storage(tmp_path: Path) -> StorageManager:
    return StorageManager(tmp_path)


class SpyStorageManager(StorageManager):
    """Record write_json paths then delegate to the real implementation."""

    def __init__(self, root: Path) -> None:
        self.paths: list[str] = []
        super().__init__(root)
        self.paths.clear()

    def write_json(self, relative_path: object, payload: Mapping[str, object]) -> Path:
        if not hasattr(self, "paths"):
            self.paths = []
        self.paths.append(str(relative_path))
        return super().write_json(relative_path, payload)  # type: ignore[arg-type]


class FaultStorageManager(StorageManager):
    """Raise OSError when writing timeline.json to simulate an interrupted write."""

    def write_json(self, relative_path: object, payload: Mapping[str, object]) -> Path:
        if str(relative_path).endswith("timeline.json"):
            raise OSError("Disk full")
        return super().write_json(relative_path, payload)  # type: ignore[arg-type]


def test_ut_7_2_1_manifest_schema_version(tmp_path: Path) -> None:
    # Arrange
    writer = RunPackageWriter(_storage(tmp_path))
    pkg = _package()
    # Act
    run_dir = writer.write(pkg, EvidencePolicy(retention="always"))
    # Assert
    assert run_dir == "runs/" + pkg.run_id
    manifest = _storage(tmp_path).read_json(f"runs/{pkg.run_id}/manifest.json")
    assert manifest["package_schema_version"] == 1
    assert manifest["format"] == "taketurn.run-package"


def test_ut_7_2_2_manifest_record_fields(tmp_path: Path) -> None:
    # Arrange
    writer = RunPackageWriter(_storage(tmp_path))
    pkg = _package()
    # Act
    writer.write(pkg, EvidencePolicy(retention="always"))
    # Assert
    manifest = _storage(tmp_path).read_json(f"runs/{pkg.run_id}/manifest.json")
    assert manifest["interaction_id"] == pkg.interaction_id
    assert manifest["run_id"] == pkg.run_id
    assert manifest["started_utc"] == _STARTED
    assert manifest["ended_utc"] == _ENDED
    assert manifest["status"] == "completed"
    steps = _storage(tmp_path).read_json(f"runs/{pkg.run_id}/steps.json")
    items = steps["items"]
    assert isinstance(items, list) and len(items) == 3


def test_ut_7_2_3_operations_fidelity(tmp_path: Path) -> None:
    # Arrange
    writer = RunPackageWriter(_storage(tmp_path))
    pkg = _package()
    # Act
    writer.write(pkg, EvidencePolicy(retention="always"))
    # Assert
    ops = _storage(tmp_path).read_json(f"runs/{pkg.run_id}/operations.json")
    items = ops["items"]
    assert isinstance(items, list) and len(items) == 3
    assert items[0]["position"] == 1 and items[0]["family"] == "window"
    assert items[0]["verb"] == "click" and items[0]["args"] == {"x": 10, "y": 20}
    assert items[1]["position"] == 2 and items[1]["family"] == "observe"
    assert items[1]["verb"] == "screenshot"
    assert items[2]["position"] == 3 and items[2]["family"] == "instrument"
    assert items[2]["verb"] == "call"


def test_ut_7_2_4_step_results_fidelity(tmp_path: Path) -> None:
    # Arrange
    writer = RunPackageWriter(_storage(tmp_path))
    pkg = _package(status="failed")
    # Act
    writer.write(pkg, EvidencePolicy(retention="always"))
    # Assert
    steps = _storage(tmp_path).read_json(f"runs/{pkg.run_id}/steps.json")
    items = steps["items"]
    assert isinstance(items, list) and len(items) == 2
    assert items[0]["status"] == "ok" and items[0]["error_code"] is None
    assert items[1]["status"] == "failed" and items[1]["error_code"] == "TT-122"


def test_ut_7_2_5_fingerprints_persisted(tmp_path: Path) -> None:
    # Arrange
    writer = RunPackageWriter(_storage(tmp_path))
    pkg = _binding_package()
    # Act
    writer.write(pkg, EvidencePolicy(retention="always"))
    # Assert
    manifest = _storage(tmp_path).read_json(f"runs/{pkg.run_id}/manifest.json")
    bindings = manifest["bindings"]
    assert isinstance(bindings, list)
    entry = next(b for b in bindings if b["label"] == "mcp:fs")
    assert {"kind": "tool", "name": "read_file", "fingerprint": "sha256:abcd1234"} in entry["tools"]
    assert {
        "kind": "resource",
        "name": "file:///etc/hosts",
        "fingerprint": "sha256:1234abcd",
    } in entry["resources"]


def test_ut_7_2_6_manifest_last_ordering(tmp_path: Path) -> None:
    # Arrange
    spy = SpyStorageManager(tmp_path)
    writer = RunPackageWriter(spy)
    pkg = _package()
    # Act
    writer.write(pkg, EvidencePolicy(retention="always"))
    # Assert
    assert len(spy.paths) == 6
    assert [Path(p).name for p in spy.paths] == [
        "operations.json",
        "steps.json",
        "timeline.json",
        "instrumentation.json",
        "diagnostics.json",
        "manifest.json",
    ]
    assert Path(spy.paths[-1]).name == "manifest.json"


def test_ut_7_2_7_interrupted_write_no_manifest_tt144(tmp_path: Path) -> None:
    # Arrange
    storage = FaultStorageManager(tmp_path)
    writer = RunPackageWriter(storage)
    pkg = _package()
    # Act
    with pytest.raises(EvidenceWriteError) as exc_info:
        writer.write(pkg, EvidencePolicy(retention="always"))
    # Assert
    assert exc_info.value.code == "TT-126"
    run_dir = tmp_path / "runs" / pkg.run_id
    assert not (run_dir / "manifest.json").exists()
    docs = {
        name: storage.read_json(f"runs/{pkg.run_id}/{name}.json")
        for name in ("operations", "steps", "instrumentation", "diagnostics")
        if (run_dir / f"{name}.json").exists()
    }
    docs["timeline"] = {"items": []}
    with pytest.raises(RunPackageCorruptError) as corrupt_info:
        from_documents(pkg.run_id, docs)
    assert corrupt_info.value.part == "manifest"
    assert corrupt_info.value.code == "TT-144"


def test_ut_7_2_8_secret_redaction_operation_args(tmp_path: Path) -> None:
    # Arrange
    writer = RunPackageWriter(_storage(tmp_path))
    pkg = _package(secret=True)
    # Act
    writer.write(pkg, EvidencePolicy(retention="always"))
    # Assert
    ops = _storage(tmp_path).read_json(f"runs/{pkg.run_id}/operations.json")
    items = ops["items"]
    assert isinstance(items, list)
    assert items[0]["args"]["token"] == "[REDACTED]"
    assert items[0]["args"]["password"] == "[REDACTED]"
    assert items[0]["args"]["label"] == "normal_val"
    raw = (tmp_path / "runs" / pkg.run_id / "operations.json").read_text(encoding="utf-8")
    assert "secret_token_12345" not in raw
    assert "super_secret_pw" not in raw


def test_ut_7_2_9_no_secrets_in_any_persisted_document(tmp_path: Path) -> None:
    # Arrange
    writer = RunPackageWriter(_storage(tmp_path))
    pkg = _secret_package()
    # Act
    writer.write(pkg, EvidencePolicy(retention="always"))
    # Assert
    for name in ("manifest", "operations", "steps", "timeline", "instrumentation", "diagnostics"):
        raw = (tmp_path / "runs" / pkg.run_id / f"{name}.json").read_text(encoding="utf-8")
        assert "tok_xyz" not in raw
        assert "Basic abc" not in raw


def test_retention_and_error_wrapping(tmp_path: Path) -> None:
    # Arrange
    storage = _storage(tmp_path)
    writer = RunPackageWriter(storage)
    completed = _package(status="completed")
    failed = _package(status="failed")
    # Act + Assert: off suppresses
    assert writer.write(completed, EvidencePolicy(retention="off")) is None
    assert storage.list_json(f"runs/{completed.run_id}") == []
    # Act + Assert: on_failure suppresses completed
    assert writer.write(completed, EvidencePolicy(retention="on_failure")) is None
    assert storage.list_json(f"runs/{completed.run_id}") == []
    # Act + Assert: on_failure writes failed
    run_dir = writer.write(failed, EvidencePolicy(retention="on_failure"))
    assert run_dir == "runs/" + failed.run_id
    assert len(storage.list_json(f"runs/{failed.run_id}")) == 6

    # Act + Assert: containment error wrapped as TT-126
    class _ContainmentStorage(StorageManager):
        def write_json(self, relative_path: object, payload: Mapping[str, object]) -> Path:
            raise StorageContainmentError(relative_path, tmp_path)  # type: ignore[arg-type]

    bad_writer = RunPackageWriter(_ContainmentStorage(tmp_path))
    with pytest.raises(EvidenceWriteError) as exc_info:
        bad_writer.write(failed, EvidencePolicy(retention="always"))
    assert exc_info.value.code == "TT-126"


def test_no_json_import_in_evidence_module() -> None:
    # Arrange
    source = Path(__file__).resolve().parents[2] / "src" / "taketurn" / "sequence" / "evidence.py"
    # Act
    tree = ast.parse(source.read_text(encoding="utf-8"))
    # Assert
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.append(node.module.split(".")[0])
    assert "json" not in imported


def test_timeline_event_and_package_helpers_used() -> None:
    # Arrange
    event = TimelineEvent(t_ms=0, index=0, operation_id="op_0001", event="start")
    # Act
    pkg = PackageBuilder.build(
        _interaction(),
        _result(),
        _STARTED,
        ended_utc=_ENDED,
        timeline=(event,),
    )
    # Assert
    assert pkg.timeline[0].event == "start"


def test_record_persist_replay_identity_without_package_mutation(tmp_path: Path) -> None:
    # Arrange
    import dataclasses as _dc
    import hashlib as _hashlib

    from taketurn.sequence.catalog import RunCatalog
    from taketurn.sequence.model import EvidencePolicy
    from taketurn.sequence.replay import compare_runs

    storage = _storage(tmp_path)
    writer = RunPackageWriter(storage)
    pkg = _package()
    run_dir = writer.write(pkg, EvidencePolicy(retention="always"))
    assert run_dir == "runs/" + pkg.run_id
    resolved = tmp_path / "runs" / pkg.run_id
    part_names = (
        "manifest.json",
        "operations.json",
        "steps.json",
        "timeline.json",
        "instrumentation.json",
        "diagnostics.json",
    )
    pre_hashes = {
        name: _hashlib.sha256((resolved / name).read_bytes()).hexdigest() for name in part_names
    }
    # Act
    catalog = RunCatalog(storage)
    loaded_pkg = catalog.load(pkg.run_id)
    replay_result = _dc.replace(_result(), source_run_id=pkg.run_id)
    comparison = compare_runs(loaded_pkg, replay_result)
    post_hashes = {
        name: _hashlib.sha256((resolved / name).read_bytes()).hexdigest() for name in part_names
    }
    # Assert
    assert comparison.equivalent is True
    assert comparison.differences == ()
    assert post_hashes == pre_hashes


def test_failed_writer_write_leaves_no_manifest(tmp_path: Path) -> None:
    # Arrange
    from taketurn.sequence.model import EvidencePolicy

    storage = FaultStorageManager(tmp_path)
    writer = RunPackageWriter(storage)
    pkg = _package()
    # Act / Assert
    with pytest.raises(EvidenceWriteError) as exc_info:
        writer.write(pkg, EvidencePolicy(retention="always"))
    assert exc_info.value.code == "TT-126"
    assert not (tmp_path / "runs" / pkg.run_id / "manifest.json").exists()
