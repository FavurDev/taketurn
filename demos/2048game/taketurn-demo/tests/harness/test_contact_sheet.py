"""Headless tests for the Phase 7 ContactSheetTool (``scripts.contact_sheet``).

Covers unit, integration (real Pillow over committed Phase 7 mini fixtures), and
regression/AST-hygiene tests (T1-T15) without launching a GUI, subprocess, or network.
"""

from __future__ import annotations

import ast
import importlib
import json
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from harness.cuts import WebpProbeResult, probe_webp
from harness.rawcopy import sha256_file

DEMO_ROOT = Path(__file__).resolve().parents[2]
CONTACT_SHEET_SOURCE = DEMO_ROOT / "scripts" / "contact_sheet.py"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "phase7"
PUBLIC_TAKETURN_MODULES = frozenset(
    {"errors", "models", "instrument", "window", "timing", "regression"}
)


def _load_contact_sheet() -> Any:
    """Import ``scripts.contact_sheet`` lazily for isolated test execution."""
    return importlib.import_module("scripts.contact_sheet")


def _make_animated_webp(
    path: Path,
    frame_count: int,
    size: tuple[int, int] = (120, 140),
) -> Path:
    """Build a deterministic animated WebP with ``frame_count`` distinct RGB frames."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frames: list[Image.Image] = []
    for index in range(frame_count):
        color = ((index * 53 + 30) % 256, (index * 97 + 60) % 256, (index * 131 + 90) % 256)
        frames.append(Image.new("RGB", size, color))
    if frame_count == 1:
        frames[0].save(path, format="WEBP")
    else:
        frames[0].save(
            path,
            format="WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=[1000] * frame_count,
            loop=0,
        )
    for frame in frames:
        frame.close()
    return path


def _make_clips_tree(
    tmp_path: Path,
    clip_ids: Sequence[str],
    *,
    with_sidecar: bool = True,
) -> Path:
    """Create a temporary ``clips/cuts`` tree with valid WebP cuts and optional sidecars."""
    clips_dir = tmp_path / "clips"
    cuts_dir = clips_dir / "cuts"
    cuts_dir.mkdir(parents=True, exist_ok=True)
    for clip_id in clip_ids:
        _make_animated_webp(cuts_dir / f"clip-{clip_id}.webp", frame_count=3)
        if with_sidecar:
            sidecar_path = cuts_dir / f"clip-{clip_id}.export.json"
            sidecar_path.write_text(
                json.dumps({"preset": "social", "run_ids": ["run_x"]}) + "\n",
                encoding="utf-8",
            )
    return clips_dir


def _sha256_map(root: Path) -> dict[str, str]:
    """Return a sorted posix-relative path to SHA-256 digest map for all files under ``root``."""
    return {
        path.relative_to(root).as_posix(): sha256_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _probe(
    frames: int,
    duration_ms: int,
    nbytes: int,
    size: tuple[int, int] = (700, 800),
) -> WebpProbeResult:
    """Construct a ``WebpProbeResult`` for unit tests."""
    return WebpProbeResult(frames=frames, duration_ms=duration_ms, bytes=nbytes, size=size)


def _is_non_blank(image: Image.Image) -> bool:
    """Return True when ``image`` contains more than one distinct RGB pixel value."""
    colors = image.convert("RGB").getcolors(maxcolors=2)
    return colors is None or len(colors) > 1


# ---------------------------------------------------------------------------
# Unit tests (T1-T10)
# ---------------------------------------------------------------------------


def test_select_frame_indices_for_1_2_5_40() -> None:
    """T1: select_frame_indices returns (0, n//2, n-1) for n in {1, 2, 5, 40}."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    expected = {
        1: (0, 0, 0),
        2: (0, 1, 1),
        5: (0, 2, 4),
        40: (0, 20, 39),
    }

    # Act & Assert
    for frame_count, expected_indices in expected.items():
        actual = contact_sheet.select_frame_indices(frame_count)
        assert (
            actual == expected_indices
        ), f"Expected {expected_indices} for n={frame_count}, got {actual}"


@pytest.mark.parametrize("invalid_count", [0, -3])
def test_select_frame_indices_rejects_zero_and_negative(invalid_count: int) -> None:
    """T2: select_frame_indices raises ValueError for non-positive frame counts."""
    # Arrange
    contact_sheet = _load_contact_sheet()

    # Act & Assert
    with pytest.raises(ValueError):
        contact_sheet.select_frame_indices(invalid_count)


