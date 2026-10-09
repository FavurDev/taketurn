"""M3 verification cases suite (Phase 1 Sprint 4 Task 6, red phase).

Headless, deterministic, in-process dispatch via importlib-loaded sketches
plus one loopback websocket wire test. ADR-013: no src/taketurn imports.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_probe(name: str, rel: str):
    """Load a sketch module from path without sys.modules coupling."""
    # Arrange helper: load sketch without sys.modules registration coupling.
    path = ROOT / rel
    if not path.is_file():
        raise FileNotFoundError(f"probe sketch not found: {path}")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise FileNotFoundError(f"cannot load probe sketch: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


listener = _load_probe("ttic_listener_sketch", "probes/ttic/listener_sketch.py")
client = _load_probe("ttic_client_sketch", "probes/ttic/client_sketch.py")

from tests.test_ttic_v1_examples import validate_ttic_message  # noqa: E402


def _state(**kw):
    """Build fresh listener state with known credentials."""
    # Arrange helper: fresh listener state with known credentials.
    args = {"expected_token": "SECRET", "expected_session_id": "sess-123"}
    args.update(kw)
    return listener.ListenerState(**args)


def _frame(method: str, params: dict, rid=1) -> bytes:
    """Encode one JSON-RPC frame."""
    # Arrange helper: encode one JSON-RPC frame.
    return json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode()


def _resp(result) -> dict:
    """Decode a FrameResult response envelope."""
    # Arrange helper: decode a FrameResult response envelope.
    assert result.response is not None
    raw = result.response
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw).decode("utf-8")
    return json.loads(raw)


def _reg_params(token="SECRET", session="sess-123", version=1):
    """Build default taketurn/register params."""
    return {
        "protocolVersion": version,
        "token": token,
        "sessionId": session,
        "application": {"name": "demo", "version": "1.0", "language": "python"},
    }


def test_m3_case1_schema_conformance():
    # Arrange
    doc = json.loads((ROOT / "protocol" / "ttic-v1.examples.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "protocol" / "ttic-v1.schema.json").read_text(encoding="utf-8"))
    examples = doc.get("examples", {})
    # Act
    failures = []
    for key, msg in examples.items():
        ok, reason = validate_ttic_message(msg, schema)
        if not ok:
            failures.append(f"{key}: {reason}")
    # Assert
    assert examples, "no examples found"
    assert not failures, f"schema failures: {failures[:3]}"


def test_m3_case2_handshake_rejection_and_unauthorized_access():
    # Arrange
    state = _state()
    bad = _frame("taketurn/register", _reg_params(token="WRONG"), rid=1)
    unauth = _frame("tools/call", {"name": "echo_tool", "arguments": {}}, rid=2)
    # Act
    fr1 = listener.handle_frame(state, bad)
    r1 = _resp(fr1)
    parsed1 = client.parse_response(fr1.response)
    verdict1 = client.classify_verdict(
        "m3_case2_handshake_rejection", "taketurn/register", parsed1, "invalid_token"
    )
    fr2 = listener.handle_frame(state, unauth)
    r2 = _resp(fr2)
    # Assert
    assert r1["error"]["code"] == -32000, r1
    assert r1["error"]["data"]["reason"] == "invalid token", r1
    assert fr1.close_connection is False
    assert verdict1.status == "PASS", verdict1
    assert r2["error"]["code"] == -32000, r2
    assert fr2.close_connection is False
    assert state.registered is False


def test_m3_case3_session_binding_conflict():
    # Arrange
    state = _state()
    frame = _frame("taketurn/register", _reg_params(session="foreign-999"), rid=1)
    # Act
    fr = listener.handle_frame(state, frame)
    resp = _resp(fr)
    parsed = client.parse_response(fr.response)
    verdict = client.classify_verdict(
        "m3_case3_session_binding", "taketurn/register", parsed, "wrong_session"
    )
    # Assert
    assert resp["error"]["code"] == -32001, resp
    assert resp["error"]["data"]["reason"] == "session conflict", resp
    assert resp["error"]["data"]["sessionId"] == "foreign-999", resp
    assert fr.close_connection is False
    assert verdict.status == "PASS", verdict
    assert state.registered is False


def test_m3_case4_version_rejection_actionable():
    # Arrange
    state = _state()
    frame = _frame("taketurn/register", _reg_params(version=2), rid=1)
    # Act
    fr = listener.handle_frame(state, frame)
    resp = _resp(fr)
    parsed = client.parse_response(fr.response)
    verdict = client.classify_verdict(
        "m3_case4_version_rejection", "taketurn/register", parsed, "unsupported_version"
    )
    # Assert
    assert resp["error"]["code"] == -32600, resp
    assert resp["error"]["data"]["supported"] == 1, resp
    assert "supported version: 1" in resp["error"]["message"], resp
    assert fr.close_connection is False
    assert verdict.status == "PASS", verdict


def test_m3_case5_malformed_input_resilience_and_aliveness():
    # Arrange
    state = _state()
    frames = [
        b'{"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": ',
        json.dumps({"jsonrpc": "2.0", "id": 2, "result": {"x": 1}}).encode(),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "echo_tool", "arguments": {}},
            }
        ).encode(),
        b"A" * (state.max_message_bytes + 16),
    ]
    # Act
    codes = [_resp(listener.handle_frame(state, f))["error"]["code"] for f in frames]
    alive = _resp(listener.handle_frame(state, _frame("taketurn/register", _reg_params(), rid=9)))
    # Assert
    assert codes == [-32700, -32600, -32000, -32002], codes
    assert alive["result"]["status"] == "registered", alive


def test_m3_case6_roundtrip_tool_call_conforming_schema():
    # Arrange
    state = _state()
    schema = json.loads((ROOT / "protocol" / "ttic-v1.schema.json").read_text(encoding="utf-8"))
    listener.handle_frame(state, _frame("taketurn/register", _reg_params(), rid=1))
    # Act
    listed = _resp(listener.handle_frame(state, _frame("tools/list", {}, rid=2)))
    ok_list, reason_list = validate_ttic_message(listed, schema)
    called = _resp(
        listener.handle_frame(
            state,
            _frame(
                "tools/call",
                {"name": "echo_tool", "arguments": {"message": "hi"}},
                rid=3,
            ),
        )
    )
    ok_call, reason_call = validate_ttic_message(called, schema)
    # Assert
    assert ok_list is True, reason_list
    assert ok_call is True, reason_call
    assert any(t["name"] == "echo_tool" for t in listed["result"]["tools"]), listed
    assert called["result"]["structuredContent"] == {"echo": "hi"}, called
    assert called["result"]["isError"] is False


def test_loopback_websocket_wire_exchange():
    # Arrange
    state = _state()

    try:
        import websockets as _ws_lib
    except ImportError:
        _ws_lib = None

    async def ws_handler(ws):
        # Mirror run_server handler: dispatch each frame via handle_frame.
        async for message in ws:
            frame = message.encode("utf-8") if isinstance(message, str) else bytes(message)
            fr = listener.handle_frame(state, frame)
            if fr.response is not None:
                raw = fr.response
                text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
                await asyncio.wait_for(ws.send(text), timeout=5)
            if fr.close_connection:
                await ws.close()
                break

    async def go_ws():
        async with _ws_lib.serve(ws_handler, "127.0.0.1", 0) as server:
            try:
                port = server.sockets[0].getsockname()[1]
                # Act
                config = client.ClientConfig(
                    host="127.0.0.1",
                    port=port,
                    token="SECRET",
                    session_id="sess-123",
                    mode="happy_path",
                    tool_name="echo_tool",
                    tool_args={"message": "wire_hello"},
                    timeout=5.0,
                )
                exit_code = await asyncio.wait_for(client.run_client(config), timeout=10)
                # Assert
                assert exit_code == 0, exit_code
                return True
            finally:
                server.close()
                await server.wait_closed()

    async def go_tcp():
        # Fallback when websockets lib is absent: real TCP loopback wire
        # exercising handle_frame dispatch plus run_client happy_path.
        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            try:
                async for line in reader:
                    fr = listener.handle_frame(state, line.strip())
                    raw = fr.response
                    blob = raw if isinstance(raw, (bytes, bytearray)) else str(raw).encode()
                    writer.write(bytes(blob) + b"\n")
                    await asyncio.wait_for(writer.drain(), timeout=5)
                    if fr.close_connection:
                        break
            finally:
                writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        try:
            port = server.sockets[0].getsockname()[1]
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", port), timeout=5
            )
            try:

                class _StreamTransport:
                    async def send(self, message):
                        blob = (
                            message.encode("utf-8") if isinstance(message, str) else bytes(message)
                        )
                        writer.write(blob + b"\n")
                        await asyncio.wait_for(writer.drain(), timeout=5)

                    async def receive(self):
                        line = await asyncio.wait_for(reader.readline(), timeout=5)
                        return line.decode("utf-8")

                    async def close(self):
                        writer.close()

                config = client.ClientConfig(
                    host="127.0.0.1",
                    port=port,
                    token="SECRET",
                    session_id="sess-123",
                    mode="happy_path",
                    tool_name="echo_tool",
                    tool_args={"message": "wire_hello"},
                    timeout=5.0,
                )
                # Act
                exit_code = await asyncio.wait_for(
                    client.run_client(config, transport=_StreamTransport()), timeout=10
                )
                # Assert
                assert exit_code == 0, exit_code
                return True
            finally:
                writer.close()
        finally:
            server.close()
            await server.wait_closed()

    # Act / Assert
    go = go_ws if _ws_lib is not None else go_tcp
    assert asyncio.run(asyncio.wait_for(go(), timeout=15)) is True


def test_verdict_definiteness_and_schema():
    # Arrange
    state = _state()
    fr = listener.handle_frame(state, _frame("taketurn/register", _reg_params(), rid=1))
    parsed = client.parse_response(fr.response)
    # Act
    verdict = client.classify_verdict("case1", "taketurn/register", parsed, "happy_path")
    line = f"VERDICT: case={verdict.case} method={verdict.method} observed={verdict.observed} status={verdict.status}"
    tline = listener.format_transcript("REGISTER_SUCCESS", "taketurn/register", fr)
    # Assert
    assert verdict.status == "PASS", verdict
    assert re.match(r"VERDICT: case=\S+ method=\S+ observed=\S+ status=(PASS|FAIL)", line), line
    assert "verdict=" in tline and ("PASS" in tline or "FAIL" in tline), tline


def test_probes_readme_contains_m3_verification_run_commands():
    # Arrange
    text = (ROOT / "probes" / "README.md").read_text(encoding="utf-8")
    # Act
    has_suite = "test_ttic_v1_verification_cases" in text
    has_pytest = "pytest tests/test_ttic_v1_verification_cases.py" in text
    # Assert
    assert has_suite and has_pytest, "README missing M3 verification run commands (expected red)"


def test_adr013_boundary_and_probe_isolation():
    # Arrange
    # Authoritative layout: Phase 2 base plus sanctioned later-phase additions —
    # window/ + instrument/ + sequence/ packages (Phase 3/5/6), facades/ split
    # (Phase 8 Sprint 2), regression/ package (Phase 8 Sprint 1), and the
    # session.py split-outs resource_ledger/session_registry/session_target
    # (Phase 8 Sprint 2). Anything else under src/taketurn/ still fails.
    PHASE2_ALLOWED = {
        "__init__.py",
        "py.typed",
        "errors.py",
        "models.py",
        "_logging.py",
        "config.py",
        "artifacts.py",
        "session.py",
        "timing.py",
        "runtime.py",
        "capabilities.py",
        "concurrency.py",
        "connections.py",
        "resource_ledger.py",
        "session_registry.py",
        "session_target.py",
        "packaging.py",
        "release_integrity.py",
    }
    src = ROOT / "src" / "taketurn"
    py_files = (
        [p for p in src.rglob("*.py") if "__pycache__" not in p.parts] if src.exists() else []
    )
    # Sprint 1 Task 2 / ADR-501: Phase 5 instrument package added;
    # Phase 6 sequence, Phase 8 Sprint 1 regression, Phase 8 Sprint 2 facades.
    non_init = [
        p
        for p in py_files
        if p.name not in PHASE2_ALLOWED
        and p.relative_to(src).parts[0] != "window"
        and p.relative_to(src).parts[0] != "instrument"
        and p.relative_to(src).parts[0] != "sequence"
        and p.relative_to(src).parts[0] != "facades"
        and p.relative_to(src).parts[0] != "regression"
    ]
    sketch_texts = [
        (ROOT / "probes" / "ttic" / "listener_sketch.py").read_text(encoding="utf-8"),
        (ROOT / "probes" / "ttic" / "client_sketch.py").read_text(encoding="utf-8"),
    ]
    # Act
    cross = [
        t
        for t in sketch_texts
        if (
            "from probes" in t
            or "import listener_sketch" in t
            or "import client_sketch" in t
            or "from taketurn" in t
            or "import taketurn" in t
        )
    ]
    # Assert
    assert not non_init, f"ADR-013: src/taketurn must stay empty: {non_init}"
    assert not cross, "ADR-013: cross-probe or src imports found"
