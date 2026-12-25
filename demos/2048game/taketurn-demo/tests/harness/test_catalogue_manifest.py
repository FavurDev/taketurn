"""Headless TDD unit tests for the Phase 7 ManifestModel (``harness.manifest``).

Covers AC-1 through AC-9 from ``registry://pseudocode/phase_7_sprint_1_task_5_code.md``:
- Render/parse round trip, determinism/LF endings, raw-only pending mode, cell escaping
- Clean validation baselines (full manifest, raw-only with require_watch=False/True)
- Seeded validation violations for every rule (missing key, empty value, 'none' rule,
  bad path, path escape, status contradicting SOURCE.json, failed limitation label,
  duration/size sidecar/window/budget checks, duplicate clip, 11 entries, missing watch,
  watch sha256 mismatch, unreadable SOURCE.json)
- F-P6-01 ``not producible`` sentinel validation and disclosed-gap reporting
- AST no-mutable-containers check, import-surface scan, and SOCIAL_MAX_BYTES preset pin
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from harness.catalogue import CLIP_SPECS, get_spec
from harness.errors import CatalogueError

DEMO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Shared test helpers (local to this module; all files live under tmp_path)
# ---------------------------------------------------------------------------


def _write_raw(
    demo_root: Path,
    clip_id: str,
    *,
    statuses: dict[str, str],
    failure_label: str | None = None,
    frame_count: int = 10,
) -> Path:
    """Write ``clips/raw/clip-NN/SOURCE.json`` under ``demo_root``."""
    raw_dir = demo_root / "clips" / "raw" / f"clip-{clip_id}"
    raw_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "taketurn-demo/raw-source/1",
        "clip_id": clip_id,
        "run_ids": list(statuses.keys()),
        "package_status": dict(statuses),
        "failure_label": failure_label,
        "frame_count": frame_count,
    }
    source_path = raw_dir / "SOURCE.json"
    source_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return source_path


def _write_cut(
    demo_root: Path,
    clip_id: str,
    *,
    size_bytes: int,
    durations_ms: list[int],
    preset: str = "social",
) -> str:
    """Write cut WebP, export sidecar, and captions JSON; return WebP sha256 hex."""
    cuts_dir = demo_root / "clips" / "cuts"
    cuts_dir.mkdir(parents=True, exist_ok=True)

    webp_path = cuts_dir / f"clip-{clip_id}.webp"
    webp_bytes = b"W" * size_bytes
    webp_path.write_bytes(webp_bytes)

    sidecar = {
        "schema": "taketurn-demo/animation-export/1",
        "preset": preset,
        "bytes": size_bytes,
        "durations_ms": list(durations_ms),
        "labels": [f"frame-{i}" for i in range(len(durations_ms))],
    }
    (cuts_dir / f"clip-{clip_id}.export.json").write_text(
        json.dumps(sidecar, indent=2) + "\n",
        encoding="utf-8",
    )
    (cuts_dir / f"clip-{clip_id}.captions.json").write_text(
        json.dumps({"captions": []}, indent=2) + "\n",
        encoding="utf-8",
    )
    return hashlib.sha256(webp_bytes).hexdigest()


def _write_watch(
    demo_root: Path,
    clip_id: str,
    *,
    cut_sha256: str,
    clip: str | None = None,
) -> Path:
    """Write ``clips/watch/clip-NN.md`` with a YAML-style front-matter block."""
    watch_dir = demo_root / "clips" / "watch"
    watch_dir.mkdir(parents=True, exist_ok=True)
    watch_path = watch_dir / f"clip-{clip_id}.md"
    content = (
        "---\n"
        f"clip: {clip if clip is not None else clip_id}\n"
        f"cut_sha256: {cut_sha256}\n"
        "reviewer: test-reviewer\n"
        "date: 2026-12-21\n"
        "watched: yes\n"
        "verdict: pass\n"
        "defects: none\n"
        "notes: ok\n"
        "---\n"
    )
    watch_path.write_text(content, encoding="utf-8")
    return watch_path


def _facts(demo_root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build ``(raws, cuts, watches)`` fact mappings matching ``demo_root``."""
    from harness.manifest import CutFacts, RawFacts, WatchFacts

    raws: dict[str, RawFacts] = {}
    cuts: dict[str, CutFacts] = {}
    watches: dict[str, WatchFacts] = {}

    for spec in CLIP_SPECS:
        cid = spec.clip_id
        source_path = demo_root / "clips" / "raw" / f"clip-{cid}" / "SOURCE.json"
        if source_path.is_file():
            src = json.loads(source_path.read_text(encoding="utf-8"))
            raws[cid] = RawFacts(
                clip_id=cid,
                run_ids=tuple(src["run_ids"]),
                package_status=tuple(src["package_status"].items()),
                failure_label=src["failure_label"],
                raw_path=f"clips/raw/clip-{cid}",
                frame_count=int(src["frame_count"]),
            )
        sidecar_path = demo_root / "clips" / "cuts" / f"clip-{cid}.export.json"
        if sidecar_path.is_file():
            sc = json.loads(sidecar_path.read_text(encoding="utf-8"))
            cuts[cid] = CutFacts(
                clip_id=cid,
                cut_path=f"clips/cuts/clip-{cid}.webp",
                captions_path=f"clips/cuts/clip-{cid}.captions.json",
                preset=str(sc["preset"]),
                duration_ms=sum(int(d) for d in sc["durations_ms"]),
                bytes=int(sc["bytes"]),
            )
        watch_path = demo_root / "clips" / "watch" / f"clip-{cid}.md"
        if watch_path.is_file():
            watches[cid] = WatchFacts(
                clip_id=cid,
                watch_path=f"clips/watch/clip-{cid}.md",
            )
    return raws, cuts, watches