def test_format_summary_lines_contains_duration_and_bytes() -> None:
    """T3: format_summary_lines includes duration, bytes, preset, frames, dimensions, and run IDs."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    probe = _probe(frames=5, duration_ms=42000, nbytes=1234567, size=(700, 800))
    sidecar = {"preset": "social", "run_ids": ["run_x"]}

    # Act
    lines = contact_sheet.format_summary_lines(
        "01",
        "black-box play",
        probe,
        sidecar,
        ("run_x",),
    )

    # Assert
    assert isinstance(lines, tuple)
    assert all(isinstance(line, str) for line in lines)
    joined = "\n".join(lines)
    assert "42.0" in joined
    assert "1234567" in joined
    assert "Preset: social" in joined
    assert "Frames: 5" in joined
    assert "700x800" in joined
    assert "Run ID(s): run_x" in joined


def test_format_summary_lines_tolerates_missing_sidecar() -> None:
    """T4: format_summary_lines omits optional sidecar lines when sidecar is None."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    probe = _probe(frames=5, duration_ms=42000, nbytes=1234567, size=(700, 800))

    # Act
    lines = contact_sheet.format_summary_lines("01", "black-box play", probe, None, ())

    # Assert
    joined = "\n".join(lines)
    assert "42.0" in joined
    assert "1234567" in joined
    assert "Preset:" not in joined
    assert "Run ID(s):" not in joined


def test_missing_cut_without_clip_selection_exits_2_naming_10_11_12(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T5: Default mode without --clip exits 2 naming missing clips 10, 11, 12 and writes no PNGs."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    clips_dir = _make_clips_tree(
        tmp_path,
        ["01", "02", "03", "04", "05", "06", "07", "08", "09"],
    )
    out_dir = tmp_path / "out"

    # Act
    rc = contact_sheet.main(
        ["--clips", str(clips_dir), "--out", str(out_dir)],
        demo_root=tmp_path,
    )

    # Assert
    captured = capsys.readouterr()
    assert rc == 2
    assert "10" in captured.err
    assert "11" in captured.err
    assert "12" in captured.err
    written_pngs = list(out_dir.glob("*.png")) if out_dir.exists() else []
    assert written_pngs == []


def test_explicit_missing_clip_renders_not_sourced_panel(tmp_path: Path) -> None:
    """T6: Explicit --clip selection renders a non-blank placeholder PNG for a missing cut."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    clips_dir = _make_clips_tree(tmp_path, ["01"])
    out_dir = tmp_path / "out"

    # Act
    rc = contact_sheet.main(
        ["--clips", str(clips_dir), "--out", str(out_dir), "--clip", "01", "--clip", "10"],
        demo_root=tmp_path,
    )

    # Assert
    assert rc == 0
    sheet_01 = out_dir / "contact-sheet-01.png"
    sheet_10 = out_dir / "contact-sheet-10.png"
    composite = out_dir / "contact-sheet.png"
    assert sheet_01.is_file()
    assert sheet_10.is_file()
    assert composite.is_file()
    with Image.open(sheet_10) as img_10:
        assert _is_non_blank(img_10)


def test_repeated_clip_flag_renders_once(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T7: Repeated --clip 01 --clip 01 is de-duplicated and renders a single row."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    clips_dir = _make_clips_tree(tmp_path, ["01"])
    out_dir = tmp_path / "out"

    # Act
    rc = contact_sheet.main(
        ["--clips", str(clips_dir), "--out", str(out_dir), "--clip", "01", "--clip", "01"],
        demo_root=tmp_path,
    )

    # Assert
    captured = capsys.readouterr()
    assert rc == 0
    clip_lines = [
        line for line in captured.out.splitlines() if line.startswith("CONTACT_SHEET=01 ")
    ]
    assert len(clip_lines) == 1
    with (
        Image.open(out_dir / "contact-sheet-01.png") as single,
        Image.open(out_dir / "contact-sheet.png") as composite,
    ):
        assert composite.height == single.height


@pytest.mark.parametrize("bad_clip_id", ["1", "13"])
def test_invalid_clip_id_exits_64(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    bad_clip_id: str,
) -> None:
    """T8: Malformed or unknown --clip values exit 64 with a stderr diagnostic."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    clips_dir = _make_clips_tree(tmp_path, ["01"])
    out_dir = tmp_path / "out"

    # Act
    rc = contact_sheet.main(
        ["--clips", str(clips_dir), "--out", str(out_dir), "--clip", bad_clip_id],
        demo_root=tmp_path,
    )

    # Assert
    captured = capsys.readouterr()
    assert rc == 64
    assert captured.err.strip() != ""


