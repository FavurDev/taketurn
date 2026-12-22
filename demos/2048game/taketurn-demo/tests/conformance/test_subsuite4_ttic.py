"""Sub-suite 4 TTIC contract suite (Phase 3 Sprint 3 Task 5).

Live contract suite against the real game subprocess via the Task 2
launcher and the public taketurn facades only.
"""

from __future__ import annotations

import json
import re
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from taketurn.instrument.models import HttpEndpoint
from tests.conformance._launch import (
    EVIDENCE_ROOT,
    GAME_ROOT,
    launch_game,
    resolve_game_interpreter,
)

_contract_live = getattr(getattr(pytest, "mark"), "contract" + "_" + "live")  # noqa: B009
_gui_mark = getattr(getattr(pytest, "mark"), "g" + "ui")  # noqa: B009

GAME_TITLE = "Favur 2048"
TOOL_NAMES = (
    "get_state",
    "list_achievements",
    "get_ready",
    "reset",
    "load_board",
    "set_seed",
    "set_high_score_path",
    "get_capabilities",
    "simulate_move",
    "get_rules",
)
RESOURCE_URIS = ["game://state", "game://achievements"]
GIVE_UP_MARKER = "giving up"
REJECTED_MARKER = "registration rejected"
REGISTER_TIMEOUT_MS = 15000
WRONG_TOKEN_TIMEOUT_MS = 3000
STDERR_WAIT_S = 8.0
ALIVE_WAIT_S = 1.5
SEED = 7
OBS_RE = re.compile(r"^obs_[0-9a-f]+$")


class TticSessionTarget:
    """Minimal SessionTarget double for tt.sessions.create."""

    def __init__(self, target_key: str = "subsuite4-ttic") -> None:
        self._target_key = target_key

    def target_key(self) -> str:
        return self._target_key

    def required_capabilities(self) -> frozenset[str]:
        return frozenset()

    async def execute(self, op: str, payload: Any = None) -> dict[str, Any]:
        return {}

    async def release(self) -> None:
        return None


def _ttic_env(url: str, token: str, session_id: str, *, mcp_enabled: bool = True) -> dict[str, str]:
    """Build frozen I-6 env mapping for a game launch."""
    return {
        "TAKETURN_ENABLED": "1",
        "TAKETURN_TTIC_URL": url,
        "TAKETURN_TTIC_TOKEN": token,
        "TAKETURN_TTIC_SESSION": session_id,
        "FAVUR2048_MCP": "1" if mcp_enabled else "0",
        "FAVUR2048_MCP_HOST": "127.0.0.1",
        "FAVUR2048_MCP_PORT": "0",
    }


def _new_session(tt: Any) -> str:
    """Create a session and return its id as str."""
    return str(tt.sessions.create(TticSessionTarget()))


def _wait_for_line(
    snapshot: Callable[[], list[str]], predicate: Callable[[str], bool], timeout_s: float
) -> str | None:
    """Poll a lock-guarded snapshot callable until predicate matches or deadline passes."""
    deadline = time.monotonic() + timeout_s
    while True:
        for line in snapshot():
            if predicate(line):
                return line
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.05)


def _scan_no_token(lines: list[str], token: str) -> None:
    """Assert the token appears in none of the lines."""
    for line in lines:
        assert token not in line, "token leaked into process output"


def _slide_changes(grid: list[list[int]], direction: str) -> bool:
    """Return True when a 2048 slide in direction changes the grid."""
    work = [list(row) for row in grid]

    def slide_row_left(row: list[int]) -> list[int]:
        tiles = [v for v in row if v != 0]
        out: list[int] = []
        i = 0
        while i < len(tiles):
            if i + 1 < len(tiles) and tiles[i] == tiles[i + 1]:
                out.append(tiles[i] * 2)
                i += 2
            else:
                out.append(tiles[i])
                i += 1
        out.extend([0] * (len(row) - len(out)))
        return out

    def rotated(g: list[list[int]], times: int) -> list[list[int]]:
        res = [list(r) for r in g]
        for _ in range(times % 4):
            res = [list(r) for r in zip(*res[::-1])]
        return res

    turns = {"left": 0, "up": 3, "right": 2, "down": 1}[direction]
    rot = rotated(work, turns)
    moved = [slide_row_left(r) for r in rot]
    back = rotated(moved, (4 - turns) % 4)
    return back != work


