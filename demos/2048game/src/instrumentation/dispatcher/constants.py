"""Dispatcher constants hoisted verbatim (I-9, ADR-203). Stdlib only."""

DEFAULT_TIMEOUT_S: float = 2.0
TIMEOUT_TT_CODE: str = "TT-131"
MAX_ITEMS_PER_FRAME: int = 32
IDLE_BUDGET_NS: int = 1_000_000
IDLE_SAMPLE_FRAMES: int = 600
GAME_OVER_ALLOWED: frozenset = frozenset(
    {
        "get_state",
        "list_achievements",
        "get_ready",
        "get_capabilities",
        "simulate_move",
        "get_rules",
        "game://state",
        "game://achievements",
        "reset",
    }
)
GAME_OVER_REFUSED: frozenset = frozenset({"load_board", "set_seed", "set_high_score_path"})
MAX_QUEUE_DEPTH: int = 64
FRAME_BUDGET_S: float = 0.005
