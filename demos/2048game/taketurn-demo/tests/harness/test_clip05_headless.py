"""Headless unit tests and live GUI functional tests for Clips 04 and 05 (Phase 4 Sprint 3 Task 5)."""

from __future__ import annotations

import ast
import json
import random
import re
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from harness import load_config, require_interactive_desktop
from scripts._clip_common import SEEDED_BOARD

DEMO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_TIMEOUT_S = 300.0
RUN_ID_PATTERN = re.compile(r"^run_[0-9a-f]{12,32}$")
GAME_CMDLINE_MARKER = "src.game.main"
VIDEO_SUFFIXES = (".mp4", ".webm", ".gif", ".webp")
RUN_LINE_KEYS = ("RUN_ID", "RUN_PACKAGE", "RUN_STATUS")
ALLOWED_INSTRUMENT_TOOLS = {"reset", "load_board", "get_state"}
ALLOWED_DIRECTIONS = {"left", "right", "up", "down"}


def _game_pids() -> set[int]:
    """Return PIDs of running processes whose command line contains ``src.game.main``."""
    result: set[int] = set()
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            cmdline = proc.info.get("cmdline") or []
            if GAME_CMDLINE_MARKER in " ".join(cmdline):
                pid = proc.info.get("pid")
                if isinstance(pid, int):
                    result.add(pid)
        except psutil.Error:
            continue
    return result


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


def _poll_new_game_pids(before_pids: set[int], *, timeout_s: float = 5.0) -> list[int]:
    """Poll up to ``timeout_s`` seconds for any newly spawned game PIDs to exit."""
    deadline = time.monotonic() + timeout_s
    new_pids = sorted(_game_pids() - before_pids)
    while new_pids and time.monotonic() < deadline:
        time.sleep(0.25)
        new_pids = sorted(_game_pids() - before_pids)
    return new_pids


def _attr_chain(node: ast.AST) -> list[str]:
    """Extract dotted attribute names from an AST attribute expression."""
    parts: list[str] = []
    current: ast.AST = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    parts.reverse()
    return parts


def _module_string_constants(tree: ast.Module) -> dict[str, str]:
    """Return module-level string literal assignments keyed by identifier name."""
    constants: dict[str, str] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants[target.id] = node.value.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            constants[node.target.id] = node.value.value
    return constants


# --- Headless unit tests (TEST 1..TEST 7) ---


def test_preview_match_assertion_fails_when_spawned_tile_differs() -> None:
    """TEST 1 (AC-4): check_spawn_matches_preview returns a failure message on value, row, or col mismatch."""
    # Arrange
    from scripts.clip_05_twist import check_spawn_matches_preview

    expected = {"value": 2, "row": 0, "col": 1}
    value_mismatch = {"value": 4, "row": 0, "col": 1}
    row_mismatch = {"value": 2, "row": 1, "col": 1}
    col_mismatch = {"value": 2, "row": 0, "col": 2}

    # Act
    msg_value = check_spawn_matches_preview(value_mismatch, expected)
    msg_row = check_spawn_matches_preview(row_mismatch, expected)
    msg_col = check_spawn_matches_preview(col_mismatch, expected)

    # Assert
    for label, message in (("value", msg_value), ("row", msg_row), ("col", msg_col)):
        assert message is not None, f"Expected mismatch message for {label} difference"
        assert "does not match" in message, f"Unexpected mismatch wording for {label}: {message!r}"


def test_preview_match_assertion_passes_on_exact_match() -> None:
    """TEST 2 (AC-3 positive control): exact match returns None; None arguments return a message."""
    # Arrange
    from scripts.clip_05_twist import check_spawn_matches_preview

    tile = {"value": 2, "row": 2, "col": 3}

    # Act
    exact = check_spawn_matches_preview(tile, dict(tile))
    missing_spawned = check_spawn_matches_preview(None, tile)
    missing_expected = check_spawn_matches_preview(tile, None)

    # Assert
    assert exact is None
    assert missing_spawned is not None and len(missing_spawned) > 0
    assert missing_expected is not None and len(missing_expected) > 0


def test_expected_spawn_after_move_is_deterministic_and_matches_game_replay() -> None:
    """TEST 3 (AC-3 positive control): expected_spawn_after_move is deterministic and matches frozen game replay."""
    # Arrange
    from scripts.clip_05_twist import expected_spawn_after_move
    from src.game.board import Board
    from src.game.twist import Twist

    seed = 42
    board = [row[:] for row in SEEDED_BOARD]
    direction = "left"

    direct_rng = random.Random(seed)
    direct_board = Board(grid=[row[:] for row in SEEDED_BOARD], rng=direct_rng)
    direct_twist = Twist(rng=direct_rng)
    direct_twist.apply(direct_board)
    direct_board.slide(direction)
    direct_twist.apply(direct_board)
    direct_peek = direct_twist.peek()

    # Act
    first = expected_spawn_after_move(seed, board, direction)
    second = expected_spawn_after_move(seed, board, direction)

    # Assert
    assert first == second
    preview = first["preview"]
    assert preview is not None
    assert preview["value"] in (2, 4)
    assert first["post_slide"][0] == [4, 0, 0, 0]
    assert first["post_slide"][1] == [4, 0, 0, 0]
    assert first["post_slide"][preview["row"]][preview["col"]] == 0
    assert direct_peek == (preview["value"], preview["row"], preview["col"])


