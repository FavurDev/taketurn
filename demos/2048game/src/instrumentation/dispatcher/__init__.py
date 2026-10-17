"""Dispatcher package marker (Phase 2 Sprint 2 Tasks 7 and 8)."""

from src.instrumentation.dispatcher.constants import (
    DEFAULT_TIMEOUT_S,
    GAME_OVER_ALLOWED,
    GAME_OVER_REFUSED,
    IDLE_BUDGET_NS,
    IDLE_SAMPLE_FRAMES,
    MAX_ITEMS_PER_FRAME,
    TIMEOUT_TT_CODE,
)
from src.instrumentation.dispatcher.dispatcher import CallOutcome, MainThreadDispatcher
from src.instrumentation.dispatcher.hook import HookHandle, install

__all__ = [
    "DEFAULT_TIMEOUT_S",
    "GAME_OVER_ALLOWED",
    "GAME_OVER_REFUSED",
    "IDLE_BUDGET_NS",
    "IDLE_SAMPLE_FRAMES",
    "MAX_ITEMS_PER_FRAME",
    "TIMEOUT_TT_CODE",
    "CallOutcome",
    "HookHandle",
    "MainThreadDispatcher",
    "install",
]
