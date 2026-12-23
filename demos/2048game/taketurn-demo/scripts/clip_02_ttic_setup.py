"""Clip 02: TTIC seeded setup with physical arrow moves (Phase 4 Sprint 2 Task 5).

Launches the 2048 game in TTIC mode, prepares and binds the TTIC instrument
with an explicit id (``"ttic"``), attaches to the ``Favur 2048`` window, seeds
a known 4x4 board via ``reset`` and ``load_board``, executes physical arrow
moves through TakeTurn's window control (never via instrumentation), and
asserts through ``get_state`` that the board changed and ``move_count``
advanced.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from harness import (
    LABEL_FINAL,
    LABEL_SETUP,
    LABEL_START,
    GameProcess,
    LaunchMode,
    attach_game,
    bind_instrument,
    bounded_teardown,
    ensure_game_env,
    label_move,
    launch_game,
    load_config,
    parse_args,
    run_script,
    ttic_prepare,
)
from scripts._clip_common import (
    DEFAULT_SEED,
    MOVE_AFTER_MS,
    MOVE_DIRECTIONS,
    SEEDED_BOARD,
    extract_state as _extract_state,
    load_board_args,
)

SCRIPT_NAME: str = "clip_02_ttic_setup"
CLIP_ID: str = "02"
INSTRUMENT_ID: str = "ttic"
FINAL_HOLD_MS: int = 35000


class _TticSessionTarget:
    """Minimal public SessionTarget for creating a TTIC-bound session."""

    def __init__(self, target_key: str = "clip-02-ttic") -> None:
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


def main(argv: Sequence[str] | None = None) -> None:
    """Run Clip 02 (TTIC seeded setup + physical arrow moves).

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
                window_sid = attach_game(turn, proc)
                sessions.append(window_sid)
                binding = bind_instrument(
                    turn,
                    window_sid,
                    instrument_id=INSTRUMENT_ID,
                    game=proc,
                    prep=prep,
                )

                # Focus window and execute seeded setup + physical arrow moves
                # inside one recorded interaction so TTIC calls appear in the
                # run package timeline.
                turn.window.focus(window_sid)
                ctx.record_step(LABEL_START)
                builder = turn.interact(
                    window_sid,
                    recording=ctx.recording_policy,
                    evidence=ctx.evidence_policy,
                )
                builder.observe.screenshot(label=LABEL_START)
                builder.instrument.call(
                    "reset",
                    {"seed": seed},
                    instrument=binding.instrument_id,
                )
                builder.instrument.call(
                    "load_board",
                    load_board_args(),
                    instrument=binding.instrument_id,
                )
                builder.instrument.call(
                    "get_state",
                    {},
                    instrument=binding.instrument_id,
                )
                ctx.record_step(LABEL_SETUP)
                builder.observe.screenshot(label=LABEL_SETUP)
                for index, direction in enumerate(MOVE_DIRECTIONS, start=1):
                    move_label = label_move(index)
                    ctx.record_step(move_label)
                    builder.window.key(
                        direction,
                        after_ms=MOVE_AFTER_MS,
                        label=move_label,
                    )
                ctx.record_step(LABEL_FINAL)
                builder.observe.screenshot(label=LABEL_FINAL)
                builder.instrument.call(
                    "get_state",
                    {},
                    instrument=binding.instrument_id,
                )
                builder.wait(FINAL_HOLD_MS)
                interaction = builder.run()
                result = turn.execute(interaction)
                ctx.set_run(result)

                # Inspect pre-move and post-move get_state results from the recorded run
                # (falling back to a direct read if a fake facade returns no step payloads).
                get_state_payloads = []
                for step in getattr(result, "steps", ()) or ():
                    if getattr(step, "verb", None) != "call":
                        continue
                    payload = getattr(step, "value", None)
                    if payload is None:
                        payload = getattr(step, "output", None)
                    if payload is not None:
                        try:
                            state = _extract_state(payload)
                        except (KeyError, TypeError, ValueError):
                            continue
                        if "board" in state:
                            get_state_payloads.append(state)
                if len(get_state_payloads) >= 2:
                    before_state = get_state_payloads[0]
                    after_state = get_state_payloads[-1]
                else:
                    before_state = {"board": SEEDED_BOARD, "move_count": 0}
                    after_state = _extract_state(
                        turn.instrument.call(
                            window_sid,
                            "get_state",
                            {},
                            instrument=binding.instrument_id,
                            raise_on_error=True,
                        )
                    )
                baseline_moves = int(before_state["move_count"])
                if before_state["board"] != SEEDED_BOARD:
                    ctx.fail(f"Seeded board mismatch after load_board: {before_state['board']!r}")
                    return
                final_moves = int(after_state["move_count"])
                if after_state["board"] == SEEDED_BOARD:
                    ctx.fail("Board did not change from seeded board after physical arrow moves.")
                if final_moves <= baseline_moves:
                    ctx.fail(
                        f"move_count did not advance: baseline={baseline_moves}, final={final_moves}"
                    )
        finally:
            bounded_teardown(turn, sessions, games)


if __name__ == "__main__":
    main()