def test_find_spawned_tile_identifies_single_new_cell() -> None:
    """TEST 4 (AC-3 helper): find_spawned_tile returns the single spawned cell or None for 0 or >1 new cells."""
    # Arrange
    from scripts.clip_05_twist import find_spawned_tile

    pre_board = [row[:] for row in SEEDED_BOARD]
    post_slide = [
        [4, 0, 0, 0],
        [4, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ]
    post_single = [row[:] for row in post_slide]
    post_single[2][1] = 2

    post_two = [row[:] for row in post_slide]
    post_two[2][1] = 2
    post_two[3][3] = 4

    # Act
    single = find_spawned_tile(pre_board, post_single, post_slide)
    none_spawned = find_spawned_tile(pre_board, post_slide, post_slide)
    two_spawned = find_spawned_tile(pre_board, post_two, post_slide)

    # Assert
    assert single == {"value": 2, "row": 2, "col": 1}
    assert none_spawned is None
    assert two_spawned is None


def test_a3_fallback_helpers_detect_missing_fields_and_format_findings_entry() -> None:
    """TEST 5 (AC-5): A-3 detection helpers and findings formatters handle full and missing states."""
    # Arrange
    import scripts.clip_04_achievement as clip_04
    import scripts.clip_05_twist as clip_05

    full_state = {
        "board": [row[:] for row in SEEDED_BOARD],
        "achievements_unlocked": [],
        "twist": {"name": "spawn preview", "preview": {"value": 2, "row": 0, "col": 1}},
    }
    missing_state = {"board": [row[:] for row in SEEDED_BOARD]}

    # Act
    has_preview_full = clip_05.state_has_preview(full_state)
    has_preview_missing = clip_05.state_has_preview(missing_state)
    has_ach_full = clip_04.state_has_achievements(full_state)
    has_ach_missing = clip_04.state_has_achievements(missing_state)
    entry_05 = clip_05._a3_findings_entry(
        "run_abcdef0123456789",
        "windows",
        "05",
        "poetry run python -m scripts.clip_05_twist --platform windows",
    )
    entry_04 = clip_04._a3_findings_entry(
        "run_1234567890abcdef",
        "windows",
        "04",
        "poetry run python -m scripts.clip_04_achievement --platform windows",
    )

    # Assert
    assert has_preview_full is True
    assert has_preview_missing is False
    assert has_ach_full is True
    assert has_ach_missing is False
    for entry, run_id, module_name in (
        (entry_05, "run_abcdef0123456789", "scripts.clip_05_twist"),
        (entry_04, "run_1234567890abcdef", "scripts.clip_04_achievement"),
    ):
        assert run_id in entry
        assert "windows" in entry
        assert module_name in entry
        assert "A-3" in entry
        assert "schema gap" in entry


def test_achievement_transition_helper_requires_locked_to_unlocked() -> None:
    """TEST 6 (AC-2 helper): check_achievement_transition passes only on locked -> unlocked transition."""
    # Arrange
    from scripts.clip_04_achievement import check_achievement_transition

    before = {"achievements_unlocked": []}
    after = {"achievements_unlocked": ["First Merge", "Tile 128"]}

    # Act
    ok = check_achievement_transition(before, after, "Tile 128")
    still_locked = check_achievement_transition(before, {"achievements_unlocked": []}, "Tile 128")
    already = check_achievement_transition(
        {"achievements_unlocked": ["Tile 128"]}, after, "Tile 128"
    )

    # Assert
    assert ok is None
    assert still_locked is not None and len(still_locked) > 0
    assert already is not None and len(already) > 0


def test_clips_use_only_physical_moves_and_allowed_instrument_tools() -> None:
    """TEST 7 (AC-6): clips 04 and 05 use only physical window.key moves and allowed instrument tools."""
    # Arrange
    clip_paths = (
        DEMO_ROOT / "scripts" / "clip_04_achievement.py",
        DEMO_ROOT / "scripts" / "clip_05_twist.py",
    )

    for clip_path in clip_paths:
        source = clip_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(clip_path))
        str_constants = _module_string_constants(tree)

        # Act
        instrument_tools: list[str] = []
        window_key_directions: list[str] = []
        top_level_funcs = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            chain = _attr_chain(node.func)
            if (
                len(chain) >= 2
                and chain[-1] == "call"
                and chain[-2] == "instrument"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
            ):
                instrument_tools.append(node.args[1].value)
            elif len(chain) >= 2 and chain[-1] == "key" and "window" in chain[:-1] and node.args:
                arg0 = node.args[0]
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    window_key_directions.append(arg0.value)
                elif isinstance(arg0, ast.Name) and arg0.id in str_constants:
                    window_key_directions.append(str_constants[arg0.id])

        # Assert
        assert instrument_tools, f"{clip_path.name} must invoke instrument.call for setup/state"
        assert set(instrument_tools).issubset(ALLOWED_INSTRUMENT_TOOLS), (
            f"{clip_path.name} called disallowed instrument tools: "
            f"{set(instrument_tools) - ALLOWED_INSTRUMENT_TOOLS}"
        )
        assert (
            len(window_key_directions) >= 1
        ), f"{clip_path.name} must perform at least one physical window.key move"
        assert set(window_key_directions).issubset(ALLOWED_DIRECTIONS), (
            f"{clip_path.name} used invalid key directions: "
            f"{set(window_key_directions) - ALLOWED_DIRECTIONS}"
        )
        assert (
            "_extract_state" not in top_level_funcs
        ), f"{clip_path.name} must import extract_state from scripts._clip_common, not define _extract_state"


