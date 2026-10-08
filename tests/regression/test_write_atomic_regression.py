"""Write-atomic regression tests (Phase 8 Sprint 2 Task 3, green phase).

Covers the RegressionGenerator._atomic_write context manager plus the
backward-compatible _write_atomic delegator: normal write, interrupted
write, OSError mapping, and delegator compatibility.

Regression scope: TT-126.

Citations: TD-GP7-3 (atomic-write partial-file purge defect and no-partial-package proof, closed Phase 9 Sprint 2 Task 7); Phase 8 Sprint 2 Task 3 (atomic write context manager and delegator compatibility, TT-126); protects against regression of partially written regression artifacts on I/O interruption.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from taketurn.errors import RegressionGenerationError
from taketurn.regression.generator import RegressionGenerator
from taketurn.sequence.catalog import RunCatalog
from tests.fixtures.run_seed import seed_replay_package
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider


def _make_generator(tmp_path: Path) -> RegressionGenerator:
    """Build a RegressionGenerator bound to a seeded catalog."""
    spy = SpyInstrumentationProvider()
    storage = seed_replay_package(
        tmp_path=tmp_path, run_id="run_atomic000001", spy=spy, target_key="win_main"
    )
    catalog = RunCatalog(storage)
    return RegressionGenerator(catalog=catalog)


def _temp_debris(parent: Path) -> list[Path]:
    """List leftover pid-tagged temp files in a directory."""
    return [p for p in parent.iterdir() if ".tmp-" in p.name]


def test_atomic_write_normal_destination_bytes_and_temp_cleaned(tmp_path: Path) -> None:
    # Arrange
    generator = _make_generator(tmp_path / "storage")
    dest_path = tmp_path / "test_module.py"
    payload = b"# test content\n"
    # Act
    with generator._atomic_write(dest_path) as handle:  # type: ignore[attr-defined]
        handle.write(payload)
    # Assert
    assert dest_path.exists()
    assert dest_path.read_bytes() == payload
    assert _temp_debris(tmp_path) == []


def test_atomic_write_interrupted_leaves_destination_unchanged_and_no_debris(
    tmp_path: Path,
) -> None:
    # Arrange
    generator = _make_generator(tmp_path / "storage")
    dest_path = tmp_path / "original.py"
    dest_path.write_bytes(b"initial data")
    # Act
    with pytest.raises(RuntimeError, match="simulated pipeline abort"):  # noqa: SIM117
        with generator._atomic_write(dest_path) as handle:  # type: ignore[attr-defined]
            handle.write(b"corrupt partial data")
            raise RuntimeError("simulated pipeline abort")
    # Assert
    assert dest_path.read_bytes() == b"initial data"
    assert _temp_debris(tmp_path) == []


def test_atomic_write_os_error_raises_tt150(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    generator = _make_generator(tmp_path / "storage")
    dest_path = tmp_path / "failing.py"

    def _boom(_src: str, _dst: str) -> None:
        raise OSError("Disk write error")

    monkeypatch.setattr(os, "replace", _boom)
    # Act
    with pytest.raises(RegressionGenerationError) as exc_info:  # noqa: SIM117
        with generator._atomic_write(dest_path) as handle:  # type: ignore[attr-defined]
            handle.write(b"data")
    # Assert
    assert str(exc_info.value.message).startswith("Failed to write regression test module:")
    assert exc_info.value.reason.startswith("os_error:")
    assert exc_info.value.code == "TT-150"
    assert _temp_debris(tmp_path) == []


def test_write_atomic_delegator_preserves_compatibility(tmp_path: Path) -> None:
    # Arrange
    generator = _make_generator(tmp_path / "storage")
    dest_path = tmp_path / "compat.py"
    source_text = "# source string"
    # Act
    generator._write_atomic(dest_path, source_text)
    # Assert
    assert dest_path.read_text(encoding="utf-8") == source_text
    assert _temp_debris(tmp_path) == []
