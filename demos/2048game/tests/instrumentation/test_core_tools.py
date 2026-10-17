"""Headless TDD red-phase suite for CoreTools read tools and resources. Stdlib + pytest only."""

import pytest

from src.game.achievements import ACHIEVEMENTS
from src.instrumentation import core as core_pkg
from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.schema import build_state
from src.instrumentation.core.tools import RESOURCES, TOOLS, CoreTools, ToolSpec


def test_get_state_happy_path(seeded_port):
    # Arrange
    port = seeded_port
    expected = build_state(port)
    core = CoreTools(port)
    # Act
    result = core.call("get_state", None)
    # Assert
    assert result == expected


def test_list_achievements_shape(seeded_port):
    # Arrange
    port = seeded_port
    core = CoreTools(port)
    expected_names = [entry.name for entry in ACHIEVEMENTS]
    # Act
    result = core.call("list_achievements", None)
    # Assert
    assert "achievements" in result
    assert len(result["achievements"]) == 10
    assert [entry["name"] for entry in result["achievements"]] == expected_names
    for entry in result["achievements"]:
        assert set(entry.keys()) == {"name", "description", "unlocked"}
        assert isinstance(entry["unlocked"], bool)


def test_get_ready_reports_renderer_and_frame(seeded_port):
    # Arrange
    port = seeded_port
    core = CoreTools(port, frame_source=lambda: 7)
    # Act
    result = core.call("get_ready", None)
    # Assert
    assert result == {"ready": False, "frame": 7}


def test_resources_byte_equal_tools(seeded_port):
    # Arrange
    port = seeded_port
    core = CoreTools(port)
    # Act
    state_resource = core.read_resource("game://state")
    ach_resource = core.read_resource("game://achievements")
    # Assert
    assert state_resource["uri"] == "game://state"
    assert state_resource["mimeType"] == "application/json"
    assert state_resource["text"].encode("utf-8") == encode_bounded(core.call("get_state", None))
    assert ach_resource["uri"] == "game://achievements"
    assert ach_resource["mimeType"] == "application/json"
    assert ach_resource["text"].encode("utf-8") == encode_bounded(core.call("list_achievements", None))


def test_unknown_names_rejected_without_state_change(seeded_port):
    # Arrange
    port = seeded_port
    core = CoreTools(port)
    before = encode_bounded(build_state(port))
    forbidden = ["move", "undo", "quit", "reset", "load_board", "set_seed", "set_high_score_path"]
    # Act + Assert
    for name in forbidden:
        assert name not in TOOLS
        with pytest.raises(CoreError) as exc_info:
            core.call(name, None)
        assert exc_info.value.code == ErrorCode.UNKNOWN_TOOL
    with pytest.raises(CoreError) as exc_info:
        core.read_resource("game://nope")
    assert exc_info.value.code == ErrorCode.UNKNOWN_RESOURCE
    after = encode_bounded(build_state(port))
    assert after == before


def test_call_enforces_bound(seeded_port, monkeypatch):
    # Arrange
    port = seeded_port
    core = CoreTools(port)

    def oversized_handler(port, frame_source):
        return {"k": "x" * 70000}

    spec = ToolSpec(
        name="big",
        description="test-only",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=oversized_handler,
        mutates=False,
    )
    monkeypatch.setitem(TOOLS, "big", spec)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call("big", None)
    # Assert
    assert exc_info.value.code == ErrorCode.RESULT_TOO_LARGE


def test_params_rejected_on_read_tool(seeded_port):
    # Arrange
    port = seeded_port
    core = CoreTools(port)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call("get_state", {})
    # Assert
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert exc_info.value.message == "get_state: params not accepted"
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call("list_achievements", {"x": 1})
    # Assert
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert exc_info.value.message == "list_achievements: params not accepted"


def test_tools_registry_shape():
    # Arrange
    expected_schema = {"type": "object", "properties": {}, "additionalProperties": False}
    # Act
    names = sorted(TOOLS.keys())
    # Assert
    assert names == ["get_ready", "get_state", "list_achievements"]
    for spec in TOOLS.values():
        assert spec.mutates is False
        assert spec.input_schema == expected_schema
    assert sorted(RESOURCES.keys()) == ["game://achievements", "game://state"]
    assert RESOURCES["game://state"] == "get_state"
    assert RESOURCES["game://achievements"] == "list_achievements"


def test_core_exports_include_tools():
    # Arrange
    pkg = core_pkg
    # Act
    exported = pkg.__all__
    # Assert
    for name in ("CoreTools", "TOOLS", "RESOURCES", "CoreError", "ErrorCode"):
        assert name in exported
        assert getattr(pkg, name) is not None
