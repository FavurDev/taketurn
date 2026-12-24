"""Headless CLI tests for taketurn.cli and python -m taketurn."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

_EXPORT_LINE_PATTERN = re.compile(
    r"^EXPORT=(?P<export>.+) POSTER=(?P<poster>.+) SIDECAR=(?P<sidecar>.+) "
    r"BYTES=(?P<bytes>\d+) FRAMES=(?P<frames>\d+) QUALITY=(?P<quality>\d+)$"
)


def test_cli_runs_export_prints_export_line_and_exits_zero(
    seeded_media_run: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-1: taketurn runs export prints the single EXPORT line and exits 0."""
    # Arrange
    from taketurn import cli

    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    argv = [
        "runs",
        "export",
        run_id,
        "--preset",
        "social",
        "--storage-root",
        str(storage_root),
    ]

    # Act
    code = cli.main(argv)
    captured = capsys.readouterr()

    # Assert
    assert code == 0
    lines = [line for line in captured.out.splitlines() if line.strip()]
    assert len(lines) == 1
    match = _EXPORT_LINE_PATTERN.match(lines[0])
    assert match is not None, f"Unexpected stdout line: {lines[0]!r}"
    export_path = Path(match.group("export"))
    assert export_path.exists()
    assert export_path.suffix == ".webp"
    assert int(match.group("frames")) >= 1
    assert int(match.group("bytes")) == export_path.stat().st_size
    with Image.open(export_path) as img:
        assert img.size == (700, 800)


def test_cli_runs_export_unknown_run_exits_one_with_tt162_stderr(
    seeded_media_run: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-3: unknown run exits 1 with TT-162 AnimationInputError line on stderr."""
    # Arrange
    from taketurn import cli

    storage_root: Path = seeded_media_run["storage_root"]
    argv = [
        "runs",
        "export",
        "run_ffffffffffff",
        "--preset",
        "social",
        "--storage-root",
        str(storage_root),
    ]

    # Act
    code = cli.main(argv)
    captured = capsys.readouterr()

    # Assert
    assert code == 1
    assert captured.out == ""
    err_lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(err_lines) == 1
    assert err_lines[0].startswith("TT-162 AnimationInputError:")


def test_cli_runs_export_bad_usage_exits_two(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-3: bad CLI usage (missing run_id or invalid preset) exits 2."""
    # Arrange
    from taketurn import cli

    # Act
    missing_id_code = cli.main(["runs", "export"])
    missing_id_out = capsys.readouterr()
    bad_preset_code = cli.main(["runs", "export", "run_0123456789ab", "--preset", "nope"])
    bad_preset_out = capsys.readouterr()

    # Assert
    assert missing_id_code == 2
    assert missing_id_out.out == ""
    assert missing_id_out.err.strip() != ""
    assert bad_preset_code == 2
    assert bad_preset_out.out == ""
    assert bad_preset_out.err.strip() != ""


def test_cli_no_subcommand_exits_two(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Invoking CLI with no subcommand exits 2."""
    # Arrange
    from taketurn import cli

    # Act
    code = cli.main([])
    _ = capsys.readouterr()

    # Assert
    assert code == 2


def test_cli_help_exits_zero(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Invoking CLI with --help exits 0."""
    # Arrange
    from taketurn import cli

    # Act
    code = cli.main(["--help"])
    _ = capsys.readouterr()

    # Assert
    assert code == 0


def test_cli_out_outside_storage_exits_one_with_tt164_stderr(
    tmp_path: Path,
    seeded_media_run: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--out outside storage containment exits 1 with TT-164 on stderr."""
    # Arrange
    from taketurn import cli

    storage_root: Path = seeded_media_run["storage_root"]
    run_id: str = seeded_media_run["run_id"]
    outside_dir = tmp_path / "outside"
    argv = [
        "runs",
        "export",
        run_id,
        "--preset",
        "social",
        "--out",
        str(outside_dir),
        "--storage-root",
        str(storage_root),
    ]

    # Act
    code = cli.main(argv)
    captured = capsys.readouterr()

    # Assert
    assert code == 1
    err_lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(err_lines) == 1
    assert err_lines[0].startswith("TT-164 AnimationOutputError:")
    assert not outside_dir.exists()


def test_python_m_taketurn_help_exits_zero() -> None:
    """Module entry python -m taketurn --help delegates to main and exits 0."""
    # Arrange
    cmd = [sys.executable, "-m", "taketurn", "--help"]

    # Act
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)

    # Assert
    assert proc.returncode == 0
    assert "runs" in proc.stdout
