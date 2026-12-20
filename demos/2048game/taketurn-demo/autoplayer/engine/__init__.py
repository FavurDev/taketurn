"""Pure, stdlib-only 4x4 rules model and search engine for 2048."""

from __future__ import annotations

from .model import (
    ROW_TABLE,
    RulesCheck,
    apply_spawn,
    check_against,
    from_board,
    is_game_over,
    legal_moves,
    slide,
    spawn_outcomes,
    to_board,
)
from .rules_spec import (
    CANONICAL_SPEC,
    RulesSpec,
    RulesSpecMismatch,
    require_canonical,
)

__all__ = [
    "CANONICAL_SPEC",
    "ROW_TABLE",
    "RulesCheck",
    "RulesSpec",
    "RulesSpecMismatch",
    "apply_spawn",
    "check_against",
    "from_board",
    "is_game_over",
    "legal_moves",
    "require_canonical",
    "slide",
    "spawn_outcomes",
    "to_board",
]
