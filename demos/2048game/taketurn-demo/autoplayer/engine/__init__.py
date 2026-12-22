"""Pure, stdlib-only 4x4 rules model and search engine for 2048."""

from __future__ import annotations

from .heuristic import (
    HeuristicWeights,
    evaluate,
    four_spawn_probability,
)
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
from .search import (
    TIE_ORDER,
    Decision,
    EngineSettings,
    NoLegalMove,
    choose_move,
)

__all__ = [
    "CANONICAL_SPEC",
    "Decision",
    "EngineSettings",
    "HeuristicWeights",
    "NoLegalMove",
    "ROW_TABLE",
    "RulesCheck",
    "RulesSpec",
    "RulesSpecMismatch",
    "TIE_ORDER",
    "apply_spawn",
    "check_against",
    "choose_move",
    "evaluate",
    "four_spawn_probability",
    "from_board",
    "is_game_over",
    "legal_moves",
    "require_canonical",
    "slide",
    "spawn_outcomes",
    "to_board",
]