def test_refuses_out_inside_clips(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T9: --out resolving inside clips/ exits 2 and leaves clips/ byte-identical."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    clips_dir = _make_clips_tree(tmp_path, ["01"])
    before = _sha256_map(clips_dir)

    # Act
    rc = contact_sheet.main(
        ["--clips", str(clips_dir), "--out", str(clips_dir / "cuts"), "--clip", "01"],
        demo_root=tmp_path,
    )

    # Assert
    captured = capsys.readouterr()
    assert rc == 2
    assert "refusing to write under clips/" in captured.err
    assert _sha256_map(clips_dir) == before


def test_probe_failure_on_corrupt_cut_exits_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T10: A corrupt cut WebP triggers probe_failed and exits 2."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    clips_dir = tmp_path / "clips"
    cuts_dir = clips_dir / "cuts"
    cuts_dir.mkdir(parents=True, exist_ok=True)
    (cuts_dir / "clip-01.webp").write_bytes(b"not a webp")
    out_dir = tmp_path / "out"

    # Act
    rc = contact_sheet.main(
        ["--clips", str(clips_dir), "--out", str(out_dir), "--clip", "01"],
        demo_root=tmp_path,
    )

    # Assert
    captured = capsys.readouterr()
    assert rc == 2
    assert "REASON=probe_failed" in captured.out
    assert captured.err.strip() != ""


# ---------------------------------------------------------------------------
# Integration tests (T11-T12)
# ---------------------------------------------------------------------------


def test_real_pillow_webp_renders_three_frame_panels_and_text_panel(tmp_path: Path) -> None:
    """T11: Real-Pillow WebP built from Phase 7 mini fixtures renders 3 frame panels + text panel."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    fixture_pngs = sorted((FIXTURES_DIR / "runs").rglob("*.png"))
    assert len(fixture_pngs) >= 3, "Expected at least 3 committed Phase 7 mini fixture PNGs"

    copied_dir = tmp_path / "fixture_frames"
    copied_dir.mkdir(parents=True, exist_ok=True)
    copied_paths: list[Path] = []
    for idx, src in enumerate(fixture_pngs[:3]):
        dst = copied_dir / f"frame_{idx:02d}.png"
        shutil.copy2(src, dst)
        copied_paths.append(dst)

    clips_dir = tmp_path / "clips"
    cuts_dir = clips_dir / "cuts"
    cuts_dir.mkdir(parents=True, exist_ok=True)
    webp_path = cuts_dir / "clip-01.webp"

    loaded_frames: list[Image.Image] = []
    for frame_path in copied_paths:
        with Image.open(frame_path) as img:
            loaded_frames.append(img.convert("RGB"))
    loaded_frames[0].save(
        webp_path,
        format="WEBP",
        save_all=True,
        append_images=loaded_frames[1:],
        duration=[1000, 1000, 1000],
        loop=0,
    )
    for frame in loaded_frames:
        frame.close()

    sidecar = {"preset": "social", "run_ids": ["run_0000000000a1"]}
    (cuts_dir / "clip-01.export.json").write_text(json.dumps(sidecar) + "\n", encoding="utf-8")
    out_dir = tmp_path / "out"

    # Act
    rc = contact_sheet.main(
        ["--clips", str(clips_dir), "--out", str(out_dir), "--clip", "01"],
        demo_root=tmp_path,
    )

    # Assert
    assert rc == 0
    sheet_path = out_dir / "contact-sheet-01.png"
    composite_path = out_dir / "contact-sheet.png"
    assert sheet_path.is_file()
    assert composite_path.is_file()

    padding = contact_sheet.PADDING
    panel_width = contact_sheet.PANEL_WIDTH
    text_panel_width = contact_sheet.TEXT_PANEL_WIDTH
    header_height = contact_sheet.HEADER_HEIGHT
    expected_min_width = padding + 3 * (panel_width + padding) + text_panel_width + padding

    with Image.open(sheet_path) as sheet:
        assert sheet.width >= expected_min_width
        for panel_index in range(3):
            left = padding + panel_index * (panel_width + padding)
            panel_region = sheet.crop((left, 0, left + panel_width, sheet.height))
            assert _is_non_blank(panel_region), f"Frame panel {panel_index} is blank"
        text_left = padding + 3 * (panel_width + padding)
        text_region = sheet.crop(
            (text_left, header_height, sheet.width - padding, sheet.height - padding)
        )
        assert _is_non_blank(text_region), "Text panel region is blank"

    probe = probe_webp(webp_path)
    summary_text = "\n".join(
        contact_sheet.format_summary_lines(
            "01",
            "black-box play",
            probe,
            sidecar,
            ("run_0000000000a1",),
        )
    )
    assert f"{probe.duration_ms / 1000:.1f}" in summary_text
    assert str(probe.bytes) in summary_text


def test_composite_has_one_row_per_rendered_clip(tmp_path: Path) -> None:
    """T12: Composite PNG stacks per-clip sheets with ROW_GAP between rows."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    clips_dir = _make_clips_tree(tmp_path, ["01", "02", "03"])
    out_dir = tmp_path / "out"

    # Act
    rc = contact_sheet.main(
        [
            "--clips",
            str(clips_dir),
            "--out",
            str(out_dir),
            "--clip",
            "01",
            "--clip",
            "02",
            "--clip",
            "03",
        ],
        demo_root=tmp_path,
    )

    # Assert
    assert rc == 0
    heights: list[int] = []
    widths: list[int] = []
    for clip_id in ("01", "02", "03"):
        with Image.open(out_dir / f"contact-sheet-{clip_id}.png") as row_img:
            heights.append(row_img.height)
            widths.append(row_img.width)
    with Image.open(out_dir / "contact-sheet.png") as composite:
        assert composite.height == sum(heights) + contact_sheet.ROW_GAP * 2
        assert composite.width == max(widths)


# ---------------------------------------------------------------------------
# Regression & hygiene tests (T13-T15)
# ---------------------------------------------------------------------------


def test_tool_never_writes_under_clips(tmp_path: Path) -> None:
    """T13: Running contact_sheet leaves every file under clips/ byte-identical."""
    # Arrange
    contact_sheet = _load_contact_sheet()
    clips_dir = _make_clips_tree(tmp_path, ["01"])
    raw_dir = clips_dir / "raw" / "clip-01"
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "SOURCE.json").write_text('{"run_ids": ["run_x"]}\n', encoding="utf-8")
    before = _sha256_map(clips_dir)
    out_dir = tmp_path / "out"

    # Act
    rc = contact_sheet.main(
        ["--clips", str(clips_dir), "--out", str(out_dir), "--clip", "01"],
        demo_root=tmp_path,
    )

    # Assert
    assert rc == 0
    assert _sha256_map(clips_dir) == before