def _valid_tree(tmp_path: Path) -> Path:
    """Create a complete, valid 12-clip tree under ``tmp_path``."""
    for spec in CLIP_SPECS:
        cid = spec.clip_id
        _write_raw(
            tmp_path,
            cid,
            statuses={f"run_{cid}_raw": "passed"},
            failure_label=None,
            frame_count=10,
        )
        sha = _write_cut(
            tmp_path,
            cid,
            size_bytes=2_000_000,
            durations_ms=[15_000, 15_000, 15_000],
            preset="social",
        )
        _write_watch(tmp_path, cid, cut_sha256=sha)
    return tmp_path


def _render_valid(demo_root: Path) -> str:
    """Render the manifest for all 12 clips from ``demo_root``."""
    from harness.manifest import render_manifest

    raws, cuts, watches = _facts(demo_root)
    return render_manifest(CLIP_SPECS, raws, cuts, watches)


def _replace_field(text: str, clip_id: str, key: str, new_value: str | None) -> str:
    """Rewrite or remove one ``| Key | Value |`` row inside ``## Clip NN``."""
    lines = text.splitlines(keepends=True)
    header_prefix = f"## Clip {clip_id} \u2014 "
    in_section = False
    replaced = False
    out: list[str] = []

    for line in lines:
        if line.startswith("## "):
            in_section = line.startswith(header_prefix)
        if in_section and line.startswith(f"| {key} |"):
            replaced = True
            if new_value is not None:
                out.append(f"| {key} | {new_value} |\n")
            continue
        out.append(line)

    assert replaced, f"Field {key!r} not found in section for clip {clip_id}"
    return "".join(out)


def _drop_section(text: str, clip_id: str) -> str:
    """Remove the ``## Clip NN — ...`` section from rendered manifest text."""
    lines = text.splitlines(keepends=True)
    header_prefix = f"## Clip {clip_id} \u2014 "
    skipping = False
    dropped = False
    out: list[str] = []

    for line in lines:
        if line.startswith("## "):
            if line.startswith(header_prefix):
                skipping = True
                dropped = True
                if out and out[-1] == "\n":
                    out.pop()
                continue
            skipping = False
        if not skipping:
            out.append(line)

    assert dropped, f"Section for clip {clip_id} not found"
    return "".join(out)


@pytest.fixture
def demo_root(tmp_path: Path) -> Path:
    """Provide a complete valid 12-clip demo tree under ``tmp_path``."""
    return _valid_tree(tmp_path)


# ---------------------------------------------------------------------------
# Unit tests — rendering and round trip
# ---------------------------------------------------------------------------


def test_render_parse_round_trip_full(demo_root: Path) -> None:
    """AC-4: render_manifest -> parse_manifest preserves all 12 entries and fields."""
    # Arrange
    from harness.manifest import parse_manifest

    text = _render_valid(demo_root)
    spec01 = get_spec("01")

    # Act
    entries = parse_manifest(text)

    # Assert
    assert len(entries) == 12
    assert [e.clip_id for e in entries] == [f"{i:02d}" for i in range(1, 13)]
    clip01 = entries[0]
    assert clip01.get("Script") == spec01.script_module
    assert clip01.get("Command") == spec01.command
    assert clip01.get("Expected exit") == "0"
    assert clip01.get("Run ID(s)") == "run_01_raw"
    assert clip01.get("Status") == "passed"
    assert clip01.get("Platform/backend") == "windows/win32"
    assert clip01.get("Raw path") == "clips/raw/clip-01"
    assert clip01.get("Cut path") == "clips/cuts/clip-01.webp"
    assert clip01.get("Captions") == "clips/cuts/clip-01.captions.json"
    assert clip01.get("Preset") == "social"
    assert clip01.get("Duration (s)") == "45.0"
    assert clip01.get("Size (bytes)") == "2000000"
    assert clip01.get("Evidence") == "clips/raw/clip-01/SOURCE.json"
    assert clip01.get("Hand edits") == spec01.hand_edits
    assert clip01.get("Known limitations") == "none"
    assert clip01.get("Watch record") == "clips/watch/clip-01.md"


def test_render_is_deterministic_and_lf(demo_root: Path) -> None:
    """AC-6: Repeated renders are byte-identical, LF-only, with one trailing LF."""
    # Arrange
    from harness.manifest import render_manifest

    raws, cuts, watches = _facts(demo_root)

    # Act
    first = render_manifest(CLIP_SPECS, raws, cuts, watches)
    second = render_manifest(CLIP_SPECS, raws, cuts, watches)

    # Assert
    assert first == second
    assert "\r" not in first
    assert first.endswith("\n")
    assert not first.endswith("\n\n")


