"""Root test conftest re-exporting the frozen Phase 4 harness fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

import tests as _tests_pkg

_DEMO_TESTS_DIR = Path(__file__).resolve().parent
_DEMO_ROOT = _DEMO_TESTS_DIR.parent
if str(_DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(_DEMO_ROOT))

if hasattr(_tests_pkg, "__path__") and str(_DEMO_TESTS_DIR) not in _tests_pkg.__path__:
    _tests_pkg.__path__.append(str(_DEMO_TESTS_DIR))

from tests.harness.conftest import (  # noqa: E402
    attached,
    game,
    game_env,
    harness_config,
    instrumented,
    launch_game_fixture,
    turn,
)

__all__ = [
    "attached",
    "game",
    "game_env",
    "harness_config",
    "instrumented",
    "launch_game_fixture",
    "turn",
]
