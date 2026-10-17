"""Dispatcher constants verification (Phase 2 Sprint 2 Task 7)."""

from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope
from src.instrumentation.dispatcher import constants


def test_dispatcher_constants_match_error_table() -> None:
    assert constants.DEFAULT_TIMEOUT_S == 2.0
    assert constants.MAX_ITEMS_PER_FRAME == 32
    envelope = to_envelope(CoreError(ErrorCode.TIMEOUT, "stall"))
    assert envelope["tt_code"] == "TT-131"
    assert constants.TIMEOUT_TT_CODE == envelope["tt_code"]


def test_i9_policy_table_literals() -> None:
    assert constants.GAME_OVER_ALLOWED.isdisjoint(constants.GAME_OVER_REFUSED)
    assert constants.GAME_OVER_REFUSED == frozenset(
        {"load_board", "set_seed", "set_high_score_path"}
    )
    assert "reset" in constants.GAME_OVER_ALLOWED
    assert "game://state" in constants.GAME_OVER_ALLOWED
    assert "game://achievements" in constants.GAME_OVER_ALLOWED
