"""Red-phase unit tests for the RunPackage v1 model + in-memory codec (Phase 7 Sprint 1 Task 5)."""

from __future__ import annotations

import ast
import copy
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from taketurn.errors import RunPackageCorruptError, SequenceVersionError

if TYPE_CHECKING:
    from taketurn.artifacts import StorageManager
    from taketurn.sequence.catalog import RunCatalog
    from taketurn.sequence.package import RunPackage

RUN_ID = "run_0123456789ab"
PARTS = ("manifest", "operations", "steps", "timeline", "instrumentation", "diagnostics")
WRAPPED_PARTS = ("operations", "steps", "timeline", "instrumentation")


def _sample_pkg() -> object:
    # Arrange helper: comprehensive completed package per blueprint fixture.
    from taketurn.models import SessionId
    from taketurn.sequence.model import (
        EvidencePolicy,
        Interaction,
        Operation,
        RecordingPolicy,
        SequenceLimits,
    )
    from taketurn.sequence.package import (
        BindingSnapshot,
        SubjectFingerprint,
        TimelineEvent,
        WindowTargetSnapshot,
    )
    from taketurn.sequence.results import SequenceResult, StepResult, VideoOutcome
    from taketurn.timing import OperationTiming

    op1 = Operation(
        operation_id="op_0001",
        position=1,
        family="window",
        verb="click",
        args={"x": 10, "y": 20},
        timing=OperationTiming(),
        label="click-main",
    )
    op2 = Operation(
        operation_id="op_0002",
        position=2,
        family="instrument",
        verb="call",
        args={"tool": "echo"},
        timing=OperationTiming(),
    )
    interaction = Interaction(
        interaction_id="int_0123456789ab",
        session_id=SessionId("ses_test123"),
        operations=(op1, op2),
        limits=SequenceLimits(max_steps=100),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(frames=True),
    )
    result = SequenceResult(
        interaction_id="int_0123456789ab",
        run_id=RUN_ID,
        session_id=SessionId("ses_test123"),
        status="completed",
        steps=(
            StepResult(operation_id="op_0001", index=0, family="window", verb="click", status="ok"),
            StepResult(
                operation_id="op_0002", index=1, family="instrument", verb="call", status="ok"
            ),
        ),
        video=VideoOutcome(status="not_requested"),
    )
    return PackageBuilder.build(
        interaction,
        result,
        "2026-10-02T12:00:00+00:00",
        bindings=(
            BindingSnapshot(
                label="mcp:test_provider",
                provider_type="mcp",
                provider_name="test_provider",
                tools=(SubjectFingerprint(kind="tool", name="echo", fingerprint="sha256:abc"),),
                resources=(
                    SubjectFingerprint(kind="resource", name="res", fingerprint="sha256:def"),
                ),
            ),
        ),
        window_target=WindowTargetSnapshot(
            target_key="win_main", title="Test Window", client_width=800, client_height=600
        ),
        timeline=(
            TimelineEvent(t_ms=0, index=0, operation_id="op_0001", event="start"),
            TimelineEvent(t_ms=5, index=1, operation_id="op_0002", event="end"),
        ),
        instrumentation=(),
        ended_utc="2026-10-02T12:00:01+00:00",
    )


def _failing_pkg() -> object:
    # Arrange helper: failed run with diagnostics per blueprint fixture.
    from taketurn.models import SessionId
    from taketurn.sequence.model import Interaction, Operation
    from taketurn.sequence.package import PackageBuilder
    from taketurn.sequence.results import CleanupIssue, SequenceResult, StepResult, VideoOutcome
    from taketurn.timing import OperationTiming

    op = Operation(
        operation_id="op_0001",
        position=1,
        family="window",
        verb="click",
        args={"x": 1},
        timing=OperationTiming(),
    )
    interaction = Interaction(
        interaction_id="int_0123456789ab",
        session_id=SessionId("ses_test123"),
        operations=(op,),
    )
    result = SequenceResult(
        interaction_id="int_0123456789ab",
        run_id=RUN_ID,
        session_id=SessionId("ses_test123"),
        status="failed",
        failing_operation_id="op_0001",
        failing_index=0,
        steps=(
            StepResult(
                operation_id="op_0001",
                index=0,
                family="window",
                verb="click",
                status="failed",
                error_code="TT-122",
            ),
        ),
        cleanup_issues=(
            CleanupIssue(stage="release_hold", code="TT-127", message="Release failed"),
        ),
        video=VideoOutcome(status="not_requested"),
    )
    return PackageBuilder.build(
        interaction,
        result,
        "2026-10-02T12:00:00+00:00",
        primary_code="TT-122",
        primary_class="InvalidOperationError",
        primary_message="Target not ready",
        ended_utc="2026-10-02T12:00:01+00:00",
    )


