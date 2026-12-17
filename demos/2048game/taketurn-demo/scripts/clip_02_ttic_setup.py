"""Clip 02: TTIC seeded setup with physical arrow moves (Phase 4 Sprint 2 Task 5).

Launches the 2048 game in TTIC mode, prepares and binds the TTIC instrument
with an explicit id (``"ttic"``), attaches to the ``Favur 2048`` window, seeds
a known 4x4 board via ``reset`` and ``load_board``, executes physical arrow
moves through TakeTurn's window control (never via instrumentation), and
asserts through ``get_state`` that the board changed and ``move_count``
advanced.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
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

SCRIPT_NAME: str = "clip_02_ttic_setup"
CLIP_ID: str = "02"
INSTRUMENT_ID: str = "ttic"
DEFAULT_SEED: int = 42
SEEDED_BOARD: list[list[int]] = [
    [2, 2, 0, 0],
    [0, 4, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
]
MOVE_DIRECTIONS: tuple[str, ...] = ("left", "down", "right", "up")
MOVE_AFTER_MS: int = 200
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


def _extract_state(result: Any) -> dict[str, Any]:
    """Extract the JSON state mapping from a TakeTurn ToolResult.

    Args:
        result: Normalized ToolResult returned by ``turn.instrument.call``.

    Returns:
        State dictionary containing ``board``, ``score``, ``move_count``,
        and ``game_over``.

    Raises:
        ValueError: If the tool result is an error or cannot be decoded.
    """
    if getattr(result, "is_error", False):
        raise ValueError(f"Instrument tool call returned error: {result!r}")
    for attr in ("structured_content", "data", "payload"):
        candidate = getattr(result, attr, None)
        if isinstance(candidate, Mapping):
            return dict(candidate)
    content = getattr(result, "content", result)
    if isinstance(content, Mapping):
        return dict(content)
    if isinstance(content, str):
        parsed = json.loads(content)
        if isinstance(parsed, Mapping):
            return dict(parsed)
    if isinstance(content, Sequence):
        for item in content:
            if isinstance(item, Mapping):
                if "board" in item:
                    return dict(item)
                text = item.get("text")
                if isinstance(text, str):
                    parsed = json.loads(text)
                    if isinstance(parsed, Mapping):
                        return dict(parsed)
            else:
                text = getattr(item, "text", None)
                if isinstance(text, str):
                    parsed = json.loads(text)
                    if isinstance(parsed, Mapping):
                        return dict(parsed)
    raise ValueError(f"Could not decode state mapping from tool result: {result!r}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run Clip 02 (TTIC seeded setup + physical arrow moves).

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.

    Returns:
        Process exit code (0 on pass, 1 on assertion failure, 2 on error).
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

                # Seeded setup strictly via instrumentation (reset + load_board only).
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
                    {"board": SEEDED_BOARD, "score": 0},
                    instrument=binding.instrument_id,
                    raise_on_error=True,
                )
                ctx.record_step(LABEL_SETUP)

                before_state = _extract_state(
                    turn.instrument.call(
                        instr_sid,
                        "get_state",
                        {},
                        instrument=binding.instrument_id,
                        raise_on_error=True,
                    )
                )
                baseline_moves = int(before_state["move_count"])
                if before_state["board"] != SEEDED_BOARD:
                    ctx.fail(
                        f"Seeded board mismatch after load_board: {before_state['board']!r}"
                    )
                    return ctx.exit_code

                # Focus window and execute recorded physical arrow moves.
                turn.window.focus(window_sid)
                builder = turn.interact(
                    window_sid,
                    recording=ctx.recording_policy,
                    evidence=ctx.evidence_policy,
                )
                builder.observe.screenshot(label=LABEL_START)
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
                builder.wait(FINAL_HOLD_MS)
                interaction = builder.run()
                result = turn.execute(interaction)
                ctx.set_run(result)

                # Assert post-move state via get_state (read-only instrumentation).
                after_state = _extract_state(
                    turn.instrument.call(
                        instr_sid,
                        "get_state",
                        {},
                        instrument=binding.instrument_id,
                        raise_on_error=True,
                    )
                )
                final_moves = int(after_state["move_count"])
                if after_state["board"] == SEEDED_BOARD:
                    ctx.fail("Board did not change from seeded board after physical arrow moves.")
                if final_moves <= baseline_moves:
                    ctx.fail(
                        f"move_count did not advance: baseline={baseline_moves}, final={final_moves}"
                    )
        finally:
            bounded_teardown(turn, sessions, games)

    return ctx.exit_code


if __name__ == "__main__":
    sys.exit(main())
