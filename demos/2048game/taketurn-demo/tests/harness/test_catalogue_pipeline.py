"""Headless integration tests for the Phase 7 clip-catalogue pipeline.

Exercises the real ``TakeTurn`` facade over isolated copies of the committed
Phase 7 mini RunPackage v1 fixtures. Raw-export integration tests use the
``test_rawcopy_`` prefix so downstream cut-stage tests can coexist in this
module.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from taketurn import TakeTurn

from harness.catalogue import get_spec

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "phase7"


def _copy_store(tmp_path: Path) -> Path:
    """Copy the committed Phase 7 fixtures into an isolated tmp_path store."""
    store = tmp_path / "store"
    shutil.copytree(FIXTURES_DIR, store)
    return store


def _sha256_file(path: Path) -> str:
    """Return the hex SHA-256 digest of ``path``."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_rawcopy_export_passed_fixture_frames_match_source_sha256(
    tmp_path: Path,
) -> None:
    """AC-1: Passed fixture export copies frames byte-identically and records all files."""
    # Arrange
    from harness.rawcopy import export_raw, verify_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

    # Act
    try:
        raw = export_raw(
            turn,
            spec,
            ["run_0000000000a1"],
            storage_root=store,
            dest_root=dest_root,
        )
    finally:
        turn.shutdown()

    # Assert
    ledger = json.loads((raw.raw_dir / "SOURCE.json").read_text(encoding="utf-8"))
    assert ledger["run_ids"] == ["run_0000000000a1"]
    assert raw.frame_count == 2

    ledger_by_path = {entry["path"]: entry for entry in ledger["files"]}
    actual_rel_paths = {
        p.relative_to(raw.raw_dir).as_posix()
        for p in raw.raw_dir.rglob("*")
        if p.is_file() and p.name != "SOURCE.json"
    }
    assert set(ledger_by_path.keys()) == actual_rel_paths

    frame_files = sorted((raw.raw_dir / "frames").glob("*.png"))
    assert len(frame_files) == 2
    for frame_file in frame_files:
        rel = frame_file.relative_to(raw.raw_dir).as_posix()
        source_file = store / ledger_by_path[rel]["source_ref"]
        assert _sha256_file(frame_file) == _sha256_file(source_file)

    assert verify_raw(raw.raw_dir, storage_root=store) == []


def test_rawcopy_rerun_is_byte_identical(tmp_path: Path) -> None:
    """SR-5: Re-running export_raw with identical inputs is idempotent."""
    # Arrange
    from harness.rawcopy import export_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

    try:
        first = export_raw(
            turn,
            spec,
            ["run_0000000000a1"],
            storage_root=store,
            dest_root=dest_root,
        )
        first_ledger_bytes = (first.raw_dir / "SOURCE.json").read_bytes()
        first_frame_hashes = {
            p.name: _sha256_file(p)
            for p in sorted((first.raw_dir / "frames").glob("*.png"))
        }

        # Act
        second = export_raw(
            turn,
            spec,
            ["run_0000000000a1"],
            storage_root=store,
            dest_root=dest_root,
        )
    finally:
        turn.shutdown()

    # Assert
    assert (second.raw_dir / "SOURCE.json").read_bytes() == first_ledger_bytes
    assert second.files == first.files
    second_frame_hashes = {
        p.name: _sha256_file(p)
        for p in sorted((second.raw_dir / "frames").glob("*.png"))
    }
    assert second_frame_hashes == first_frame_hashes


def test_rawcopy_two_run_fixture_lists_both_run_ids(tmp_path: Path) -> None:
    """Two-run export orders frames across both runs and copies both manifests."""
    # Arrange
    from harness.rawcopy import export_raw, verify_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("08")
    run_ids = ["run_0000000000a4", "run_0000000000a5"]
    turn = TakeTurn(storage_root=store)

    # Act
    try:
        raw = export_raw(
            turn,
            spec,
            run_ids,
            storage_root=store,
            dest_root=dest_root,
        )
    finally:
        turn.shutdown()

    # Assert
    ledger = json.loads((raw.raw_dir / "SOURCE.json").read_text(encoding="utf-8"))
    assert ledger["run_ids"] == run_ids
    frame_names = sorted(p.name for p in (raw.raw_dir / "frames").iterdir())
    assert frame_names == ["0000-run_a_frame.png", "0001-run_b_frame.png"]

    a4_manifest = (store / "runs" / "run_0000000000a4" / "manifest.json").read_bytes()
    a5_manifest = (store / "runs" / "run_0000000000a5" / "manifest.json").read_bytes()
    assert (raw.raw_dir / "package.json").read_bytes() == a4_manifest
    assert (raw.raw_dir / "package-run_0000000000a5.json").read_bytes() == a5_manifest

    ledger_paths = {entry["path"] for entry in ledger["files"]}
    assert "package.json" in ledger_paths
    assert "package-run_0000000000a5.json" in ledger_paths
    assert verify_raw(raw.raw_dir, storage_root=store) == []
