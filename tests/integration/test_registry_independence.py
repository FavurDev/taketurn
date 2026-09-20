"""Registry independence: dual registries and storage roots (M2 UT-13)."""

from __future__ import annotations

from pathlib import Path

import pytest

from taketurn import TakeTurn
from taketurn.artifacts import StorageManager
from taketurn.errors import SessionNotFoundError
from taketurn.models import SessionStatus
from taketurn.session import SessionRegistry
from tests.fixtures.fake_target import FakeTarget


def _make_pair(tmp_path: Path) -> tuple[SessionRegistry, SessionRegistry, Path, Path]:
    # Arrange helper: two registries over two distinct roots.
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    root_a.mkdir(parents=True, exist_ok=True)
    root_b.mkdir(parents=True, exist_ok=True)
    storage_a = StorageManager(root_a)
    storage_b = StorageManager(root_b)
    reg_a = SessionRegistry(storage_manager=storage_a)
    reg_b = SessionRegistry(storage_manager=storage_b)
    return reg_a, reg_b, root_a, root_b


def test_dual_registries_and_storage_roots_isolation(tmp_path: Path) -> None:
    # Arrange
    reg_a, reg_b, _root_a, _root_b = _make_pair(tmp_path)
    t_a = FakeTarget(target_key="shared_target_key")
    t_b = FakeTarget(target_key="shared_target_key")
    # Act
    id_a = reg_a.create(t_a)
    id_b = reg_b.create(t_b)
    # Assert
    assert id_a != id_b
    assert id_a in reg_a._sessions
    assert id_b in reg_b._sessions
    assert id_a not in reg_b._sessions
    assert id_b not in reg_a._sessions
    assert [s.session_id for s in reg_a.list_active()] == [id_a]
    assert [s.session_id for s in reg_b.list_active()] == [id_b]


def test_cross_registry_routing_and_persistence_isolation(tmp_path: Path) -> None:
    # Arrange
    reg_a, reg_b, root_a, root_b = _make_pair(tmp_path)
    id_a = reg_a.create(FakeTarget(target_key="shared_target_key"))
    id_b = reg_b.create(FakeTarget(target_key="shared_target_key"))
    # Act
    reg_a.close(id_a)
    # Assert
    with pytest.raises(SessionNotFoundError):
        reg_b.get(id_a)
    with pytest.raises(SessionNotFoundError):
        reg_b.execute(id_a, "op", {})
    assert (root_a / "sessions" / f"{id_a}.json").is_file() is True
    assert (root_b / "sessions" / f"{id_a}.json").exists() is False
    assert reg_b.get(id_b).status == SessionStatus.ACTIVE
    res_b = reg_b.execute(id_b, "check", {"foo": "bar"})
    assert res_b["status"] == "ok"
    reg_b.close(id_b)
    assert (root_b / "sessions" / f"{id_b}.json").is_file() is True


def test_taketurn_facade_storage_root_independence(tmp_path: Path) -> None:
    # Arrange
    path_a = tmp_path / "facade_a"
    path_b = tmp_path / "facade_b"
    # Act
    f_a = TakeTurn(storage_root=path_a)
    f_b = TakeTurn(storage_root=path_b)
    # Assert
    assert f_a.config.storage_root == path_a.resolve()
    assert f_b.config.storage_root == path_b.resolve()
    assert f_a.config.storage_root != f_b.config.storage_root
    assert (path_a / "layout.json").is_file() is True
    assert (path_b / "layout.json").is_file() is True
