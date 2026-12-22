"""Headless unit tests for scripts._clip_common and AC-1/AC-4 source-scan pins (Phase 4 Sprint 3 Task 1)."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import scripts._clip_common as common

DEMO_ROOT = Path(__file__).resolve().parents[2]
_MISSING = object()


class FakeResult:
    """ToolResult-shaped test double for extract_state unit tests."""

    def __init__(
        self,
        *,
        is_error: bool = False,
        structured: Any = _MISSING,
        content: Any = _MISSING,
    ) -> None:
        self.is_error = is_error
        if structured is not _MISSING:
            self.structured = structured
        if content is not _MISSING:
            self.content = content


# --- Group A: extract_state decoding matrix (TC-1..TC-9) ---


def test_extract_state_returns_structured_mapping() -> None:
    """TC-1: structured Mapping on a fake ToolResult returns a dict copy."""
    # Arrange
    payload = {
        "board": [[2, 2, 0, 0], [0, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        "score": 0,
        "move_count": 2,
        "game_over": False,
    }
    result = FakeResult(structured=payload)
    # Act
    state = common.extract_state(result)
    # Assert
    assert state == payload
    assert state is not payload
    assert set(state.keys()) >= {"board", "score", "move_count", "game_over"}


def test_extract_state_returns_content_mapping() -> None:
    """TC-2: content Mapping returns a dict copy when structured is None."""
    # Arrange
    payload = {"board": [[0] * 4] * 4, "score": 5, "move_count": 1, "game_over": False}
    result = FakeResult(structured=None, content=payload)
    # Act
    state = common.extract_state(result)
    # Assert
    assert state == payload
    assert state is not payload


def test_extract_state_parses_json_string_content() -> None:
    """TC-3: content JSON string is parsed into a dict."""
    # Arrange
    payload = {"board": [[0] * 4] * 4, "score": 0, "move_count": 0, "game_over": False}
    result = FakeResult(structured=None, content=json.dumps(payload))
    # Act
    state = common.extract_state(result)
    # Assert
    assert state == payload


def test_extract_state_returns_mapping_item_containing_board() -> None:
    """TC-4: content Sequence of Mapping prefers an item containing 'board'."""
    # Arrange
    payload = {"board": [[0] * 4] * 4, "score": 0, "move_count": 0, "game_over": False}
    result = FakeResult(structured=None, content=[{"text": "ignored"}, payload])
    # Act
    state = common.extract_state(result)
    # Assert
    assert state == payload


def test_extract_state_parses_text_mapping_item() -> None:
    """TC-5: content Sequence of Mapping with {'text': '<json>'} parses JSON."""
    # Arrange
    payload = {"board": [[0] * 4] * 4, "score": 0, "move_count": 0, "game_over": False}
    result = FakeResult(structured=None, content=[{"text": json.dumps(payload)}])
    # Act
    state = common.extract_state(result)
    # Assert
    assert state == payload


def test_extract_state_parses_object_with_text_attribute() -> None:
    """TC-6: content Sequence of objects exposing .text JSON parses JSON."""
    # Arrange
    payload = {"board": [[0] * 4] * 4, "score": 0, "move_count": 0, "game_over": False}
    result = FakeResult(structured=None, content=[SimpleNamespace(text=json.dumps(payload))])
    # Act
    state = common.extract_state(result)
    # Assert
    assert state == payload


def test_extract_state_raises_value_error_on_error_result() -> None:
    """TC-7: result with is_error=True raises ValueError."""
    # Arrange
    result = FakeResult(is_error=True, structured={"board": [[0] * 4] * 4})
    # Act / Assert
    with pytest.raises(ValueError, match=r"^Instrument tool call returned error:"):
        common.extract_state(result)


@pytest.mark.parametrize("bad_content", [12345, []])
def test_extract_state_raises_value_error_when_undecodable(bad_content: Any) -> None:
    """TC-8: undecodable content (scalar or empty sequence) raises ValueError."""
    # Arrange
    result = FakeResult(structured=None, content=bad_content)
    # Act / Assert
    with pytest.raises(ValueError, match=r"^Could not decode state mapping from tool result:"):
        common.extract_state(result)


def test_extract_state_propagates_json_decode_error() -> None:
    """TC-9: invalid JSON string content propagates json.JSONDecodeError."""
    # Arrange
    result = FakeResult(structured=None, content="{not json")
    # Act / Assert
    with pytest.raises(json.JSONDecodeError):
        common.extract_state(result)


# --- Group B: load_board_args and constants (TC-10..TC-13) ---


def test_load_board_args_defaults_to_seeded_board_and_zero_score() -> None:
    """TC-10: load_board_args() defaults to SEEDED_BOARD and score=0."""
    # Act
    args = common.load_board_args()
    # Assert
    assert args == {"board": common.SEEDED_BOARD, "score": 0}
    assert args["board"] is common.SEEDED_BOARD


def test_load_board_args_accepts_explicit_board_and_score() -> None:
    """TC-11: load_board_args accepts explicit board and score."""
    # Arrange
    board = [[0] * 4 for _ in range(4)]
    # Act
    args = common.load_board_args(board=board, score=12)
    # Assert
    assert args == {"board": board, "score": 12}


def test_load_board_args_returns_fresh_dict_each_call() -> None:
    """TC-12: two calls to load_board_args() return distinct dict objects."""
    # Act
    first = common.load_board_args()
    second = common.load_board_args()
    first["score"] = 99
    # Assert
    assert first is not second
    assert second["score"] == 0


def test_clip_common_constants_pinned() -> None:
    """TC-13: shared clip constants match the frozen seeded-board values."""
    # Assert
    assert common.DEFAULT_SEED == 42
    assert common.MOVE_DIRECTIONS == ("left", "down", "right", "up")
    assert common.MOVE_AFTER_MS == 200
    assert common.SEEDED_BOARD == [
        [2, 2, 0, 0],
        [0, 4, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ]


# --- Group C: AST source-scan pins (TC-14..TC-16) ---


def test_clips_02_and_03_import_extract_state_from_clip_common() -> None:
    """TC-14 (AC-1): clips 02 and 03 define no _extract_state and import from scripts._clip_common."""
    # Arrange
    clip_paths = (
        DEMO_ROOT / "scripts" / "clip_02_ttic_setup.py",
        DEMO_ROOT / "scripts" / "clip_03_mcp_setup.py",
    )
    required_imports = {
        "extract_state",
        "SEEDED_BOARD",
        "DEFAULT_SEED",
        "MOVE_DIRECTIONS",
        "MOVE_AFTER_MS",
    }
    forbidden_module_assigns = {
        "SEEDED_BOARD",
        "DEFAULT_SEED",
        "MOVE_DIRECTIONS",
        "MOVE_AFTER_MS",
    }

    for clip_path in clip_paths:
        source = clip_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(clip_path))

        # Act
        func_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
        imported_from_common = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == "scripts._clip_common"
            for alias in node.names
        }
        module_assigned: set[str] = set()
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        module_assigned.add(target.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                module_assigned.add(node.target.id)

        has_json_loads = any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "json"
            and node.func.attr == "loads"
            for node in ast.walk(tree)
        )

        # Assert
        assert (
            "_extract_state" not in func_names
        ), f"{clip_path.name} must not define _extract_state"
        assert required_imports.issubset(imported_from_common), (
            f"{clip_path.name} missing imports from scripts._clip_common: "
            f"{required_imports - imported_from_common}"
        )
        assert forbidden_module_assigns.isdisjoint(module_assigned), (
            f"{clip_path.name} must not reassign shared constants: "
            f"{forbidden_module_assigns & module_assigned}"
        )
        assert not has_json_loads, f"{clip_path.name} must not call json.loads directly"


def test_instrument_has_no_importlib_and_static_http_endpoint_import() -> None:
    """TC-15 (AC-4): harness/instrument.py uses static HttpEndpoint import with no importlib fallback."""
    # Arrange
    instrument_path = DEMO_ROOT / "harness" / "instrument.py"
    source = instrument_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(instrument_path))

    # Act
    has_static_http_endpoint = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "taketurn.instrument.models"
        and any(alias.name == "HttpEndpoint" for alias in node.names)
        for node in ast.walk(tree)
    )
    has_getattr_http_endpoint = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == "HttpEndpoint"
        for node in ast.walk(tree)
    )
    http_endpoint_vars: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "HttpEndpoint"
        ):
            http_endpoint_vars.add(node.targets[0].id)

    endpoint_kw_values = [
        kw.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "attach_mcp"
        for kw in node.keywords
        if kw.arg == "endpoint"
    ]

    # Assert
    assert "importlib" not in source
    assert "ModuleNotFoundError" not in source
    assert has_static_http_endpoint is True
    assert has_getattr_http_endpoint is False
    assert len(endpoint_kw_values) >= 1
    for value in endpoint_kw_values:
        is_direct_call = (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id == "HttpEndpoint"
        )
        is_bound_var = isinstance(value, ast.Name) and value.id in http_endpoint_vars
        assert (
            is_direct_call or is_bound_var
        ), "attach_mcp endpoint= must be an HttpEndpoint(...) call or variable bound to one"


def test_clip_common_does_not_import_harness() -> None:
    """TC-16: scripts/_clip_common.py never imports harness (preserves scripts -> harness direction)."""
    # Arrange
    common_path = DEMO_ROOT / "scripts" / "_clip_common.py"
    source = common_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(common_path))

    # Act
    harness_imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "harness" or alias.name.startswith("harness."):
                    harness_imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == "harness" or mod.startswith("harness."):
                harness_imports.append(mod)

    # Assert
    assert harness_imports == []