# --- Live GUI functional tests (TEST 8..TEST 9) ---


@pytest.mark.gui
def test_clip04_live_run() -> None:
    """TEST 8 (AC-1, AC-2): live GUI run of clip 04 exits 0 with RunLines, evidence, and unlocked Tile 128."""
    # Arrange
    require_interactive_desktop()
    before_pids = _game_pids()
    storage_root = Path(load_config(platform="windows").storage_root)

    # Act
    completed = subprocess.run(
        [sys.executable, "-m", "scripts.clip_04_achievement", "--platform", "windows"],
        cwd=DEMO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=SCRIPT_TIMEOUT_S,
        check=False,
    )
    new_pids = _poll_new_game_pids(before_pids)

    # Assert
    diag = f"rc={completed.returncode}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    assert completed.returncode == 0, f"Expected exit 0.\n{diag}"
    lines = _parse_run_lines(completed.stdout)
    run_id = lines.get("RUN_ID")
    assert run_id is not None and RUN_ID_PATTERN.match(run_id), f"Invalid RUN_ID.\n{diag}"
    assert lines.get("RUN_PACKAGE") not in (None, "", "none"), f"Missing RUN_PACKAGE.\n{diag}"
    assert lines.get("RUN_STATUS") == "passed", f"Expected RUN_STATUS=passed.\n{diag}"

    record_path = storage_root / "harness-records" / f"{run_id}.json"
    assert record_path.is_file(), f"Missing RunRecord at {record_path}.\n{diag}"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["status"] == "passed"
    assert record["exit_code"] == 0
    assert _has_package_evidence(
        Path(record["package_path"])
    ), f"Package lacks evidence: {record!r}"
    assert "CLIP04_ACHIEVEMENT=Tile 128" in completed.stdout, f"Missing achievement marker.\n{diag}"
    assert "CLIP04_A3_FALLBACK=1" not in completed.stdout, f"Unexpected A-3 fallback.\n{diag}"
    assert new_pids == [], f"Leftover game PIDs after clip 04 run: {new_pids}"


@pytest.mark.gui
def test_clip05_live_run() -> None:
    """TEST 9 (AC-3): live GUI run of clip 05 exits 0 with RunLines, evidence, and preview match."""
    # Arrange
    require_interactive_desktop()
    before_pids = _game_pids()
    storage_root = Path(load_config(platform="windows").storage_root)

    # Act
    completed = subprocess.run(
        [sys.executable, "-m", "scripts.clip_05_twist", "--platform", "windows"],
        cwd=DEMO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=SCRIPT_TIMEOUT_S,
        check=False,
    )
    new_pids = _poll_new_game_pids(before_pids)

    # Assert
    diag = f"rc={completed.returncode}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    assert completed.returncode == 0, f"Expected exit 0.\n{diag}"
    lines = _parse_run_lines(completed.stdout)
    run_id = lines.get("RUN_ID")
    assert run_id is not None and RUN_ID_PATTERN.match(run_id), f"Invalid RUN_ID.\n{diag}"
    assert lines.get("RUN_PACKAGE") not in (None, "", "none"), f"Missing RUN_PACKAGE.\n{diag}"
    assert lines.get("RUN_STATUS") == "passed", f"Expected RUN_STATUS=passed.\n{diag}"

    record_path = storage_root / "harness-records" / f"{run_id}.json"
    assert record_path.is_file(), f"Missing RunRecord at {record_path}.\n{diag}"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["status"] == "passed"
    assert record["exit_code"] == 0
    assert _has_package_evidence(
        Path(record["package_path"])
    ), f"Package lacks evidence: {record!r}"
    assert "CLIP05_PREVIEW_MATCH=ok" in completed.stdout, f"Missing preview-match marker.\n{diag}"
    assert "CLIP05_PREVIEW_PREMOVE=" in completed.stdout, f"Missing pre-move preview line.\n{diag}"
    assert "CLIP05_PREVIEW_EXPECTED=" in completed.stdout, f"Missing expected preview line.\n{diag}"
    assert "CLIP05_SPAWNED=" in completed.stdout, f"Missing spawned tile line.\n{diag}"
    assert "CLIP05_A3_FALLBACK=1" not in completed.stdout, f"Unexpected A-3 fallback.\n{diag}"
    assert new_pids == [], f"Leftover game PIDs after clip 05 run: {new_pids}"
