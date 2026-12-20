"""Headless TDD red-phase suite for CoreTools read tools and resources. Stdlib + pytest only."""

import pytest
from src.game import rules as game_rules
from src.game.achievements import ACHIEVEMENTS
from src.game.board import Board
from src.game.score import save_high_score
from src.instrumentation import core as core_pkg
from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.schema import build_state
from src.instrumentation.core.tools import (
    RESOURCES,
    TOOLS,
    CoreTools,
    ToolSpec,
    build_capabilities,
)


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
    assert ach_resource["text"].encode("utf-8") == encode_bounded(
        core.call("list_achievements", None)
    )


def test_unknown_names_rejected_without_state_change(seeded_port):
    # Arrange
    port = seeded_port
    core = CoreTools(port)
    before = encode_bounded(build_state(port))
    forbidden = ["move", "undo", "quit", "nope"]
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
    expected = build_state(port)
    # Act
    result = core.call("get_state", {})
    # Assert
    assert result == expected
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call("list_achievements", {"x": 1})
    # Assert
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert exc_info.value.message == "list_achievements: unknown parameter: x"


def test_tools_registry_shape():
    # Arrange
    expected_empty = {"type": "object", "properties": {}, "additionalProperties": False}
    # Act
    names = sorted(TOOLS.keys())
    # Assert
    assert names == [
        "get_capabilities",
        "get_ready",
        "get_rules",
        "get_state",
        "list_achievements",
        "load_board",
        "reset",
        "set_high_score_path",
        "set_seed",
        "simulate_move",
    ]
    for name in ("get_ready", "get_rules", "get_state", "list_achievements", "get_capabilities"):
        assert TOOLS[name].mutates is False
        assert TOOLS[name].input_schema == expected_empty
    assert TOOLS["get_rules"].refused_on_game_over is False
    sim_spec = TOOLS["simulate_move"]
    assert sim_spec.mutates is False
    assert sim_spec.refused_on_game_over is False
    assert sim_spec.input_schema["required"] == ["direction"]
    assert sim_spec.input_schema["additionalProperties"] is False
    assert sim_spec.input_schema["properties"]["direction"]["enum"] == [
        "up",
        "down",
        "left",
        "right",
    ]
    for name in ("reset", "load_board", "set_seed", "set_high_score_path"):
        assert TOOLS[name].mutates is True
        assert TOOLS[name].input_schema["additionalProperties"] is False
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


_SETUP_TOOLS = ("reset", "load_board", "set_seed", "set_high_score_path")

_LEGAL_GRID = [
    [2, 4, 8, 16],
    [32, 64, 128, 256],
    [512, 1024, 2048, 4096],
    [8192, 16384, 32768, 65536],
]


def test_reset_seed_determinism(app_factory, tmp_path):
    # Arrange
    app_a = app_factory(12345, tmp_path / "a.json")
    app_b = app_factory(12345, tmp_path / "b.json")
    app_c = app_factory(999, tmp_path / "c.json")
    tools_a = CoreTools(ModelPort(app_a), frame_source=app_a)
    tools_b = CoreTools(ModelPort(app_b), frame_source=app_b)
    tools_c = CoreTools(ModelPort(app_c), frame_source=app_c)
    # Act
    state_a = tools_a.call("reset", {"seed": 12345})
    state_b = tools_b.call("reset", {"seed": 12345})
    state_c = tools_c.call("reset", {"seed": 999})
    # Assert
    assert encode_bounded(state_a) == encode_bounded(state_b)
    assert encode_bounded(state_a) != encode_bounded(state_c)
    assert state_a["move_count"] == 0
    assert state_a["history_depth"] == 0
    assert state_c["move_count"] == 0
    assert state_c["history_depth"] == 0


def test_set_seed_is_one_shot(app_factory, tmp_path):
    # Arrange
    app = app_factory(1, tmp_path / "hs.json")
    tools = CoreTools(ModelPort(app), frame_source=app)
    control = CoreTools(ModelPort(app_factory(1, tmp_path / "ctl.json")), frame_source=app)
    # Act
    tools.call("set_seed", {"seed": 4242})
    first = tools.call("reset", {})
    second = tools.call("reset", {})
    expected = control.call("reset", {"seed": 4242})
    # Assert
    assert encode_bounded(first) == encode_bounded(expected)
    assert encode_bounded(second) != encode_bounded(first)


def test_load_board_installs_state(seeded_app):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    grid = [row[:] for row in _LEGAL_GRID]
    # Act
    result = tools.call("load_board", {"board": grid, "score": 512})
    # Assert
    assert result["board"] == grid
    assert result["score"] == 512
    assert result["move_count"] == 0
    assert result["history_depth"] == 0
    assert result["game_over"] == game_rules.is_game_over(Board(grid=grid))
    assert ModelPort(seeded_app).board() == grid