def test_render_raw_only_reports_pending(demo_root: Path) -> None:
    """AC-5: Raw-only rendering omits cut/watch keys and reports Status pending."""
    # Arrange
    from harness.manifest import parse_manifest, render_manifest

    raws, _, _ = _facts(demo_root)

    # Act
    text = render_manifest(CLIP_SPECS, raws, {}, {})
    entries = parse_manifest(text)

    # Assert
    clip01 = entries[0]
    assert clip01.get("Status") == "pending"
    assert clip01.get("Cut path") is None
    assert clip01.get("Captions") is None
    assert clip01.get("Preset") is None
    assert clip01.get("Duration (s)") is None
    assert clip01.get("Size (bytes)") is None
    assert clip01.get("Watch record") is None
    summary_lines = [line for line in text.splitlines() if line.startswith("| 01 |")]
    assert len(summary_lines) == 1
    assert summary_lines[0].endswith("| pending |")


def test_render_sentinel_for_zero_frame_failed_fp601(demo_root: Path) -> None:
    """Sentinel is emitted only for zero-frame failed F-P6-01 raw with no cut."""
    # Arrange
    from harness.manifest import NOT_PRODUCIBLE_SENTINEL, parse_manifest, render_manifest

    _write_raw(
        demo_root,
        "02",
        statuses={"run_02_raw": "failed"},
        failure_label="F-P6-01",
        frame_count=0,
    )
    raws, cuts, watches = _facts(demo_root)
    cuts.pop("02", None)

    # Act
    entries = parse_manifest(render_manifest(CLIP_SPECS, raws, cuts, watches))

    # Assert
    clip02 = entries[1]
    assert clip02.get("Status") == "failed"
    assert clip02.get("Cut path") == NOT_PRODUCIBLE_SENTINEL
    assert "F-P6-01" in (clip02.get("Known limitations") or "")
    assert clip02.get("Duration (s)") is None


def test_render_missing_raw_facts_raises_source_unreadable(demo_root: Path) -> None:
    """Missing RawFacts raises CatalogueError(reason='source_unreadable')."""
    # Arrange
    from harness.manifest import render_manifest

    raws, cuts, watches = _facts(demo_root)
    raws.pop("05")

    # Act
    with pytest.raises(CatalogueError) as exc_info:
        render_manifest(CLIP_SPECS, raws, cuts, watches)

    # Assert
    assert exc_info.value.reason == "source_unreadable"
    assert exc_info.value.clip_id == "05"


def test_render_escapes_pipe_and_newline_in_command(demo_root: Path) -> None:
    """Pipe and newline characters in Command are escaped and round-tripped."""
    # Arrange
    from harness.manifest import parse_manifest, render_manifest

    raws, cuts, watches = _facts(demo_root)
    modified_spec01 = dataclasses.replace(CLIP_SPECS[0], command="a | b\nc")
    specs = (modified_spec01, *CLIP_SPECS[1:])

    # Act
    text = render_manifest(specs, raws, cuts, watches)
    entries = parse_manifest(text)

    # Assert
    assert r"a \| b<br>c" in text
    assert entries[0].get("Command") == "a | b\nc"


# ---------------------------------------------------------------------------
# Unit tests — clean baselines
# ---------------------------------------------------------------------------


def test_validate_clean_manifest_returns_no_violations(demo_root: Path) -> None:
    """A complete valid manifest validates with zero violations."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    entries = parse_manifest(_render_valid(demo_root))

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert violations == []


def test_validate_raw_only_manifest_passes_with_require_watch_false(
    demo_root: Path,
) -> None:
    """AC-5: Raw-only manifest validates clean when require_watch=False."""
    # Arrange
    from harness.manifest import parse_manifest, render_manifest, validate_manifest

    raws, _, _ = _facts(demo_root)
    entries = parse_manifest(render_manifest(CLIP_SPECS, raws, {}, {}))

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=False)

    # Assert
    assert violations == []


def test_validate_raw_only_manifest_fails_with_require_watch_true(
    demo_root: Path,
) -> None:
    """Raw-only manifest reports missing watch record for all 12 clips when required."""
    # Arrange
    from harness.manifest import parse_manifest, render_manifest, validate_manifest

    raws, _, _ = _facts(demo_root)
    entries = parse_manifest(render_manifest(CLIP_SPECS, raws, {}, {}))

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert len(violations) == 12
    for idx, violation in enumerate(violations, start=1):
        assert f"clip {idx:02d}" in violation
        assert "missing watch record" in violation


# ---------------------------------------------------------------------------
# Unit tests — seeded violations (one per rule)
# ---------------------------------------------------------------------------


def test_missing_key_reported(demo_root: Path) -> None:
    """AC-7: Removing a required key reports missing key naming the clip."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(_render_valid(demo_root), "03", "Preset", None)
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 03" in v and "missing key Preset" in v for v in violations)


def test_empty_value_reported(demo_root: Path) -> None:
    """AC-7: Setting a field value to empty string reports empty value naming the clip."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(_render_valid(demo_root), "04", "Script", "")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 04" in v and "empty value for Script" in v for v in violations)


def test_none_only_valid_for_hand_edits_and_limitations(demo_root: Path) -> None:
    """AC-7: Literal 'none' outside Hand edits / Known limitations is rejected."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(_render_valid(demo_root), "06", "Preset", "none")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 06" in v and "invalid value 'none' for Preset" in v for v in violations)


def test_bad_path_reported(demo_root: Path) -> None:
    """AC-7: An unresolvable path reports path does not resolve naming the clip."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(_render_valid(demo_root), "07", "Raw path", "clips/raw/clip-99")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 07" in v and "path does not resolve" in v for v in violations)


def test_path_escape_reported(demo_root: Path) -> None:
    """AC-7: A path escaping demo_root reports path escapes demo root."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(_render_valid(demo_root), "07", "Raw path", "../outside")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 07" in v and "path escapes demo root" in v for v in violations)


