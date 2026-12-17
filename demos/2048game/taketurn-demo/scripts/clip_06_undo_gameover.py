"""Clip 06: TTIC seeded undo restoration and seeded game-over (Phase 4 Sprint 3 Task 6).

Launches the 2048 game in TTIC mode, stages a seeded board through ``reset`` and
``load_board``, sends one physical arrow key followed by the physical undo key
(``u``), and asserts through ``get_state`` that the board and score match the
pre-move snapshot. It then stages a seeded near-full board one physical move
away from game-over, sends one physical arrow, and asserts through ``get_state``
that ``game_over`` is true while retaining a ``game-over`` capture.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from harness import (
    LABEL_FINAL,
    LABEL_GAME_OVER,
    LABEL_SETUP,
    LABEL_START,
    GameProcess,
    LaunchMode,
    attach_game,
    bind_instrument,
    bounded_teardown,
    ensure_game_env,
    label_move,
    label_undo,
    launch_game,
    load_config,
    parse_args,
    run_script,
    ttic_prepare,
)
from scripts._clip_common import (
    DEFAULT_SEED,
    MOVE_AFTER_MS,
    SEEDED_BOARD,
    extract_state,
    load_board_args,
)

SCRIPT_NAME: str = "clip_06_undo_gameover"
CLIP_ID: str = "06"
INSTRUMENT_ID: str = "ttic"
UNDO_KEY: str = "u"
UNDO_MOVE_DIRECTION: str = "left"
UNDO_SCORE: int = 0
UNDO_BOARD: list[list[int]] = SEEDED_BOARD
GAMEOVER_BOARD: list[list[int]] = [
    [8, 8, 16, 8],
    [16, 16, 8, 16],
    [8, 8, 16, 8],
    [0, 16, 8, 16],
]
GAMEOVER_MOVE_DIRECTION: str = "down"
FINAL_HOLD_MS: int = 2000


class _TticSessionTarget:
    """Minimal public SessionTarget for creating a TTIC-bound session."""

    def __init__(self, target_key: str = "clip-06-ttic") -> None:
        self._target_key = target_key

    def target_key(self) -> str:
        """Return the stable target identity."""
        return self._target_key

    def required_capabilities(self) -> frozenset[str]:
        """Return required capabilities (none for TTIC session birth)."""
        return frozenset()

    async def execute(self, op: str, payload: Any = None) -> dict[str, Any]:
        """No-op target execute hook."""
        _ = (op, payload)
        return {}

    async def release(self) -> None:
        """No-op target release hook."""
        return


def undo_restoration_failure(
    pre_state: Mapping[str, Any],
    post_state: Mapping[str, Any],
) -> str | None:
    """Compare pre-move and post-undo ``get_state`` mappings for exact restoration.

    Args:
        pre_state: ``get_state`` mapping captured before the physical move.
        post_state: ``get_state`` mapping captured after the physical undo key.

    Returns:
        ``None`` when both ``board`` and ``score`` match ``pre_state``;
        otherwise a diagnostic failure message naming the mismatched field.
    """
    if post_state.get("board") != pre_state.get("board"):
        return (
            f"Undo did not restore the board: "
            f"expected {pre_state.get('board')!r}, got {post_state.get('board')!r}"
        )
    if post_state.get("score") != pre_state.get("score"):
        return (
            f"Undo did not restore the score: "
            f"expected {pre_state.get('score')!r}, got {post_state.get('score')!r}"
        )
    return None


def game_over_failure(state: Mapping[str, Any]) -> str | None:
    """Verify that ``get_state`` reports ``game_over`` as strictly ``True``.

    Args:
        state: ``get_state`` mapping captured after the final physical move.

    Returns:
        ``None`` when ``state.get("game_over") is True``; otherwise a
        diagnostic failure message.
    """
    if state.get("game_over") is True:
        return None
    return (
        f"Expected game_over=true after the physical move, "
        f"got {state.get('game_over')!r}"
    )


def main(argv: Sequence[str] | None = None) -> None:
    """Run Clip 06 (TTIC seeded undo restoration + seeded game-over).

    Exits the process via ``run_script`` with code 0 on pass, 1 on assertion
    failure, or 2 on setup/unhandled error.

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.
    """
    args = parse_args(argv)
    config = load_config(platform=args.platform)
    ensure_game_env(config)
    seed = args.seed if args.seed is not None else DEFAULT_SEED

    with run_script(
        SCRIPT_NAME,
        CLIP_ID,
        config,
        force_failure=args.force_failure,
        debug=args.debug,
    ) as ctx:
        turn = ctx.turn
        sessions: list[str] = []
        games: list[GameProcess] = []
        try:
            instr_sid = str(turn.sessions.create(_TticSessionTarget()))
            sessions.append(instr_sid)
            prep = ttic_prepare(turn, session_id=instr_sid)

            with launch_game(config, LaunchMode.TTIC, seed=seed, ttic=prep) as proc:
                games.append(proc)
                binding = bind_instrument(
                    turn,
                    instr_sid,
                    instrument_id=INSTRUMENT_ID,
                    game=proc,
                    prep=prep,
                )
                window_sid = attach_game(turn, proc)
                sessions.append(window_sid)

                # Phase A: undo restores the pre-move board and score.
                ctx.record_step(LABEL_START)
                turn.instrument.call(
                    instr_sid,
                    "reset",
                    {"seed": seed},
                    instrument=binding.instrument_id,
                    raise_on_error=True,
                )
                turn.instrument.call(
                    instr_sid,
                    "load_board",
                    load_board_args(UNDO_BOARD, UNDO_SCORE),
                    instrument=binding.instrument_id,
                    raise_on_error=True,
                )
                ctx.record_step(LABEL_SETUP)

                pre_state = extract_state(
                    turn.instrument.call(
                        instr_sid,
                        "get_state",
                        {},
                        instrument=binding.instrument_id,
                        raise_on_error=True,
                    )
                )
                if pre_state["board"] != UNDO_BOARD:
                    ctx.fail(
                        f"Seeded undo board mismatch after load_board: {pre_state['board']!r}"
                    )
                    return

                turn.window.focus(window_sid)

                # Interaction 1: one physical arrow key (the move to be undone).
                builder = turn.interact(
                    window_sid,
                    recording=ctx.recording_policy,
                    evidence=ctx.evidence_policy,
                )
                builder.observe.screenshot(label=LABEL_SETUP)
                builder.window.key(
                    UNDO_MOVE_DIRECTION,
                    after_ms=MOVE_AFTER_MS,
                    label=label_move(1),
                )
                interaction = builder.run()
                result = turn.execute(interaction)
                ctx.set_run(result)

                mid_state = extract_state(
                    turn.instrument.call(
                        instr_sid,
                        "get_state",
                        {},
                        instrument=binding.instrument_id,
                        raise_on_error=True,
                    )
                )
                if mid_state["board"] == pre_state["board"]:
                    ctx.fail(
                        "Physical arrow move did not change the board; undo would be a no-op."
                    )
                    return

                turn.window.focus(window_sid)

                # Interaction 2: the physical undo key.
                builder = turn.interact(
                    window_sid,
                    recording=ctx.recording_policy,
                    evidence=ctx.evidence_policy,
                )
                builder.window.key(UNDO_KEY, after_ms=MOVE_AFTER_MS, label=None)
                builder.observe.screenshot(label=label_undo(1))
                interaction = builder.run()
                result = turn.execute(interaction)
                ctx.set_run(result)

                post_state = extract_state(
                    turn.instrument.call(
                        instr_sid,
                        "get_state",
                        {},
                        instrument=binding.instrument_id,
                        raise_on_error=True,
                    )
                )
                message = undo_restoration_failure(pre_state, post_state)
                if message is not None:
                    ctx.fail(message)
                    return

                # Phase B: seeded near-full board reaches game-over.
                ctx.record_step(LABEL_SETUP)
                turn.instrument.call(
                    instr_sid,
                    "reset",
                    {"seed": seed},
                    instrument=binding.instrument_id,
                    raise_on_error=True,
                )
                turn.instrument.call(
                    instr_sid,
                    "load_board",
                    load_board_args(GAMEOVER_BOARD, 0),
                    instrument=binding.instrument_id,
                    raise_on_error=True,
                )

                setup_state = extract_state(
                    turn.instrument.call(
                        instr_sid,
                        "get_state",
                        {},
                        instrument=binding.instrument_id,
                        raise_on_error=True,
                    )
                )
                if setup_state["board"] != GAMEOVER_BOARD:
                    ctx.fail(
                        f"Seeded game-over board mismatch after load_board: {setup_state['board']!r}"
                    )
                    return
                if setup_state["game_over"] is True:
                    ctx.fail(
                        "Near-full board is already game-over before any physical move."
                    )
                    return

                turn.window.focus(window_sid)

                # Interaction 3: one physical arrow reaches game-over.
                builder = turn.interact(
                    window_sid,
                    recording=ctx.recording_policy,
                    evidence=ctx.evidence_policy,
                )
                builder.observe.screenshot(label=LABEL_SETUP)
                builder.window.key(
                    GAMEOVER_MOVE_DIRECTION,
                    after_ms=MOVE_AFTER_MS,
                    label=label_move(1),
                )
                builder.observe.screenshot(label=LABEL_GAME_OVER)
                builder.wait(FINAL_HOLD_MS)
                interaction = builder.run()
                result = turn.execute(interaction)
                ctx.set_run(result)

                final_state = extract_state(
                    turn.instrument.call(
                        instr_sid,
                        "get_state",
                        {},
                        instrument=binding.instrument_id,
                        raise_on_error=True,
                    )
                )
                message = game_over_failure(final_state)
                if message is not None:
                    ctx.fail(message)
                    return

                ctx.record_step(LABEL_FINAL)
        finally:
            bounded_teardown(turn, sessions, games)


if __name__ == "__main__":
    main()