def test_set_high_score_path_reads_never_writes(tmp_path, app_factory):
    # Arrange
    target = tmp_path / "hs.json"
    save_high_score(str(target), 777)
    bytes_before = target.read_bytes()
    mtime_before = target.stat().st_mtime_ns
    app = app_factory(3, tmp_path / "other.json")
    tools = CoreTools(ModelPort(app), frame_source=app)
    # Act
    result = tools.call("set_high_score_path", {"path": str(target)})
    # Assert
    assert result["high_score"] == 777
    assert result["high_score_path"] == str(target)
    assert ModelPort(app).high_score_path() == str(target)
    assert ModelPort(app).best() == 777
    assert target.read_bytes() == bytes_before
    assert target.stat().st_mtime_ns == mtime_before
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(p.name for p in tmp_path.iterdir())
    absent = tmp_path / "absent.json"
    result2 = tools.call("set_high_score_path", {"path": str(absent)})
    assert result2["high_score"] == 0
    assert not absent.exists()


def test_load_board_shape_derived_from_model(seeded_app):
    # Arrange
    port = ModelPort(seeded_app)
    live = port.board()
    rows = len(live)
    cols = len(live[0])
    tools = CoreTools(port, frame_source=seeded_app)
    # Act: exact shape accepted
    good = [[0] * cols for _ in range(rows)]
    result = tools.call("load_board", {"board": good, "score": 0})
    # Assert
    assert result["board"] == good
    # Act + Assert: rows+1 rejected
    bad_rows = [[0] * cols for _ in range(rows + 1)]
    with pytest.raises(CoreError) as exc_info:
        tools.call("load_board", {"board": bad_rows, "score": 0})
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert repr(bad_rows) not in exc_info.value.message
    # Act + Assert: cols-1 rejected
    bad_cols = [[0] * (cols - 1) for _ in range(rows)]
    with pytest.raises(CoreError) as exc_info:
        tools.call("load_board", {"board": bad_cols, "score": 0})
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert repr(bad_cols) not in exc_info.value.message


def test_reset_happy_path(seeded_app):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    # Act
    result = tools.call("reset", {})
    # Assert
    assert set(result.keys()) == set(build_state(ModelPort(seeded_app)).keys())
    assert result["move_count"] == 0
    assert result["history_depth"] == 0


def test_reset_with_explicit_seed_happy_path(seeded_app):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    # Act
    result = tools.call("reset", {"seed": 0})
    # Assert
    assert result["move_count"] == 0
    assert result["history_depth"] == 0


def test_load_board_happy_path(seeded_app):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    # Act
    result = tools.call("load_board", {"board": [row[:] for row in _LEGAL_GRID], "score": 0})
    # Assert
    assert result["board"] == _LEGAL_GRID
    assert result["game_over"] == game_rules.is_game_over(
        Board(grid=[row[:] for row in _LEGAL_GRID])
    )


def test_set_seed_happy_path(seeded_app):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    # Act
    result = tools.call("set_seed", {"seed": 11})
    # Assert
    assert result == {"seed": 11, "pending": True}


def test_set_high_score_path_happy_path(seeded_app, tmp_path):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    target = tmp_path / "new.json"
    # Act
    result = tools.call("set_high_score_path", {"path": str(target)})
    # Assert
    assert result["high_score"] == 0
    assert not target.exists()


def test_setup_tools_declare_mutates_true():
    # Arrange
    tools = CoreTools(ModelPort.__new__(ModelPort))
    # Act
    specs = tools._specs if hasattr(tools, "_specs") else TOOLS
    # Assert
    for name in _SETUP_TOOLS:
        assert specs[name].mutates is True
        assert specs[name].input_schema["additionalProperties"] is False


def test_registry_has_expected_tools_and_no_move_undo_quit():
    # Arrange
    # Act
    names = set(TOOLS.keys())
    # Assert
    assert len(TOOLS) == 10
    assert names == {
        "get_capabilities",
        "get_state",
        "list_achievements",
        "get_ready",
        "reset",
        "load_board",
        "set_seed",
        "set_high_score_path",
        "simulate_move",
        "get_rules",
    }
    assert "move" not in names
    assert "undo" not in names
    assert "quit" not in names


def test_unknown_parameter_rejected_for_each_setup_tool(seeded_app):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    base = {
        "reset": {"seed": 1},
        "load_board": {"board": [row[:] for row in _LEGAL_GRID], "score": 0},
        "set_seed": {"seed": 1},
        "set_high_score_path": {"path": "/tmp/x.json"},
    }
    # Act + Assert
    for name in _SETUP_TOOLS:
        params = dict(base[name])
        params["bogus"] = 1
        with pytest.raises(CoreError) as exc_info:
            tools.call(name, params)
        assert exc_info.value.code == ErrorCode.INVALID_PARAMS
        assert exc_info.value.message == name + ": unknown parameter: bogus"
        assert "bogus" in exc_info.value.message