def test_status_passed_contradicts_source_failed(demo_root: Path) -> None:
    """AC-1: Status passed contradicting failed SOURCE.json reports violation naming clip."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    _write_raw(
        demo_root,
        "02",
        statuses={"run_02_raw": "failed"},
        failure_label="F-P6-01",
        frame_count=3,
    )
    text = _replace_field(_render_valid(demo_root), "02", "Status", "passed")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 02" in v and "contradicts SOURCE.json" in v for v in violations)


def test_failed_status_requires_limitation_label(demo_root: Path) -> None:
    """AC-7: Failed status without its failure_label in Known limitations is rejected."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    _write_raw(
        demo_root,
        "02",
        statuses={"run_02_raw": "failed"},
        failure_label="F-P6-01",
        frame_count=3,
    )
    text = _replace_field(_render_valid(demo_root), "02", "Known limitations", "none")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 02" in v and "failed status requires" in v for v in violations)


def test_duration_mismatch_reported(demo_root: Path) -> None:
    """AC-7: Duration disagreeing with sidecar durations_ms reports mismatch."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(_render_valid(demo_root), "01", "Duration (s)", "44.0")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 01" in v and "duration does not match sidecar" in v for v in violations)


def test_duration_outside_window_reported(demo_root: Path) -> None:
    """AC-7: Duration outside the ClipSpec [min_seconds, max_seconds] window is rejected."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    sha = _write_cut(
        demo_root,
        "01",
        size_bytes=2_000_000,
        durations_ms=[5_000],
        preset="social",
    )
    _write_watch(demo_root, "01", cut_sha256=sha)
    entries = parse_manifest(_render_valid(demo_root))

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 01" in v and "outside window [30, 90]" in v for v in violations)


def test_size_over_budget_reported(demo_root: Path) -> None:
    """AC-7: Cut size exceeding SOCIAL_MAX_BYTES reports preset budget violation."""
    # Arrange
    from harness.manifest import SOCIAL_MAX_BYTES, parse_manifest, validate_manifest

    over_budget = SOCIAL_MAX_BYTES + 1
    sha = _write_cut(
        demo_root,
        "01",
        size_bytes=over_budget,
        durations_ms=[15_000, 15_000, 15_000],
        preset="social",
    )
    _write_watch(demo_root, "01", cut_sha256=sha)
    entries = parse_manifest(_render_valid(demo_root))

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 01" in v and "exceeds preset budget" in v for v in violations)


def test_size_mismatch_sidecar_reported(demo_root: Path) -> None:
    """AC-7: Declared Size (bytes) disagreeing with sidecar reports mismatch."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(_render_valid(demo_root), "01", "Size (bytes)", "2000001")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 01" in v and "size does not match sidecar" in v for v in violations)


def test_duplicate_clip_reported(demo_root: Path) -> None:
    """AC-2: Duplicate clip section reports manifest duplicate clip violation."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _render_valid(demo_root)
    marker = "## Clip 01 \u2014 "
    start = text.index(marker)
    end = text.index("## Clip 02 \u2014 ", start)
    dup_text = text + "\n" + text[start:end].rstrip("\n") + "\n"
    entries = parse_manifest(dup_text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("manifest: duplicate clip 01" in v for v in violations)


def test_eleven_entries_reported(demo_root: Path) -> None:
    """AC-2: A manifest with 11 entries reports expected 12 entries, found 11."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _drop_section(_render_valid(demo_root), "12")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("manifest: expected 12 entries, found 11" in v for v in violations)


def test_missing_watch_record_reported(demo_root: Path) -> None:
    """AC-7: Missing watch file on disk reports missing watch record when required."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    entries = parse_manifest(_render_valid(demo_root))
    (demo_root / "clips" / "watch" / "clip-10.md").unlink()

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 10" in v and "missing watch record" in v for v in violations)


def test_watch_sha_mismatch_reported(demo_root: Path) -> None:
    """AC-7: Modified cut bytes disagreeing with watch cut_sha256 reports mismatch."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    entries = parse_manifest(_render_valid(demo_root))
    cut_path = demo_root / "clips" / "cuts" / "clip-11.webp"
    cut_path.write_bytes(b"X" * 2_000_000)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 11" in v and "watch cut_sha256 mismatch" in v for v in violations)


def test_source_unreadable_reported(demo_root: Path) -> None:
    """AC-7: Missing SOURCE.json reports SOURCE.json unreadable without raising."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    entries = parse_manifest(_render_valid(demo_root))
    (demo_root / "clips" / "raw" / "clip-09" / "SOURCE.json").unlink()

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert any("clip 09" in v and "SOURCE.json unreadable" in v for v in violations)


# ---------------------------------------------------------------------------
# Unit tests — sentinel (AC-3)
# ---------------------------------------------------------------------------


def _render_sentinel_clip02(demo_root: Path) -> str:
    """Render a valid manifest where clip 02 is an accepted F-P6-01 sentinel."""
    from harness.manifest import render_manifest

    _write_raw(
        demo_root,
        "02",
        statuses={"run_02_raw": "failed"},
        failure_label="F-P6-01",
        frame_count=0,
    )
    raws, cuts, watches = _facts(demo_root)
    cuts.pop("02", None)
    watches.pop("02", None)
    return render_manifest(CLIP_SPECS, raws, cuts, watches)


def test_sentinel_rejected_without_failed_status(demo_root: Path) -> None:
    """AC-3: Sentinel with Status passed is rejected and not reported as a gap."""
    # Arrange
    from harness.manifest import disclosed_gaps, parse_manifest, validate_manifest

    text = _replace_field(_render_sentinel_clip02(demo_root), "02", "Status", "passed")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=False)
    gaps = disclosed_gaps(entries)

    # Assert
    assert any("clip 02" in v and "sentinel requires Status failed" in v for v in violations)
    assert gaps == ()


