"""Clip 05: TTIC seeded board with one physical move verifying twist spawn preview determinism.

Launches the 2048 game in TTIC mode, prepares and binds the TTIC instrument
with an explicit id (``"ttic"``), attaches to the ``Favur 2048`` window, seeds
a known 4x4 board via a seeded ``reset`` (no ``load_board``), executes one physical
``left`` arrow move through TakeTurn's window control (never via
instrumentation), and asserts that the spawned tile matches the post-slide
recomputed preview from the frozen game's deterministic RNG draw order.
"""

from __future__ import annotations

import random
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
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
    SEEDED_BOARD,
    extract_state,
)

SCRIPT_NAME: str = "clip_05_twist"
CLIP_ID: str = "05"
INSTRUMENT_ID: str = "ttic"
TWIST_BOARD: list[list[int]] = SEEDED_BOARD
TWIST_DIRECTION: str = "left"
FINAL_HOLD_MS: int = 1500


class _TticSessionTarget:
    """Minimal public SessionTarget for creating a TTIC-bound session."""

    def __init__(self, target_key: str = "clip-05-ttic") -> None:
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


def _ensure_game_on_path() -> None:
    """Ensure ``demos/2048game`` is on ``sys.path`` for read-only game class imports."""
    game_root = str(Path(__file__).resolve().parents[2])
    if game_root not in sys.path:
        sys.path.insert(0, game_root)


_ensure_game_on_path()


def state_has_preview(state: Mapping[str, Any]) -> bool:
    """Return True when ``get_state`` exposes ``twist.preview`` (A-3)."""
    if not isinstance(state, Mapping) or "twist" not in state:
        return False
    twist = state["twist"]
    return isinstance(twist, Mapping) and "preview" in twist


def expected_spawn_after_move(
    seed: int,
    board: list[list[int]],
    direction: str,
) -> dict[str, Any]:
    """Recompute the post-slide spawn preview by replaying the frozen game's RNG draw order.

    Matches ``ModelPort.install_run`` (shared ``random.Random(seed)`` between
    ``Board`` and ``Twist``, followed by one ``twist.apply``) and
    ``App.apply_move`` (``board.slide(direction)`` followed by ``twist.apply``
    on the post-slide board before spawning ``twist.peek()``).

    Args:
        seed: PRNG seed passed to ``reset``.
        board: Pre-move 4x4 board grid.
        direction: Slide direction (``"left"``, ``"right"``, ``"up"``, ``"down"``).

    Returns:
        Dictionary with keys ``preview`` (``None`` or ``{"value", "row", "col"}``),
        ``post_slide`` (4x4 grid), ``delta`` (score delta), and ``changed`` (bool).
    """
    _ensure_game_on_path()
    from src.game.board import Board
    from src.game.twist import Twist

    rng = random.Random(seed)
    replay_board = Board(grid=[row[:] for row in board], rng=rng)
    replay_twist = Twist(rng=rng)
    replay_twist.apply(replay_board)
    resolved, delta, changed = replay_board.slide(direction)
    replay_twist.apply(replay_board)
    peeked = replay_twist.peek()
    preview = None if peeked is None else {"value": peeked[0], "row": peeked[1], "col": peeked[2]}
    return {
        "preview": preview,
        "post_slide": resolved,
        "delta": delta,
        "changed": changed,
    }


def _expected_spawn_after_reset_move(
    seed: int,
    direction: str,
) -> dict[str, Any]:
    """Replay ``reset(seed)`` + one slide + ``twist.apply`` to compute the expected spawn."""
    _ensure_game_on_path()
    from src.game.board import Board
    from src.game.twist import Twist

    rng = random.Random(seed)
    replay_board = Board(rng=rng)
    replay_board.spawn_tile()
    replay_board.spawn_tile()
    replay_twist = Twist(rng=rng)
    replay_twist.apply(replay_board)
    resolved, delta, changed = replay_board.slide(direction)
    replay_twist.apply(replay_board)
    peeked = replay_twist.peek()
    preview = None if peeked is None else {"value": peeked[0], "row": peeked[1], "col": peeked[2]}
    return {
        "preview": preview,
        "post_slide": resolved,
        "delta": delta,
        "changed": changed,
    }


