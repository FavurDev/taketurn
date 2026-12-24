"""Headless functional CLI tests for D4 export flags and ``taketurn --version``."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from taketurn.packaging import taketurn_version

_FFMPEG_MISSING = shutil.which("ffmpeg") is None


def test_cli_version_prints_installed_package_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``taketurn --version`` prints the installed package version and exits 0."""
    # Arrange
    from taketurn import cli

    expected = taketurn_version()

    # Act
    code = cli.main(["--version"])
    captured = capsys.readouterr()

    # Assert
    assert code == 0
    assert expected in captured.out.strip()


def test_python_m_taketurn_version_prints_installed_version() -> None:
    """``python -m taketurn --version`` prints the installed package version and exits 0."""
    # Arrange
    expected = taketurn_version()
    cmd = [sys.executable, "-m", "taketurn", "--version"]

    # Act
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)

    # Assert
    assert proc.returncode == 0
    assert expected in proc.stdout.strip()


@pytest.mark.skipif(
    _FFMPEG_MISSING,
    reason="ENVIRONMENT_LIMITED:toolchain - ffmpeg not available on PATH",
)
def test_cli_runs_export_format_mp4_writes_to_nested_custom_path_outside_storage(
    tmp_path: Path,
    seeded_media_run: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``taketurn runs export --format mp4 --preset x --out <nested>`` writes outside storage root."""
    # Arrange
    from taketurn import cli

    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    out_file = tmp_path / "custom" / "nested" / "clip-11-x.mp4"
    argv = [
        "runs",
        "export",
        run_id,
        "--format",
        "mp4",
        "--preset",
        "x",
        "--out",
        str(out_file),
        "--storage-root",
        str(storage_root),
    ]

    # Act
    code = cli.main(argv)
    captured = capsys.readouterr()

    # Assert
    assert code == 0, f"stderr: {captured.err}"
    assert out_file.exists()
    assert out_file.stat().st_size > 0


def test_cli_runs_export_refuses_three_runs_and_grid_layout_without_writing(
    tmp_path: Path,
    seeded_media_run: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Three run IDs with --layout side-by-side or a grid layout are refused without writing."""
    # Arrange
    from taketurn import cli

    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    out_three = tmp_path / "out_three" / "three.mp4"
    out_grid = tmp_path / "out_grid" / "grid.mp4"

    # Act
    code_three = cli.main(
        [
            "runs",
            "export",
            run_id,
            run_id,
            run_id,
            "--format",
            "mp4",
            "--preset",
            "x",
            "--layout",
            "side-by-side",
            "--out",
            str(out_three),
            "--storage-root",
            str(storage_root),
        ]
    )
    _ = capsys.readouterr()

    code_grid = cli.main(
        [
            "runs",
            "export",
            run_id,
            run_id,
            "--format",
            "mp4",
            "--preset",
            "x",
            "--layout",
            "2x2",
            "--out",
            str(out_grid),
            "--storage-root",
            str(storage_root),
        ]
    )
    _ = capsys.readouterr()

    # Assert
    assert code_three != 0
    assert not out_three.exists()
    assert code_grid != 0
    assert not out_grid.exists()
