"""Closed-loop 2048 game player over the public TakeTurn facade.

Drives one full game using only the allowed runtime tools (``reset``,
``get_rules``, ``get_state``, ``simulate_move``, ``get_ready``) and arrow
keystrokes, with pre-game and post-move four-direction rules verification
and per-move capture accounting. Stdlib plus ``autoplayer.engine``,
``autoplayer.capture``, ``autoplayer.policy``, and ``harness.errors`` only;
never imports ``taketurn``.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from autoplayer.capture import GAME_NAME, GameCapture
from autoplayer.engine import (
    RulesSpec,
    RulesSpecMismatch,
    check_against,
    from_board,
    require_canonical,
    to_board,
)
from autoplayer.engine.rules_spec import CANONICAL_RULES_PAYLOAD
from autoplayer.policy import Policy
from harness.errors import HarnessError

logger = logging.getLogger("autoplayer.player")

DEFAULT_MAX_SETTLE_POLLS: int = 20

DIRECTIONS: tuple[str, ...] = ("up", "down", "left", "right")
DIRECTION_TO_KEY: dict[str, str] = {
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
}

HALT_KEY_DROPPED = "key_dropped"
HALT_PREDICTION_MISMATCH = "prediction_mismatch"
HALT_RULES_MISMATCH = "rules_mismatch"
HALT_SETTLE_TIMEOUT = "settle_timeout"
HALT_RULES_SPEC_CHANGED = "rules_spec_changed"
HALT_ERROR = "error"

EXIT_COMPLETED = 0
EXIT_HALT = 1
EXIT_RULES_SPEC_CHANGED = 2

FORCE_FAILURE_VALUES: frozenset[str] = frozenset({"key-drop", "rules-mismatch"})


class PlayerError(HarnessError):
    """Typed failure raised by ``ClosedLoopPlayer`` construction or execution."""

    def __init__(self, message: str, *, reason: str) -> None:
        """Initialise the player error with message and machine-readable reason.

        Args:
            message: Human-readable failure description.
            reason: Machine-readable reason identifier.
        """
        super().__init__(message, reason=reason)


@dataclass(frozen=True)
class HaltDiagnostic:
    """Structured diagnostic written to ``halt.json`` on any abnormal halt."""

    reason: str
    exit_code: int
    message: str
    move_index: int | None = None
    gate: str | None = None
    direction: str | None = None
    expected: dict[str, Any] | None = None
    actual: dict[str, Any] | None = None


@dataclass(frozen=True)
class GameOutcome:
    """Terminal summary returned by ``ClosedLoopPlayer.play`` and passed to ``GameCapture.finish``."""

    status: str
    exit_code: int
    moves: int
    final_score: int = 0
    max_tile: int = 0
    run_ids: tuple[str, ...] = ()
    halt: HaltDiagnostic | None = None
    stop_reason: str | None = None
    terminal_label: str = "game-over"
    terminal_path: str | None = None
    terminal_run_id: str | None = None
    game_json: str = ""


@dataclass(frozen=True)
class GateResult:
    """Result of running the four-direction ``RulesGate`` check on one board."""

    passed: bool
    gate: str
    mismatched_direction: str | None = None
    expected: dict[str, Any] | None = None
    actual: dict[str, Any] | None = None


def _extract_error_detail(raw: Any) -> str:
    """Extract a readable error detail from a failed ``ToolResult``-like object."""
    structured = getattr(raw, "structured", None)
    if isinstance(structured, Mapping):
        return json.dumps(dict(structured), separators=(",", ":"))
    content = getattr(raw, "content", None)
    if isinstance(content, Sequence) and not isinstance(content, (str, bytes)) and content:
        first = content[0]
        text = first.get("text") if isinstance(first, Mapping) else getattr(first, "text", None)
        if isinstance(text, str) and text.strip():
            return text.strip()
    if isinstance(content, str) and content.strip():
        return content.strip()
    return repr(raw)


def _decode_json_object(text: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PlayerError(f"invalid tool JSON: {exc}", reason="tool_error") from exc
    return parsed if isinstance(parsed, dict) else None


def decode_tool_result(raw: Any) -> dict[str, Any]:
    """Extract a JSON object payload from a ``ToolResult`` or plain mapping.

    Checks ``is_error`` first, then reads ``structured`` (``Mapping``) as
    returned by ``taketurn.instrument.models.ToolResult``, and falls back to
    ``content`` (``Mapping``, ``ContentBlock``-like sequence whose first item
    exposes ``.text`` or ``["text"]`` JSON, or a JSON string).

    Args:
        raw: Return value from ``turn.instrument.call(...)``.

    Returns:
        Decoded dictionary payload.

    Raises:
        PlayerError: With ``reason="tool_error"`` when the tool reports an error
            or returns an unparseable payload.
    """
    if getattr(raw, "is_error", False):
        raise PlayerError(
            f"instrument tool returned error: {_extract_error_detail(raw)}",
            reason="tool_error",
        )
    if isinstance(raw, Mapping):
        return dict(raw)
    structured = getattr(raw, "structured", None)
    if isinstance(structured, Mapping):
        return dict(structured)
    content = getattr(raw, "content", None)
    if isinstance(content, Mapping):
        return dict(content)
    if isinstance(content, Sequence) and not isinstance(content, (str, bytes)) and content:
        first = content[0]
        if isinstance(first, Mapping):
            text = first.get("text")
            if isinstance(text, str):
                parsed = _decode_json_object(text)
                if parsed is not None:
                    return parsed
            return dict(first)
        text = getattr(first, "text", None)
        if isinstance(text, str):
            parsed = _decode_json_object(text)
            if parsed is not None:
                return parsed
    if isinstance(content, str):
        parsed = _decode_json_object(content)
        if parsed is not None:
            return parsed
    raise PlayerError(f"unsupported tool result shape: {type(raw).__name__}", reason="tool_error")


def _extract_screenshot_path(result: Any, label: str) -> str | None:
    if result is None:
        return None
    if isinstance(result, str):
        return result
    image_ref = getattr(result, "image_ref", None)
    if isinstance(image_ref, str) and image_ref:
        return image_ref
    path = getattr(result, "path", None)
    if isinstance(path, str) and path:
        return path
    artifact_ref = getattr(result, "artifact_ref", None)
    if isinstance(artifact_ref, str) and artifact_ref:
        return artifact_ref
    steps = getattr(result, "steps", None)
    if isinstance(steps, Sequence):
        for step in reversed(steps):
            ref = getattr(step, "artifact_ref", None) or getattr(step, "image_ref", None)
            if isinstance(ref, str) and ref:
                return ref
    artifact_refs = getattr(result, "artifact_refs", None)
    if isinstance(artifact_refs, Mapping):
        for value in artifact_refs.values():
            if isinstance(value, str) and value:
                return value
    return f"{label}.png"


def _is_settle_timeout_error(exc: BaseException) -> bool:
    """Return True when ``exc`` represents a ``get_ready`` settle timeout."""
    if isinstance(exc, TimeoutError):
        return True
    if getattr(exc, "tool_name", None) == "get_ready":
        return True
    if getattr(exc, "error_code", None) == HALT_SETTLE_TIMEOUT:
        return True
    return getattr(exc, "reason", None) == HALT_SETTLE_TIMEOUT


def _board_matches_prediction(
    actual_board: list[list[int]],
    predicted_board: list[list[int]],
    *,
    spawn_values: tuple[int, ...] = (2, 4),
) -> bool:
    """Return True when ``actual_board`` equals ``predicted_board`` plus at most one new spawn tile."""
    diffs: list[tuple[int, int, int, int]] = []
    for row_idx in range(4):
        for col_idx in range(4):
            pred_val = predicted_board[row_idx][col_idx]
            act_val = actual_board[row_idx][col_idx]
            if pred_val != act_val:
                diffs.append((row_idx, col_idx, pred_val, act_val))
    if not diffs:
        return True
    if len(diffs) == 1:
        _, _, pred_val, act_val = diffs[0]
        return pred_val == 0 and act_val in spawn_values
    return False


class RulesGate:
    """Four-direction model-vs-game oracle gate using ``simulate_move``."""

    def check(
        self,
        *,
        gate: str,
        board: list[list[int]],
        spec: RulesSpec,
        simulate_fn: Callable[[str], dict[str, Any]],
        force_mismatch: bool = False,
    ) -> GateResult:
        """Verify ``model.check_against`` against ``simulate_fn`` in all four directions.

        Args:
            gate: Gate position label (``"pre_game"`` or ``"post_move"``).
            board: Current 4x4 board grid.
            spec: Canonical ``RulesSpec``.
            simulate_fn: Callable taking a direction and returning the ``simulate_move`` payload.
            force_mismatch: When ``True``, synthetically fails the first direction for fault testing.

        Returns:
            ``GateResult`` indicating pass or the first mismatching direction.
        """
        state = from_board(board)
        for direction in DIRECTIONS:
            payload = simulate_fn(direction)
            if force_mismatch:
                return GateResult(
                    passed=False,
                    gate=gate,
                    mismatched_direction=direction,
                    expected={"direction": direction, "board": to_board(state)},
                    actual={"direction": direction, "forced_failure": "rules-mismatch"},
                )
            check = check_against(payload, state, spec)
            if not check.match:
                return GateResult(
                    passed=False,
                    gate=gate,
                    mismatched_direction=direction,
                    expected={
                        "direction": direction,
                        "field": check.field,
                        "value": check.expected,
                    },
                    actual={
                        "direction": direction,
                        "field": check.field,
                        "value": check.actual,
                    },
                )
        return GateResult(passed=True, gate=gate)


class ClosedLoopPlayer:
    """Closed-loop 2048 game driver over the public TakeTurn facade."""

    def __init__(
        self,
        turn: Any,
        session_id: str,
        policy: Policy,
        gate: RulesGate | None = None,
        capture: GameCapture | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        settle_ms: int = 60,
        force_failure: str | None = None,
        max_moves: int | None = None,
        max_runtime_s: float | None = None,
        seed: int | None = None,
        progress: Callable[[int], Any] | None = None,
    ) -> None:
        """Initialise the closed-loop player.

        Args:
            turn: Public ``TakeTurn`` facade (or compatible test double).
            session_id: Active TakeTurn session ID.
            policy: Move-selection policy implementing ``Policy``.
            gate: Optional four-direction ``RulesGate`` instance; defaults to ``RulesGate()``.
            capture: ``GameCapture`` writer for the game package.
            clock: Injectable monotonic clock.
            settle_ms: Per-move settle delay in milliseconds passed to ``get_ready``.
            force_failure: Optional forced-failure hook (``"key-drop"`` or ``"rules-mismatch"``).
            max_moves: Optional safety cap on moves played.
            max_runtime_s: Optional safety cap on wall-clock runtime in seconds.
            seed: Optional RNG seed forwarded to the game-side ``reset`` tool.
            progress: Optional callback invoked every 50 moves with ``move_index``.

        Raises:
            PlayerError: If ``force_failure`` is invalid or ``capture`` is ``None``.
        """
        if force_failure is not None and force_failure not in FORCE_FAILURE_VALUES:
            raise PlayerError(
                f"unknown force_failure: {force_failure!r}",
                reason="invalid_force_failure",
            )
        if capture is None:
            raise PlayerError("capture is required", reason="missing_capture")
        self._turn = turn
        self._session_id = session_id
        self._policy = policy
        self._gate = gate if gate is not None else RulesGate()
        self._capture = capture
        self._clock = clock
        self._settle_ms = settle_ms
        self._force_failure = force_failure
        self._max_moves = max_moves
        self._max_runtime_s = max_runtime_s
        self._seed = seed
        self._progress = progress

    def _call_tool(self, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        raw = self._turn.instrument.call(self._session_id, tool_name, arguments or {})
        return decode_tool_result(raw)

    def _interact(self) -> Any:
        """Open a TakeTurn interaction with ``retention='always'`` when supported."""
        try:
            import taketurn

            return self._turn.interact(
                self._session_id,
                evidence=taketurn.EvidencePolicy(retention="always"),
            )
        except TypeError:
            return self._turn.interact(self._session_id)

    def _capture_screenshot_interaction(self, label: str) -> tuple[str | None, str | None]:
        """Capture a screenshot inside a TakeTurn interaction so it lands in a run package."""
        builder = self._interact()
        builder.observe.screenshot(label=label)
        seq_result = self._turn.execute(builder.run())
        run_id = getattr(seq_result, "run_id", None)
        run_id_str = str(run_id) if run_id is not None else None
        return run_id_str, _extract_screenshot_path(seq_result, label)

    def _record_reset_interaction(self, seed: int | None) -> str | None:
        """Execute ``reset`` inside a TakeTurn interaction and record its run id."""
        builder = self._interact()
        args: dict[str, Any] = {"seed": seed} if seed is not None else {}
        builder.instrument.call("reset", args)
        seq_result = self._turn.execute(builder.run())
        run_id = getattr(seq_result, "run_id", None)
        run_id_str = str(run_id) if run_id is not None else None
        self._capture.record_run_id(run_id_str)
        return run_id_str

    def _settle_barrier(
        self,
        prev_move_count: int,
        *,
        max_polls: int | None = None,
    ) -> dict[str, Any] | None:
        """Poll ``get_state`` and ``get_ready`` until ``move_count`` advances.

        Args:
            prev_move_count: ``move_count`` observed before sending the keystroke.
            max_polls: Optional maximum number of ``get_ready`` poll cycles.

        Returns:
            Post-key ``get_state`` payload once ``move_count`` changes, or ``None``
            when the poll budget is exhausted.
        """
        limit = DEFAULT_MAX_SETTLE_POLLS if max_polls is None else max_polls
        polls = 0
        last_ready: bool | None = None
        while True:
            post_state = self._call_tool("get_state")
            if int(post_state["move_count"]) != prev_move_count:
                return post_state
            if polls >= limit:
                return post_state if last_ready is True else None
            ready_payload = self._call_tool("get_ready", {})
            last_ready = (
                bool(ready_payload.get("ready", True))
                if isinstance(ready_payload, Mapping)
                else True
            )
            polls += 1

    def _validate_rules(self) -> RulesSpec:
        payload = self._call_tool("get_rules")
        spec = RulesSpec.from_payload(payload)
        require_canonical(spec)
        if dict(payload) != dict(CANONICAL_RULES_PAYLOAD):
            raise RulesSpecMismatch("payload", dict(CANONICAL_RULES_PAYLOAD), dict(payload))
        return spec

    def _halt(
        self,
        *,
        reason: str,
        exit_code: int,
        message: str,
        move_index: int,
        final_score: int,
        max_tile: int,
        gate: str | None = None,
        direction: str | None = None,
        expected: dict[str, Any] | None = None,
        actual: dict[str, Any] | None = None,
    ) -> GameOutcome:
        diag = HaltDiagnostic(
            reason=reason,
            exit_code=exit_code,
            message=message,
            move_index=move_index,
            gate=gate,
            direction=direction,
            expected=expected,
            actual=actual,
        )
        self._capture.write_halt(diag)
        halt_run_id: str | None = None
        halt_path: str | None = None
        try:
            halt_run_id, halt_path = self._capture_screenshot_interaction("halt")
        except Exception as exc:  # noqa: BLE001 — best-effort halt screenshot must not mask halt diagnostic
            logger.warning("halt screenshot failed: %s", exc)
            halt_run_id = None
            halt_path = None
        run_ids = (
            (*self._capture.run_ids, halt_run_id)
            if halt_run_id is not None and halt_run_id not in self._capture.run_ids
            else self._capture.run_ids
        )
        outcome = GameOutcome(
            status="halted",
            exit_code=exit_code,
            moves=self._capture.moves,
            final_score=final_score,
            max_tile=max_tile,
            run_ids=run_ids,
            halt=diag,
            terminal_label="halt",
            terminal_path=halt_path,
            terminal_run_id=halt_run_id,
            game_json=str(self._capture.game_dir / GAME_NAME),
        )
        self._capture.finish(outcome)
        return outcome

    def run(self) -> GameOutcome:
        """Drive one game from reset to completion or halt.

        Returns:
            ``GameOutcome`` describing completion or halt status, exit code, and score.
        """
        return self.play()

    def play(self) -> GameOutcome:
        """Drive one game from reset to completion or halt.

        Returns:
            ``GameOutcome`` describing completion or halt status, exit code, and score.
        """
        self._capture.start()
        try:
            return self._play()
        except Exception as exc:  # noqa: BLE001 — top-level isolation point to persist halt diagnostic
            logger.warning("player error: %s", exc)
            return self._halt(
                reason=HALT_ERROR,
                exit_code=EXIT_HALT,
                message=f"unexpected player error: {exc}",
                move_index=self._capture.moves,
                final_score=0,
                max_tile=0,
                actual={"error": str(exc)},
            )
        finally:
            self._capture.close()

    def _play(self) -> GameOutcome:
        start_time = self._clock()
        self._record_reset_interaction(self._seed)

        try:
            spec = self._validate_rules()
        except RulesSpecMismatch as exc:
            return self._halt(
                reason=HALT_RULES_SPEC_CHANGED,
                exit_code=EXIT_RULES_SPEC_CHANGED,
                message=str(exc),
                move_index=0,
                final_score=0,
                max_tile=0,
                expected={"canonical": True},
                actual={"mismatch": str(exc)},
            )

        state_payload = self._call_tool("get_state")
        board: list[list[int]] = state_payload["board"]
        score: int = int(state_payload["score"])
        prev_move_count: int = int(state_payload["move_count"])
        max_tile = max(cell for row in board for cell in row)

        def _simulate(direction: str) -> dict[str, Any]:
            return self._call_tool("simulate_move", {"direction": direction})

        pre_gate = self._gate.check(
            gate="pre_game",
            board=board,
            spec=spec,
            simulate_fn=_simulate,
            force_mismatch=(self._force_failure == "rules-mismatch"),
        )
        if not pre_gate.passed:
            return self._halt(
                reason=HALT_RULES_MISMATCH,
                exit_code=EXIT_HALT,
                message=f"pre_game rules mismatch on {pre_gate.mismatched_direction}",
                move_index=0,
                final_score=score,
                max_tile=max_tile,
                gate="pre_game",
                direction=pre_gate.mismatched_direction,
                expected=pre_gate.expected,
                actual=pre_gate.actual,
            )

        start_run_id, start_path = self._capture_screenshot_interaction("start")
        self._capture.record_frame(
            "start",
            run_id=start_run_id,
            path=start_path,
            move=0,
            board=board,
            score=score,
            max_tile=max_tile,
            move_count=prev_move_count,
            rules_check=pre_gate.passed,
        )

        moves = 0
        stop_reason: str | None = None
        while not state_payload.get("game_over", False):
            if self._max_moves is not None and moves >= self._max_moves:
                stop_reason = "max_moves"
                break
            if (
                self._max_runtime_s is not None
                and (self._clock() - start_time) >= self._max_runtime_s
            ):
                stop_reason = "max_runtime"
                break

            move_index = moves + 1
            label = f"move-{move_index:05d}"
            decision_t0 = self._clock()
            direction = self._policy.choose(from_board(board), spec)
            decision_ms = (self._clock() - decision_t0) * 1000.0
            pred_payload = _simulate(direction)

            builder = self._interact()
            if self._force_failure != "key-drop":
                try:
                    builder.window.key(DIRECTION_TO_KEY[direction], after_ms=self._settle_ms)
                except TypeError:
                    builder.window.key(DIRECTION_TO_KEY[direction])
            builder.instrument.call("get_ready", {})
            interaction = builder.run()

            try:
                seq_result = self._turn.execute(interaction)
                key_run_id = getattr(seq_result, "run_id", None)
                self._capture.record_run_id(str(key_run_id) if key_run_id is not None else None)
                if self._force_failure == "key-drop":
                    post_state: dict[str, Any] | None = self._call_tool("get_state")
                else:
                    post_state = self._settle_barrier(prev_move_count)
            except Exception as exc:  # noqa: BLE001 — classify settle timeout vs generic error
                logger.warning("key/settle error on move %d: %s", move_index, exc)
                if _is_settle_timeout_error(exc):
                    return self._halt(
                        reason=HALT_SETTLE_TIMEOUT,
                        exit_code=EXIT_HALT,
                        message=f"settle timed out on move {move_index}: {exc}",
                        move_index=move_index,
                        final_score=score,
                        max_tile=max_tile,
                        direction=direction,
                        expected={"ready": True, "after_ms": self._settle_ms},
                        actual={"error": str(exc)},
                    )
                raise

            if post_state is None:
                return self._halt(
                    reason=HALT_SETTLE_TIMEOUT,
                    exit_code=EXIT_HALT,
                    message=f"settlement did not complete on move {move_index}",
                    move_index=move_index,
                    final_score=score,
                    max_tile=max_tile,
                    direction=direction,
                    expected={"move_count": prev_move_count + 1},
                    actual={"polls": DEFAULT_MAX_SETTLE_POLLS},
                )

            if int(post_state["move_count"]) == prev_move_count:
                return self._halt(
                    reason=HALT_KEY_DROPPED,
                    exit_code=EXIT_HALT,
                    message=f"move_count stayed {prev_move_count} after key {direction}",
                    move_index=move_index,
                    final_score=score,
                    max_tile=max_tile,
                    direction=direction,
                    expected={"move_count": prev_move_count + 1},
                    actual={"move_count": int(post_state["move_count"])},
                )

            shot_run_id, shot_path = self._capture_screenshot_interaction(label)
            run_id = shot_run_id or f"run-{move_index:05d}"

            post_board: list[list[int]] = post_state["board"]
            post_score = int(post_state["score"])
            pred_board_full = pred_payload.get("board")
            pred_board_slide = pred_payload.get("board_after_slide")
            if isinstance(pred_board_full, list):
                board_ok = post_board == pred_board_full
                expected_board: Any = pred_board_full
            elif isinstance(pred_board_slide, list):
                board_ok = _board_matches_prediction(post_board, pred_board_slide)
                expected_board = pred_board_slide
            else:
                board_ok = True
                expected_board = post_board
            pred_score = pred_payload.get("score")
            score_ok = not isinstance(pred_score, int) or post_score == pred_score
            if not (board_ok and score_ok):
                return self._halt(
                    reason=HALT_PREDICTION_MISMATCH,
                    exit_code=EXIT_HALT,
                    message=f"post-key state differed from simulate_move prediction on move {move_index}",
                    move_index=move_index,
                    final_score=post_score,
                    max_tile=max(max_tile, max(cell for row in post_board for cell in row)),
                    direction=direction,
                    expected={"board": expected_board, "score": pred_score},
                    actual={"board": post_board, "score": post_score},
                )

            board = post_board
            score = post_score
            prev_move_count = int(post_state["move_count"])
            max_tile = max(max_tile, max(cell for row in board for cell in row))
            state_payload = post_state

            self._capture.record_move(
                move_index,
                run_id=run_id,
                label=label,
                path=shot_path,
                direction=direction,
                board=board,
                score=score,
                max_tile=max_tile,
                decision_ms=decision_ms,
                rules_check=True,
                move_count=prev_move_count,
            )
            moves = move_index
            if self._progress is not None and move_index % 50 == 0:
                self._progress(move_index)

            try:
                spec = self._validate_rules()
            except RulesSpecMismatch as exc:
                return self._halt(
                    reason=HALT_RULES_SPEC_CHANGED,
                    exit_code=EXIT_RULES_SPEC_CHANGED,
                    message=str(exc),
                    move_index=move_index,
                    final_score=score,
                    max_tile=max_tile,
                    expected={"canonical": True},
                    actual={"mismatch": str(exc)},
                )

            post_gate = self._gate.check(
                gate="post_move",
                board=board,
                spec=spec,
                simulate_fn=_simulate,
                force_mismatch=False,
            )
            if not post_gate.passed:
                return self._halt(
                    reason=HALT_RULES_MISMATCH,
                    exit_code=EXIT_HALT,
                    message=f"post_move rules mismatch on {post_gate.mismatched_direction}",
                    move_index=move_index,
                    final_score=score,
                    max_tile=max_tile,
                    gate="post_move",
                    direction=post_gate.mismatched_direction,
                    expected=post_gate.expected,
                    actual=post_gate.actual,
                )

        if stop_reason is None and state_payload.get("game_over", False):
            stop_reason = "game_over"

        end_run_id, end_path = self._capture_screenshot_interaction("game-over")
        run_ids = (
            (*self._capture.run_ids, end_run_id)
            if end_run_id is not None and end_run_id not in self._capture.run_ids
            else self._capture.run_ids
        )
        outcome = GameOutcome(
            status="completed",
            exit_code=EXIT_COMPLETED,
            moves=moves,
            final_score=score,
            max_tile=max_tile,
            run_ids=run_ids,
            halt=None,
            stop_reason=stop_reason,
            terminal_label="game-over",
            terminal_path=end_path,
            terminal_run_id=end_run_id,
            game_json=str(self._capture.game_dir / GAME_NAME),
        )
        self._capture.finish(outcome)
        return outcome


__all__ = [
    "DIRECTIONS",
    "DIRECTION_TO_KEY",
    "EXIT_COMPLETED",
    "EXIT_HALT",
    "EXIT_RULES_SPEC_CHANGED",
    "FORCE_FAILURE_VALUES",
    "HALT_ERROR",
    "HALT_KEY_DROPPED",
    "HALT_PREDICTION_MISMATCH",
    "HALT_RULES_MISMATCH",
    "HALT_RULES_SPEC_CHANGED",
    "HALT_SETTLE_TIMEOUT",
    "ClosedLoopPlayer",
    "GameOutcome",
    "GateResult",
    "HaltDiagnostic",
    "PlayerError",
    "RulesGate",
    "decode_tool_result",
]