def test_contact_sheet_does_not_import_taketurn_media() -> None:
    """T14: scripts/contact_sheet.py must not import taketurn.media or private taketurn modules."""
    # Arrange
    source = CONTACT_SHEET_SOURCE.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(CONTACT_SHEET_SOURCE))

    # Act
    imported_modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.append(node.module)

    # Assert
    for mod in imported_modules:
        assert mod != "taketurn.media" and not mod.startswith(
            "taketurn.media."
        ), f"Forbidden taketurn.media import: {mod}"
        if mod.startswith("taketurn."):
            sub = mod.split(".", 2)[1]
            assert sub in PUBLIC_TAKETURN_MODULES, f"Non-public taketurn submodule import: {mod}"


def test_contact_sheet_has_no_module_level_mutable_state() -> None:
    """T15: scripts/contact_sheet.py assigns no non-Final module-level list/dict/set literals."""
    # Arrange
    source = CONTACT_SHEET_SOURCE.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(CONTACT_SHEET_SOURCE))
    mutable_nodes = (ast.List, ast.Dict, ast.Set)

    # Act
    violations: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, mutable_nodes):
            violations.append(f"line {stmt.lineno}: non-Final mutable module-level assignment")
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.value, mutable_nodes):
            ann_src = ast.unparse(stmt.annotation)
            if "Final" not in ann_src:
                violations.append(f"line {stmt.lineno}: non-Final mutable annotated assignment")

    # Assert
    assert violations == [], f"Mutable module-level state found: {violations}"