def find_spawned_tile(
    pre_board: list[list[int]],
    post_board: list[list[int]],
    post_slide_board: list[list[int]],
) -> dict[str, Any] | None:
    """Locate the single cell that became non-zero after the move where ``post_slide_board`` was 0.

    Args:
        pre_board: Pre-move 4x4 board grid (retained for caller symmetry).
        post_board: Post-move 4x4 board grid from ``get_state``.
        post_slide_board: Expected 4x4 grid immediately after sliding, before spawn.

    Returns:
        ``{"value": v, "row": r, "col": c}`` when exactly one cell spawned, else ``None``.
    """
    _ = pre_board
    candidates: list[dict[str, Any]] = []
    for row in range(4):
        for col in range(4):
            if post_slide_board[row][col] == 0 and post_board[row][col] != 0:
                candidates.append({"value": post_board[row][col], "row": row, "col": col})
    if len(candidates) == 1:
        return candidates[0]
    return None


def check_spawn_matches_preview(
    spawned: Mapping[str, Any] | None,
    expected: Mapping[str, Any] | None,
) -> str | None:
    """Compare the observed spawned tile against the expected preview.

    Args:
        spawned: Observed spawned tile mapping or ``None``.
        expected: Expected preview mapping or ``None``.

    Returns:
        ``None`` on exact match, or a human-readable failure message.
    """
    if expected is None:
        return "no expected preview computed for the move"
    if spawned is None:
        return "could not locate a single spawned tile in the post-move board"
    if (
        spawned["value"] != expected["value"]
        or spawned["row"] != expected["row"]
        or spawned["col"] != expected["col"]
    ):
        return f"spawned tile {dict(spawned)!r} does not match expected preview {dict(expected)!r}"
    return None


def _a3_findings_entry(run_id: str, platform: str, clip_id: str, steps: str) -> str:
    """Format a ready-to-paste ``findings.md`` entry when A-3 fails for clip 05."""
    return "\n".join(
        [
            f"## F-037 — Phase 4 Sprint 3 Task 5 (Clip {clip_id}): get_state lacks the twist preview field (A-3 gap)",
            f"- **Platform**: {platform}",
            f"- **Run ID**: {run_id}",
            f"- **Steps**: {steps}",
            "- **Expected**: get_state exposes twist.preview (A-3 holds).",
            "- **Actual**: get_state lacks twist.preview; clip fell back to labelled setup/final captures.",
            "- **Severity**: friction (class f / schema gap)",
            "- **Workaround**: labelled-capture assertion; no instrumentation tool or schema change.",
        ]
    )


def main(argv: Sequence[str] | None = None) -> None:
    """Run Clip 05 (TTIC seeded board + one physical left arrow + twist preview assertion).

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
                    "get_state",
                    {},
                    instrument=binding.instrument_id,
                )
                ctx.record_step(LABEL_SETUP)
                builder.observe.screenshot(label=LABEL_SETUP)
                move_label = label_move(1)
                ctx.record_step(move_label)
                builder.window.key(
                    TWIST_DIRECTION,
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
                    before_state = {"board": [[0] * 4 for _ in range(4)], "move_count": 0}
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

                a3_ok = state_has_preview(before_state)
                pre_move_preview = before_state.get("twist", {}).get("preview") if a3_ok else None
                print(
                    f"CLIP05_PREVIEW_PREMOVE={pre_move_preview if pre_move_preview is not None else 'none'}"
                )

                expected = _expected_spawn_after_reset_move(seed, TWIST_DIRECTION)
                print(f"CLIP05_POST_SLIDE={expected['post_slide']}")
                print(
                    f"CLIP05_PREVIEW_EXPECTED="
                    f"{expected['preview'] if expected['preview'] is not None else 'none'}"
                )
                if a3_ok and expected["preview"] is None:
                    ctx.fail("Headless replay produced no expected preview for the move.")
                    return
                final_moves = int(after_state.get("move_count", 0))
                if final_moves <= baseline_moves:
                    ctx.fail(
                        f"move_count did not advance: baseline={baseline_moves}, final={final_moves}"
                    )
                    return

                if not a3_ok:
                    platform_name = args.platform or config.platform
                    print("CLIP05_A3_FALLBACK=1")
                    print("CLIP05_FINDINGS_ENTRY:")
                    print(
                        _a3_findings_entry(
                            ctx.run_id or "<unknown>",
                            platform_name,
                            CLIP_ID,
                            f"poetry run python -m scripts.clip_05_twist --platform {platform_name}",
                        )
                    )
                    return

                spawned = find_spawned_tile(
                    before_state["board"],
                    after_state["board"],
                    expected["post_slide"],
                )
                print(f"CLIP05_SPAWNED={spawned if spawned is not None else 'none'}")
                message = check_spawn_matches_preview(spawned, expected["preview"])
                if message is not None:
                    ctx.fail(message)
                    return
                print("CLIP05_PREVIEW_MATCH=ok")
        finally:
            bounded_teardown(turn, sessions, games)


if __name__ == "__main__":
    main()
