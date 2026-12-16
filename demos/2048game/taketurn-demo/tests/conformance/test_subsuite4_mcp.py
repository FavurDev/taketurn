"""Sub-suite 4 MCP contract_live suite (Phase 3 Sprint 3 Task 4)."""

import ast
import contextlib
import ctypes
import json
import os
from pathlib import Path
import sys
import time

import pytest

from taketurn import TakeTurn
from taketurn.instrument.models import HttpEndpoint
from tests.conformance._launch import EVIDENCE_ROOT, GAME_ROOT, LaunchError, launch_game

pytestmark = pytest.mark.contract_live

REQUIRED_REVISION = "2026-07-28"
SEED = 12345
ATTACH_TIMEOUT_MS = 15000
CALL_TIMEOUT_MS = 10000
LAUNCH_TIMEOUT_S = 60.0
SHUTDOWN_TIMEOUT_S = 5.0
REAP_POLL_S = 5.0
EXPECTED_TOOL_NAMES = frozenset(
    {
        "get_state",
        "list_achievements",
        "get_ready",
        "reset",
        "load_board",
        "set_seed",
        "set_high_score_path",
        "get_capabilities",
    }
)
EXPECTED_RESOURCE_URIS = frozenset({"game://state", "game://achievements"})
VALID_BOARD = [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
ALLOWED_IMPORT_ROOTS = frozenset(
    {
        "ast",
        "contextlib",
        "ctypes",
        "json",
        "os",
        "pathlib",
        "sys",
        "time",
        "pytest",
        "taketurn",
        "tests.conformance._launch",
    }
)


class _SessionTargetDouble:
    """Minimal SessionTarget used only to obtain a session id."""

    def target_key(self) -> str:
        return "subsuite4-mcp-target"

    def required_capabilities(self) -> frozenset:
        return frozenset()

    async def execute(self, op, payload):
        return {}

    async def release(self) -> None:
        return None


def _resolve_game_interpreter() -> Path:
    """Resolve the game interpreter path; fail loudly when absent."""
    override = os.environ.get("FAVUR2048_GAME_PYTHON", "")
    if override:
        candidate = Path(override)
        if candidate.exists() and candidate.is_file():
            return candidate
    subdir = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    return GAME_ROOT / ".venv-spike" / subdir


def _pid_alive(pid: int) -> bool:
    """Check PID liveness without psutil."""
    if os.name == "nt":
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_pid_dead(pid: int, deadline_s: float = REAP_POLL_S) -> bool:
    """Poll until a PID is dead or the deadline passes."""
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.05)
    return not _pid_alive(pid)


def _assert_revision(handshake, operation: str, records: list) -> str:
    """Re-assert the negotiated revision and record it for an operation."""
    revision = handshake.protocol_version
    records.append({"operation": operation, "revision": revision})
    assert revision == REQUIRED_REVISION, f"{operation}: expected {REQUIRED_REVISION}, got {revision}"
    return revision


