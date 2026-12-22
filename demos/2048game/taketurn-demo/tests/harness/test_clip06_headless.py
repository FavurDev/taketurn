"""Headless unit tests and live GUI functional test for Clip 06 (Phase 4 Sprint 3 Task 6)."""

from __future__ import annotations

import ast
import copy
import re
import subprocess
import sys
from pathlib import Path

import pytest

from harness import require_interactive_desktop

DEMO_ROOT = Path(__file__).resolve().parents[2]
CLIP06_SCRIPT_PATH = DEMO_ROOT / "scripts" / "clip_06_undo_gameover.py"
SCRIPT_TIMEOUT_S = 300.0
RUN_ID_PATTERN = re.compile(r"^run_[0-9a-f]{12,32}$")
VIDEO_SUFFIXES = (".mp4", ".webm", ".avi", ".mkv", ".gif", ".webp")
RUN_LINE_KEYS = ("RUN_ID", "RUN_PACKAGE", "RUN_STATUS")
ALLOWED_INSTRUMENT_TOOLS = frozenset({"reset", "load_board", "get_state"})
FORBIDDEN_INSTRUMENT_TOOLS = frozenset({"apply_undo", "move", "simulate_move", "undo"})


def _parse_run_lines(stdout: str) -> dict[str, str]:
    """Parse ``RUN_ID=``, ``RUN_PACKAGE=``, and ``RUN_STATUS=`` from the last three non-empty lines."""
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    parsed: dict[str, str] = {}
    for line in lines[-3:]:
        for key in RUN_LINE_KEYS:
            prefix = f"{key}="
            if line.startswith(prefix):
                parsed[key] = line[len(prefix) :]
                break
    return parsed


def _has_package_evidence(package_dir: Path) -> bool:
    """Return True if ``package_dir`` contains a non-empty ``frames/`` dir or a root video file."""
    if not package_dir.is_dir():
        return False
    frames_dir = package_dir / "frames"
    if frames_dir.is_dir() and any(entry.is_file() for entry in frames_dir.iterdir()):
        return True
    return any(
        entry.is_file() and entry.suffix.lower() in VIDEO_SUFFIXES
        for entry in package_dir.iterdir()
    )


def _dotted_name(node: ast.AST) -> str | None:
    """Return the dotted attribute chain for an AST Name/Attribute node, or None."""
    parts: list[str] = []
    current: ast.AST = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        return ".".join(reversed(parts))
    return None


def _expr_references_force_failure(node: ast.AST) -> bool:
    """Return True if an AST expression references ``force_failure`` or ``args.force_failure``."""
    for child in ast.walk(node):
        dotted = _dotted_name(child)
        if dotted in {"force_failure", "args.force_failure"}:
            return True
    return False


