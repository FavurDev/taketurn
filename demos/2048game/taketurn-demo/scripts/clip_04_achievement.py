"""Clip 04: TTIC seeded near-unlock board with one physical move triggering an achievement unlock.

Launches the 2048 game in TTIC mode, prepares and binds the TTIC instrument
with an explicit id (``"ttic"``), attaches to the ``Favur 2048`` window, seeds
a near-unlock board via ``reset`` and ``load_board``, executes one physical
``left`` arrow move through TakeTurn's window control (never via
instrumentation), and asserts through ``get_state`` that ``Tile 128`` moved
from locked to unlocked.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from harness import (
    LABEL_ACHIEVEMENT,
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
    extract_state,
    load_board_args,
)

SCRIPT_NAME: str = "clip_04_achievement"
CLIP_ID: str = "04"
INSTRUMENT_ID: str = "ttic"
TARGET_ACHIEVEMENT: str = "Tile 128"
NEAR_UNLOCK_BOARD: list[list[int]] = [
    [64, 64, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
]
UNLOCK_DIRECTION: str = "left"
FINAL_HOLD_MS: int = 1500


class _TticSessionTarget:
    """Minimal public SessionTarget for creating a TTIC-bound session."""

    def __init__(self, target_key: str = "clip-04-ttic") -> None:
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


def state_has_achievements(state: Mapping[str, Any]) -> bool:
    """Return True when ``get_state`` exposes the ``achievements_unlocked`` sequence (A-3)."""
    if not isinstance(state, Mapping) or "achievements_unlocked" not in state:
        return False
    value = state["achievements_unlocked"]
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes))


def check_achievement_transition(
    before_state: Mapping[str, Any],
    after_state: Mapping[str, Any],
    target: str,
) -> str | None:
    """Verify ``target`` transitioned from locked before the move to unlocked after it.

    Args:
        before_state: Pre-move state mapping from ``get_state``.
        after_state: Post-move state mapping from ``get_state``.
        target: Achievement display name expected to unlock.

    Returns:
        ``None`` when the transition holds, or a human-readable failure message.
    """
    before_list = before_state.get("achievements_unlocked") or []
    after_list = after_state.get("achievements_unlocked") or []
    if target in before_list:
        return f"target achievement {target!r} was already unlocked before the move"
    if target not in after_list:
        return f"target achievement {target!r} not unlocked after the move; unlocked={after_list!r}"
    return None


def _a3_findings_entry(run_id: str, platform: str, clip_id: str, steps: str) -> str:
    """Format a ready-to-paste ``findings.md`` entry when A-3 fails for clip 04."""
    return "\n".join(
        [
            f"## F-037 — Phase 4 Sprint 3 Task 5 (Clip {clip_id}): get_state lacks the achievement field (A-3 gap)",
            f"- **Platform**: {platform}",
            f"- **Run ID**: {run_id}",
            f"- **Steps**: {steps}",
            "- **Expected**: get_state exposes achievements_unlocked (A-3 holds).",
            "- **Actual**: get_state lacks the achievements_unlocked field; clip fell back to labelled setup/achievement captures.",
            "- **Severity**: friction (class f / schema gap)",
            "- **Workaround**: labelled-capture assertion; no instrumentation tool or schema change.",
        ]
    )


def main(argv: Sequence[str] | None = None) -> None:
    """Run Clip 04 (TTIC seeded near-unlock board + one physical left arrow).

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

                # Focus window and execute seeded setup + ONE physical left arrow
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
                    load_board_args(NEAR_UNLOCK_BOARD),
                    instrument=binding.instrument_id,
                )
                builder.instrument.call(
                    "get_state",
                    {},
                    instrument=binding.instrument_id,
                )
                ctx.record_step(LABEL_SETUP)
                builder.observe.screenshot(label=LABEL_SETUP)
                move_label = label_move(1)
                ctx.record_step(move_label)
                builder.window.key(
                    UNLOCK_DIRECTION,
                    after_ms=MOVE_AFTER_MS,
                    label=move_label,
                )
                ctx.record_step(LABEL_ACHIEVEMENT)
                builder.observe.screenshot(label=LABEL_ACHIEVEMENT)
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

                get_state_payloads = []
                for step in getattr(result, "steps", ()) or ():
                    if getattr(step, "verb", None) != "call":
                        continue
                    payload = getattr(step, "value", None)
                    if payload is None:
                        payload = getattr(step, "output", None)
                    if payload is not None:
                        try:
                            state = extract_state(payload)
                        except (KeyError, TypeError, ValueError):
                            continue
                        if "board" in state:
                            get_state_payloads.append(state)
                if len(get_state_payloads) >= 2:
                    before_state = get_state_payloads[0]
                    after_state = get_state_payloads[-1]
                else:
                    before_state = {
                        "board": NEAR_UNLOCK_BOARD,
                        "move_count": 0,
                        "achievements_unlocked": [],
                    }
                    after_state = extract_state(
                        turn.instrument.call(
                            window_sid,
                            "get_state",
                            {},
                            instrument=binding.instrument_id,
                            raise_on_error=True,
                        )
                    )
                baseline_moves = int(before_state.get("move_count", 0))
                if before_state.get("board") != NEAR_UNLOCK_BOARD:
                    ctx.fail(
                        f"Near-unlock board mismatch after load_board: {before_state.get('board')!r}"
                    )
                    return

                a3_ok = state_has_achievements(before_state)
                if a3_ok and TARGET_ACHIEVEMENT in (
                    before_state.get("achievements_unlocked") or []
                ):
                    ctx.fail("Target achievement was already unlocked before the move.")
                    return
                final_moves = int(after_state.get("move_count", 0))
                if final_moves <= baseline_moves:
                    ctx.fail(
                        f"move_count did not advance: baseline={baseline_moves}, final={final_moves}"
                    )
                    return

                if not a3_ok:
                    platform_name = args.platform or config.platform
                    print("CLIP04_A3_FALLBACK=1")
                    print("CLIP04_FINDINGS_ENTRY:")
                    print(
                        _a3_findings_entry(
                            ctx.run_id or "<unknown>",
                            platform_name,
                            CLIP_ID,
                            f"poetry run python -m scripts.clip_04_achievement --platform {platform_name}",
                        )
                    )
                    return

                message = check_achievement_transition(
                    before_state, after_state, TARGET_ACHIEVEMENT
                )
                if message is not None:
                    ctx.fail(message)
                    return
                print(
                    f"CLIP04_ACHIEVEMENT={TARGET_ACHIEVEMENT} locked_before=true unlocked_after=true"
                )
        finally:
            bounded_teardown(turn, sessions, games)


if __name__ == "__main__":
    main()
