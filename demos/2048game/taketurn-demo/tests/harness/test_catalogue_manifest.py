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
    assert any(
        "clip 06" in v and "invalid value 'none' for Preset" in v for v in violations
    )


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
    assert any(
        "clip 01" in v and "duration does not match sidecar" in v for v in violations
    )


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
    assert any(
        "clip 01" in v and "size does not match sidecar" in v for v in violations
    )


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
    assert any(
        "clip 02" in v and "sentinel requires Status failed" in v for v in violations
    )
    assert gaps == ()


def test_sentinel_rejected_without_fp601_limitation(demo_root: Path) -> None:
    """AC-3: Sentinel without an F-P6-01 limitation is rejected."""
    # Arrange
    from harness.manifest import parse_manifest, validate_manifest

    text = _replace_field(
        _render_sentinel_clip02(demo_root), "02", "Known limitations", "none"
    )
    entries = parse_manifest(text)

    # Act
    violations = validate_manifest(entries, demo_root, require_watch=False)

    # Assert
    assert any(
        "clip 02" in v and "sentinel requires an F-P6-01 limitation" in v
        for v in violations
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
    assert not any(
        "clip 02" in v and "missing watch record" in v for v in violations
    )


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
        assert top in sys.stdlib_module_names or mod in allowed_project, (
            f"Unexpected import in harness/manifest.py: {mod}"
        )


def test_social_max_bytes_matches_preset() -> None:
    """AC-9: SOCIAL_MAX_BYTES equals taketurn.media.get_preset('social').max_bytes."""
    # Arrange
    from harness.manifest import SOCIAL_MAX_BYTES

    media = importlib.import_module("taketurn.media")

    # Act
    budget = media.get_preset("social").max_bytes

    # Assert
    assert budget == SOCIAL_MAX_BYTES