def test_undo_restoration_passes_when_board_and_score_match() -> None:
    """UT-CLIP06-01: undo_restoration_failure returns None when board and score match pre-move."""
    # Arrange
    from scripts.clip_06_undo_gameover import undo_restoration_failure

    pre = {
        "board": [[2, 2, 0, 0], [0, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        "score": 0,
        "game_over": False,
    }
    post = copy.deepcopy(pre)

    # Act
    result = undo_restoration_failure(pre, post)

    # Assert
    assert result is None, f"Expected None when board and score match, got {result!r}"


def test_undo_restoration_fails_when_board_differs() -> None:
    """UT-CLIP06-02: undo_restoration_failure returns a board diagnostic when board differs."""
    # Arrange
    from scripts.clip_06_undo_gameover import undo_restoration_failure

    pre = {
        "board": [[2, 2, 0, 0], [0, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        "score": 0,
        "game_over": False,
    }
    post = copy.deepcopy(pre)
    post["board"][0][0] = 4

    # Act
    result = undo_restoration_failure(pre, post)

    # Assert
    assert (
        isinstance(result, str) and result.strip()
    ), f"Expected non-empty failure string, got {result!r}"
    assert "board" in result.lower(), f"Expected failure message to mention 'board', got {result!r}"


def test_undo_restoration_fails_when_score_differs() -> None:
    """UT-CLIP06-03: undo_restoration_failure returns a score diagnostic when score differs."""
    # Arrange
    from scripts.clip_06_undo_gameover import undo_restoration_failure

    pre = {
        "board": [[2, 2, 0, 0], [0, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        "score": 0,
        "game_over": False,
    }
    post = copy.deepcopy(pre)
    post["score"] = 4

    # Act
    result = undo_restoration_failure(pre, post)

    # Assert
    assert (
        isinstance(result, str) and result.strip()
    ), f"Expected non-empty failure string, got {result!r}"
    assert "score" in result.lower(), f"Expected failure message to mention 'score', got {result!r}"


def test_game_over_check_passes_when_flag_true() -> None:
    """UT-CLIP06-04: game_over_failure returns None when state['game_over'] is True."""
    # Arrange
    from scripts.clip_06_undo_gameover import game_over_failure

    state = {
        "board": [[8, 8, 16, 8], [16, 16, 8, 16], [8, 8, 16, 8], [2, 16, 8, 16]],
        "score": 0,
        "game_over": True,
    }

    # Act
    result = game_over_failure(state)

    # Assert
    assert result is None, f"Expected None when game_over is True, got {result!r}"


def test_game_over_check_fails_when_flag_false() -> None:
    """UT-CLIP06-05: game_over_failure returns a game_over diagnostic when flag is False."""
    # Arrange
    from scripts.clip_06_undo_gameover import game_over_failure

    state = {
        "board": [[8, 8, 16, 8], [16, 16, 8, 16], [8, 8, 16, 8], [0, 16, 8, 16]],
        "score": 0,
        "game_over": False,
    }

    # Act
    result = game_over_failure(state)

    # Assert
    assert (
        isinstance(result, str) and result.strip()
    ), f"Expected non-empty failure string, got {result!r}"
    assert (
        "game_over" in result.lower()
    ), f"Expected failure message to mention 'game_over', got {result!r}"


def test_script_uses_only_physical_keys_for_move_and_undo() -> None:
    """UT-CLIP06-06: clip 06 sends moves/undo via physical keys, uses allowed tools, and has no force_failure branch."""
    # Arrange
    assert CLIP06_SCRIPT_PATH.is_file(), f"Missing clip 06 script at {CLIP06_SCRIPT_PATH}"
    source = CLIP06_SCRIPT_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(CLIP06_SCRIPT_PATH))

    # Act
    window_key_calls = 0
    undo_key_values: list[object] = []
    instrument_tool_names: list[str] = []
    force_failure_branches: list[int] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            dotted = _dotted_name(node.func)
            if dotted == "builder.window.key":
                window_key_calls += 1
            elif dotted == "turn.instrument.call":
                tool_node: ast.AST | None = None
                if len(node.args) >= 2:
                    tool_node = node.args[1]
                else:
                    for kw in node.keywords:
                        if kw.arg == "tool":
                            tool_node = kw.value
                            break
                if isinstance(tool_node, ast.Constant) and isinstance(tool_node.value, str):
                    instrument_tool_names.append(tool_node.value)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == "UNDO_KEY"
                    and isinstance(node.value, ast.Constant)
                ):
                    undo_key_values.append(node.value.value)
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "UNDO_KEY"
            and isinstance(node.value, ast.Constant)
        ):
            undo_key_values.append(node.value.value)
        elif isinstance(node, ast.If) and _expr_references_force_failure(node.test):
            force_failure_branches.append(node.lineno)

    # Assert
    assert (
        window_key_calls >= 2
    ), f"Expected at least 2 builder.window.key calls, found {window_key_calls}"
    assert "u" in undo_key_values, f"Expected UNDO_KEY = 'u', found {undo_key_values!r}"
    assert instrument_tool_names, "Expected turn.instrument.call invocations for setup/state reads"
    disallowed = [name for name in instrument_tool_names if name not in ALLOWED_INSTRUMENT_TOOLS]
    assert disallowed == [], f"Disallowed instrumentation tools called: {disallowed!r}"
    forbidden_used = [name for name in instrument_tool_names if name in FORBIDDEN_INSTRUMENT_TOOLS]
    assert (
        forbidden_used == []
    ), f"Forbidden move/undo instrumentation tools called: {forbidden_used!r}"
    assert (
        force_failure_branches == []
    ), f"Script body must not branch on force_failure (lines {force_failure_branches})"


@pytest.mark.gui
def test_clip06_live_run() -> None:
    """FT-CLIP06-01: live GUI run of clip 06 exits 0 with RunLines and retained package evidence."""
    # Arrange
    require_interactive_desktop()

    # Act
    completed = subprocess.run(
        [sys.executable, "-m", "scripts.clip_06_undo_gameover", "--platform", "windows"],
        cwd=DEMO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=SCRIPT_TIMEOUT_S,
        check=False,
    )
    lines = _parse_run_lines(completed.stdout)

    # Assert
    diag = f"rc={completed.returncode}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    assert completed.returncode == 0, f"Expected exit 0.\n{diag}"
    run_id = lines.get("RUN_ID")
    assert run_id is not None and RUN_ID_PATTERN.match(run_id), f"Invalid RUN_ID.\n{diag}"
    package_str = lines.get("RUN_PACKAGE")
    assert package_str not in (None, "", "none"), f"Missing RUN_PACKAGE.\n{diag}"
    assert lines.get("RUN_STATUS") == "passed", f"Expected RUN_STATUS=passed.\n{diag}"
    assert _has_package_evidence(
        Path(package_str)
    ), f"Package lacks evidence: {package_str}.\n{diag}"
