"""Seeded-violation pins for the autouse env-leak guard (Task 8).

Proves the guard detects a direct os.environ leak (red) and passes
legitimate monkeypatch use (green) without nested pytest processes.
"""

from __future__ import annotations

import os

from .conftest import _watched_env_snapshot


def _leaked_keys(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Mirror of the guard comparison: keys added, removed, or changed."""
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def test_guard_catches_direct_os_environ_leak() -> None:
    # Arrange: snapshot, then deliberately leak without restore.
    before = _watched_env_snapshot()
    os.environ["TAKETURN_ENABLED"] = "1"
    try:
        # Act
        after = _watched_env_snapshot()
        leaked = _leaked_keys(before, after)
    finally:
        del os.environ["TAKETURN_ENABLED"]
    # Assert: the guard comparison names the leaked key.
    assert leaked == ["TAKETURN_ENABLED"]
    assert "1" not in " ".join(leaked)


def test_guard_passes_for_monkeypatch_setenv(monkeypatch) -> None:
    # Arrange: legitimate monkeypatch use, auto-restored by pytest.
    before = _watched_env_snapshot()
    # Act
    monkeypatch.setenv("FAVUR2048_MCP", "x")
    assert _watched_env_snapshot().get("FAVUR2048_MCP") == "x"
    monkeypatch.undo()
    # Assert: after undo, no leak remains.
    assert _leaked_keys(before, _watched_env_snapshot()) == []
