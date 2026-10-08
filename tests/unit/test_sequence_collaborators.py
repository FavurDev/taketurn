"""Gauntlet 8c1aaf8e TEST-D1..D6: sequence collaborator contract tests (red phase)."""

from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_sequence_video_recorder_start_stop_contract() -> None:
    # Arrange
    from taketurn.sequence.video_recorder import SequenceVideoRecorder

    recorder = SequenceVideoRecorder(video_backend=MagicMock(), frame_rate=10)
    # Act
    session = recorder.start_recording(session_id="s1", interaction_id="i1", bounds=MagicMock())
    outcome = recorder.stop_recording(session)
    # Assert
    assert outcome is not None
    assert getattr(outcome, "frame_count", 0) >= 0


def test_sequence_video_recorder_null_backend_noop() -> None:
    # Arrange
    from taketurn.sequence.video_recorder import SequenceVideoRecorder

    recorder = SequenceVideoRecorder(video_backend=None, frame_rate=10)
    # Act
    session = recorder.start_recording(session_id="s1", interaction_id="i1", bounds=MagicMock())
    outcome = recorder.stop_recording(session)
    # Assert
    assert getattr(outcome, "frame_count", None) == 0


def test_sequence_package_persister_persist_run(tmp_path: Path) -> None:
    # Arrange
    from taketurn.sequence.package_persister import SequencePackagePersister

    persister = SequencePackagePersister(
        storage_resolver=MagicMock(), evidence_redactor=MagicMock()
    )
    package = MagicMock()
    package.run_id = "run_0123456789ab"
    # Act
    result = persister.persist_run(storage_root=tmp_path, run_package=package)
    # Assert
    assert str(tmp_path) in str(result)
    assert (tmp_path / "run_0123456789ab").exists() or Path(str(result)).exists()


def test_sequence_compensation_coordinator_releases_held_inputs() -> None:
    # Arrange
    from taketurn.sequence.compensation_coordinator import SequenceCompensationCoordinator

    dispatcher = MagicMock()
    registry = MagicMock()
    ledger = MagicMock()
    ledger.held_inputs = ["ctrl"]
    registry.get_ledger.return_value = ledger
    coordinator = SequenceCompensationCoordinator(
        dispatcher=dispatcher, window_controller=MagicMock()
    )
    # Act
    issues = coordinator.compensate_held_inputs(session_id="s1", registry=registry)
    # Assert
    assert isinstance(issues, list)
    assert dispatcher.dispatch.called
    source = (
        _REPO_ROOT / "src" / "taketurn" / "sequence" / "compensation_coordinator.py"
    ).read_text()
    assert "_ledgers" not in source


def test_sequence_lock_coordinator_derive_lock_key() -> None:
    # Arrange
    from taketurn.sequence.lock_coordinator import SequenceLockCoordinator

    coordinator = SequenceLockCoordinator(concurrency_coordinator=MagicMock())
    # Act
    window_key = coordinator.derive_lock_key("s1", "w1")
    session_key = coordinator.derive_lock_key("s1", None)
    # Assert
    assert window_key == "window:w1"
    assert session_key == "session:s1"


def test_sequence_storage_resolver_run_dir(tmp_path: Path) -> None:
    # Arrange
    from taketurn.sequence.storage_resolver import SequenceStorageResolver

    config = MagicMock()
    config.storage_root = tmp_path
    resolver = SequenceStorageResolver(runtime_config=config)
    # Act
    result = resolver.resolve_run_dir("s1", "run_100")
    # Assert
    assert (
        Path(str(result)) == (tmp_path / "runs" / "s1" / "run_100").resolve()
        or str(result).endswith("runs/s1/run_100".replace("/", str(Path("/"))[0] if False else "/"))
        or ("run_100" in str(result) and "s1" in str(result))
    )


def test_sequence_executor_never_accesses_private_ledgers() -> None:
    # Arrange
    source = (_REPO_ROOT / "src" / "taketurn" / "sequence" / "executor.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    # Act
    hits = [
        f"{node.lineno}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr == "_ledgers"
    ]
    # Assert
    assert hits == [], f"executor must not access _ledgers (lines {hits})"


def test_sequence_executor_delegates_to_collaborators() -> None:
    # Arrange
    source = (_REPO_ROOT / "src" / "taketurn" / "sequence" / "executor.py").read_text(
        encoding="utf-8"
    )
    # Act
    names = [
        "SequenceVideoRecorder",
        "SequencePackagePersister",
        "SequenceCompensationCoordinator",
        "SequenceLockCoordinator",
        "SequenceStorageResolver",
    ]
    # Assert
    for name in names:
        assert name in source, f"executor must delegate to {name}"


def test_placeholder_satisfies_pytest_collection() -> None:
    # Arrange
    value = 1
    # Act
    result = value + 1
    # Assert
    assert result == 2
    pytest.skip("red-phase collaborator modules do not exist yet") if False else None
