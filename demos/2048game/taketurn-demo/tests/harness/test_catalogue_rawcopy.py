"""Headless TDD unit tests for Phase 7 RawExporter (``harness.rawcopy``).

Covers AC-2, AC-3, and supporting requirements SR-1 through SR-4 from
``registry://pseudocode/phase_7_sprint_1_task_2_code.md``:
- ``export_raw`` failure slugs (CAT-02..CAT-07) and no-partial-directory invariant
- ``SOURCE.json`` schema ``taketurn-demo/raw-source/1``, LF line endings, no absolute paths
- ``package.json`` verbatim manifest copy and operation-order frame naming
- ``verify_raw`` offline and live checks plus ``source_unreadable``
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from taketurn import TakeTurn

from harness.catalogue import get_spec
from harness.errors import CatalogueError

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "phase7"
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:[/\\]")

_EXPECTED_LEDGER_KEYS: list[str] = [
    "schema",
    "clip_id",
    "run_ids",
    "package_status",
    "failure_label",
    "source_commit",
    "platform",
    "backend",
    "files",
    "frame_count",
    "copied_at",
]


def _copy_store(tmp_path: Path) -> Path:
    """Copy the committed Phase 7 fixtures into an isolated tmp_path store."""
    store = tmp_path / "store"
    shutil.copytree(FIXTURES_DIR, store)
    return store


def _iter_strings(obj: object) -> Iterator[str]:
    """Yield every string value nested inside a JSON-decoded structure."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for val in obj.values():
            yield from _iter_strings(val)
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_strings(item)


# ---------------------------------------------------------------------------
# Unit tests — export_raw failure paths and no-partial-dir invariant
# ---------------------------------------------------------------------------


def test_non_passed_unlabelled_raises_and_writes_nothing(tmp_path: Path) -> None:
    """AC-2: Non-passed package without failure_label raises CAT-03 and writes nothing."""
    # Arrange
    from harness.rawcopy import export_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

    # Act & Assert
    try:
        with pytest.raises(CatalogueError) as exc_info:
            export_raw(
                turn,
                spec,
                ["run_0000000000a3"],
                storage_root=store,
                dest_root=dest_root,
                failure_label=None,
            )
    finally:
        turn.shutdown()

    assert exc_info.value.reason == "run_not_passed_unlabelled"
    assert exc_info.value.clip_id == "01"
    assert exc_info.value.run_id == "run_0000000000a3"
    assert not dest_root.exists()


def test_labelled_non_passed_copy_records_failure_label(tmp_path: Path) -> None:
    """Labelled non-passed package exports cleanly and records failure_label in SOURCE.json."""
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
            ["run_0000000000a3"],
            storage_root=store,
            dest_root=dest_root,
            failure_label="F-P6-01",
        )
    finally:
        turn.shutdown()

    # Assert
    ledger = json.loads((raw.raw_dir / "SOURCE.json").read_text(encoding="utf-8"))
    assert ledger["failure_label"] == "F-P6-01"
    assert ledger["package_status"] == {"run_0000000000a3": "failed"}
    assert ledger["frame_count"] == 2
    assert verify_raw(raw.raw_dir) == []


def test_containment_escape_raises_and_leaves_no_partial_dir(tmp_path: Path) -> None:
    """AC-3: Artifact ref escaping storage_root raises CAT-05 and leaves no partial dir."""
    # Arrange
    from harness.rawcopy import export_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    (tmp_path / "outside.png").write_bytes(b"outside-bytes")
    steps_path = store / "runs" / "run_0000000000a1" / "steps.json"
    steps_payload = json.loads(steps_path.read_text(encoding="utf-8"))
    steps_payload["items"][0]["artifact_ref"] = "../../outside.png"
    steps_path.write_text(json.dumps(steps_payload, indent=2) + "\n", encoding="utf-8")

    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

    # Act & Assert
    try:
        with pytest.raises(CatalogueError) as exc_info:
            export_raw(
                turn,
                spec,
                ["run_0000000000a1"],
                storage_root=store,
                dest_root=dest_root,
            )
    finally:
        turn.shutdown()

    assert exc_info.value.reason == "containment_escape"
    assert not dest_root.exists() or list(dest_root.iterdir()) == []