def test_sentinel_rejected_without_fp601_limitation(demo_root: Path) -> None:
    """AC-3: Sentinel without an F-P6-01 limitation is rejected."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(_render_sentinel_clip02(demo_root), "02", "Known limitations", "none")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=False)

    # Assert
    assert any(
        "clip 02" in v and "sentinel requires an F-P6-01 limitation" in v for v in violations
    )


def test_sentinel_accepted_and_reported_as_gap(demo_root: Path) -> None:
    """AC-3: Valid sentinel produces no clip violation and is reported as a gap."""
    # Arrange
    from harness.manifest import disclosed_gaps, parse_manifest, validate_manifest

    entries = parse_manifest(_render_sentinel_clip02(demo_root))

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=False)
    gaps = disclosed_gaps(entries)

    # Assert
    assert not any("clip 02" in v for v in violations)
    assert len(gaps) == 1
    assert "clip 02" in gaps[0]
    assert "disclosed gap" in gaps[0]
    assert entries[1].get("Status") != "passed"


def test_sentinel_exempt_from_watch_when_required(demo_root: Path) -> None:
    """AC-3: Accepted sentinel entry is exempt from require_watch=True."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    entries = parse_manifest(_render_sentinel_clip02(demo_root))

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=True)

    # Assert
    assert not any("clip 02" in v for v in violations)
    assert not any("clip 02" in v and "missing watch record" in v for v in violations)


def test_sentinel_malformed_text_rejected(demo_root: Path) -> None:
    """AC-3: Altered sentinel text is rejected as malformed."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(
        _render_sentinel_clip02(demo_root),
        "02",
        "Cut path",
        "not producible \u2014 TT-162 (F-P6-01)",
    )
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=False)

    # Assert
    assert any("clip 02" in v and "sentinel text malformed" in v for v in violations)


# ---------------------------------------------------------------------------
# Unit tests — structure and pins
# ---------------------------------------------------------------------------


def test_no_module_level_mutable_containers() -> None:
    """AC-8: harness/manifest.py contains no module-level mutable container."""
    # Arrange
    import harness.manifest  # noqa: F401

    manifest_path = DEMO_ROOT / "harness" / "manifest.py"
    source = manifest_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(manifest_path))
    forbidden_types = (
        ast.List,
        ast.Dict,
        ast.Set,
        ast.ListComp,
        ast.DictComp,
        ast.SetComp,
    )
    forbidden_calls = {"list", "dict", "set"}

    # Act
    violations: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for node in ast.walk(stmt):
            if isinstance(node, forbidden_types):
                violations.append(f"line {node.lineno}: {type(node).__name__}")
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in forbidden_calls
            ):
                violations.append(f"line {node.lineno}: call {node.func.id}()")

    # Assert
    assert violations == [], f"Mutable containers at module level: {violations}"


def test_manifest_module_imports_only_stdlib_and_harness() -> None:
    """AC-8: harness/manifest.py imports only stdlib, harness.catalogue, harness.errors."""
    # Arrange
    import harness.manifest  # noqa: F401

    manifest_path = DEMO_ROOT / "harness" / "manifest.py"
    source = manifest_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(manifest_path))
    allowed_project = {"harness.catalogue", "harness.errors"}

    # Act
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.append(node.module)

    # Assert
    for mod in imported:
        top = mod.split(".", maxsplit=1)[0]
        assert not mod.startswith("taketurn"), f"Forbidden taketurn import: {mod}"
        assert not mod.startswith("harness._"), f"Forbidden private harness import: {mod}"
        assert (
            top in sys.stdlib_module_names or mod in allowed_project
        ), f"Unexpected import in harness/manifest.py: {mod}"


def test_social_max_bytes_matches_preset() -> None:
    """AC-9: SOCIAL_MAX_BYTES equals taketurn.media.get_preset('social').max_bytes."""
    # Arrange
    from harness.manifest import SOCIAL_MAX_BYTES

    media = importlib.import_module("taketurn.media")

    # Act
    budget = media.get_preset("social").max_bytes

    # Assert
    assert budget == SOCIAL_MAX_BYTES


# ---------------------------------------------------------------------------
# Phase 7 Sprint 2 Task 2 — committed manifest, watch records, and driver tests
# ---------------------------------------------------------------------------

_SOURCED_CLIP_IDS: tuple[str, ...] = tuple(f"{i:02d}" for i in range(1, 10))
_UNSOURCED_CLIP_IDS: tuple[str, ...] = ("10", "11", "12")
_ALLOWED_WATCH_VERDICTS: tuple[str, ...] = (
    "accepted",
    "accepted_with_limitations",
    "rejected",
)
_WATCH_FRONT_MATTER_KEYS: tuple[str, ...] = (
    "clip",
    "cut_sha256",
    "reviewer",
    "date",
    "watched",
    "verdict",
    "defects",
    "notes",
)


def _normalize_lf(text: str) -> str:
    """Normalize CRLF/CR line endings to LF for deterministic comparison."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _write_driver_raw(
    demo_root: Path,
    clip_id: str,
    *,
    statuses: dict[str, str],
    failure_label: str | None = None,
    frame_count: int = 10,
) -> Path:
    """Write a complete ``RawSource.from_dict``-compatible ``SOURCE.json``."""
    raw_dir = demo_root / "clips" / "raw" / f"clip-{clip_id}"
    raw_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "taketurn-demo/raw-source/1",
        "clip_id": clip_id,
        "run_ids": list(statuses.keys()),
        "package_status": dict(statuses),
        "failure_label": failure_label,
        "source_commit": None,
        "platform": "windows",
        "backend": "win32",
        "files": [],
        "frame_count": frame_count,
        "copied_at": "2026-12-21T00:00:00Z",
    }
    source_path = raw_dir / "SOURCE.json"
    source_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return source_path