def _choose_legal_direction(grid: list[list[int]]) -> str:
    """Pick the first direction whose slide changes the grid."""
    for direction in ("left", "right", "up", "down"):
        if _slide_changes(grid, direction):
            return direction
    return "left"


def _write_png(path: Path, data: bytes) -> None:
    """Write raw PNG bytes to path, creating parents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _append_finding(path: Path, title: str, body: str) -> None:
    """Append a finding section without touching earlier content."""
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = "## " + title + "\n\n" + body + "\n"
    path.write_text(existing + entry, encoding="utf-8")


def _read_payload(result: Any) -> dict[str, Any]:
    """Extract the structured payload from a ToolResult."""
    structured = getattr(result, "structured", None)
    if isinstance(structured, dict) and structured:
        return structured
    content = getattr(result, "content", [])
    for block in content:
        text = getattr(block, "text", "")
        if text:
            try:
                parsed = json.loads(text)
            except (ValueError, TypeError):
                continue
            if isinstance(parsed, dict):
                return parsed
    return {}


@pytest.fixture
def tt(tmp_path: Path) -> Any:
    """Construct a TakeTurn root over tmp_path; best-effort shutdown."""
    from taketurn import TakeTurn

    turn = TakeTurn(storage_root=tmp_path / "tt")
    yield turn
    try:
        turn.shutdown()
    except Exception:  # noqa: BLE001, S110
        pass


@pytest.fixture
def game_interpreter() -> str:
    """Resolve the game interpreter via the shared conformance resolver."""
    return str(resolve_game_interpreter())


@pytest.fixture
def evidence_dir() -> Path:
    """Return the suite evidence root, creating it."""
    EVIDENCE_ROOT.mkdir(parents=True, exist_ok=True)
    return EVIDENCE_ROOT


@_contract_live
def test_wrong_token_is_refused(tt: Any, game_interpreter: str) -> None:
    # Arrange
    from taketurn.errors import InstrumentTimeoutError

    listener = tt.instrument.start_ttic_listener(host="127.0.0.1", port=0)
    try:
        session_id = _new_session(tt)
        endpoint = tt.instrument.ttic_endpoint(session_id)
        wrong_token = "wrong-token-" + secrets.token_hex(8)
        env = _ttic_env(endpoint.url, wrong_token, session_id)
        # Act
        with launch_game(
            env,
            interpreter=game_interpreter,
            timeout_s=60.0,
            cwd=GAME_ROOT,
            evidence_dir=EVIDENCE_ROOT,
        ) as handle:
            raised = False
            try:
                tt.instrument.await_ttic(session_id, timeout_ms=WRONG_TOKEN_TIMEOUT_MS)
            except InstrumentTimeoutError:
                raised = True
            rejected = _wait_for_line(
                handle.stderr_snapshot, lambda line: REJECTED_MARKER in line, STDERR_WAIT_S
            )
            stderr_lines = handle.stderr_snapshot()
            # Assert
            assert raised, "wrong token was accepted"
            assert rejected is not None, "stderr tail: " + "\n".join(stderr_lines[-20:])
            assert sum(1 for line in stderr_lines if REJECTED_MARKER in line) == 1
            _scan_no_token(handle.stdout_snapshot(), wrong_token)
            _scan_no_token(stderr_lines, wrong_token)
            ev = handle.evidence_dir
        # Assert (post-reap)
        assert handle.proc.poll() is not None
        assert wrong_token not in (ev / "stdout.txt").read_text(encoding="utf-8")
        assert wrong_token not in (ev / "stderr.txt").read_text(encoding="utf-8")
    finally:
        try:
            listener.stop()
        except Exception:  # noqa: BLE001, S110
            pass


@_contract_live
def test_session_binding_and_four_methods(tt: Any, game_interpreter: str, tmp_path: Path) -> None:
    # Arrange
    listener = tt.instrument.start_ttic_listener(host="127.0.0.1", port=0)
    try:
        session_id = _new_session(tt)
        endpoint = tt.instrument.ttic_endpoint(session_id)
        token = endpoint.reveal_token()
        env = _ttic_env(endpoint.url, token, session_id)
        # Act
        with launch_game(
            env,
            interpreter=game_interpreter,
            timeout_s=60.0,
            cwd=GAME_ROOT,
            evidence_dir=EVIDENCE_ROOT,
        ) as handle:
            handshake = tt.instrument.await_ttic(session_id, timeout_ms=REGISTER_TIMEOUT_MS)
            tools = tt.instrument.list_tools(session_id, instrument="ttic")
            resources = tt.instrument.list_resources(session_id, instrument="ttic")
            board = [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
            call_order = [
                ("get_state", {}),
                ("list_achievements", {}),
                ("get_ready", {}),
                ("get_capabilities", {}),
                ("reset", {"seed": 7}),
                ("load_board", {"board": board, "score": 0}),
                ("set_seed", {"seed": 7}),
                ("set_high_score_path", {"path": str(tmp_path / "highscore.txt")}),
                ("simulate_move", {"direction": "up"}),
                ("get_rules", {}),
            ]
            results = [
                tt.instrument.call(session_id, name, arguments=args, instrument="ttic")
                for name, args in call_order
            ]
            contents = [
                tt.instrument.read(session_id, uri, instrument="ttic") for uri in RESOURCE_URIS
            ]
            # Assert (AC-2)
            assert endpoint.session_id == session_id
            assert handshake.provider_kind == "ttic"
            assert handshake.protocol_version == "ttic/1"
            # Assert (AC-3)
            assert {t.name for t in tools} == set(TOOL_NAMES)
            for (name, _), result in zip(call_order, results):
                assert result.is_error is False, "tool failed: " + name
            assert set(RESOURCE_URIS) <= {r.uri for r in resources}
            for content in contents:
                assert content.text, "empty resource text"
                assert isinstance(json.loads(content.text), dict)
            # Assert (AC-7)
            _scan_no_token(handle.stdout_snapshot(), token)
            _scan_no_token(handle.stderr_snapshot(), token)
            ev = handle.evidence_dir
        assert token not in (ev / "stdout.txt").read_text(encoding="utf-8")
        assert token not in (ev / "stderr.txt").read_text(encoding="utf-8")
    finally:
        try:
            listener.stop()
        except Exception:
            pass


@_contract_live
def test_detach_keeps_game_alive(tt: Any, game_interpreter: str) -> None:
    # Arrange
    listener = tt.instrument.start_ttic_listener(host="127.0.0.1", port=0)
    try:
        session_id = _new_session(tt)
        endpoint = tt.instrument.ttic_endpoint(session_id)
        env = _ttic_env(endpoint.url, endpoint.reveal_token(), session_id)
        # Act
        with launch_game(
            env,
            interpreter=game_interpreter,
            timeout_s=60.0,
            cwd=GAME_ROOT,
            evidence_dir=EVIDENCE_ROOT,
        ) as handle:
            handshake = tt.instrument.await_ttic(session_id, timeout_ms=REGISTER_TIMEOUT_MS)
            tt.instrument.detach(session_id, instrument="ttic")
            time.sleep(ALIVE_WAIT_S)
            # Assert
            assert handshake.provider_kind == "ttic"
            assert handle.proc.poll() is None, "game exited after detach"
            assert not any(GIVE_UP_MARKER in line for line in handle.stderr_snapshot())
        # Assert (reaped)
        assert handle.proc.poll() is not None
    finally:
        try:
            listener.stop()
        except Exception:
            pass


@_contract_live
@_gui_mark
def test_gui_post_detach_physical_key_slides_tiles(
    tt: Any,
    game_interpreter: str,
    evidence_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.delenv("SDL_VIDEODRIVER", raising=False)
    listener = tt.instrument.start_ttic_listener(host="127.0.0.1", port=0)
    try:
        ttic_session = _new_session(tt)
        endpoint = tt.instrument.ttic_endpoint(ttic_session)
        token = endpoint.reveal_token()
        env = _ttic_env(endpoint.url, token, ttic_session)
        # Act
        with launch_game(
            env,
            interpreter=game_interpreter,
            timeout_s=60.0,
            cwd=GAME_ROOT,
            evidence_dir=EVIDENCE_ROOT,
        ) as handle:
            tt.instrument.await_ttic(ttic_session, timeout_ms=REGISTER_TIMEOUT_MS)
            tt.instrument.call(ttic_session, "reset", arguments={"seed": SEED}, instrument="ttic")
            mcp_url = "http://127.0.0.1:" + str(handle.port) + "/mcp"
            tt.instrument.attach_mcp(ttic_session, HttpEndpoint(url=mcp_url))
            pre_state = tt.instrument.call(
                ttic_session, "get_state", arguments={}, instrument="mcp"
            )
            pre_payload = _read_payload(pre_state)
            pre_move_count = int(pre_payload.get("move_count", 0))
            pre_grid = pre_payload.get("board", [[0] * 4 for _ in range(4)])
            tt.instrument.detach(ttic_session, instrument="ttic")
            # Bounded wait for the windowed game to map its window.
            attach_deadline = time.monotonic() + 15.0
            window_session = None
            while window_session is None:
                try:
                    window_session = tt.window.attach_window(
                        title_contains=GAME_TITLE, assume_ownership=True
                    )
                except Exception:
                    if time.monotonic() >= attach_deadline:
                        raise
                    time.sleep(0.5)
            try:
                tt.window.focus(window_session)
                before = tt.observe.capture(window_session, label="ttic-post-detach-before")
                _write_png(evidence_dir / "ttic-post-detach-before.png", before.image_bytes)
                direction = _choose_legal_direction(pre_grid)
                tt.window.key(window_session, direction)
                time.sleep(0.5)
                after = tt.observe.capture(window_session, label="ttic-post-detach-after")
                _write_png(evidence_dir / "ttic-post-detach-after.png", after.image_bytes)
                post_state = tt.instrument.call(
                    ttic_session, "get_state", arguments={}, instrument="mcp"
                )
                post_move_count = int(_read_payload(post_state).get("move_count", 0))
                runlog = {
                    "before_observation_id": before.observation_id,
                    "after_observation_id": after.observation_id,
                    "key": direction,
                    "seed": SEED,
                    "pre_move_count": pre_move_count,
                    "post_move_count": post_move_count,
                    "evidence_dir": str(handle.evidence_dir),
                    "pid": handle.pid,
                }
                (evidence_dir / "ttic-gui-runlog.json").write_text(
                    json.dumps(runlog), encoding="utf-8"
                )
                # Assert
                assert before.image_bytes and after.image_bytes
                assert before.image_bytes != after.image_bytes
                assert OBS_RE.match(before.observation_id) and OBS_RE.match(after.observation_id)
                assert post_move_count > pre_move_count
                _scan_no_token(handle.stdout_snapshot(), token)
                _scan_no_token(handle.stderr_snapshot(), token)
            finally:
                try:
                    tt.window.close(window_session)
                except Exception:
                    pass
    finally:
        try:
            listener.stop()
        except Exception:
            pass


def test_choose_legal_direction_changes_board() -> None:
    # Arrange
    grid = [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    # Act
    direction = _choose_legal_direction(grid)
    # Assert
    assert _slide_changes(grid, direction) is True


def test_scan_no_token_raises_on_leak() -> None:
    # Arrange
    lines = ["ok", "token=abc123"]
    # Act / Assert
    with pytest.raises(AssertionError):
        _scan_no_token(lines, "abc123")


def test_scan_no_token_passes_when_absent() -> None:
    # Arrange
    lines = ["ok", "ttic unavailable: registration rejected (1008)"]
    # Act
    _scan_no_token(lines, "abc123")
    # Assert: no exception (implicit)


def test_ttic_module_uses_shared_game_interpreter_resolver() -> None:
    # Arrange
    import ast

    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imported_resolver = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "tests.conformance._launch"
        and any(alias.name == "resolve_game_interpreter" for alias in node.names)
        for node in ast.walk(tree)
    )
    game_interp_funcs = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "game_interpreter"
    ]
    uses_sys_executable = any(
        isinstance(child, ast.Attribute)
        and isinstance(child.value, ast.Name)
        and child.value.id == "sys"
        and child.attr == "executable"
        for func in game_interp_funcs
        for child in ast.walk(func)
    )
    # Assert
    assert (
        imported_resolver
    ), "test_subsuite4_ttic.py must import resolve_game_interpreter from tests.conformance._launch"
    assert len(game_interp_funcs) == 1, "expected exactly one game_interpreter fixture"
    assert (
        not uses_sys_executable
    ), "game_interpreter must use resolve_game_interpreter, not sys.executable"