def test_frame_missing_raises_and_leaves_no_partial_dir(tmp_path: Path) -> None:
    """Missing frame artifact raises CAT-04 and leaves no partial dir under dest_root."""
    # Arrange
    from harness.rawcopy import export_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    (store / "runs" / "run_0000000000a1" / "observations" / "op_0001.png").unlink()
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

    # Act & Assert
    try:
        with pytest.raises(CatalogueError) as exc_info:
            export_raw(
                turn,
                spec,
                ["run_0000000000a1"],
                storage_root=store,
                dest_root=dest_root,
            )
    finally:
        turn.shutdown()

    assert exc_info.value.reason == "frame_missing"
    assert not dest_root.exists() or list(dest_root.iterdir()) == []


def test_hash_mismatch_raises_and_removes_staging(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Corrupted copy raises CAT-06 and removes the staging directory under dest_root."""
    # Arrange
    import harness.rawcopy as rawcopy_mod

    real_copy = rawcopy_mod.copy_file

    def _corrupting_copy(source: Path, destination: Path) -> None:
        if destination.name.endswith(".png"):
            destination.write_bytes(b"corrupted")
            return
        real_copy(source, destination)

    monkeypatch.setattr(rawcopy_mod, "copy_file", _corrupting_copy)

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

    # Act & Assert
    try:
        with pytest.raises(CatalogueError) as exc_info:
            rawcopy_mod.export_raw(
                turn,
                spec,
                ["run_0000000000a1"],
                storage_root=store,
                dest_root=dest_root,
            )
    finally:
        turn.shutdown()

    assert exc_info.value.reason == "hash_mismatch"
    assert not (dest_root / "clip-01").exists()
    assert list(dest_root.glob(".clip-01.staging-*")) == []


def test_raw_exists_when_destination_differs(tmp_path: Path) -> None:
    """Re-exporting into a differing destination raises CAT-07 without modifying it."""
    # Arrange
    from harness.rawcopy import export_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

    try:
        raw = export_raw(
            turn,
            spec,
            ["run_0000000000a1"],
            storage_root=store,
            dest_root=dest_root,
        )
        original_ledger_bytes = (raw.raw_dir / "SOURCE.json").read_bytes()

        png_path = store / "runs" / "run_0000000000a1" / "observations" / "op_0001.png"
        png_path.write_bytes(png_path.read_bytes() + b"extra")

        # Act
        with pytest.raises(CatalogueError) as exc_info:
            export_raw(
                turn,
                spec,
                ["run_0000000000a1"],
                storage_root=store,
                dest_root=dest_root,
            )
    finally:
        turn.shutdown()

    # Assert
    assert exc_info.value.reason == "raw_exists"
    assert (raw.raw_dir / "SOURCE.json").read_bytes() == original_ledger_bytes


def test_run_not_found_wraps_tt145(tmp_path: Path) -> None:
    """Absent run ID wraps TT-145 as CatalogueError(reason='run_not_found')."""
    # Arrange
    from harness.rawcopy import export_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

    # Act & Assert
    try:
        with pytest.raises(CatalogueError) as exc_info:
            export_raw(
                turn,
                spec,
                ["run_000000000000"],
                storage_root=store,
                dest_root=dest_root,
            )
    finally:
        turn.shutdown()

    assert exc_info.value.reason == "run_not_found"
    assert exc_info.value.tt_code == "TT-145"
    assert exc_info.value.run_id == "run_000000000000"
    assert not dest_root.exists() or list(dest_root.iterdir()) == []


# ---------------------------------------------------------------------------
# Unit tests — SOURCE.json schema, package.json, and frame naming
# ---------------------------------------------------------------------------


def test_source_json_schema_lf_and_no_absolute_paths(tmp_path: Path) -> None:
    """SOURCE.json uses LF line endings, matches raw-source/1, and has no absolute paths."""
    # Arrange
    from harness.rawcopy import export_raw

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

    raw_bytes = (raw.raw_dir / "SOURCE.json").read_bytes()
    text = raw_bytes.decode("utf-8")
    payload = json.loads(text)

    # Assert
    assert b"\r\n" not in raw_bytes
    assert payload["schema"] == "taketurn-demo/raw-source/1"
    assert list(payload.keys()) == _EXPECTED_LEDGER_KEYS

    store_str = str(store)
    store_posix = store.as_posix()
    for value in _iter_strings(payload):
        assert store_str not in value
        assert store_posix not in value
        assert not _DRIVE_PREFIX_RE.match(value), f"Absolute drive path found: {value!r}"
        assert not value.startswith("/"), f"Absolute POSIX path found: {value!r}"

    for entry in payload["files"]:
        rel_path = entry["path"]
        assert "\\" not in rel_path
        assert not Path(rel_path).is_absolute()
        assert ".." not in Path(rel_path).parts
        assert entry["source_ref"].startswith("runs/")
        assert "\\" not in entry["source_ref"]


def test_package_json_is_verbatim_manifest_bytes(tmp_path: Path) -> None:
    """package.json is a verbatim byte copy of runs/<run_id>/manifest.json."""
    # Arrange
    from harness.rawcopy import export_raw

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
    expected_bytes = (store / "runs" / "run_0000000000a1" / "manifest.json").read_bytes()
    assert (raw.raw_dir / "package.json").read_bytes() == expected_bytes


def test_frames_named_in_operation_order(tmp_path: Path) -> None:
    """Frames are named frames/<NNNN>-<label>.png in operation order."""
    # Arrange
    from harness.rawcopy import export_raw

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
    frame_names = sorted(p.name for p in (raw.raw_dir / "frames").iterdir())
    assert frame_names == ["0000-frame_0.png", "0001-frame_1.png"]
    assert raw.frame_count == 2


# ---------------------------------------------------------------------------
# Unit tests — verify_raw (offline, live, and source_unreadable)
# ---------------------------------------------------------------------------


def test_verify_raw_clean_export_returns_empty(tmp_path: Path) -> None:
    """verify_raw returns an empty list on an untampered raw directory."""
    # Arrange
    from harness.rawcopy import export_raw, verify_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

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

    # Act
    violations = verify_raw(raw.raw_dir)

    # Assert
    assert violations == []


def test_verify_raw_reports_tampered_frame(tmp_path: Path) -> None:
    """verify_raw reports a sha256 violation when a copied frame is tampered."""
    # Arrange
    from harness.rawcopy import export_raw, verify_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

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

    (raw.raw_dir / "frames" / "0000-frame_0.png").write_bytes(b"tampered-bytes")

    # Act
    violations = verify_raw(raw.raw_dir)

    # Assert
    assert violations
    assert any("frames/0000-frame_0.png" in v and "sha256" in v for v in violations)


def test_verify_raw_reports_wrong_frame_count(tmp_path: Path) -> None:
    """verify_raw reports a frame_count violation when SOURCE.json disagrees with frames."""
    # Arrange
    from harness.rawcopy import export_raw, verify_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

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

    source_path = raw.raw_dir / "SOURCE.json"
    payload = json.loads(source_path.read_text(encoding="utf-8"))
    payload["frame_count"] = 99
    source_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    # Act
    violations = verify_raw(raw.raw_dir)

    # Assert
    assert any("frame_count" in v for v in violations)


def test_verify_raw_unreadable_ledger_raises_source_unreadable(tmp_path: Path) -> None:
    """verify_raw raises CatalogueError(reason='source_unreadable') for missing or invalid JSON."""
    # Arrange
    from harness.rawcopy import export_raw, verify_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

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

    source_path = raw.raw_dir / "SOURCE.json"
    source_path.unlink()

    # Act & Assert — missing ledger
    with pytest.raises(CatalogueError) as missing_exc:
        verify_raw(raw.raw_dir)
    assert missing_exc.value.reason == "source_unreadable"

    # Act & Assert — invalid JSON
    source_path.write_text("not json", encoding="utf-8")
    with pytest.raises(CatalogueError) as invalid_exc:
        verify_raw(raw.raw_dir)
    assert invalid_exc.value.reason == "source_unreadable"


def test_verify_raw_live_mode_checks_source_hashes(tmp_path: Path) -> None:
    """verify_raw(storage_root=...) passes on clean store and flags modified source PNGs."""
    # Arrange
    from harness.rawcopy import export_raw, verify_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    turn = TakeTurn(storage_root=store)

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

    # Act & Assert — clean live check
    assert verify_raw(raw.raw_dir, storage_root=store) == []

    # Mutate source PNG in storage
    (store / "runs" / "run_0000000000a1" / "observations" / "op_0001.png").write_bytes(
        b"mutated-source"
    )
    violations = verify_raw(raw.raw_dir, storage_root=store)

    assert any("frames/0000-frame_0.png" in v and "source" in v for v in violations)


# ---------------------------------------------------------------------------
# Phase 7 Sprint 3 Task 3 — caption part copying and ledger recording (AC-1, T6-T7)
# ---------------------------------------------------------------------------


def test_export_raw_copies_caption_parts_and_records_them(tmp_path: Path) -> None:
    """T6 (AC-1): export_raw copies operations.json and steps.json and records them in SOURCE.json."""
    # Arrange
    import hashlib

    from harness.rawcopy import export_raw, verify_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    run_id = "run_0000000000a1"
    turn = TakeTurn(storage_root=store)

    # Act
    try:
        raw = export_raw(
            turn,
            spec,
            [run_id],
            storage_root=store,
            dest_root=dest_root,
        )
    finally:
        turn.shutdown()

    # Assert
    ledger = json.loads((raw.raw_dir / "SOURCE.json").read_text(encoding="utf-8"))
    by_path = {entry["path"]: entry for entry in ledger["files"]}
    for part_name in ("operations.json", "steps.json"):
        copied_path = raw.raw_dir / part_name
        assert copied_path.is_file(), f"Missing copied caption part: {part_name}"
        assert part_name in by_path, f"Missing SOURCE.json ledger entry for {part_name}"
        raw_bytes = copied_path.read_bytes()
        assert by_path[part_name]["sha256"] == hashlib.sha256(raw_bytes).hexdigest()
        assert by_path[part_name]["bytes"] == len(raw_bytes)
    assert verify_raw(raw.raw_dir) == []


def test_export_raw_missing_required_part_raises_run_not_found(tmp_path: Path) -> None:
    """T7 (AC-1): Missing required caption part raises run_not_found (TT-144) with no partial dir."""
    # Arrange
    from harness.rawcopy import export_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    run_id = "run_0000000000a1"
    (store / "runs" / run_id / "operations.json").unlink()
    turn = TakeTurn(storage_root=store)

    # Act
    try:
        with pytest.raises(CatalogueError) as exc_info:
            export_raw(
                turn,
                spec,
                [run_id],
                storage_root=store,
                dest_root=dest_root,
            )
    finally:
        turn.shutdown()

    # Assert
    assert exc_info.value.reason == "run_not_found"
    assert exc_info.value.tt_code == "TT-144"
    assert not (dest_root / "clip-01").exists()


def test_export_raw_normalizes_crlf_caption_parts_to_lf_and_hashes_lf(
    tmp_path: Path,
) -> None:
    """export_raw writes CRLF caption-part sources as LF-only JSON and records LF sha256/bytes."""
    # Arrange
    import hashlib

    from harness.rawcopy import export_raw, verify_raw

    store = _copy_store(tmp_path)
    dest_root = tmp_path / "clips" / "raw"
    spec = get_spec("01")
    run_id = "run_0000000000a1"
    ops_src = store / "runs" / run_id / "operations.json"
    crlf_bytes = ops_src.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8")
    assert b"\r\n" in crlf_bytes
    ops_src.write_bytes(crlf_bytes)

    turn = TakeTurn(storage_root=store)

    # Act
    try:
        raw = export_raw(
            turn,
            spec,
            [run_id],
            storage_root=store,
            dest_root=dest_root,
        )
    finally:
        turn.shutdown()

    # Assert
    exported_ops = raw.raw_dir / "operations.json"
    written_bytes = exported_ops.read_bytes()
    assert b"\r\n" not in written_bytes, "Exported caption part must use LF-only line endings"
    ledger = json.loads((raw.raw_dir / "SOURCE.json").read_text(encoding="utf-8"))
    by_path = {entry["path"]: entry for entry in ledger["files"]}
    assert by_path["operations.json"]["sha256"] == hashlib.sha256(written_bytes).hexdigest()
    assert by_path["operations.json"]["bytes"] == len(written_bytes)
    assert verify_raw(raw.raw_dir) == []