def test_committed_manifest_is_consistent() -> None:
    """T1 (AC-2, AC-3): Committed manifest validates for 01-09 and matches re-render."""
    # Arrange
    from harness.manifest import parse_manifest, render_manifest, validate_manifest
    from scripts.build_clip_catalogue import (
        _collect_manifest_facts,
        _manifest_specs_to_render,
    )

    manifest_path = DEMO_ROOT / "clips" / "MANIFEST.md"
    assert manifest_path.is_file(), f"Committed manifest missing: {manifest_path}"
    committed_text = manifest_path.read_text(encoding="utf-8")
    entries = parse_manifest(committed_text)
    present_ids = [entry.clip_id for entry in entries]
    expected_ids = [spec.clip_id for spec in CLIP_SPECS]
    missing_ids = [cid for cid in expected_ids if cid not in present_ids]

    # Act
    violations = validate_manifest(entries, DEMO_ROOT, require_watch=True)
    raws, cuts, watches = _collect_manifest_facts(DEMO_ROOT)
    sourced_specs = _manifest_specs_to_render(CLIP_SPECS, raws, cuts)
    re_rendered = render_manifest(sourced_specs, raws, cuts, watches)

    # Assert (AC-2)
    assert present_ids == list(
        _SOURCED_CLIP_IDS
    ), f"Expected committed manifest entries {_SOURCED_CLIP_IDS}, got {present_ids}"
    assert missing_ids == list(
        _UNSOURCED_CLIP_IDS
    ), f"Expected missing clip ids {_UNSOURCED_CLIP_IDS}, got {missing_ids}"
    expected_count_violation = "manifest: expected 12 entries, found 9"
    for violation in violations:
        if violation == expected_count_violation:
            continue
        assert violation.startswith("clip "), f"Unexpected manifest violation: {violation}"
        clip_token = violation.split()[1].rstrip(":")
        assert (
            clip_token in _UNSOURCED_CLIP_IDS
        ), f"Violation outside unsourced clips 10-12: {violation}"
    for cid in present_ids:
        assert not any(
            v.startswith(f"clip {cid}:") for v in violations
        ), f"Unexpected violation for sourced clip {cid}: {violations}"

    # Assert (AC-3)
    assert _normalize_lf(committed_text) == _normalize_lf(
        re_rendered
    ), "Committed clips/MANIFEST.md drifted from re-rendered output"


def test_committed_watch_records_match_cut_sha256() -> None:
    """T2 (AC-1): Watch records 01-09 parse, match cut sha256, and populate all fields."""
    # Arrange
    from harness.manifest import parse_watch_record

    # Act & Assert
    for cid in _SOURCED_CLIP_IDS:
        watch_path = DEMO_ROOT / "clips" / "watch" / f"clip-{cid}.md"
        cut_path = DEMO_ROOT / "clips" / "cuts" / f"clip-{cid}.webp"
        assert watch_path.is_file(), f"clip {cid}: missing watch record {watch_path}"
        assert cut_path.is_file(), f"clip {cid}: missing committed cut {cut_path}"

        record = parse_watch_record(watch_path.read_text(encoding="utf-8"))
        assert record is not None, f"clip {cid}: watch record front matter unreadable"
        digest = hashlib.sha256(cut_path.read_bytes()).hexdigest()

        assert (
            record.clip == cid
        ), f"clip {cid}: watch record clip={record.clip!r} (reviewer={record.reviewer!r})"
        assert record.cut_sha256 == digest, (
            f"clip {cid}: watch cut_sha256 mismatch "
            f"(record={record.cut_sha256!r}, actual={digest!r}, reviewer={record.reviewer!r})"
        )
        assert record.reviewer.strip(), f"clip {cid}: watch record reviewer is empty"
        assert record.date.strip(), f"clip {cid}: watch record date is empty"
        assert (
            f"clips/cuts/clip-{cid}.webp" in record.watched.strip()
        ), f"clip {cid}: watch record watched={record.watched!r} missing cut path"
        assert (
            record.verdict.strip() in _ALLOWED_WATCH_VERDICTS
        ), f"clip {cid}: unexpected verdict={record.verdict!r}"
        assert record.defects.strip(), f"clip {cid}: watch record defects is empty"
        assert record.notes.strip(), f"clip {cid}: watch record notes is empty"


