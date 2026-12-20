"""Phase 4 Sprint 1 Task 5 debt tests: fail-closed game_over() and core-output guard.

Headless, stdlib + pytest only. The fail-closed tests use local fake port objects;
the core-output regression guard uses the seeded_port fixture from conftest.py.
"""

from __future__ import annotations

import pytest

from src.game.achievements import ACHIEVEMENTS
from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.schema import build_state
from src.instrumentation.core.tools import RESOURCES, CoreTools


class _RaisingPort:
    """Fake port whose game_over probe raises RuntimeError."""

    def game_over(self) -> bool:
        raise RuntimeError("boom")


class _NoProbePort:
    """Fake port with no game_over attribute."""


class _TruthyPort:
    """Fake port whose game_over probe returns a truthy non-bool value."""

    def game_over(self) -> int:
        return 1


def test_core_tools_game_over_raises_core_error_internal_when_probe_raises():
    # Arrange
    core = CoreTools(_RaisingPort())
    # Act / Assert
    with pytest.raises(CoreError) as exc_info:
        core.game_over()
    assert exc_info.value.code is ErrorCode.INTERNAL
    assert "RuntimeError" in exc_info.value.message


def test_core_tools_game_over_raises_core_error_internal_when_probe_absent():
    # Arrange
    core = CoreTools(_NoProbePort())
    # Act / Assert
    with pytest.raises(CoreError) as exc_info:
        core.game_over()
    assert exc_info.value.code is ErrorCode.INTERNAL


def test_core_tools_game_over_returns_bool_when_probe_returns_value():
    # Arrange
    core = CoreTools(_TruthyPort())
    # Act
    result = core.game_over()
    # Assert
    assert result is True


def test_core_tool_outputs_unchanged_after_debt_cleanup(seeded_port):
    # Arrange
    port = seeded_port
    core = CoreTools(port, frame_source=lambda: 7)
    expected_state = build_state(port)
    expected_names = [entry.name for entry in ACHIEVEMENTS]
    # Act
    state = core.call("get_state", None)
    achievements = core.call("list_achievements", None)
    ready = core.call("get_ready", None)
    capabilities = core.call("get_capabilities", None)
    state_resource = core.read_resource("game://state")
    # Assert
    assert state == expected_state
    assert "achievements" in achievements
    assert len(achievements["achievements"]) == 10
    assert [entry["name"] for entry in achievements["achievements"]] == expected_names
    for entry in achievements["achievements"]:
        assert set(entry.keys()) == {"name", "description", "unlocked"}
        assert isinstance(entry["unlocked"], bool)
    assert ready == {"ready": False, "frame": 7}
    assert capabilities["schema"] == expected_state["schema"]
    assert [tool["name"] for tool in capabilities["tools"]] == [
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
    assert capabilities["resources"] == sorted(RESOURCES)
    assert state_resource["uri"] == "game://state"
    assert state_resource["mimeType"] == "application/json"
    assert state_resource["text"].encode("utf-8") == encode_bounded(state)


class _CoreErrorPort:
    """Fake port whose game_over probe raises a specific CoreError instance."""

    def __init__(self, error: CoreError) -> None:
        self._error = error

    def game_over(self) -> bool:
        raise self._error


def test_core_tools_game_over_reraises_probe_core_error_unchanged():
    """RF-6d1e5965: CoreTools.game_over re-raises a probe CoreError unchanged."""
    # Arrange
    sentinel = CoreError(ErrorCode.INTERNAL, "probe sentinel")
    core = CoreTools(_CoreErrorPort(sentinel))

    # Act
    with pytest.raises(CoreError) as exc_info:
        core.game_over()

    # Assert
    assert exc_info.value is sentinel
    assert exc_info.value.code is ErrorCode.INTERNAL
    assert exc_info.value.message == "probe sentinel"