def _docs(pkg_obj: object) -> dict[str, Any]:
    # Arrange helper: encode fixture to six documents.
    from taketurn.sequence.package import to_documents as _to_docs

    return _to_docs(pkg_obj)  # type: ignore[arg-type]


def _decode(run_id: str, docs: dict[str, Any]) -> object:
    # Act helper: lazy codec import so red phase fails per-test with ModuleNotFoundError.
    from taketurn.sequence.package import from_documents as _from_docs

    return _from_docs(run_id, docs)


from_documents = _decode


class PackageBuilder:
    """Red-phase proxy: lazy import so each test fails with ModuleNotFoundError."""

    @staticmethod
    def build(*args: object, **kwargs: object) -> object:
        from taketurn.sequence.package import PackageBuilder as _PB

        return _PB.build(*args, **kwargs)  # type: ignore[arg-type]


class TestRoundTrip:
    def test_codec_round_trip_completed_package(self) -> None:
        # Arrange
        p = _sample_pkg()
        # Act
        docs = _docs(p)
        restored = from_documents(RUN_ID, docs)
        # Assert
        assert restored == p
        assert restored.package_schema_version == 1  # type: ignore[attr-defined]

    def test_codec_round_trip_failed_package_with_diagnostics(self) -> None:
        # Arrange
        p = _failing_pkg()
        # Act
        restored = from_documents(RUN_ID, _docs(p))
        # Assert
        assert restored == p
        assert restored.status == "failed"  # type: ignore[attr-defined]
        assert restored.failing_operation_id == "op_0001"  # type: ignore[attr-defined]
        assert restored.primary_code == "TT-122"  # type: ignore[attr-defined]
        assert len(restored.cleanup_issues) == 1  # type: ignore[attr-defined]

    def test_operation_reconstruction_fidelity(self) -> None:
        # Arrange
        p = _sample_pkg()
        # Act
        restored = from_documents(RUN_ID, _docs(p))
        # Assert: each packaged op rebuilds a validated Operation
        for packaged in restored.operations:  # type: ignore[attr-defined]
            op = packaged.to_operation()
            assert op.operation_id == packaged.operation_id
            assert op.position == packaged.position
            assert op.family == packaged.family
            assert op.verb == packaged.verb


class TestMalformedParts:
    def test_missing_required_part_document_raises_tt144(self) -> None:
        # Arrange
        base = _docs(_sample_pkg())
        # Act / Assert: one mutation per part file
        for part in PARTS:
            # Arrange
            docs = copy.deepcopy(base)
            del docs[part]
            # Act / Assert
            with pytest.raises(RunPackageCorruptError) as ei:
                from_documents(RUN_ID, docs)
            assert ei.value.part == part

    def test_non_mapping_part_document_raises_tt144(self) -> None:
        # Arrange
        base = _docs(_sample_pkg())
        # Act / Assert
        for part in PARTS:
            # Arrange
            docs = copy.deepcopy(base)
            docs[part] = ["not", "a", "mapping"]
            # Act / Assert
            with pytest.raises(RunPackageCorruptError) as ei:
                from_documents(RUN_ID, docs)
            assert ei.value.part == part

    def test_wrapped_list_missing_items_raises_tt144(self) -> None:
        # Arrange
        base = _docs(_sample_pkg())
        # Act / Assert: one mutation per wrapped part file
        for part in WRAPPED_PARTS:
            # Arrange
            docs = copy.deepcopy(base)
            docs[part] = {}
            # Act / Assert
            with pytest.raises(RunPackageCorruptError) as ei:
                from_documents(RUN_ID, docs)
            assert ei.value.part == part
            assert "items" in ei.value.reason

    def test_malformed_field_types_raise_tt144(self) -> None:
        # Arrange: manifest status invalid
        docs = _docs(_sample_pkg())
        docs["manifest"] = {**docs["manifest"], "status": "invalid_status"}
        # Act / Assert
        with pytest.raises(RunPackageCorruptError) as ei:
            from_documents(RUN_ID, docs)
        assert ei.value.part == "manifest"
        # Arrange: operations bad id
        docs2 = _docs(_sample_pkg())
        docs2["operations"]["items"][0] = {
            **docs2["operations"]["items"][0],
            "operation_id": "invalid_id",
        }
        # Act / Assert
        with pytest.raises(RunPackageCorruptError) as ei2:
            from_documents(RUN_ID, docs2)
        assert ei2.value.part == "operations"
        # Arrange: steps bad status
        docs3 = _docs(_sample_pkg())
        docs3["steps"]["items"][0] = {**docs3["steps"]["items"][0], "status": "unknown"}
        # Act / Assert
        with pytest.raises(RunPackageCorruptError) as ei3:
            from_documents(RUN_ID, docs3)
        assert ei3.value.part == "steps"


