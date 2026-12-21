"""Recording fake TakeTurn facade and scripted fake 2048 game for headless tests.

Stdlib plus ``autoplayer.engine`` only; never imports ``taketurn``.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from autoplayer.engine import model
from autoplayer.engine.rules_spec import CANONICAL_RULES_PAYLOAD

ARROW_TO_DIRECTION: dict[str, str] = {
    "Up": "up",
    "Down": "down",
    "Left": "left",
    "Right": "right",
}

_PNG_HEADER = b"\x89PNG\r\n\x1a\n"


class FakeToolCallError(RuntimeError):
    """Typed tool execution error carrying the failing tool name."""

    def __init__(self, message: str, *, tool_name: str, error_code: str | None = None) -> None:
        super().__init__(message)
        self.tool_name = tool_name
        self.error_code = error_code


@dataclass(frozen=True)
class FakeContentBlock:
    """Minimal stand-in for ``taketurn.instrument.models.ContentBlock``."""

    text: str
    type: str = "text"


@dataclass
class FakeToolResult:
    """Minimal stand-in for ``taketurn.instrument.models.ToolResult``."""

    structured: dict[str, object] | None = None
    is_error: bool = False
    content: tuple[FakeContentBlock, ...] = ()

    def __post_init__(self) -> None:
        if not self.content and self.structured is not None:
            self.content = (FakeContentBlock(text=json.dumps(self.structured)),)


@dataclass
class FakeObservation:
    """Minimal stand-in for ``taketurn.window.models.Observation``."""

    observation_id: str
    label: str | None
    image_bytes: bytes
    image_ref: str


@dataclass
class FakeStepResult:
    """Minimal stand-in for ``taketurn.sequence.results.StepResult``."""

    operation_id: str
    index: int
    family: str
    verb: str
    status: str = "completed"
    value: object = None
    artifact_ref: str | None = None


@dataclass
class FakeSequenceResult:
    """Minimal stand-in for ``taketurn.sequence.results.SequenceResult``."""

    run_id: str
    interaction_id: str
    status: str = "completed"
    steps: list[FakeStepResult] = field(default_factory=list)


@dataclass
class FakeInteraction:
    """Minimal stand-in for ``taketurn.sequence.model.Interaction``."""

    interaction_id: str
    session_id: str
    ops: list[dict[str, object]] = field(default_factory=list)


@dataclass
class FakeFaults:
    """Configurable fault-injection switches for :class:`FakeGame`."""

    drop_key_once: bool = False
    tamper_simulate_direction: str | None = None
    tamper_board: list[list[int]] | None = None
    tamper_after_move: int | None = None
    tamper_apply_direction: str | None = None
    tamper_apply_board: list[list[int]] | None = None
    tamper_apply_score: int | None = None
    rules_payload_after_n_calls: int | None = None
    tampered_payload: dict[str, object] | None = None
    settle_timeout: bool = False


class _FakeWindowRecorder:
    def __init__(self, builder: FakeBuilder) -> None:
        self._builder = builder

    def key(
        self,
        key: str,
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> dict[str, object]:
        op: dict[str, object] = {
            "family": "window",
            "verb": "key",
            "key": key,
            "before_ms": before_ms,
            "after_ms": after_ms,
            "label": label,
        }
        self._builder.ops.append(op)
        return {"queued": True}


class _FakeInstrumentRecorder:
    def __init__(self, builder: FakeBuilder) -> None:
        self._builder = builder

    def call(
        self,
        name: str,
        arguments: Mapping[str, object] | None = None,
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
        before_ms: int = 0,
        after_ms: int = 0,
    ) -> dict[str, object]:
        op: dict[str, object] = {
            "family": "instrument",
            "verb": "call",
            "name": name,
            "arguments": dict(arguments) if arguments is not None else {},
            "instrument": instrument,
            "timeout_ms": timeout_ms,
            "before_ms": before_ms,
            "after_ms": after_ms,
        }
        self._builder.ops.append(op)
        return {"queued": True}


class _FakeObserveRecorder:
    def __init__(self, builder: FakeBuilder) -> None:
        self._builder = builder

    def screenshot(
        self,
        label: str | None = None,
        *,
        before_ms: int = 0,
        after_ms: int = 0,
    ) -> dict[str, object]:
        op: dict[str, object] = {
            "family": "observe",
            "verb": "screenshot",
            "label": label,
            "before_ms": before_ms,
            "after_ms": after_ms,
        }
        self._builder.ops.append(op)
        return {"queued": True}


class FakeBuilder:
    """Minimal stand-in for ``taketurn.sequence.builder.InteractionBuilder``."""

    def __init__(self, turn: FakeTurn, session_id: str, max_steps: int) -> None:
        self._turn = turn
        self.session_id = session_id
        self.max_steps = max_steps
        self.ops: list[dict[str, object]] = []
        self.window = _FakeWindowRecorder(self)
        self.instrument = _FakeInstrumentRecorder(self)
        self.observe = _FakeObserveRecorder(self)

    def run(self) -> FakeInteraction:
        """Finalize and return an immutable-like :class:`FakeInteraction`."""
        interaction_id = self._turn._next_interaction_id()
        return FakeInteraction(
            interaction_id=interaction_id,
            session_id=self.session_id,
            ops=list(self.ops),
        )


def _swap_two_cells(board: list[list[int]]) -> list[list[int]]:
    """Return a copy of ``board`` with two distinct-valued cells swapped (or (0,0) bumped)."""
    tampered = copy.deepcopy(board)
    first = tampered[0][0]
    for r in range(4):
        for c in range(4):
            if tampered[r][c] != first:
                tampered[0][0], tampered[r][c] = tampered[r][c], first
                return tampered
    tampered[0][0] = 4 if first != 4 else 2
    return tampered


class FakeGame:
    """Deterministic in-memory 2048 game backed by ``autoplayer.engine.model``."""

    def __init__(
        self,
        initial_board: Sequence[Sequence[int]],
        *,
        spawn_script: Sequence[tuple[int, int, int]] | None = None,
        rules_payload: Mapping[str, object] | None = None,
    ) -> None:
        self._initial_board: list[list[int]] = [list(row) for row in initial_board]
        self._spawn_script: list[tuple[int, int, int]] = list(spawn_script or [])
        self._rules_payload: dict[str, object] = copy.deepcopy(
            dict(rules_payload) if rules_payload is not None else dict(CANONICAL_RULES_PAYLOAD)
        )
        self.faults = FakeFaults()
        self.board: list[list[int]] = []
        self.score: int = 0
        self.move_count: int = 0
        self.game_over: bool = False
        self._spawn_script_index: int = 0
        self._rules_call_count: int = 0
        self.reset()

    def reset(self) -> None:
        """Reset board, score, move_count, spawn cursor, and rules call counter."""
        self.board = copy.deepcopy(self._initial_board)
        self.score = 0
        self.move_count = 0
        self.game_over = model.is_game_over(model.from_board(self.board))
        self._spawn_script_index = 0
        self._rules_call_count = 0

    def _peek_spawn(self, slid_board: list[list[int]]) -> tuple[int, int, int] | None:
        if self._spawn_script_index < len(self._spawn_script):
            row, col, value = self._spawn_script[self._spawn_script_index]
            if slid_board[row][col] == 0:
                return (row, col, value)
        for r in range(4):
            for c in range(4):
                if slid_board[r][c] == 0:
                    return (r, c, 2)
        return None

    def _compute_move(self, direction: str) -> dict[str, object]:
        state = model.from_board(self.board)
        slid, delta, changed = model.slide(state, direction)
        legal = changed
        if legal:
            board_after_slide = model.to_board(slid)
            spawn_tuple = self._peek_spawn(board_after_slide)
            if spawn_tuple is not None:
                row, col, value = spawn_tuple
                cell_index = row * 4 + col
                after_state = model.apply_spawn(slid, cell_index, value)
                spawn_dict: dict[str, int] | None = {"row": row, "col": col, "value": value}
            else:
                after_state = slid
                spawn_dict = None
            board_after = model.to_board(after_state)
            score_after = self.score + delta
            move_count_after = self.move_count + 1
            game_over_after = model.is_game_over(after_state)
        else:
            board_after_slide = copy.deepcopy(self.board)
            board_after = copy.deepcopy(self.board)
            spawn_dict = None
            score_after = self.score
            move_count_after = self.move_count
            game_over_after = self.game_over
        return {
            "schema": "favur2048/simulate-move/1",
            "direction": direction,
            "legal": legal,
            "board_after_slide": board_after_slide,
            "board": board_after,
            "score_delta": delta,
            "score": score_after,
            "spawn": spawn_dict,
            "game_over": game_over_after,
            "move_count": move_count_after,
        }

    def simulate(self, direction: str) -> dict[str, object]:
        """Return a read-only ``simulate_move`` payload, applying simulate tamper faults if active."""
        result = self._compute_move(direction)
        if self.faults.tamper_simulate_direction == direction and (
            self.faults.tamper_after_move is None
            or self.move_count >= self.faults.tamper_after_move
        ):
            board_val = result["board"]
            assert isinstance(board_val, list)
            result["board"] = (
                copy.deepcopy(self.faults.tamper_board)
                if self.faults.tamper_board is not None
                else _swap_two_cells(board_val)
            )
        return result

    def apply(self, direction: str) -> dict[str, object]:
        """Apply a physical arrow-key move to the game state."""
        if self.faults.drop_key_once and self.move_count == 0:
            self.faults.drop_key_once = False
            return self._compute_move(direction)
        result = self._compute_move(direction)
        if result["legal"]:
            board_val = result["board"]
            assert isinstance(board_val, list)
            if self.faults.tamper_apply_direction == direction:
                applied_board = (
                    copy.deepcopy(self.faults.tamper_apply_board)
                    if self.faults.tamper_apply_board is not None
                    else _swap_two_cells(board_val)
                )
            else:
                applied_board = copy.deepcopy(board_val)
            self.board = applied_board
            score_val = result["score"]
            move_count_val = result["move_count"]
            game_over_val = result["game_over"]
            assert isinstance(score_val, int)
            assert isinstance(move_count_val, int)
            assert isinstance(game_over_val, bool)
            self.score = (
                self.faults.tamper_apply_score
                if self.faults.tamper_apply_direction == direction
                and self.faults.tamper_apply_score is not None
                else score_val
            )
            self.move_count = move_count_val
            self.game_over = game_over_val
            if self._spawn_script_index < len(self._spawn_script):
                self._spawn_script_index += 1
        return result

    def state(self) -> dict[str, object]:
        """Return a ``favur2048/state/1`` snapshot."""
        return {
            "schema": "favur2048/state/1",
            "rows": 4,
            "cols": 4,
            "board": copy.deepcopy(self.board),
            "score": self.score,
            "high_score": self.score,
            "move_count": self.move_count,
            "history_depth": 0,
            "game_over": self.game_over,
        }

    def rules(self) -> dict[str, object]:
        """Return ``favur2048/rules/1`` payload, applying rules-change fault if configured."""
        self._rules_call_count += 1
        if (
            self.faults.rules_payload_after_n_calls is not None
            and self._rules_call_count >= self.faults.rules_payload_after_n_calls
            and self.faults.tampered_payload is not None
        ):
            return copy.deepcopy(self.faults.tampered_payload)
        return copy.deepcopy(self._rules_payload)

    def ready(self, after_ms: int | None) -> FakeToolResult:
        """Return ``get_ready`` tool result or error on settle_timeout fault."""
        if self.faults.settle_timeout:
            return FakeToolResult(structured={"error": "settle_timeout"}, is_error=True)
        return FakeToolResult(structured={"ok": True, "after_ms": after_ms})


class _FakeInstrumentNamespace:
    def __init__(self, turn: FakeTurn) -> None:
        self._turn = turn

    def call(
        self,
        session_id: str,
        name: str,
        arguments: Mapping[str, object] | None = None,
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
        timing: object = None,
        raise_on_error: bool = False,
    ) -> FakeToolResult:
        del session_id, timeout_ms, timing
        args = dict(arguments) if arguments is not None else {}
        self._turn._record("instrument", name=name, arguments=args, instrument=instrument)
        game = self._turn.game
        if name == "reset":
            game.reset()
            return FakeToolResult(structured={"ok": True})
        if name == "get_state":
            return FakeToolResult(structured=game.state())
        if name == "simulate_move":
            direction = str(args["direction"])
            return FakeToolResult(structured=game.simulate(direction))
        if name == "get_rules":
            return FakeToolResult(structured=game.rules())
        if name == "get_ready":
            after_ms_raw = args.get("after_ms")
            after_ms = after_ms_raw if isinstance(after_ms_raw, int) else None
            result = game.ready(after_ms)
            if result.is_error and raise_on_error:
                raise FakeToolCallError(
                    "settle timed out",
                    tool_name="get_ready",
                    error_code="settle_timeout",
                )
            return result
        err = FakeToolResult(structured={"error": f"unknown tool: {name}"}, is_error=True)
        if raise_on_error:
            raise RuntimeError(f"unknown tool: {name}")
        return err


class _FakeWindowNamespace:
    def __init__(self, turn: FakeTurn) -> None:
        self._turn = turn

    def key(
        self,
        session_id: str,
        key: str,
        action: str = "press",
        timing: object = None,
    ) -> dict[str, object]:
        del session_id, timing
        self._turn._record("window_key", key=key, action=action)
        if key not in ARROW_TO_DIRECTION:
            raise ValueError(f"non-arrow key: {key}")
        return {"ok": True}


class _FakeObserveNamespace:
    def __init__(self, turn: FakeTurn) -> None:
        self._turn = turn

    def capture(
        self,
        session_id: str,
        label: str | None = None,
        *,
        inline_bytes: bool = True,
        timing: object = None,
    ) -> FakeObservation:
        del session_id, inline_bytes, timing
        self._turn._record("observe", label=label)
        obs_id = self._turn._next_observation_id()
        safe_label = label or obs_id
        return FakeObservation(
            observation_id=obs_id,
            label=label,
            image_bytes=_PNG_HEADER,
            image_ref=f"observations/{safe_label}.png",
        )


class FakeTurn:
    """Recording fake TakeTurn facade over a :class:`FakeGame`."""

    def __init__(self, game: FakeGame, *, session_id: str = "sess-fake") -> None:
        self.game = game
        self.session_id = session_id
        self.call_log: list[dict[str, object]] = []
        self._run_counter = 0
        self._interaction_counter = 0
        self._observation_counter = 0
        self.instrument = _FakeInstrumentNamespace(self)
        self.window = _FakeWindowNamespace(self)
        self.observe = _FakeObserveNamespace(self)
        self._packages: dict[str, FakeRunPackage] = {}
        self.runs = FakeRunsNamespace(self)

    def _record(self, kind: str, **fields: object) -> None:
        entry: dict[str, object] = {"kind": kind}
        entry.update(fields)
        self.call_log.append(entry)

    def _next_interaction_id(self) -> str:
        self._interaction_counter += 1
        return f"int_fake_{self._interaction_counter:04d}"

    def _next_observation_id(self) -> str:
        self._observation_counter += 1
        return f"obs_fake_{self._observation_counter:04d}"

    def interact(
        self,
        session_id: str,
        *,
        max_steps: int = 256,
        max_runtime_ms: int = 60000,
        evidence: object = None,
        recording: object = None,
    ) -> FakeBuilder:
        """Open a recording :class:`FakeBuilder` for one interaction."""
        del max_runtime_ms, evidence, recording
        self._record("interact", max_steps=max_steps)
        return FakeBuilder(self, session_id, max_steps)

    def execute(self, interaction: FakeInteraction) -> FakeSequenceResult:
        """Execute a :class:`FakeInteraction` against the fake game and return a result."""
        self._run_counter += 1
        run_id = f"run_fake_{self._run_counter:04d}"
        steps: list[FakeStepResult] = []
        for index, op in enumerate(interaction.ops):
            verb = op["verb"]
            op_id = f"op_{index:03d}"
            if verb == "key":
                key_name = str(op["key"])
                self.window.key(interaction.session_id, key_name, action="press")
                direction = ARROW_TO_DIRECTION[key_name]
                self.game.apply(direction)
                steps.append(
                    FakeStepResult(
                        operation_id=op_id,
                        index=index,
                        family="window",
                        verb="key",
                        value={"ok": True},
                    )
                )
            elif verb == "call":
                tool_name = str(op["name"])
                raw_args = op.get("arguments")
                tool_args = raw_args if isinstance(raw_args, Mapping) else {}
                raw_inst = op.get("instrument")
                inst_id = raw_inst if isinstance(raw_inst, str) else None
                result = self.instrument.call(
                    interaction.session_id,
                    tool_name,
                    tool_args,
                    instrument=inst_id,
                    raise_on_error=True,
                )
                steps.append(
                    FakeStepResult(
                        operation_id=op_id,
                        index=index,
                        family="instrument",
                        verb="call",
                        value=result.structured,
                    )
                )
            elif verb == "screenshot":
                raw_label = op.get("label")
                label = raw_label if isinstance(raw_label, str) else None
                obs = self.observe.capture(interaction.session_id, label)
                safe_label = label or obs.observation_id
                steps.append(
                    FakeStepResult(
                        operation_id=op_id,
                        index=index,
                        family="observe",
                        verb="screenshot",
                        value={"observation_id": obs.observation_id},
                        artifact_ref=f"runs/{run_id}/observations/{safe_label}.png",
                    )
                )
        package_ops: list[FakePackageOperation] = []
        for index, op in enumerate(interaction.ops):
            verb = str(op["verb"])
            if verb == "key":
                package_ops.append(
                    FakePackageOperation(
                        position=index,
                        family="window",
                        verb="key",
                        args={"key": op["key"]},
                    )
                )
            elif verb == "call":
                package_ops.append(
                    FakePackageOperation(
                        position=index,
                        family="instrument",
                        verb="call",
                        args={
                            "name": op["name"],
                            "arguments": op.get("arguments") or {},
                        },
                    )
                )
            elif verb == "screenshot":
                package_ops.append(
                    FakePackageOperation(
                        position=index,
                        family="observe",
                        verb="screenshot",
                        args={"label": op.get("label")},
                    )
                )
        self._packages[run_id] = FakeRunPackage(run_id=run_id, operations=tuple(package_ops))
        self._record("execute", run_id=run_id, ops=len(interaction.ops))
        return FakeSequenceResult(
            run_id=run_id,
            interaction_id=interaction.interaction_id,
            status="completed",
            steps=steps,
        )


@dataclass(frozen=True)
class FakePackageOperation:
    """Recorded operation inside a :class:`FakeRunPackage` for audit tests."""

    position: int
    family: str
    verb: str
    args: dict[str, object]


@dataclass(frozen=True)
class FakeRunPackage:
    """Minimal run package returned by :class:`FakeRunsNamespace.load`."""

    run_id: str
    operations: tuple[FakePackageOperation, ...]


class FakeRunsNamespace:
    """Fake ``turn.runs`` namespace exposing executed interactions for ``audit_games``."""

    def __init__(self, turn: FakeTurn) -> None:
        self._turn = turn

    def load(self, run_id: str) -> FakeRunPackage:
        """Return the recorded :class:`FakeRunPackage` for *run_id*."""
        if run_id not in self._turn._packages:
            raise KeyError(f"unknown run_id {run_id!r}")
        return self._turn._packages[run_id]


class ScriptedPolicy:
    """Deterministic policy returning a fixed sequence of directions."""

    def __init__(self, directions: Sequence[str]) -> None:
        self._directions = list(directions)
        self._index = 0

    def choose(self, state: tuple[int, ...], spec: object) -> str:
        """Return the next scripted direction."""
        del state, spec
        direction = self._directions[self._index]
        self._index += 1
        return direction
