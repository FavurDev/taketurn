"""TDD red-phase suite for ModelPort reads and State schema. Headless, seeded, stdlib+pytest only."""

import json

from src.game.achievements import ACHIEVEMENTS
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.schema import (
    build_achievements,
    build_state,
    validate_board,
    validate_path,
    validate_score,
    validate_seed,
)

EXPECTED_KEYS = [
    "schema",
    "rows",
    "cols",
    "board",
    "score",
    "high_score",
    "move_count",
    "history_depth",
    "game_over",
    "achievements_unlocked",
    "twist",
]
EXPECTED_ACCESSORS = {
    "board",
    "score",
    "best",
    "move_count",
    "history_depth",
    "game_over",
    "running",
    "renderer",
    "achievements_unlocked",
    "twist_name",
    "twist_preview",
    "high_score_path",
}


def _encode(state):
    # Arrange: state dict built from a port.
    # Act: encode via bound module if present, else compact JSON fallback.
    try:
        from src.instrumentation.core import bound as _bound

        return _bound.encode_bounded(state)
    except ImportError:
        return json.dumps(state, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def test_port_surface_read_only(seeded_port):
    # Arrange: fixture-wrapped port.
    port = seeded_port
    # Act: call each read accessor once.
    values = {
        "board": port.board(),
        "score": port.score(),
        "best": port.best(),
        "move_count": port.move_count(),
        "history_depth": port.history_depth(),
        "game_over": port.game_over(),
        "running": port.running(),
        "renderer": port.renderer(),
        "achievements_unlocked": port.achievements_unlocked(),
        "twist_name": port.twist_name(),
        "twist_preview": port.twist_preview(),
        "high_score_path": port.high_score_path(),
    }
    # Assert: no raise, renderer None, exact read surface.
    assert values["renderer"] is None
    public = {n for n in dir(port) if not n.startswith("_")}
    assert EXPECTED_ACCESSORS <= public
    assert not any(
        n.startswith(("set_", "install_", "apply_")) and n not in ("set_high_score", "install_run")
        for n in public
    )


def test_state_shape_and_key_order(seeded_port):
    # Arrange: fixture port.
    port = seeded_port
    # Act: build state.
    state = build_state(port)
    # Assert: frozen key order, schema tag, live-derived shape, twist shape.
    assert list(state.keys()) == EXPECTED_KEYS
    assert state["schema"] == "favur2048.state/1"
    assert state["rows"] == len(port.board())
    assert state["cols"] == len(port.board()[0])
    assert state["board"] == port.board()
    assert list(state["twist"].keys()) == ["name", "preview"]
    assert state["twist"]["name"] == port.twist_name()
    preview = state["twist"]["preview"]
    assert preview is None or list(preview.keys()) == ["value", "row", "col"]


def test_achievements_ordering(seeded_port):
    # Arrange: registry names + fixture port.
    registry_names = [a.name for a in ACHIEVEMENTS]
    # Act: build achievements.
    result = build_achievements(seeded_port)
    # Assert: length, registry order, entry keys, unlocked flags.
    assert len(result["achievements"]) == len(ACHIEVEMENTS)
    assert [e["name"] for e in result["achievements"]] == registry_names
    unlocked = seeded_port.achievements_unlocked()
    for entry in result["achievements"]:
        assert list(entry.keys()) == ["name", "description", "unlocked"]
        assert entry["unlocked"] == (entry["name"] in unlocked)


def test_state_equal_seed_byte_identical(app_factory, tmp_path):
    # Arrange: two fresh apps with the same seed.
    app_a = app_factory(12345, tmp_path / "a.json")
    app_b = app_factory(12345, tmp_path / "b.json")
    # Act: encode both states.
    bytes_a = _encode(build_state(ModelPort(app_a)))
    bytes_b = _encode(build_state(ModelPort(app_b)))
    # Assert: byte-identical.
    assert bytes_a == bytes_b


def test_state_read_is_non_mutating(seeded_port, seeded_app):
    # Arrange: snapshot of the live grid.
    before = [row[:] for row in seeded_app.board._grid]
    # Act: build state and mutate the returned board.
    state = build_state(seeded_port)
    state["board"][0][0] = 999
    # Assert: live model unchanged.
    assert seeded_app.board._grid == before


def test_state_matches_model_after_moves_and_undo(seeded_port, seeded_app):
    # Arrange: fixture app + port.
    app = seeded_app
    port = seeded_port
    # Act: several moves then an undo, then build state.
    for direction in ("left", "up", "right", "down", "left"):
        app.apply_move(direction)
    app.apply_undo()
    state = build_state(port)
    # Assert: field-by-field fidelity against the live model.
    assert state["board"] == app.board._grid
    assert state["score"] == app.score.value
    assert state["high_score"] == max(app.best, app.score.value)
    assert state["move_count"] == app.move_count
    assert state["history_depth"] == app.history.depth()
    assert state["game_over"] == app.game_over
    registry_names = [a.name for a in ACHIEVEMENTS]
    assert state["achievements_unlocked"] == [
        n for n in registry_names if n in app.achievements.unlocked
    ]
    assert state["twist"]["name"] == app.twist.describe()


def test_validate_seed_accepts_bounds():
    # Arrange: boundary seeds.
    # Act / Assert: both accepted.
    assert validate_seed(0) is True
    assert validate_seed(2**63 - 1) is True


def test_validate_seed_rejects_bool():
    # Arrange: bools masquerading as ints.
    # Act / Assert: rejected.
    assert validate_seed(True) is False
    assert validate_seed(False) is False


def test_validate_seed_rejects_out_of_range():
    # Arrange: out-of-range seeds.
    # Act / Assert: rejected.
    assert validate_seed(-1) is False
    assert validate_seed(2**63) is False


def test_validate_seed_rejects_non_int():
    # Arrange: non-int seeds.
    # Act / Assert: rejected.
    assert validate_seed(1.0) is False
    assert validate_seed("1") is False
    assert validate_seed(None) is False


def test_validate_board_accepts_valid_grid():
    # Arrange: 4x4 grid of 0 and legal powers of two.
    grid = [[0, 2, 4, 8], [16, 32, 64, 128], [256, 512, 1024, 2048], [4096, 8192, 16384, 131072]]
    # Act / Assert: accepted.
    assert validate_board(grid, 4, 4) is True


def test_validate_board_rejects_ragged():
    # Arrange: grid with one short row.
    grid = [[0, 2, 4, 8], [2, 4], [0, 0, 0, 0], [0, 0, 0, 0]]
    # Act / Assert: rejected.
    assert validate_board(grid, 4, 4) is False


def test_validate_board_rejects_illegal_cells():
    # Arrange: one illegal cell each in a 1x1 grid.
    # Act / Assert: each rejected.
    for bad in (1, 3, 262144, -2, True, "2"):
        assert validate_board([[bad]], 1, 1) is False


def test_validate_score_accepts_zero_and_positive():
    # Arrange / Act / Assert: zero and positive accepted.
    assert validate_score(0) is True
    assert validate_score(100) is True


def test_validate_score_rejects_bool_negative_non_int():
    # Arrange / Act / Assert: bool, negative, float, None rejected.
    assert validate_score(True) is False
    assert validate_score(-1) is False
    assert validate_score(1.0) is False
    assert validate_score(None) is False


def test_validate_path_accepts_absolute_file_in_existing_parent(tmp_path):
    # Arrange: non-existent file in an existing parent.
    # Act / Assert: accepted.
    assert validate_path(str(tmp_path / "new.json")) is True


def test_validate_path_rejects_invalid(tmp_path):
    # Arrange: empty, relative, NUL, missing parent, existing directory.
    # Act / Assert: each rejected.
    assert validate_path("") is False
    assert validate_path("relative.json") is False
    assert validate_path("a\x00b") is False
    assert validate_path(str(tmp_path / "missing" / "x.json")) is False
    assert validate_path(str(tmp_path)) is False


def test_achievements_entries_cover_registry(seeded_port):
    # Arrange: fixture port.
    # Act: build achievements.
    result = build_achievements(seeded_port)
    # Assert: every registry name exactly once, description matches, bool flag.
    by_name = {a.name: a.description for a in ACHIEVEMENTS}
    names = [e["name"] for e in result["achievements"]]
    assert sorted(names) == sorted(by_name)
    assert len(set(names)) == len(names)
    for entry in result["achievements"]:
        assert entry["description"] == by_name[entry["name"]]
        assert isinstance(entry["unlocked"], bool)