class TestMalformedPackageDiskRefusals:
    def _write_valid_package(self, tmp_path: Path) -> tuple[StorageManager, RunCatalog, RunPackage]:
        # Arrange helper: persist a valid package, return (storage, catalog, pkg).
        from typing import cast

        from taketurn.artifacts import StorageManager
        from taketurn.sequence.catalog import RunCatalog
        from taketurn.sequence.evidence import RunPackageWriter
        from taketurn.sequence.model import EvidencePolicy

        storage = StorageManager(tmp_path)
        writer = RunPackageWriter(storage)
        pkg = cast("RunPackage", _sample_pkg())
        writer.write(pkg, EvidencePolicy(retention="always"))
        return (storage, RunCatalog(storage), pkg)

    def test_malformed_package_refusals_leave_no_partial_package_truncated(
        self, tmp_path: Path
    ) -> None:
        # Arrange
        _, catalog, pkg = self._write_valid_package(tmp_path)
        run_id: str = pkg.run_id
        manifest_path = tmp_path / "runs" / run_id / "manifest.json"
        manifest_path.write_text('{ "format": ', encoding="utf-8")
        # Act / Assert
        with pytest.raises(RunPackageCorruptError) as ei:
            catalog.load(run_id)
        assert ei.value.code == "TT-144"

    def test_malformed_package_refusals_leave_no_partial_package_extra_member(
        self, tmp_path: Path
    ) -> None:
        # Arrange
        import json as _json

        _, catalog, pkg = self._write_valid_package(tmp_path)
        run_id: str = pkg.run_id
        manifest_path = tmp_path / "runs" / run_id / "manifest.json"
        doc = _json.loads(manifest_path.read_text(encoding="utf-8"))
        doc["format"] = "foreign.package.v9"
        manifest_path.write_text(_json.dumps(doc), encoding="utf-8")
        # Act / Assert
        with pytest.raises(RunPackageCorruptError) as ei:
            catalog.load(run_id)
        assert ei.value.code == "TT-144"

    def test_malformed_package_refusals_leave_no_partial_package_invalid_utf8(
        self, tmp_path: Path
    ) -> None:
        # Arrange
        _, catalog, pkg = self._write_valid_package(tmp_path)
        run_id: str = pkg.run_id
        ops_path = tmp_path / "runs" / run_id / "operations.json"
        ops_path.write_bytes(b"\xff\xfe\x00\x00")
        # Act / Assert
        with pytest.raises(RunPackageCorruptError) as ei:
            catalog.load(run_id)
        assert ei.value.code == "TT-144"


class TestVersionValidation:
    def test_unsupported_integer_version_raises_tt140(self) -> None:
        # Arrange
        docs = _docs(_sample_pkg())
        docs["manifest"] = {**docs["manifest"], "package_schema_version": 2}
        # Act / Assert
        with pytest.raises(SequenceVersionError) as ei:
            from_documents(RUN_ID, docs)
        assert ei.value.found == 2
        assert ei.value.supported == (1,)
        assert "unsupported run package version 2; supported: 1" in str(ei.value)

    @pytest.mark.parametrize("bad", ["1", True, 1.5])
    def test_non_integer_version_raises_tt144(self, bad: object) -> None:
        # Arrange
        docs = _docs(_sample_pkg())
        docs["manifest"] = {**docs["manifest"], "package_schema_version": bad}
        # Act / Assert
        with pytest.raises(RunPackageCorruptError) as ei:
            from_documents(RUN_ID, docs)
        assert ei.value.part == "manifest"
        assert "package_schema_version" in ei.value.reason


