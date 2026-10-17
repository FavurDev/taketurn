"""Dispatcher package marker (Phase 2 Sprint 2 Task 7)."""

from src.instrumentation.dispatcher.constants import (
    DEFAULT_TIMEOUT_S,
    GAME_OVER_ALLOWED,
    GAME_OVER_REFUSED,
    IDLE_BUDGET_NS,
    IDLE_SAMPLE_FRAMES,
    MAX_ITEMS_PER_FRAME,
    TIMEOUT_TT_CODE,
)

__all__ = [
    "DEFAULT_TIMEOUT_S",
    "GAME_OVER_ALLOWED",
    "GAME_OVER_REFUSED",
    "IDLE_BUDGET_NS",
    "IDLE_SAMPLE_FRAMES",
    "MAX_ITEMS_PER_FRAME",
    "TIMEOUT_TT_CODE",
]
