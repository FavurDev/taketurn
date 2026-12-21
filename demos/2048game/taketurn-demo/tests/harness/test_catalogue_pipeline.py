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


def test_cuts_build_cut_real_pillow_probe_in_window_and_caption_keys(
    tmp_path: Path,
) -> None:
    """AC-2: Real Pillow cut export probes in window, within budget, with matching caption keys."""
    # Arrange
    from harness.cuts import build_cut
    from harness.rawcopy import export_raw

    store = _copy_store(tmp_path)
    spec = get_spec("01")
    dest_root = tmp_path / "clips" / "cuts"
    turn = TakeTurn(storage_root=store)
    captions = {
        "frame_0": "Clip 01 · step 1/2 · screenshot",
        "frame_1": "Clip 01 · step 2/2 · screenshot",
    }
    stop_reason = "PASSED"

    # Act
    try:
        raw = export_raw(
            turn,
            spec,
            ["run_0000000000a1"],
            storage_root=store,
            dest_root=tmp_path / "clips" / "raw",
        )
        result = build_cut(
            turn,
            spec,
            raw,
            captions,
            stop_reason,
            dest_root=dest_root,
        )
    finally:
        turn.shutdown()

    # Assert
    assert 30_000 <= result.probe.duration_ms <= 90_000
    assert result.probe.bytes <= 15 * 1024 * 1024
    assert result.probe.frames == 2
    assert result.probe.size == (700, 800)
    assert result.audio == "none"
    assert result.github_compatible == (result.probe.bytes <= 5 * 1024 * 1024)
    assert result.webp_path == dest_root / "clip-01.webp"

    for name in (
        "clip-01.webp",
        "clip-01.poster.png",
        "clip-01.export.json",
        "clip-01.captions.json",
    ):
        assert (dest_root / name).is_file(), f"Missing cut artifact: {name}"

    assert result.webp_path.stat().st_size == result.probe.bytes

    sidecar = json.loads((dest_root / "clip-01.export.json").read_text(encoding="utf-8"))
    assert sidecar["schema"] == "taketurn-demo/animation-export/1"
    assert sidecar["decimation"] == 1
    assert set(sidecar["labels"]) == set(captions.keys()) == {"frame_0", "frame_1"}

    captions_bytes = (dest_root / "clip-01.captions.json").read_bytes()
    assert b"\r\n" not in captions_bytes
    captions_payload = json.loads(captions_bytes)
    assert captions_payload["schema"] == "taketurn-demo/captions/1"
    assert captions_payload["clip_id"] == "01"
    assert captions_payload["captions"] == captions
    assert captions_payload["stop_reason"] == "PASSED"
    assert captions_payload["run_ids"] == ["run_0000000000a1"]

    staging_leftovers = [
        entry.name for entry in dest_root.iterdir() if entry.name.startswith(".clip-01.staging-")
    ]
    assert staging_leftovers == []


def test_cuts_tt163_leaves_cuts_dir_unchanged(tmp_path: Path) -> None:
    """AC-3: TT-163 export failure raises CatalogueError(reason='size_budget') and leaves clips/cuts/ unchanged."""
    # Arrange
    import pytest
    from harness.cuts import build_cut
    from harness.errors import CatalogueError
    from harness.rawcopy import export_raw
    from taketurn.errors import AnimationSizeBudgetError

    store = _copy_store(tmp_path)
    spec = get_spec("01")
    real_turn = TakeTurn(storage_root=store)
    try:
        raw = export_raw(
            real_turn,
            spec,
            ["run_0000000000a1"],
            storage_root=store,
            dest_root=tmp_path / "clips" / "raw",
        )
    finally:
        real_turn.shutdown()

    dest_root = tmp_path / "clips" / "cuts"

    class _FailingRuns:
        def export_animation(self, *args: object, **kwargs: object) -> object:
            raise AnimationSizeBudgetError(
                reason="budget_exceeded",
                smallest_bytes=16_000_000,
                max_bytes=15 * 1024 * 1024,
            )

    class _FakeTurn:
        runs = _FailingRuns()

    # Act / Assert
    with pytest.raises(CatalogueError) as exc_info:
        build_cut(
            _FakeTurn(),
            spec,
            raw,
            {"frame_0": "c0", "frame_1": "c1"},
            "PASSED",
            dest_root=dest_root,
        )

    assert exc_info.value.reason == "size_budget"
    assert exc_info.value.tt_code == "TT-163"
    assert exc_info.value.clip_id == "01"
    assert not dest_root.exists() or list(dest_root.iterdir()) == []
    assert not (store / "exports" / "phase-7" / "clip-01" / "clip-01.webp").exists()