@pytest.mark.xfail(
    strict=True,
    reason=(
        "ENVIRONMENT_LIMITED:display - F-P7-01 clip 10 has no RunPackage; F-P7-02 clips "
        "11/12 have no retained packages until live desktop sourcing completes"
    ),
)
def test_full_twelve_entry_rule_is_expected_failure() -> None:
    """T3 (AC-4): Full 12-entry rule is a strict xfail citing F-P7-01/F-P7-02."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = (DEMO_ROOT / "clips" / "MANIFEST.md").read_text(encoding="utf-8")
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, DEMO_ROOT, require_watch=True)

    # Assert
    assert len(entries) == len(CLIP_SPECS)
    assert violations == []


def test_manifest_driver_renders_only_sourced_specs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T4 (AC-2): Driver renders 01-09 only, exits 1 with count violation, skips 10-12."""
    # Arrange
    from harness.cuts import WebpProbeResult
    from harness.manifest import parse_manifest
    from scripts import build_clip_catalogue

    for cid in _SOURCED_CLIP_IDS:
        _write_driver_raw(
            tmp_path,
            cid,
            statuses={f"run_{cid}": "passed"},
            failure_label=None,
            frame_count=10,
        )
        sha = _write_cut(
            tmp_path,
            cid,
            size_bytes=2_000_000,
            durations_ms=[15_000, 15_000, 15_000],
            preset="social",
        )
        _write_watch(tmp_path, cid, cut_sha256=sha)

    # Clip 10 has a raw SOURCE.json but no built cut; clips 11-12 have neither.
    _write_driver_raw(
        tmp_path,
        "10",
        statuses={"run_10": "passed"},
        failure_label=None,
        frame_count=10,
    )

    monkeypatch.setattr(
        build_clip_catalogue,
        "probe_webp",
        lambda path: WebpProbeResult(
            frames=3,
            duration_ms=45_000,
            bytes=path.stat().st_size,
            size=(700, 800),
        ),
    )

    # Act
    code = build_clip_catalogue.main(["manifest", "--all"], demo_root=tmp_path)
    captured = capsys.readouterr()

    # Assert
    assert code == 1, f"Expected EXIT_VIOLATIONS (1) after driver adaptation, got {code}"
    manifest_path = tmp_path / "clips" / "MANIFEST.md"
    assert manifest_path.is_file()
    entries = parse_manifest(manifest_path.read_text(encoding="utf-8"))
    assert [entry.clip_id for entry in entries] == list(_SOURCED_CLIP_IDS)
    assert "CATALOGUE=09 STEP=manifest STATUS=violations REASON=manifest" in captured.out
    assert "CATALOGUE=10 STEP=manifest" not in captured.out
    assert "clip 10: no built cut" in captured.err
    assert "manifest: expected 12 entries, found 9" in captured.err


def test_collect_manifest_facts_skips_unsourced_spec(tmp_path: Path) -> None:
    """T5 (AC-2): _collect_manifest_facts skips specs without SOURCE.json."""
    # Arrange
    from scripts.build_clip_catalogue import _collect_manifest_facts

    for cid in _SOURCED_CLIP_IDS:
        _write_driver_raw(
            tmp_path,
            cid,
            statuses={f"run_{cid}": "passed"},
            failure_label=None,
            frame_count=10,
        )

    # Act
    raws, cuts, watches = _collect_manifest_facts(tmp_path)

    # Assert
    assert sorted(raws) == list(_SOURCED_CLIP_IDS)
    assert all(cid not in raws for cid in _UNSOURCED_CLIP_IDS)
    assert cuts == {}
    assert watches == {}


def test_collect_manifest_facts_malformed_source_still_raises(tmp_path: Path) -> None:
    """T6 (AC-2): Present-but-malformed SOURCE.json mapping still raises."""
    # Arrange
    from scripts.build_clip_catalogue import _collect_manifest_facts

    raw_dir = tmp_path / "clips" / "raw" / "clip-01"
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "SOURCE.json").write_text(
        json.dumps({"schema": "taketurn-demo/raw-source/1"}) + "\n",
        encoding="utf-8",
    )

    # Act & Assert
    with pytest.raises((CatalogueError, KeyError, TypeError, ValueError, AssertionError)):
        _collect_manifest_facts(tmp_path)


def test_manifest_driver_no_sourced_clips_exits_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T7 (AC-2): manifest --all with zero sourced clips exits 2 and writes no file."""
    # Arrange
    from scripts.build_clip_catalogue import main

    # Act
    code = main(["manifest", "--all"], demo_root=tmp_path)
    captured = capsys.readouterr()

    # Assert
    assert code == 2
    assert "REASON=source_unreadable" in captured.out
    assert not (tmp_path / "clips" / "MANIFEST.md").exists()


def test_manifest_driver_clip_unsourced_exits_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T8 (AC-2): manifest --clip 10 when clip 10 is unsourced exits 2."""
    # Arrange
    from scripts.build_clip_catalogue import main

    for cid in _SOURCED_CLIP_IDS:
        _write_driver_raw(
            tmp_path,
            cid,
            statuses={f"run_{cid}": "passed"},
            failure_label=None,
            frame_count=10,
        )

    # Act
    code = main(["manifest", "--clip", "10"], demo_root=tmp_path)
    captured = capsys.readouterr()

    # Assert
    assert code == 2
    assert "REASON=source_unreadable" in captured.out
    assert not (tmp_path / "clips" / "MANIFEST.md").exists()


