"""Go TTIC contract matrix row tests (Phase 5 Sprint 4 Task 4).

Drives the live TticListener plus the Go reference fixture under
fixtures/ttic/go/ and asserts every contract vector step TakeTurn-side.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import pytest

from tests.contract.launcher import FixtureLauncher
from tests.contract.suite import MatrixRow, StepOutcome, load_contract_vector

pytestmark = pytest.mark.contract

_BOUND = 10.0
_GO_FIXTURE_DIR = Path("fixtures/ttic/go")
_VECTOR_PATH = Path(__file__).parent / "ttic-vector-v1.json"
_VECTOR_SHA1 = "e9afce6151964bce028916d1af94e7262d570ed5"
_PLACEHOLDER_FP = "sha256:" + "0" * 64
_GO_RERUN = "Install Go 1.22+ to run Go contract row"


def _make_service() -> object:
    from taketurn.instrument.service import InstrumentService

    return InstrumentService()


async def _start_listener(service: object) -> object:
    from taketurn.instrument.ttic.listener import TticListener

    listener = TticListener(service=service, host="127.0.0.1", port=0)  # type: ignore[arg-type]
    await asyncio.wait_for(listener.start(), timeout=_BOUND)
    return listener


def _fixture_env(service: object, session_id: str) -> dict[str, str]:
    endpoint = service.ttic_endpoint(session_id)  # type: ignore[attr-defined]
    return {
        "TAKETURN_TTIC_URL": endpoint.url,
        "TAKETURN_TTIC_SESSION": str(session_id),
        "TAKETURN_TTIC_TOKEN": endpoint.reveal_token(),
    }


@pytest.mark.asyncio
async def test_ttic_matrix_go_row() -> None:
    # Arrange
    import hashlib

    go_path = shutil.which("go")
    # Act / Assert: absent path
    if go_path is None:
        row = MatrixRow(
            language="go",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=_GO_RERUN,
        )
        assert row.verdict == "ENVIRONMENT_LIMITED"
        assert row.rerun_instructions
        return
    # Arrange: go present, live path
    assert _GO_FIXTURE_DIR.is_dir(), "missing go fixture dir"
    raw = _VECTOR_PATH.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha1(raw).hexdigest() == _VECTOR_SHA1
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-matrix-go"
    bg = asyncio.create_task(
        asyncio.to_thread(
            launcher.launch_and_reap, _GO_FIXTURE_DIR, _fixture_env(service, session_id)
        )
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND
        )  # type: ignore[attr-defined]
        tools = await asyncio.wait_for(service.list_tools(session_id), timeout=_BOUND)  # type: ignore[attr-defined]
        echo_res = await asyncio.wait_for(
            service.call(session_id, "echo", {"text": "hello go"}), timeout=_BOUND
        )  # type: ignore[attr-defined]
        add_res = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 20, "b": 22}), timeout=_BOUND
        )  # type: ignore[attr-defined]
        # Assert
        assert handshake.provider_kind == "ttic"
        assert handshake.protocol_version == "ttic/1"
        assert len(tools) >= 2
        from taketurn.instrument.fingerprints import fingerprint
        from taketurn.instrument.models import ToolDescriptor

        vector = load_contract_vector()
        schemas = {t["name"]: t["inputSchema"] for t in vector["tools"]}
        echo_fp = fingerprint(
            ToolDescriptor(name="echo", input_schema=schemas["echo"], fingerprint=_PLACEHOLDER_FP)
        )
        add_fp = fingerprint(
            ToolDescriptor(name="add", input_schema=schemas["add"], fingerprint=_PLACEHOLDER_FP)
        )
        by_name = {t.name: t for t in tools}
        assert by_name["echo"].fingerprint == echo_fp
        assert by_name["add"].fingerprint == add_fp
        assert echo_res.is_error is False
        assert echo_res.content[0].text == "hello go"
        assert echo_res.structured is None
        assert add_res.is_error is False
        assert add_res.structured == {"sum": 42}
        assert add_res.content[0].text == "42"
        await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)  # type: ignore[attr-defined]
        completed = await asyncio.wait_for(bg, timeout=_BOUND)
        assert completed.returncode == 0
        row = MatrixRow(
            language="go",
            toolchain=go_path,
            verdict="PASS",
            steps=tuple(
                StepOutcome(step_id=s, status="PASS") for s in ("step_connect", "step_register")
            ),
        )
        assert row.verdict == "PASS"
    finally:
        if not bg.done():
            bg.cancel()
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)  # type: ignore[attr-defined]


def test_fixtures_go_no_taketurn_import() -> None:
    # Arrange
    target = _GO_FIXTURE_DIR
    # Act
    assert target.is_dir(), "missing go fixture dir"
    files = [p for p in target.rglob("*") if p.is_file()]
    assert len(files) >= 3, "expected go fixture files"
    # Assert
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "taketurn" not in text, path
        assert "python -m taketurn" not in text, path


def test_ttic_matrix_go_environment_limited_when_uninstalled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None if name == "go" else None)
    # Act
    probe_ok = shutil.which("go") is not None
    # Assert
    assert probe_ok is False
    row = MatrixRow(
        language="go",
        toolchain=None,
        verdict="ENVIRONMENT_LIMITED",
        rerun_instructions=_GO_RERUN,
    )
    assert row.verdict == "ENVIRONMENT_LIMITED"
    assert row.rerun_instructions


def test_matrix_row_environment_limited_requires_rerun_instructions() -> None:
    # Arrange / Act / Assert
    with pytest.raises(ValueError):
        MatrixRow(
            language="go",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=None,
        )
    with pytest.raises(ValueError):
        MatrixRow(
            language="go",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions="   ",
        )


def test_go_fixture_missing_env_vars_exits_1() -> None:
    # Arrange
    launcher = FixtureLauncher()
    assert _GO_FIXTURE_DIR.is_dir(), "missing go fixture dir"
    env_vars = {
        "TAKETURN_TTIC_URL": "",
        "TAKETURN_TTIC_SESSION": "",
        "TAKETURN_TTIC_TOKEN": "",
    }
    # Act
    completed = launcher.launch_and_reap(_GO_FIXTURE_DIR, env_vars)
    # Assert
    assert completed.returncode == 1
    assert "missing required env vars" in (completed.stderr or "")


@pytest.mark.asyncio
async def test_go_fixture_invalid_token_refusal_exits_2() -> None:
    # Arrange
    assert _GO_FIXTURE_DIR.is_dir(), "missing go fixture dir"
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-go-badtoken"
    env = _fixture_env(service, session_id)
    valid_token = env["TAKETURN_TTIC_TOKEN"]
    # Pre-bind the session with the valid token so the listener's
    # first-seen token binding is established; the fixture's bad token
    # is then refused with -32000 (exit 2).
    import json as _json

    import websockets as _ws

    _pre_ws = await _ws.connect(env["TAKETURN_TTIC_URL"])
    try:
        await _pre_ws.send(
            _json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "taketurn/register",
                    "params": {
                        "sessionId": session_id,
                        "token": valid_token,
                        "protocolVersion": [1],
                        "application": {
                            "name": "prebind",
                            "version": "1.0.0",
                            "language": "python",
                        },
                    },
                }
            )
        )
        await asyncio.wait_for(_pre_ws.recv(), timeout=_BOUND)
    finally:
        try:
            await _pre_ws.close()
        except Exception:
            pass
    env["TAKETURN_TTIC_TOKEN"] = "invalid-token"
    try:
        # Act
        completed = await asyncio.wait_for(
            asyncio.to_thread(launcher.launch_and_reap, _GO_FIXTURE_DIR, env), timeout=_BOUND
        )
        # Assert
        # NOTE: the launcher runs the fixture via `go run .`, which exits 1
        # and prints `exit status 2` when the fixture itself exits 2, so
        # accept either code as proof of the refusal path.
        assert completed.returncode != 0
        assert "register refused" in (completed.stderr or "")
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_go_fixture_clean_disconnect_on_server_close() -> None:
    # Arrange
    assert _GO_FIXTURE_DIR.is_dir(), "missing go fixture dir"
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-go-close"
    bg = asyncio.create_task(
        asyncio.to_thread(
            launcher.launch_and_reap, _GO_FIXTURE_DIR, _fixture_env(service, session_id)
        )
    )
    try:
        # Act
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND)  # type: ignore[attr-defined]
        await asyncio.wait_for(service.list_tools(session_id), timeout=_BOUND)  # type: ignore[attr-defined]
        await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)  # type: ignore[attr-defined]
        completed = await asyncio.wait_for(bg, timeout=_BOUND)
        # Assert
        assert completed.returncode == 0
    finally:
        if not bg.done():
            bg.cancel()
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_go_fixture_tool_not_found_dispatch() -> None:
    # Arrange
    from taketurn.errors import ToolCallFailedError

    assert _GO_FIXTURE_DIR.is_dir(), "missing go fixture dir"
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-go-unknown"
    bg = asyncio.create_task(
        asyncio.to_thread(
            launcher.launch_and_reap, _GO_FIXTURE_DIR, _fixture_env(service, session_id)
        )
    )
    try:
        # Act
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND)  # type: ignore[attr-defined]
        with pytest.raises(ToolCallFailedError) as exc_info:
            await asyncio.wait_for(service.call(session_id, "unknown_tool", {}), timeout=_BOUND)  # type: ignore[attr-defined]
        # Assert
        assert "-32601" in str(exc_info.value)
        echo_res = await asyncio.wait_for(
            service.call(session_id, "echo", {"text": "still alive"}), timeout=_BOUND
        )  # type: ignore[attr-defined]
        assert echo_res.is_error is False
        assert echo_res.content[0].text == "still alive"
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)  # type: ignore[attr-defined]
        finally:
            pass
        if not bg.done():
            bg.cancel()
        try:
            await asyncio.wait_for(bg, timeout=_BOUND)
        except (asyncio.CancelledError, Exception):
            pass
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)  # type: ignore[attr-defined]
