"""Unit suite for StorageManager (Phase 2 Sprint 1 Task 5)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.errors import (
    SchemaVersionError,
    StorageContainmentError,
    StorageEntryNotFoundError,
)


@pytest.fixture
def storage_dir(tmp_path: Path) -> Path:
    """Arrange a clean temporary storage root."""
    root = tmp_path / "store"
    root.mkdir()
    return root


@pytest.fixture
def storage_manager(storage_dir: Path) -> StorageManager:
    """Arrange an initialized StorageManager."""
    return StorageManager(storage_dir)


@pytest.fixture
def secondary_storage_dir(tmp_path: Path) -> Path:
    """Arrange a distinct second temporary storage root."""
    root = tmp_path / "store2"
    root.mkdir()
    return root


def test_layout_creation_and_contract(storage_dir: Path) -> None:
    # Arrange
    # Act
    sm = StorageManager(storage_dir)
    # Assert
    assert (storage_dir / "connections").is_dir()
    assert (storage_dir / "sessions").is_dir()
    assert (storage_dir / "runs").is_dir()
    assert list((storage_dir / "runs").iterdir()) == []
    assert (storage_dir / "layout.json").is_file()
    assert json.loads((storage_dir / "layout.json").read_text(encoding="utf-8")) == {
        "layout_version": 1
    }
    assert sm.storage_root == storage_dir.resolve()


def test_layout_initialization_idempotent(storage_dir: Path) -> None:
    # Arrange
    sm1 = StorageManager(storage_dir)
    sm1.write_json("sessions/session_1.json", {"hello": "world"})
    # Act
    sm2 = StorageManager(storage_dir)
    # Assert
    assert (storage_dir / "sessions" / "session_1.json").is_file()
    assert (
        json.loads((storage_dir / "layout.json").read_text(encoding="utf-8"))["layout_version"] == 1
    )
    assert sm2.read_json("sessions/session_1.json") == {"hello": "world"}


def test_containment_refusal_traversal_absolute_symlink(
    storage_dir: Path, storage_manager: StorageManager, tmp_path: Path
) -> None:
    # Arrange
    sm = storage_manager
    # Act / Assert -- Vector A: parent traversal
    with pytest.raises(StorageContainmentError) as exc_a:
        sm.resolve("../escaped.json")
    assert exc_a.value.relative_path == "../escaped.json"
    assert exc_a.value.storage_root == sm.storage_root
    with pytest.raises(StorageContainmentError):
        sm.resolve("connections/../../escaped.json")
    assert not (storage_dir.parent / "escaped.json").exists()
    # Act / Assert -- Vector B: absolute path outside root
    outside = tmp_path / "evil.json"
    with pytest.raises(StorageContainmentError):
        sm.resolve(outside)
    assert not outside.exists()
    # Act / Assert -- Vector C: outward symlink inside root
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir(exist_ok=True)
    link = storage_dir / "symlink_out"
    try:
        link.symlink_to(outside_dir, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink creation not permitted: {exc}")
    with pytest.raises(StorageContainmentError):
        sm.resolve("symlink_out/evil.json")
    assert not (outside_dir / "evil.json").exists()


def test_atomic_write_integrity_and_replacement(
    storage_manager: StorageManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    sm = storage_manager
    payload_v1 = {"version": 1, "data": "initial"}
    sm.write_json("sessions/s1.json", payload_v1)
    # Act
    assert sm.read_json("sessions/s1.json") == payload_v1

    def _boom(_src: object, _dst: object) -> None:
        raise OSError("Simulated disk error during replace")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(OSError):
        sm.write_json("sessions/s1.json", {"version": 2, "data": "corrupt"})
    # Assert
    assert sm.read_json("sessions/s1.json") == payload_v1
    leftovers = list((sm.storage_root / "sessions").glob(".tmp.*"))
    assert leftovers == []
    monkeypatch.undo()
    sm.write_json("sessions/s1.json", {"version": 2, "data": "updated"})
    assert sm.read_json("sessions/s1.json")["version"] == 2


def test_read_json_missing_entry_raises_not_found(
    storage_manager: StorageManager,
) -> None:
    # Arrange
    sm = storage_manager
    # Act / Assert
    with pytest.raises(StorageEntryNotFoundError) as exc:
        sm.read_json("sessions/nonexistent.json")
    assert exc.value.relative_path == "sessions/nonexistent.json"
    with pytest.raises(StorageEntryNotFoundError):
        sm.read_json("nonexistent_dir/file.json")


def test_read_json_unsupported_schema_version_rejected(
    storage_manager: StorageManager,
) -> None:
    # Arrange
    sm = storage_manager
    sm.write_json("connections/future.json", {"schema_version": 99, "name": "test"})
    # Act / Assert
    with pytest.raises(SchemaVersionError) as exc:
        sm.read_json("connections/future.json")
    assert exc.value.payload_version == 99
    assert exc.value.supported_version == 1


def test_list_json_absent_directory_vs_empty(storage_manager: StorageManager) -> None:
    # Arrange
    sm = storage_manager
    sm.write_json("connections/con_b.json", {"id": "b"})
    sm.write_json("connections/con_a.json", {"id": "a"})
    # Act / Assert
    assert sm.list_json("nonexistent_subfolder") == []
    assert sm.list_json("runs") == []
    assert sm.list_json("connections") == [
        "connections/con_a.json",
        "connections/con_b.json",
    ]


def test_delete_existing_and_absent_with_containment(
    storage_manager: StorageManager,
) -> None:
    # Arrange
    sm = storage_manager
    sm.write_json("sessions/to_delete.json", {"x": 1})
    # Act / Assert
    assert sm.delete("sessions/to_delete.json") is True
    assert not (sm.storage_root / "sessions" / "to_delete.json").exists()
    assert sm.delete("sessions/to_delete.json") is False
    assert sm.delete("sessions/never_existed.json") is False
    with pytest.raises(StorageContainmentError):
        sm.delete("../../outside.json")


def test_two_storage_managers_cross_root_isolation(
    storage_dir: Path, secondary_storage_dir: Path
) -> None:
    # Arrange
    sm1 = StorageManager(storage_dir)
    sm2 = StorageManager(secondary_storage_dir)
    # Act
    sm1.write_json("sessions/ses_alpha.json", {"name": "alpha"})
    sm2.write_json("sessions/ses_beta.json", {"name": "beta"})
    # Assert
    assert "sessions/ses_alpha.json" in sm1.list_json("sessions")
    assert "sessions/ses_beta.json" not in sm1.list_json("sessions")
    assert "sessions/ses_beta.json" in sm2.list_json("sessions")
    assert "sessions/ses_alpha.json" not in sm2.list_json("sessions")
    with pytest.raises(StorageEntryNotFoundError):
        sm1.read_json("sessions/ses_beta.json")
    with pytest.raises(StorageEntryNotFoundError):
        sm2.read_json("sessions/ses_alpha.json")


def test_round_trip_write_read_and_redaction(storage_manager: StorageManager) -> None:
    # Arrange
    sm = storage_manager
    payload = {"nested": {"a": [1, 2, 3]}, "text": "héllo wörld ✓", "n": 42}
    # Act
    path = sm.write_json("connections/roundtrip.json", payload)
    loaded = sm.read_json("connections/roundtrip.json")
    # Assert
    assert loaded == payload
    raw = Path(path).read_text(encoding="utf-8")
    assert "\n" in raw
    assert json.loads(raw) == payload


# --- Gauntlet d21023f6 AC-4: owner-only permissions, POSIX-guarded (red phase) ---


def test_storage_creates_directories_with_0700_posix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: build all paths before simulating POSIX (pathlib dispatches on
    # os.name, so no Path may be constructed while it is patched on Windows).
    sm = StorageManager(tmp_path / "guarded")
    monkeypatch.setattr(os, "name", "posix")
    chmod_calls: list[tuple[str, int]] = []
    monkeypatch.setattr(os, "chmod", lambda path, mode: chmod_calls.append((str(path), mode)))
    # Act
    sm.write_json("sessions/nested/deep.json", {"k": "v"})
    # Assert: a created directory received owner-only 0o700.
    assert chmod_calls, "expected os.chmod calls on posix, got none"
    assert any(
        mode == 0o700 for _, mode in chmod_calls
    ), f"no 0o700 directory chmod observed: {chmod_calls}"


def test_storage_writes_json_with_0600_posix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: build all paths before simulating POSIX (see above).
    sm = StorageManager(tmp_path)
    monkeypatch.setattr(os, "name", "posix")
    chmod_calls: list[tuple[str, int]] = []
    monkeypatch.setattr(os, "chmod", lambda path, mode: chmod_calls.append((str(path), mode)))
    # Act
    target = sm.write_json("runs/evidence.json", {"a": 1})
    # Assert: the written JSON file received owner-only 0o600.
    file_chmods = [(path, mode) for path, mode in chmod_calls if path == str(target)]
    assert file_chmods, f"expected chmod on {target}, got {chmod_calls}"
    assert file_chmods[-1][1] == 0o600, f"expected 0o600, got {file_chmods}"


def test_storage_windows_noop_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange: build RuntimeConfig before simulating Windows os.name (Python 3.13 Path() checks os.name).
    from taketurn.config import RuntimeConfig

    cfg = RuntimeConfig(storage_root=tmp_path)
    monkeypatch.setattr(os, "name", "nt")
    chmod_calls: list[tuple[str, int]] = []
    monkeypatch.setattr(os, "chmod", lambda path, mode: chmod_calls.append((str(path), mode)))
    # Act: construction and write must succeed without POSIX permission calls.
    sm = StorageManager(cfg)
    written = sm.write_json("runs/probe.json", {"ok": True})
    # Assert
    assert written.exists()
    assert sm.read_json("runs/probe.json") == {"ok": True}
    assert chmod_calls == []
