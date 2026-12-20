"""Headless unit and functional parity tests for RunsFacade.export_animation."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from taketurn import TakeTurn
from taketurn.errors import (
    AnimationInputError,
    AnimationOutputError,
    MediaDependencyMissingError,
)


def test_export_animation_api_and_cli_produce_identical_webp_bytes(
    seeded_media_run: dict[str, Any],
    seeded_media_turn: TakeTurn,
) -> None:
    """AC-2: API and CLI export of the same run and preset yield identical WebP bytes."""
    # Arrange
    from taketurn import cli

    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    api_dir = storage_root / "api_out"
    cli_dir = storage_root / "cli_out"

    # Act
    api_export = seeded_media_turn.runs.export_animation(
        run_id,
        preset="social",
        output_dir=api_dir,
    )
    cli_code = cli.main(
        [
            "runs",
            "export",
            run_id,
            "--preset",
            "social",
            "--out",
            str(cli_dir),
            "--storage-root",
            str(storage_root),
        ]
    )

    # Assert
    assert cli_code == 0
    assert api_export.webp_path.read_bytes() == (cli_dir / "animation.webp").read_bytes()
    assert api_export.width == 700
    assert api_export.height == 800


def test_export_animation_unknown_run_raises_tt162_without_writing(
    seeded_media_run: dict[str, Any],
    seeded_media_turn: TakeTurn,
) -> None:
    """AC-3 (API): unknown run raises TT-162 naming the run and writes nothing."""
    # Arrange
    storage_root: Path = seeded_media_run["storage_root"]
    out_dir = storage_root / "out_unknown"
    missing_run_id = "run_ffffffffffff"

    # Act
    with pytest.raises(AnimationInputError) as exc_info:
        seeded_media_turn.runs.export_animation(
            missing_run_id,
            preset="social",
            output_dir=out_dir,
        )

    # Assert
    err = exc_info.value
    assert err.code == "TT-162"
    assert err.reason == "unknown_run"
    assert err.run_id == missing_run_id
    assert not out_dir.exists()


def test_export_animation_zero_screenshot_run_raises_tt162_without_writing(
    seeded_empty_run: dict[str, Any],
) -> None:
    """Zero-screenshot run raises TT-162 run_has_no_screenshots before any write."""
    # Arrange
    storage_root: Path = seeded_empty_run["storage_root"]
    run_id: str = seeded_empty_run["run_id"]
    out_dir = storage_root / "out_empty"
    turn = TakeTurn(storage_root=storage_root)

    try:
        # Act
        with pytest.raises(AnimationInputError) as exc_info:
            turn.runs.export_animation(
                run_id,
                preset="social",
                output_dir=out_dir,
            )
    finally:
        turn.shutdown()

    # Assert
    err = exc_info.value
    assert err.code == "TT-162"
    assert err.reason == "run_has_no_screenshots"
    assert err.run_id == run_id
    assert not out_dir.exists()


def test_export_animation_output_dir_outside_storage_raises_tt164_before_writing(
    tmp_path: Path,
    seeded_media_run: dict[str, Any],
    seeded_media_turn: TakeTurn,
) -> None:
    """Output directory outside storage containment raises TT-164 before writing."""
    # Arrange
    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    outside_dir = tmp_path / "outside"
    default_exports_dir = storage_root / "runs" / run_id / "exports"

    # Act
    with pytest.raises(AnimationOutputError) as exc_info:
        seeded_media_turn.runs.export_animation(
            run_id,
            preset="social",
            output_dir=outside_dir,
        )

    # Assert
    err = exc_info.value
    assert err.code == "TT-164"
    assert err.reason == "outside_storage"
    assert not outside_dir.exists()
    assert not default_exports_dir.exists()


def test_export_animation_pillow_absent_raises_tt161_and_preserves_other_runs_methods(
    seeded_media_run: dict[str, Any],
    seeded_media_turn: TakeTurn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-4: Pillow absent raises TT-161, writes nothing, and other turn.runs methods work."""
    # Arrange
    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    run_dir = storage_root / "runs" / run_id
    for module_name in ("PIL", "PIL.Image", "PIL.ImageDraw", "PIL.ImageFont"):
        monkeypatch.setitem(sys.modules, module_name, None)

    # Act
    with pytest.raises(MediaDependencyMissingError) as exc_info:
        seeded_media_turn.runs.export_animation(run_id, preset="social")

    # Assert
    assert exc_info.value.code == "TT-161"
    assert not (run_dir / "exports").exists()
    assert list(run_dir.rglob("*.webp")) == []
    assert list(run_dir.rglob("poster*.png")) == []
    summaries = seeded_media_turn.runs.list()
    assert any(summary.run_id == run_id for summary in summaries)
    assert seeded_media_turn.runs.load(run_id).run_id == run_id


def test_export_animation_default_output_dir_uses_run_exports_directory(
    seeded_media_run: dict[str, Any],
    seeded_media_turn: TakeTurn,
) -> None:
    """Default output_dir resolves to <storage_root>/runs/<run_id>/exports."""
    # Arrange
    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    expected_dir = (storage_root / "runs" / run_id / "exports").resolve()

    # Act
    export = seeded_media_turn.runs.export_animation(run_id, preset="github")

    # Assert
    assert export.webp_path.parent == expected_dir
    assert export.preset == "github"
    assert export.webp_path.exists()


def test_export_animation_unknown_preset_raises_tt162_before_writing(
    seeded_media_run: dict[str, Any],
    seeded_media_turn: TakeTurn,
) -> None:
    """Unknown preset raises TT-162 before any write."""
    # Arrange
    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    out_dir = storage_root / "out_bad_preset"

    # Act
    with pytest.raises(AnimationInputError) as exc_info:
        seeded_media_turn.runs.export_animation(
            run_id,
            preset="x",
            output_dir=out_dir,
        )

    # Assert
    assert exc_info.value.code == "TT-162"
    assert not out_dir.exists()


def test_export_animation_empty_label_glob_raises_tt162_before_writing(
    seeded_media_run: dict[str, Any],
    seeded_media_turn: TakeTurn,
) -> None:
    """Label glob matching nothing raises TT-162 before any write."""
    # Arrange
    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    out_dir = storage_root / "out_labels"

    # Act
    with pytest.raises(AnimationInputError) as exc_info:
        seeded_media_turn.runs.export_animation(
            run_id,
            preset="social",
            labels="nope-*",
            output_dir=out_dir,
        )

    # Assert
    assert exc_info.value.code == "TT-162"
    assert not out_dir.exists()
