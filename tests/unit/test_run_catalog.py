"""TDD RED-phase unit tests for RunCatalog/RunSummary (Phase 7 Sprint 2 Task 5).

Covers UT-7.2.17 through UT-7.2.21, redaction tolerance, no-json AST
scope guard, no-mutable-global-state isolation, and the missing-video
downgrade edge case. RunCatalog/RunSummary do not exist yet, so this
suite must fail (ImportError) in the red phase.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.errors import RunNotFoundError, RunPackageCorruptError, SequenceVersionError
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.catalog import RunCatalog, RunSummary
from taketurn.sequence.package import PackageBuilder, RunPackage
from taketurn.sequence.results import SequenceResult, StepResult, VideoOutcome

_INTERACTION_ID = "int_abcdef123456"
_SESSION_ID = "ses_testphase7s2"
_ALWAYS = EvidencePolicy(retention="always")


def _ops(secret: bool = False) -> tuple[Operation, ...]:
    # Arrange helper: three typed operations; secret variant bears redactable args.
    args0: dict[str, object] = {"x": 10, "y": 20}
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
    # Arrange helper: interaction carrying the given (or default) operations.
    return Interaction(
        interaction_id=_INTERACTION_ID,
        session_id=_SESSION_ID,  # type: ignore[arg-type]
        operations=ops if ops is not None else _ops(),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )


def _steps() -> tuple[StepResult, ...]:
    # Arrange helper: three ok step results matching _ops().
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
            status="ok",
            started_ms=45,
            ended_ms=110,
        ),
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


def _result(run_id: str) -> SequenceResult:
    # Arrange helper: completed result bound to the given run id.
    return SequenceResult(
        interaction_id=_INTERACTION_ID,
        run_id=run_id,
        session_id=_SESSION_ID,  # type: ignore[arg-type]
        status="completed",  # type: ignore[arg-type]
        steps=_steps(),
    )


def _storage(tmp_path: Path) -> StorageManager:
    # Arrange helper: real containment-checked storage rooted at tmp_path.
    return StorageManager(tmp_path)


def _writer(storage: StorageManager) -> RunPackageWriter:
    # Arrange helper: manifest-last package writer bound to storage.
    return RunPackageWriter(storage)


def _make_package(
    run_id: str,
    started_utc: str,
    status: str = "completed",
    secret: bool = False,
    steps_count: int = 3,
) -> RunPackage:
    # Arrange helper: valid RunPackage with the given run id and start time.
    assert steps_count == 3, "red-phase helper supports exactly 3 steps"
    pkg = PackageBuilder.build(
        _interaction(_ops(secret=secret)),
        _result(run_id),
        started_utc,
        ended_utc="2026-10-02T12:00:05+00:00",
    )
    assert pkg.status == status
    return pkg


def test_ut_7_2_17_list_ordering(tmp_path: Path) -> None:
    # Arrange
    storage = _storage(tmp_path)
    writer = _writer(storage)
    writer.write(_make_package("run_000000000001", "2026-10-02T12:00:00+00:00"), _ALWAYS)
    writer.write(_make_package("run_000000000002", "2026-10-02T10:00:00+00:00"), _ALWAYS)
    writer.write(_make_package("run_000000000003", "2026-10-02T14:00:00+00:00"), _ALWAYS)
    catalog = RunCatalog(storage)
    # Act
    summaries = catalog.list()
    # Assert
    assert len(summaries) == 3
    assert [s.run_id for s in summaries] == [
        "run_000000000002",
        "run_000000000001",
        "run_000000000003",
    ]
    for summary in summaries:
        assert isinstance(summary, RunSummary)
        assert summary.package_schema_version == 1
        assert summary.status == "completed"
        assert summary.step_count == 3
        assert summary.interaction_id == _INTERACTION_ID


def test_ut_7_2_18_list_skips_manifestless(tmp_path: Path) -> None:
    # Arrange
    storage = _storage(tmp_path)
    _writer(storage).write(_make_package("run_abcdef000001", "2026-10-02T12:00:00+00:00"), _ALWAYS)
    (tmp_path / "runs" / "run_nomanifest01").mkdir(parents=True)
    storage.write_json("runs/run_nomanifest01/operations.json", {"items": []})
    (tmp_path / "runs" / "run_badjson0002").mkdir(parents=True)
    (tmp_path / "runs" / "run_badjson0002" / "manifest.json").write_text(
        "{invalid", encoding="utf-8"
    )
    (tmp_path / "runs" / "random_dir").mkdir(parents=True)
    (tmp_path / "runs" / "random_dir" / "notes.txt").write_text("hello", encoding="utf-8")
    catalog = RunCatalog(storage)
    records: list[str] = []
    from loguru import logger as _loguru

    handler_id = _loguru.add(records.append, level="WARNING")
    try:
        # Act
        summaries = catalog.list()
    finally:
        _loguru.remove(handler_id)
    # Assert
    assert len(summaries) == 1
    assert summaries[0].run_id == "run_abcdef000001"
    assert len(records) == 3
    assert any("run_nomanifest01" in r for r in records)
    assert any("run_badjson0002" in r for r in records)
    assert any("random_dir" in r for r in records)


def test_ut_7_2_19_load_unknown_id_raises_tt145(tmp_path: Path) -> None:
    # Arrange
    catalog = RunCatalog(_storage(tmp_path))
    # Act & Assert
    with pytest.raises(RunNotFoundError) as exc_info:
        catalog.load("run_999999999999")
    assert exc_info.value.code == "TT-145"
    assert exc_info.value.run_id == "run_999999999999"


def test_ut_7_2_20_load_corrupt_or_provisional_raises_tt144(tmp_path: Path) -> None:
    # Arrange
    storage = _storage(tmp_path)
    writer = _writer(storage)
    base = _make_package("run_000000000099", "2026-10-02T12:00:00+00:00")
    # Subcase 4A: existing directory without manifest.
    (tmp_path / "runs" / "run_111111111111").mkdir(parents=True)
    storage.write_json("runs/run_111111111111/operations.json", {"items": []})
    # Subcase 4B: Phase 6 provisional format.
    writer.write(base, _ALWAYS)
    manifest_b = dict(storage.read_json("runs/run_000000000099/manifest.json"))
    manifest_b["format"] = "phase6-provisional"
    manifest_b["layout"] = "phase6-provisional"
    manifest_b["run_id"] = "run_222222222222"
    for name in ("operations", "steps", "timeline", "instrumentation", "diagnostics"):
        doc = storage.read_json(f"runs/run_000000000099/{name}.json")
        storage.write_json(f"runs/run_222222222222/{name}.json", doc)
    storage.write_json("runs/run_222222222222/manifest.json", manifest_b)
    # Subcase 4C: truncated steps.json.
    writer.write(_make_package("run_333333333333", "2026-10-02T12:00:00+00:00"), _ALWAYS)
    (tmp_path / "runs" / "run_333333333333" / "steps.json").write_text(
        '{"items": [', encoding="utf-8"
    )
    # Subcase 4D: missing diagnostics.json.
    writer.write(_make_package("run_444444444444", "2026-10-02T12:00:00+00:00"), _ALWAYS)
    (tmp_path / "runs" / "run_444444444444" / "diagnostics.json").unlink()
    # Subcase 4E: unsupported schema version 2.
    writer.write(_make_package("run_555555555555", "2026-10-02T12:00:00+00:00"), _ALWAYS)
    manifest_e = dict(storage.read_json("runs/run_555555555555/manifest.json"))
    manifest_e["package_schema_version"] = 2
    storage.write_json("runs/run_555555555555/manifest.json", manifest_e)
    catalog = RunCatalog(storage)
    # Act & Assert
    with pytest.raises(RunPackageCorruptError) as exc_a:
        catalog.load("run_111111111111")
    assert exc_a.value.code == "TT-144"
    assert exc_a.value.part == "manifest"
    assert exc_a.value.reason == "manifest_missing"
    with pytest.raises(RunPackageCorruptError) as exc_b:
        catalog.load("run_222222222222")
    assert exc_b.value.code == "TT-144"
    assert exc_b.value.part == "manifest"
    with pytest.raises(RunPackageCorruptError) as exc_c:
        catalog.load("run_333333333333")
    assert exc_c.value.code == "TT-144"
    assert exc_c.value.part == "steps"
    with pytest.raises(RunPackageCorruptError) as exc_d:
        catalog.load("run_444444444444")
    assert exc_d.value.code == "TT-144"
    assert exc_d.value.part == "diagnostics"
    with pytest.raises(SequenceVersionError) as exc_e:
        catalog.load("run_555555555555")
    assert exc_e.value.code == "TT-140"
    assert exc_e.value.found == 2


def test_ut_7_2_21_path_traversal_rejected(tmp_path: Path) -> None:
    # Arrange
    catalog = RunCatalog(_storage(tmp_path))
    candidates = [
        "../run_123456789012",
        "../../etc/passwd",
        "run_123456789012/..",
        "/runs/run_123456789012",
        "run_1234;rm -rf",
        "run_../../etc",
        "run_%2e%2e",
    ]
    # Act & Assert
    for candidate in candidates:
        with pytest.raises(RunNotFoundError) as exc_info:
            catalog.load(candidate)
        assert exc_info.value.code == "TT-145"


def test_load_redacted_package_roundtrip(tmp_path: Path) -> None:
    # Arrange
    storage = _storage(tmp_path)
    pkg = _make_package("run_abcdef123456", "2026-10-02T12:00:00+00:00", secret=True)
    _writer(storage).write(pkg, _ALWAYS)
    stored_ops = storage.read_json(f"runs/{pkg.run_id}/operations.json")
    items = stored_ops["items"]
    assert isinstance(items, list)
    assert items[0]["args"]["token"] == "[REDACTED]"
    catalog = RunCatalog(storage)
    # Act
    loaded_pkg = catalog.load(pkg.run_id)
    # Assert
    assert loaded_pkg.run_id == pkg.run_id
    assert loaded_pkg.operations[0].args["token"] == "[REDACTED]"
    assert loaded_pkg.operations[0].args["password"] == "[REDACTED]"
    assert loaded_pkg.status == "completed"
    assert len(loaded_pkg.operations) == len(pkg.operations)
    assert len(loaded_pkg.steps) == len(pkg.steps)


def test_catalog_no_json_import() -> None:
    # Arrange
    source = Path(__file__).resolve().parents[2] / "src" / "taketurn" / "sequence" / "package.py"
    # Act
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.append(node.module.split(".")[0])
    # Assert
    assert "json" not in imported


def test_catalog_no_mutable_global_state(tmp_path: Path) -> None:
    # Arrange
    storage1 = StorageManager(tmp_path / "s1")
    storage2 = StorageManager(tmp_path / "s2")
    _writer(storage1).write(_make_package("run_111111111111", "2026-10-02T12:00:00+00:00"), _ALWAYS)
    _writer(storage2).write(_make_package("run_222222222222", "2026-10-02T12:00:00+00:00"), _ALWAYS)
    cat1 = RunCatalog(storage1)
    cat2 = RunCatalog(storage2)
    # Act
    list1 = cat1.list()
    list2 = cat2.list()
    # Assert
    assert [s.run_id for s in list1] == ["run_111111111111"]
    assert [s.run_id for s in list2] == ["run_222222222222"]
    with pytest.raises(RunNotFoundError) as exc_info:
        cat1.load("run_222222222222")
    assert exc_info.value.code == "TT-145"


def test_load_missing_video_downgrades_gracefully(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.chdir(tmp_path)
    storage = _storage(tmp_path)
    (tmp_path / "video.mp4").write_bytes(b"\x00\x01")
    pkg = _make_package("run_abcdef789012", "2026-10-02T12:00:00+00:00")
    pkg = RunPackage(
        format=pkg.format,
        package_schema_version=pkg.package_schema_version,
        run_id=pkg.run_id,
        interaction_id=pkg.interaction_id,
        session_id=pkg.session_id,
        source_run_id=pkg.source_run_id,
        started_utc=pkg.started_utc,
        ended_utc=pkg.ended_utc,
        status=pkg.status,
        failing_operation_id=pkg.failing_operation_id,
        failing_index=pkg.failing_index,
        primary_code=pkg.primary_code,
        primary_class=pkg.primary_class,
        primary_message=pkg.primary_message,
        operations=pkg.operations,
        steps=pkg.steps,
        timeline=pkg.timeline,
        instrumentation=pkg.instrumentation,
        bindings=pkg.bindings,
        window_target=pkg.window_target,
        limits=pkg.limits,
        evidence=pkg.evidence,
        recording=pkg.recording,
        video=VideoOutcome(status="recorded", backend="fake", reason="", path="video.mp4"),
        frames_captured=pkg.frames_captured,
        cleanup_issues=pkg.cleanup_issues,
        replay_config=pkg.replay_config,
    )
    _writer(storage).write(pkg, _ALWAYS)
    (tmp_path / "video.mp4").unlink()
    assert not (tmp_path / "runs" / pkg.run_id / "video.mp4").exists()
    catalog = RunCatalog(storage)
    # Act
    loaded_pkg = catalog.load(pkg.run_id)
    # Assert
    assert loaded_pkg.video.status == "unavailable"
    assert loaded_pkg.video.reason == "file missing at load"
    assert loaded_pkg.video.path is None


def test_list_skips_unexpected_status(tmp_path: Path) -> None:
    # Arrange
    storage = _storage(tmp_path)
    _writer(storage).write(_make_package("run_abcdef000010", "2026-10-02T12:00:00+00:00"), _ALWAYS)
    _writer(storage).write(_make_package("run_abcdef000011", "2026-10-02T13:00:00+00:00"), _ALWAYS)
    manifest = dict(storage.read_json("runs/run_abcdef000011/manifest.json"))
    manifest["status"] = "pending"
    storage.write_json("runs/run_abcdef000011/manifest.json", manifest)
    catalog = RunCatalog(storage)
    # Act
    summaries = catalog.list()
    # Assert
    assert [s.run_id for s in summaries] == ["run_abcdef000010"]
    with pytest.raises(RunPackageCorruptError) as exc_info:
        catalog.load("run_abcdef000011")
    assert exc_info.value.code == "TT-144"
    assert exc_info.value.part == "manifest"
