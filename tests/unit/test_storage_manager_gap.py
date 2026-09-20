"""Gap-closure tests for StorageManager branch coverage (Sprint 4 Task 9)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from taketurn.artifacts import StorageManager
from taketurn.config import RuntimeConfig
from taketurn.errors import (
    SchemaVersionError,
    StorageContainmentError,
    StorageEntryNotFoundError,
)


def _make_manager(root: Path) -> StorageManager:
    # Arrange helper.
    return StorageManager(root)


def test_layout_bad_version_string_rejected(tmp_path: Path) -> None:
    # Arrange
    root = tmp_path / "s1"
    root.mkdir()
    (root / "connections").mkdir()
    (root / "sessions").mkdir()
    (root / "runs").mkdir()
    (root / "layout.json").write_text('{"layout_version": "1"}', encoding="utf-8")
    # Act / Assert
    with pytest.raises(SchemaVersionError):
        _make_manager(root)


def test_layout_future_version_rejected(tmp_path: Path) -> None:
    # Arrange
    root = tmp_path / "s2"
    root.mkdir()
    (root / "connections").mkdir()
    (root / "sessions").mkdir()
    (root / "runs").mkdir()
    (root / "layout.json").write_text('{"layout_version": 99}', encoding="utf-8")
    # Act / Assert
    with pytest.raises(SchemaVersionError):
        _make_manager(root)


def test_config_property_and_init_variants(tmp_path: Path) -> None:
    # Arrange
    root = tmp_path / "s3"
    root.mkdir()
    # Act
    sm = StorageManager(root)
    sm2 = StorageManager(str(root))
    sm3 = StorageManager(RuntimeConfig(storage_root=root))
    # Assert
    assert sm.config.storage_root == sm.storage_root
    assert sm2.storage_root == sm.storage_root
    assert sm3.config.storage_root == sm.storage_root


def test_resolve_rejects_non_str_path(tmp_path: Path) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s4")
    # Act / Assert
    with pytest.raises(StorageContainmentError):
        sm.resolve(123)  # type: ignore[arg-type]


def test_resolve_absolute_inside_root(tmp_path: Path) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s5")
    target = sm.storage_root / "sessions" / "a.json"
    # Act
    resolved = sm.resolve(target)
    # Assert
    assert resolved == target.resolve(strict=False)


def test_write_json_rejects_non_mapping(tmp_path: Path) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s6")
    # Act / Assert
    with pytest.raises(ValueError, match="Mapping"):
        sm.write_json("sessions/x.json", ["not", "mapping"])  # type: ignore[arg-type]


def test_write_json_fsync_oserror_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s7")

    def _boom(_fd: int) -> None:
        raise OSError("fsync boom")

    monkeypatch.setattr(os, "fsync", _boom)
    # Act
    path = sm.write_json("sessions/f.json", {"a": 1})
    # Assert
    assert json.loads(Path(path).read_text(encoding="utf-8")) == {"a": 1}


def test_write_json_replace_failure_cleans_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s8")
    sm.write_json("sessions/k.json", {"v": 1})

    def _boom(_src: object, _dst: object) -> None:
        raise OSError("replace boom")

    monkeypatch.setattr(os, "replace", _boom)
    # Act / Assert
    with pytest.raises(OSError):
        sm.write_json("sessions/k.json", {"v": 2})
    assert sm.read_json("sessions/k.json") == {"v": 1}
    assert list((sm.storage_root / "sessions").glob(".tmp.*")) == []


def test_write_json_cleanup_unlink_oserror_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s9")

    def _boom(_src: object, _dst: object) -> None:
        raise OSError("replace boom")

    monkeypatch.setattr(os, "replace", _boom)

    def _unlink_boom(self: Path, *args: Any, **kwargs: Any) -> None:
        raise OSError("x")

    monkeypatch.setattr(Path, "unlink", _unlink_boom)
    # Act / Assert
    with pytest.raises(OSError):
        sm.write_json("sessions/z.json", {"v": 1})


def test_read_json_invalid_json(tmp_path: Path) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s10")
    (sm.storage_root / "sessions" / "bad.json").write_text("{oops", encoding="utf-8")
    # Act / Assert
    with pytest.raises(ValueError, match="Invalid JSON"):
        sm.read_json("sessions/bad.json")


def test_read_json_non_dict_and_bad_schema(tmp_path: Path) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s11")
    (sm.storage_root / "sessions" / "lst.json").write_text("[1,2]", encoding="utf-8")
    (sm.storage_root / "sessions" / "bs.json").write_text(
        '{"schema_version": "x"}', encoding="utf-8"
    )
    # Act / Assert
    with pytest.raises(ValueError, match="JSON object"):
        sm.read_json("sessions/lst.json")
    with pytest.raises(ValueError, match="schema_version"):
        sm.read_json("sessions/bs.json")


def test_read_json_directory_raises_not_found(tmp_path: Path) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s12")
    # Act / Assert
    with pytest.raises(StorageEntryNotFoundError):
        sm.read_json("sessions")


def test_list_json_file_target_and_filters(tmp_path: Path) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s13")
    sm.write_json("connections/a.json", {"i": 1})
    (sm.storage_root / "connections" / "note.txt").write_text("x", encoding="utf-8")
    (sm.storage_root / "connections" / ".tmp.stray.json").write_text(
        "{}", encoding="utf-8"
    )
    # Act
    file_target = sm.list_json("connections/a.json")
    listed = sm.list_json("connections")
    default = sm.list_json()
    # Assert
    assert file_target == []
    assert listed == ["connections/a.json"]
    assert "layout.json" in default


def test_delete_directory_returns_false_and_race(tmp_path: Path) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s14")
    # Act / Assert
    assert sm.delete("sessions") is False


def test_delete_race_file_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    sm = _make_manager(tmp_path / "s15")
    sm.write_json("sessions/r.json", {"v": 1})
    target = sm.storage_root / "sessions" / "r.json"
    orig_unlink = Path.unlink

    def _racy(self: Path, *args: Any, **kwargs: Any) -> None:
        if self == target:
            raise FileNotFoundError("gone")
        orig_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", _racy)
    # Act
    result = sm.delete("sessions/r.json")
    # Assert
    assert result is False