class TestForwardTolerance:
    def test_unknown_keys_ignored_in_manifest(self) -> None:
        # Arrange
        docs = _docs(_sample_pkg())
        docs["manifest"] = {**docs["manifest"], "future_flag": True, "new_metadata": {"foo": "bar"}}
        # Act
        restored = from_documents(RUN_ID, docs)
        # Assert
        assert restored == _sample_pkg()

    def test_unknown_keys_ignored_in_part_documents_and_items(self) -> None:
        # Arrange
        docs = _docs(_sample_pkg())
        docs["operations"]["items"][0] = {
            **docs["operations"]["items"][0],
            "experimental_field": 123,
        }
        docs["steps"] = {**docs["steps"], "experimental_top": "x"}
        # Act
        restored = from_documents(RUN_ID, docs)
        # Assert
        assert restored == _sample_pkg()


class TestVideoDowngrade:
    def test_video_recorded_with_missing_path_downgraded_to_unavailable(self) -> None:
        # Arrange
        docs = _docs(_sample_pkg())
        docs["manifest"] = {
            **docs["manifest"],
            "video": {"status": "recorded", "backend": "null", "reason": "", "path": None},
        }
        # Act
        restored = from_documents(RUN_ID, docs)
        # Assert
        assert restored.video.status == "unavailable"  # type: ignore[attr-defined]
        assert restored.video.reason == "file missing at load"  # type: ignore[attr-defined]
        assert restored.video.path is None  # type: ignore[attr-defined]

    def test_video_recorded_with_empty_string_path_downgraded(self) -> None:
        # Arrange
        docs = _docs(_sample_pkg())
        docs["manifest"] = {
            **docs["manifest"],
            "video": {"status": "recorded", "backend": "null", "reason": "", "path": "   "},
        }
        # Act
        restored = from_documents(RUN_ID, docs)
        # Assert
        assert restored.video.status == "unavailable"  # type: ignore[attr-defined]
        assert restored.video.reason == "file missing at load"  # type: ignore[attr-defined]

    def test_video_recorded_with_file_deleted_at_load_downgraded(self, tmp_path: Path) -> None:
        # Arrange: real non-empty temp file, build package, delete before decode.
        from taketurn.models import SessionId
        from taketurn.sequence.model import Interaction, Operation
        from taketurn.sequence.results import SequenceResult, StepResult, VideoOutcome
        from taketurn.timing import OperationTiming

        video_file = tmp_path / "recording.mp4"
        video_file.write_bytes(b"fake-video-bytes")
        video = VideoOutcome(status="recorded", backend="test_backend", path=str(video_file))
        op = Operation(
            operation_id="op_0001",
            position=1,
            family="timing",
            verb="wait",
            args={"ms": 5},
            timing=OperationTiming(),
        )
        interaction = Interaction(
            interaction_id="int_0123456789ab", session_id=SessionId("ses_test123"), operations=(op,)
        )
        result = SequenceResult(
            interaction_id="int_0123456789ab",
            run_id=RUN_ID,
            session_id=SessionId("ses_test123"),
            status="completed",
            steps=(
                StepResult(
                    operation_id="op_0001", index=0, family="timing", verb="wait", status="ok"
                ),
            ),
            video=video,
        )
        pkg = PackageBuilder.build(
            interaction, result, "2026-10-02T12:00:00+00:00", ended_utc="2026-10-02T12:00:01+00:00"
        )
        docs = _docs(pkg)
        video_file.unlink()
        # Act
        restored = from_documents(RUN_ID, docs)
        # Assert
        assert restored.video.status == "unavailable"  # type: ignore[attr-defined]
        assert restored.video.reason == "file missing at load"  # type: ignore[attr-defined]
        assert restored.video.path is None  # type: ignore[attr-defined]
        assert restored.video.backend == "test_backend"  # type: ignore[attr-defined]