def test_committed_manifest_has_no_entry_for_clips_10_to_12() -> None:
    """T9 (AC-2): Committed manifest has entries 01-09 and no placeholder for 10-12."""
    # Arrange
    from harness.manifest import NOT_PRODUCIBLE_SENTINEL, parse_manifest

    text = (DEMO_ROOT / "clips" / "MANIFEST.md").read_text(encoding="utf-8")
    entries = parse_manifest(text)

    # Act
    ids = {entry.clip_id for entry in entries}

    # Assert
    assert ids == set(
        _SOURCED_CLIP_IDS
    ), f"Expected committed manifest clip ids {_SOURCED_CLIP_IDS}, got {sorted(ids)}"
    for cid in _UNSOURCED_CLIP_IDS:
        assert cid not in ids
        assert f"## Clip {cid}" not in text
    assert NOT_PRODUCIBLE_SENTINEL not in text


def test_committed_watch_record_front_matter_is_single_line() -> None:
    """T10 (AC-1): Watch record front matter uses single-line key: value pairs."""
    # Arrange
    from harness.manifest import parse_watch_record

    # Act & Assert
    for cid in _SOURCED_CLIP_IDS:
        watch_path = DEMO_ROOT / "clips" / "watch" / f"clip-{cid}.md"
        assert watch_path.is_file(), f"clip {cid}: missing watch record {watch_path}"
        text = watch_path.read_text(encoding="utf-8")
        lines = _normalize_lf(text).splitlines()
        assert (
            lines and lines[0].strip() == "---"
        ), f"clip {cid}: watch record must begin with '---'"
        closing_idx = next(
            (idx for idx in range(1, len(lines)) if lines[idx].strip() == "---"),
            None,
        )
        assert closing_idx is not None, f"clip {cid}: watch record missing closing '---'"
        fm_lines = [line for line in lines[1:closing_idx] if line.strip()]
        for line in fm_lines:
            assert not line[
                0
            ].isspace(), f"clip {cid}: indented continuation line in front matter: {line!r}"
        for key in _WATCH_FRONT_MATTER_KEYS:
            matching = [line for line in fm_lines if line.startswith(f"{key}:")]
            assert (
                len(matching) == 1
            ), f"clip {cid}: expected 1 front-matter line for {key!r}, found {len(matching)}"
            _, raw_value = matching[0].split(":", 1)
            assert raw_value.strip(), f"clip {cid}: empty front-matter value for {key!r}"

        record = parse_watch_record(text)
        assert record is not None, f"clip {cid}: parse_watch_record returned None"
        for key in _WATCH_FRONT_MATTER_KEYS:
            assert getattr(record, key).strip(), f"clip {cid}: parsed WatchRecord.{key} is empty"


# ---------------------------------------------------------------------------
# Phase 7 Sprint 3 Task 3 — tracked-only raw inputs and no-.taketurn guard (AC-2, T3-T4)
# ---------------------------------------------------------------------------


def test_every_source_json_file_is_git_tracked() -> None:
    """T3 (AC-2): Every file listed in clips/raw/clip-01..09/SOURCE.json is git-tracked."""
    # Arrange
    from harness.gitcmd import run_git

    repo_root = DEMO_ROOT.parents[2]

    # Act & Assert
    for clip_id in _SOURCED_CLIP_IDS:
        source_path = DEMO_ROOT / "clips" / "raw" / f"clip-{clip_id}" / "SOURCE.json"
        payload = json.loads(source_path.read_text(encoding="utf-8"))
        for entry in payload["files"]:
            rel = f"demos/2048game/taketurn-demo/clips/raw/clip-{clip_id}/{entry['path']}"
            completed = run_git(["git", "ls-files", "-z", "--", rel], cwd=repo_root)
            assert (
                completed.returncode == 0
            ), f"clip {clip_id}: git ls-files failed for {rel}: {completed.stderr}"
            tracked = [item for item in completed.stdout.split("\x00") if item]
            assert tracked == [
                rel
            ], f"clip {clip_id}: raw file not git-tracked: {rel} (got {tracked!r})"


def test_manifest_facts_read_no_taketurn_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T4 (AC-2): _collect_manifest_facts reads no files under .taketurn/."""
    # Arrange
    from scripts.build_clip_catalogue import _collect_manifest_facts

    forbidden_root = (DEMO_ROOT / ".taketurn").resolve()
    real_read_text = Path.read_text
    real_read_bytes = Path.read_bytes
    real_open = Path.open

    def _guard(path: Path) -> None:
        resolved = path.resolve()
        if resolved == forbidden_root or resolved.is_relative_to(forbidden_root):
            raise AssertionError(f"Unexpected read under .taketurn/: {resolved}")

    def _guarded_read_text(self: Path, *args: object, **kwargs: object) -> str:
        _guard(self)
        return real_read_text(self, *args, **kwargs)

    def _guarded_read_bytes(self: Path) -> bytes:
        _guard(self)
        return real_read_bytes(self)

    def _guarded_open(self: Path, *args: object, **kwargs: object) -> object:
        _guard(self)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _guarded_read_text)
    monkeypatch.setattr(Path, "read_bytes", _guarded_read_bytes)
    monkeypatch.setattr(Path, "open", _guarded_open)

    # Act
    raws, cuts, _watches = _collect_manifest_facts(DEMO_ROOT)

    # Assert
    assert set(raws) == {spec.clip_id for spec in CLIP_SPECS}
    assert set(cuts) == set(_SOURCED_CLIP_IDS)