def _write_evidence_json(evidence_dir: Path, payload: dict) -> None:
    """Write the evidence record; warn to stderr on failure, never raise."""
    try:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        (evidence_dir / "subsuite4_mcp.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"warning: failed to write subsuite4_mcp.json: {exc}", file=sys.stderr)


@pytest.fixture(scope="module")
def live_mcp_session(tmp_path_factory):
    """Launch the game, attach MCP, yield the live record, then detach/reap."""
    interpreter = _resolve_game_interpreter()
    storage_root = tmp_path_factory.mktemp("taketurn-storage")
    record: dict = {"revision_records": [], "detach_outcomes": [], "tool_summaries": {}}
    launch_env = {"FAVUR2048_MCP": "1", "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"}
    try:
        with launch_game(
            launch_env,
            interpreter=interpreter,
            timeout_s=LAUNCH_TIMEOUT_S,
            cwd=GAME_ROOT,
            evidence_dir=EVIDENCE_ROOT,
        ) as handle:
            turn = TakeTurn(storage_root=str(storage_root))
            session_id = turn.sessions.create(_SessionTargetDouble())
            endpoint = HttpEndpoint(url=f"http://127.0.0.1:{handle.port}/mcp")
            try:
                handshake = turn.instrument.attach_mcp(
                    session_id, endpoint=endpoint, timeout_ms=ATTACH_TIMEOUT_MS
                )
            except Exception as exc:
                pytest.fail(f"attach_mcp failed: {type(exc).__name__}: {exc}")
            record["handshake"] = handshake
            record["turn"] = turn
            record["session_id"] = session_id
            record["handle"] = handle
            record["evidence_dir"] = handle.evidence_dir
            yield record
    except LaunchError as exc:
        pytest.fail(f"game launch failed: {exc.reason}: {exc}")
    finally:
        turn = record.get("turn")
        session_id = record.get("session_id")
        if turn is not None and session_id is not None:
            try:
                turn.instrument.detach(session_id)
                record["detach_outcomes"].append("ok")
            except Exception as exc:
                record["detach_outcomes"].append(f"{type(exc).__name__}: {exc}")
            with contextlib.suppress(Exception):
                turn.shutdown(timeout_s=SHUTDOWN_TIMEOUT_S)
        evidence_dir = record.get("evidence_dir")
        handshake = record.get("handshake")
        handle = record.get("handle")
        if evidence_dir is not None and handshake is not None:
            _write_evidence_json(
                Path(evidence_dir),
                {
                    "negotiated_revision": handshake.protocol_version,
                    "provider_kind": handshake.provider_kind,
                    "tool_names": sorted(record.get("tool_names", [])),
                    "resource_uris": sorted(record.get("resource_uris", [])),
                    "revision_records": record["revision_records"],
                    "tool_summaries": record["tool_summaries"],
                    "detach_outcomes": record["detach_outcomes"],
                    "port": handle.port if handle is not None else None,
                    "pid": handle.pid if handle is not None else None,
                },
            )


def test_handshake_reports_required_revision(live_mcp_session) -> None:
    # Arrange
    record = live_mcp_session
    # Act
    handshake = record["handshake"]
    # Assert
    assert handshake.provider_kind == "mcp"
    assert handshake.protocol_version == REQUIRED_REVISION
    record["revision_records"].append({"operation": "handshake", "revision": handshake.protocol_version})


def test_list_tools_returns_exact_registry_set(live_mcp_session) -> None:
    # Arrange
    record = live_mcp_session
    _assert_revision(record["handshake"], "list_tools", record["revision_records"])
    # Act
    descriptors = record["turn"].instrument.list_tools(record["session_id"], timeout_ms=CALL_TIMEOUT_MS)
    # Assert
    names = {d.name for d in descriptors}
    assert names == set(EXPECTED_TOOL_NAMES), f"tool set mismatch: {sorted(names)}"
    assert len(descriptors) == len(EXPECTED_TOOL_NAMES)
    record["tool_names"] = sorted(names)


def test_list_resources_returns_exact_registry_uris(live_mcp_session) -> None:
    # Arrange
    record = live_mcp_session
    _assert_revision(record["handshake"], "list_resources", record["revision_records"])
    # Act
    descriptors = record["turn"].instrument.list_resources(record["session_id"], timeout_ms=CALL_TIMEOUT_MS)
    # Assert
    uris = {d.uri for d in descriptors}
    assert uris == set(EXPECTED_RESOURCE_URIS), f"resource set mismatch: {sorted(uris)}"
    assert len(descriptors) == len(EXPECTED_RESOURCE_URIS)
    record["resource_uris"] = sorted(uris)


def test_every_registry_tool_call_returns_non_error_result(live_mcp_session, tmp_path) -> None:
    # Arrange
    record = live_mcp_session
    turn = record["turn"]
    session_id = record["session_id"]
    _assert_revision(record["handshake"], "call:reset", record["revision_records"])
    # Act: reset first
    reset_result = turn.instrument.call(session_id, "reset", {"seed": SEED}, timeout_ms=CALL_TIMEOUT_MS)
    # Assert
    assert reset_result.is_error is False, f"reset returned error: {reset_result}"
    assert reset_result.structured is not None, "reset returned no structured payload"
    record["tool_summaries"]["reset"] = {"is_error": False, "has_structured": True}
    plan = [
        ("get_state", {}),
        ("list_achievements", {}),
        ("get_ready", {}),
        ("get_capabilities", {}),
        ("set_seed", {"seed": SEED}),
        ("set_high_score_path", {"path": str(tmp_path / "high_score.json")}),
        ("load_board", {"board": VALID_BOARD, "score": 0}),
    ]
    for name, arguments in plan:
        _assert_revision(record["handshake"], f"call:{name}", record["revision_records"])
        result = turn.instrument.call(session_id, name, arguments, timeout_ms=CALL_TIMEOUT_MS)
        assert result.is_error is False, f"{name} returned error: {result}"
        assert result.structured is not None, f"{name} returned no structured payload"
        record["tool_summaries"][name] = {"is_error": False, "has_structured": True}
    assert set(record["tool_summaries"].keys()) == set(EXPECTED_TOOL_NAMES)
    restore = turn.instrument.call(session_id, "reset", {"seed": SEED}, timeout_ms=CALL_TIMEOUT_MS)
    assert restore.is_error is False, f"final reset returned error: {restore}"


def test_resource_reads_return_json_and_state_matches_get_state(live_mcp_session) -> None:
    # Arrange
    record = live_mcp_session
    turn = record["turn"]
    session_id = record["session_id"]
    reset_result = turn.instrument.call(session_id, "reset", {"seed": SEED}, timeout_ms=CALL_TIMEOUT_MS)
    assert reset_result.is_error is False
    _assert_revision(record["handshake"], "call:get_state", record["revision_records"])
    state_result = turn.instrument.call(session_id, "get_state", {}, timeout_ms=CALL_TIMEOUT_MS)
    assert state_result.is_error is False
    assert state_result.structured is not None
    # Act
    _assert_revision(record["handshake"], "read:game://state", record["revision_records"])
    state_content = turn.instrument.read(session_id, "game://state", timeout_ms=CALL_TIMEOUT_MS)
    # Assert
    assert state_content.uri == "game://state"
    try:
        state_json = json.loads(state_content.text)
    except ValueError:
        pytest.fail(f"game://state text is not JSON: {state_content.text!r}")
    assert state_json == state_result.structured, "game://state does not match get_state"
    _assert_revision(record["handshake"], "read:game://achievements", record["revision_records"])
    achievements_content = turn.instrument.read(session_id, "game://achievements", timeout_ms=CALL_TIMEOUT_MS)
    assert achievements_content.uri == "game://achievements"
    try:
        achievements_json = json.loads(achievements_content.text)
    except ValueError:
        pytest.fail(f"game://achievements text is not JSON: {achievements_content.text!r}")
    assert isinstance(achievements_json, dict) and "achievements" in achievements_json
    assert isinstance(achievements_json["achievements"], list)
    assert len(achievements_json["achievements"]) == 10


def test_revision_recorded_on_every_operation(live_mcp_session) -> None:
    # Arrange
    records = live_mcp_session["revision_records"]
    # Act: inspect recorded operations (no new launch)
    # Assert
    assert len(records) > 0, "no revision records captured"
    for entry in records:
        assert entry["revision"] == REQUIRED_REVISION, f"{entry['operation']} carried {entry['revision']}"
        assert isinstance(entry["operation"], str) and entry["operation"]
    assert {entry["revision"] for entry in records} == {REQUIRED_REVISION}


def test_detach_is_idempotent_and_game_process_reaped(tmp_path_factory) -> None:
    # Arrange
    interpreter = _resolve_game_interpreter()
    storage_root = tmp_path_factory.mktemp("taketurn-reap")
    launch_env = {"FAVUR2048_MCP": "1", "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"}
    pid = None
    try:
        with launch_game(
            launch_env,
            interpreter=interpreter,
            timeout_s=LAUNCH_TIMEOUT_S,
            cwd=GAME_ROOT,
            evidence_dir=EVIDENCE_ROOT,
        ) as handle:
            pid = handle.pid
            turn = TakeTurn(storage_root=str(storage_root))
            session_id = turn.sessions.create(_SessionTargetDouble())
            endpoint = HttpEndpoint(url=f"http://127.0.0.1:{handle.port}/mcp")
            handshake = turn.instrument.attach_mcp(session_id, endpoint=endpoint, timeout_ms=ATTACH_TIMEOUT_MS)
            assert handshake.protocol_version == REQUIRED_REVISION
            # Act
            turn.instrument.detach(session_id)
            turn.instrument.detach(session_id)
            turn.shutdown(timeout_s=SHUTDOWN_TIMEOUT_S)
    except LaunchError as exc:
        pytest.fail(f"game launch failed: {exc.reason}: {exc}")
    # Assert
    assert handle.proc.poll() is not None, "game process still running after launcher exit"
    assert pid is not None
    assert _wait_pid_dead(pid, REAP_POLL_S) is True, f"pid {pid} survived reap"


def test_module_imports_only_public_taketurn() -> None:
    # Arrange
    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    # Assert
    for name in imported:
        assert name in ALLOWED_IMPORT_ROOTS or name.startswith("taketurn."), f"unexpected import: {name}"
        assert not name.startswith("src."), f"game import forbidden: {name}"
        assert not name.startswith("spikes"), f"spike import forbidden: {name}"
        assert not name.startswith("demos"), f"demos import forbidden: {name}"
        assert "game" not in name.split("."), f"game import forbidden: {name}"
    taketurn_imports = {n for n in imported if n == "taketurn" or n.startswith("taketurn.")}
    assert taketurn_imports == {"taketurn", "taketurn.instrument.models"}, f"taketurn imports: {sorted(taketurn_imports)}"