class TestBuilderPurity:
    def _builder_inputs(self) -> tuple[object, object]:
        # Arrange helper: identical builder inputs.
        from taketurn.models import SessionId
        from taketurn.sequence.model import Interaction, Operation
        from taketurn.sequence.results import SequenceResult, StepResult, VideoOutcome
        from taketurn.timing import OperationTiming

        op = Operation(
            operation_id="op_0001",
            position=1,
            family="timing",
            verb="wait",
            args={"ms": 5},
            timing=OperationTiming(),
        )
        interaction = Interaction(
            interaction_id="int_0123456789ab", session_id=SessionId("ses_test123"), operations=(op,)
        )
        result = SequenceResult(
            interaction_id="int_0123456789ab",
            run_id=RUN_ID,
            session_id=SessionId("ses_test123"),
            status="completed",
            steps=(
                StepResult(
                    operation_id="op_0001", index=0, family="timing", verb="wait", status="ok"
                ),
            ),
            video=VideoOutcome(status="not_requested"),
        )
        return (interaction, result)

    def test_package_builder_purity_identical_inputs(self) -> None:
        # Arrange
        interaction, result = self._builder_inputs()
        # Act
        pkg1 = PackageBuilder.build(
            interaction, result, "2026-10-02T12:00:00+00:00", ended_utc="2026-10-02T12:00:01+00:00"
        )
        pkg2 = PackageBuilder.build(
            interaction, result, "2026-10-02T12:00:00+00:00", ended_utc="2026-10-02T12:00:01+00:00"
        )
        # Assert
        assert pkg1 == pkg2
        assert hash(pkg1) == hash(pkg2)

    def test_package_builder_handles_exception_and_code(self) -> None:
        # Arrange
        interaction, result = self._builder_inputs()
        exc = ValueError("something failed")
        # Act
        built = PackageBuilder.build(
            interaction,
            result,
            "2026-10-02T12:00:00+00:00",
            primary_exception=exc,
            ended_utc="2026-10-02T12:00:01+00:00",
        )
        # Assert
        assert built.primary_class == "ValueError"  # type: ignore[attr-defined]
        assert built.primary_message == "something failed"  # type: ignore[attr-defined]


class TestModuleScope:
    def _load_tree(self) -> ast.Module:
        # Arrange: parse package.py source via AST (no import side effects).
        path = Path("src/taketurn/sequence/package.py")
        if not path.exists():
            pytest.fail("src/taketurn/sequence/package.py is absent (red phase)")
        return ast.parse(path.read_text(encoding="utf-8"))

    def test_package_module_imports_restricted(self) -> None:
        # Arrange
        tree = self._load_tree()
        # Act: collect top-level imported module roots
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    imported.add(a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        # Assert: only stdlib roots + taketurn allowed; taketurn limited to permitted submodules
        assert "taketurn" in imported
        full: set[str] = set()
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.startswith("taketurn")
            ):
                full.add(node.module)
        allowed = {
            "taketurn.errors",
            "taketurn.sequence.model",
            "taketurn.sequence.results",
            "taketurn.artifacts",
        }
        assert full <= allowed, f"forbidden taketurn imports: {full - allowed}"
        assert "taketurn.models" not in full
        assert "taketurn.timing" not in full
        # Assert: no filesystem/storage I/O imports
        assert imported.isdisjoint({"os", "pathlib", "shutil", "json"} - {"dataclasses"})
        src = ast.unparse(tree)
        assert "open(" not in src
        assert "StorageManager" not in src

    def test_no_module_level_mutable_state(self) -> None:
        # Arrange
        tree = self._load_tree()
        # Act / Assert: every module-level assignment is an UPPER_CASE Final constant
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = []
                if isinstance(node, ast.Assign):
                    targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
                else:
                    if isinstance(node.target, ast.Name):
                        targets = [node.target.id]
                for name in targets:
                    assert name.isupper(), f"mutable module state: {name}"
                if isinstance(node, ast.Assign):
                    assert not isinstance(
                        node.value, (ast.List, ast.Dict, ast.Set)
                    ), "mutable module-level literal"