def test_invalid_seed_rejected(seeded_app):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    # Act + Assert
    expected = {
        -1: "reset: seed: out of range 0..2**63-1",
        2**63: "reset: seed: out of range 0..2**63-1",
        True: "reset: seed: expected integer",
        "5": "reset: seed: expected integer",
    }
    for bad in (-1, 2**63, True, "5"):
        with pytest.raises(CoreError) as exc_info:
            tools.call("reset", {"seed": bad})
        assert exc_info.value.code == ErrorCode.INVALID_PARAMS
        # Note: the range bound itself contains "-1", so a substring check is not meaningful; require the exact mandated message.
        assert exc_info.value.message == expected[bad]


def test_invalid_board_rejected(seeded_app):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    ragged = [[0] * 4, [0] * 3, [0] * 4, [0] * 4]
    three = [[3 if (r == 0 and c == 0) else 0 for c in range(4)] for r in range(4)]
    big = [[262144 if (r == 0 and c == 0) else 0 for c in range(4)] for r in range(4)]
    booled = [[True if (r == 0 and c == 0) else 0 for c in range(4)] for r in range(4)]
    # Act + Assert
    for bad in ("nope", ragged, three, big, booled):
        with pytest.raises(CoreError) as exc_info:
            tools.call("load_board", {"board": bad, "score": 0})
        assert exc_info.value.code == ErrorCode.INVALID_PARAMS
        assert repr(bad) not in exc_info.value.message


def test_invalid_path_rejected(seeded_app, tmp_path):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_bytes(b"{not json")
    corrupt_before = corrupt.read_bytes()
    subdir = tmp_path / "sub"
    subdir.mkdir()
    # Act + Assert
    for bad in (
        "",
        "relative/path.json",
        str(subdir),
        str(tmp_path / "missing" / "x.json"),
        str(corrupt),
    ):
        with pytest.raises(CoreError) as exc_info:
            tools.call("set_high_score_path", {"path": bad})
        assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert corrupt.read_bytes() == corrupt_before


def test_failed_write_leaves_state_unchanged(seeded_app, tmp_path):
    # Arrange
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    before = encode_bounded(build_state(ModelPort(seeded_app)))
    # Act
    with pytest.raises(CoreError):
        tools.call("load_board", {"board": [[3] * 4 for _ in range(4)], "score": 0})
    with pytest.raises(CoreError):
        tools.call("reset", {"seed": -1})
    with pytest.raises(CoreError):
        tools.call("set_high_score_path", {"path": "relative.json"})
    # Assert
    after = encode_bounded(build_state(ModelPort(seeded_app)))
    assert after == before


def test_core_never_writes_high_score_file(seeded_app, tmp_path):
    # Arrange
    import pathlib

    target = tmp_path / "hs.json"
    save_high_score(str(target), 42)
    before = target.read_bytes()
    tools = CoreTools(ModelPort(seeded_app), frame_source=seeded_app)
    # Act
    tools.call("reset", {})
    tools.call("set_seed", {"seed": 5})
    tools.call("load_board", {"board": [[0] * 4 for _ in range(4)], "score": 0})
    tools.call("set_high_score_path", {"path": str(target)})
    # Assert
    assert target.read_bytes() == before
    root = pathlib.Path(__file__).resolve().parents[3] / "src" / "instrumentation"
    hits = [p for p in root.rglob("*.py") if "save_high_score" in p.read_text(encoding="utf-8")]
    assert hits == []


def test_registry_order_and_64kib_bound(seeded_app, tmp_path):
    """U3: core registry lists 10 tools in order and every tool result stays under 64 KiB."""
    # Arrange
    expected_order = [
        "get_state",
        "list_achievements",
        "get_ready",
        "reset",
        "load_board",
        "set_seed",
        "set_high_score_path",
        "get_capabilities",
        "simulate_move",
        "get_rules",
    ]
    port = ModelPort(seeded_app)
    tools = CoreTools(port, frame_source=lambda: 0, default_seed=12345)
    hs_path = str(tmp_path / "bound_hs.json")
    valid_calls = [
        ("get_state", None),
        ("list_achievements", None),
        ("get_ready", None),
        ("reset", {"seed": 12345}),
        ("load_board", {"board": [row[:] for row in _LEGAL_GRID], "score": 0}),
        ("set_seed", {"seed": 7}),
        ("set_high_score_path", {"path": hs_path}),
        ("get_capabilities", None),
        ("simulate_move", {"direction": "up"}),
        ("get_rules", None),
    ]

    # Act
    order = list(TOOLS.keys())
    caps = build_capabilities()
    results = [tools.call(name, params) for name, params in valid_calls]

    # Assert
    assert order == expected_order
    assert [entry["name"] for entry in caps["tools"]] == expected_order
    assert len(caps["tools"]) == 10
    for result in results:
        assert len(encode_bounded(result)) <= 65536
