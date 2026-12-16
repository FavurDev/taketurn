"""Red-phase remediation tests for gauntlet c3f69683. Headless, stdlib + pytest only."""

from __future__ import annotations

import dataclasses
import inspect
import pathlib
import threading

import pytest

import src.instrumentation.core.tools as tools_mod
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.schema import build_state
from src.instrumentation.core.tools import RESOURCES, TOOLS, CoreTools
from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher, WorkItem

DECLARED_PEER_SCHEMA_ID = "favur2048.state/1"


def test_invoke_propagates_handler_type_error_once(seeded_port, snapshot, monkeypatch):
    # Arrange
    before = snapshot(seeded_port._app)
    calls = {"n": 0}

    def handler(port, params, frame_source):
        calls["n"] += 1
        port.install_run(board=[[0] * 4 for _ in range(4)], score=0)
        raise TypeError("boom")

    spec = dataclasses.replace(TOOLS["get_state"], handler=handler)
    monkeypatch.setitem(TOOLS, "get_state", spec)
    core = CoreTools(seeded_port)
    # Act
    with pytest.raises(TypeError):
        core.call("get_state", {})
    # Assert
    assert calls["n"] == 1
    assert snapshot(seeded_port._app) == before


def test_invoke_two_arg_handler_compatibility(seeded_port):
    # Arrange
    from src.instrumentation.core.tools import _invoke

    seen = {}

    def handler(port, frame_source):
        seen["args"] = (port, frame_source)
        return "two-arg-ok"

    # Act
    result = _invoke(handler, seeded_port, {}, "src")
    # Assert
    assert result == "two-arg-ok"
    assert seen["args"] == (seeded_port, "src")


def test_invoke_three_arg_handler_with_varargs(seeded_port):
    # Arrange
    from src.instrumentation.core.tools import _invoke

    seen = {}

    def handler(port, *rest):
        seen["args"] = (port,) + tuple(rest)
        return "varargs-ok"

    # Act
    result = _invoke(handler, seeded_port, {"a": 1}, "src")
    # Assert
    assert result == "varargs-ok"
    assert seen["args"] == (seeded_port, {"a": 1}, "src")


def test_invoke_incompatible_arity_raises_type_error(seeded_port):
    # Arrange
    from src.instrumentation.core.tools import _invoke

    def handler(port):
        return "unreachable"

    # Act / Assert
    with pytest.raises(TypeError):
        _invoke(handler, seeded_port, {}, "src")


def test_dispatcher_internal_names_operation_on_handler_type_error(
    seeded_port, snapshot, monkeypatch
):
    # Arrange
    before = snapshot(seeded_port._app)

    def handler(port, params, frame_source):
        port.install_run(board=[[0] * 4 for _ in range(4)], score=0)
        raise TypeError("boom")

    spec = dataclasses.replace(TOOLS["get_state"], handler=handler)
    monkeypatch.setitem(TOOLS, "get_state", spec)
    core = CoreTools(seeded_port)
    dispatcher = MainThreadDispatcher(
        core, owner_thread_id=threading.get_ident(), game_over_source=lambda: False
    )
    item = WorkItem(name="get_state", params={}, event=dispatcher._event_factory())
    dispatcher._queue.put(item)
    # Act
    dispatcher.service_frame()
    # Assert
    assert item.outcome["ok"] is False
    assert item.outcome["error"]["code"] == "INTERNAL"
    assert item.outcome["error"]["message"] == "get_state: TypeError"
    assert snapshot(seeded_port._app) == before


@pytest.mark.parametrize(
    ("tool", "params", "expected"),
    [
        ("reset", {"seed": "SENTINEL_X"}, "reset: seed: expected integer"),
        ("set_seed", {"seed": -1}, "set_seed: seed: out of range 0..2**63-1"),
        ("load_board", {"board": [[0]]}, "load_board: board: expected 4 rows"),
        ("load_board", {"score": -1}, "load_board: score: out of range >= 0"),
        (
            "set_high_score_path",
            {"path": "relative/path"},
            "set_high_score_path: path: must be absolute",
        ),
    ],
)
def test_rejection_messages_name_field_and_rule(seeded_port, tool, params, expected):
    # Arrange
    core = CoreTools(seeded_port)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call(tool, params)
    # Assert
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert exc_info.value.message == expected
    assert "SENTINEL_X" not in exc_info.value.message


def test_unknown_key_names_offending_key(seeded_port):
    # Arrange
    core = CoreTools(seeded_port)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call("reset", {"bogus_key": "SENTINEL_X"})
    # Assert
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert exc_info.value.message == "reset: unknown parameter: bogus_key"
    assert "SENTINEL_X" not in exc_info.value.message


def test_read_tool_accepts_empty_and_none_params(seeded_port):
    # Arrange
    core = CoreTools(seeded_port)
    expected = build_state(seeded_port)
    # Act / Assert
    assert core.call("get_state", {}) == expected
    assert core.call("get_state", None) == expected


def test_read_tool_rejects_non_mapping_params(seeded_port):
    # Arrange
    core = CoreTools(seeded_port)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call("get_state", [1])
    # Assert
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert exc_info.value.message == "get_state: params: expected object"


def test_read_tool_rejects_unknown_key_naming_first_key(seeded_port):
    # Arrange
    core = CoreTools(seeded_port)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call("list_achievements", {"x": 1})
    # Assert
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert exc_info.value.message == "list_achievements: unknown parameter: x"


def test_tool_layer_has_no_app_reference():
    # Arrange
    src = pathlib.Path(tools_mod.__file__).read_text(encoding="utf-8")
    # Act / Assert
    assert "_app" not in src
    assert "is_game_over" not in src
    assert "getattr(" not in inspect.getsource(ModelPort.board)
    assert "._grid" in inspect.getsource(ModelPort.board)


def test_model_port_board_returns_fresh_copy(seeded_port):
    # Arrange
    snap = [row[:] for row in seeded_port.board()]
    # Act
    g = seeded_port.board()
    g[0][0] = 9999
    # Assert
    assert seeded_port.board() == snap


def test_capabilities_enumeration_and_peer_schema_id(seeded_port):
    # Arrange
    core = CoreTools(seeded_port)
    # Act
    caps = core.call("get_capabilities", {})
    state = core.call("get_state", {})
    # Assert
    assert caps["schema"] == DECLARED_PEER_SCHEMA_ID == state["schema"]
    assert [t["name"] for t in caps["tools"]] == list(TOOLS)
    assert caps["resources"] == sorted(RESOURCES)
    for entry in caps["tools"]:
        assert set(entry.keys()) == {"name", "description", "input_schema", "mutates"}
    by_name = {t["name"]: t for t in caps["tools"]}
    assert by_name["get_capabilities"]["mutates"] is False


def test_capabilities_allowed_while_game_over():
    # Arrange
    from src.instrumentation.dispatcher.constants import GAME_OVER_ALLOWED

    # Act / Assert
    assert "get_capabilities" in GAME_OVER_ALLOWED
