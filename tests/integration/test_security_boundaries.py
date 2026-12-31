"""Security boundaries integration suite (Phase 10 Sprint 4 Task 2, IT-10.4.1..IT-10.4.4).

Verifies pre-existing production security boundaries hold end to end:
loopback-only TTIC listener binding (IT-10.4.1), handshake token-mismatch
refusal (IT-10.4.2), planted-secret redaction in persisted run packages
(IT-10.4.3), and storage path containment (IT-10.4.4). Headless, in-process,
loopback/tmp-dir bounded. AAA-structured. Tests only; no production changes.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import websockets

from taketurn.artifacts import StorageManager
from taketurn.errors import EndpointPolicyError, StorageContainmentError
from taketurn.instrument.service import InstrumentService
from taketurn.instrument.ttic.listener import TticListener
from taketurn.models import SessionId

_BOUND = 30.0

ListenerContext = tuple[TticListener, str, int, InstrumentService, str, str]


@pytest.fixture
def ephemeral_storage_manager(tmp_path: Path) -> Iterator[StorageManager]:
    """Yield an isolated StorageManager rooted in the pytest tmp dir."""
    yield StorageManager(tmp_path)


def _register_frame(session_id: str, token: str, frame_id: int) -> str:
    """Build a taketurn/register first frame for the given credentials."""
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": frame_id,
            "method": "taketurn/register",
            "params": {
                "sessionId": session_id,
                "token": token,
                "protocolVersion": [1],
                "application": {"name": "sec-probe", "version": "0.0.1"},
            },
        }
    )


def _provisioned_service(tmp_path: Path) -> tuple[InstrumentService, str, str]:
    """Build an InstrumentService bound to a registry holding one ACTIVE session."""
    from taketurn.session import SessionRegistry
    from tests.fixtures.fake_target import FakeTarget
    from tests.fixtures.manual_clock import ManualClock

    storage = StorageManager(tmp_path)
    registry = SessionRegistry(storage_manager=storage, clock=ManualClock())
    session_id = str(registry.create(FakeTarget(target_key="sec-boundary-target")))
    token = str(registry.get(SessionId(session_id)).token.unwrap())  # type: ignore[union-attr]
    return InstrumentService(sessions=registry), session_id, token


@pytest_asyncio.fixture
async def live_ttic_listener_context(
    tmp_path: Path,
) -> AsyncIterator[ListenerContext]:
    """Start a TticListener on 127.0.0.1:0 with one provisioned session; stop on teardown."""
    service, session_id, token = _provisioned_service(tmp_path)
    listener = TticListener(service=service, host="127.0.0.1", port=0)
    await asyncio.wait_for(listener.start(), timeout=_BOUND)
    try:
        yield (listener, "127.0.0.1", listener.port, service, session_id, token)
    finally:
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def _recv_error_and_close_code(ws: Any) -> tuple[dict[str, Any], int | None]:
    """Read the refusal frame then observe the websocket close code."""
    raw = await asyncio.wait_for(ws.recv(), timeout=_BOUND)
    body: dict[str, Any] = json.loads(str(raw))
    try:
        await asyncio.wait_for(ws.wait_closed(), timeout=_BOUND)
    except Exception:
        pass
    return body, ws.close_code


@pytest.mark.asyncio
async def test_it_10_4_1_loopback_binding_and_refusal() -> None:
    """IT-10.4.1: loopback hosts bind; non-loopback hosts raise EndpointPolicyError pre-bind."""
    # Arrange
    service = InstrumentService()
    # Act & Assert 1: loopback construction succeeds for IPv4 and IPv6
    listener_v4 = TticListener(service=service, host="127.0.0.1", port=0)
    assert listener_v4.host == "127.0.0.1"
    listener_v6 = TticListener(service=service, host="::1", port=0)
    assert listener_v6.host == "::1"
    # Act & Assert 2: non-loopback start attempts are refused before any socket opens
    for bad_host in ["0.0.0.0", "192.168.1.100", "10.0.0.1", "example.com"]:
        listener = TticListener(service=service, host=bad_host, port=0)
        with pytest.raises(EndpointPolicyError) as exc_info:
            await asyncio.wait_for(listener.start(), timeout=_BOUND)
        assert bad_host in str(exc_info.value)
        assert exc_info.value.code == "TT-131"
        assert listener.port == 0


@pytest.mark.asyncio
async def test_it_10_4_2_handshake_token_mismatch_refusal(
    live_ttic_listener_context: ListenerContext,
) -> None:
    """IT-10.4.2: wrong-token registration refused with -32000 and close 1008; zero bindings."""
    # Arrange
    _listener, host, port, service, session_id, real_token = live_ttic_listener_context
    bad_tokens = ["wrong-token-abc", "Bearer invalid", "NULL", real_token + "x"]
    # Act & Assert: every non-empty bad token is refused with -32000 and close code 1008
    for frame_id, bad_token in enumerate(bad_tokens, start=1):
        ws = await asyncio.wait_for(
            websockets.connect(f"ws://{host}:{port}/ttic/v1"), timeout=_BOUND
        )
        try:
            await asyncio.wait_for(
                ws.send(_register_frame(session_id, bad_token, frame_id)), timeout=_BOUND
            )
            body, close_code = await _recv_error_and_close_code(ws)
        finally:
            await ws.close()
        assert body["error"]["code"] == -32000
        assert close_code == 1008
    # Act & Assert: an empty token is refused at validation with -32600 and close 1002
    ws_empty = await asyncio.wait_for(
        websockets.connect(f"ws://{host}:{port}/ttic/v1"), timeout=_BOUND
    )
    try:
        await asyncio.wait_for(ws_empty.send(_register_frame(session_id, "", 99)), timeout=_BOUND)
        empty_body, empty_close = await _recv_error_and_close_code(ws_empty)
    finally:
        await ws_empty.close()
    assert empty_body["error"]["code"] == -32600
    assert empty_close == 1002
    # Assert: no provider binding leaked into tt.instrument for the probed session
    assert service.bindings.has_binding(SessionId(session_id)) is False
    # Act & Assert: the correct token still registers (no TOFU poisoning from refusals)
    ws_ok = await asyncio.wait_for(
        websockets.connect(f"ws://{host}:{port}/ttic/v1"), timeout=_BOUND
    )
    try:
        await asyncio.wait_for(
            ws_ok.send(_register_frame(session_id, real_token, 99)), timeout=_BOUND
        )
        raw_ok = await asyncio.wait_for(ws_ok.recv(), timeout=_BOUND)
    finally:
        await ws_ok.close()
    assert json.loads(str(raw_ok))["result"]["status"] == "registered"


def test_it_10_4_3_planted_secret_redaction_in_persisted_runs(tmp_path: Path) -> None:
    """IT-10.4.3: planted secrets are redacted in the persisted run package; zero leak on disk."""
    # Arrange
    from taketurn.sequence.evidence import RunPackageWriter
    from taketurn.sequence.model import (
        EvidencePolicy,
        Interaction,
        Operation,
        RecordingPolicy,
        SequenceLimits,
    )
    from taketurn.sequence.package import PackageBuilder
    from taketurn.sequence.results import SequenceResult, StepResult

    storage = StorageManager(tmp_path)
    secret_api_key = "sk-live-super-secret-api-key-998877"
    secret_password = "my-super-secret-password-12345"
    secret_bearer = "bearer-token-val-77889"
    secret_nested = "nested-secret-value-44556"
    op = Operation(
        operation_id="op_0001",
        position=1,
        family="window",
        verb="click",
        args={
            "text": "hello",
            "api_key": secret_api_key,
            "password": secret_password,
            "auth_token": secret_bearer,
            "nested": {"client_secret": secret_nested},
        },
    )
    interaction = Interaction(
        interaction_id="int_abcdef123456",
        session_id=SessionId("ses_test"),
        operations=(op,),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )
    result = SequenceResult(
        interaction_id="int_abcdef123456",
        run_id="run_sec_redact_001",
        session_id=SessionId("ses_test"),
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001",
                index=0,
                family="window",
                verb="click",
                status="ok",
                started_ms=10,
                ended_ms=40,
            ),
        ),
        failing_operation_id=None,
        failing_index=None,
        cleanup_issues=(),
    )
    pkg = PackageBuilder.build(interaction, result, datetime(2026, 1, 1, tzinfo=UTC))
    # Act
    rel_dir = RunPackageWriter(storage).write(pkg, EvidencePolicy(retention="always"))
    assert rel_dir == "runs/run_sec_redact_001"
    run_dir = tmp_path / rel_dir
    # Assert: zero plain secrets anywhere on disk
    secrets = [
        secret_api_key.encode(),
        secret_password.encode(),
        secret_bearer.encode(),
        secret_nested.encode(),
    ]
    hits = 0
    for path in run_dir.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for secret in secrets:
                hits += data.count(secret)
    assert hits == 0
    # Assert: loaded operations carry [REDACTED] while non-sensitive args survive
    operations_doc = json.loads((run_dir / "operations.json").read_text(encoding="utf-8"))
    persisted_args = operations_doc["items"][0]["args"]
    assert operations_doc["items"][0]["operation_id"] == "op_0001"
    assert persisted_args["api_key"] == "[REDACTED]"
    assert persisted_args["password"] == "[REDACTED]"
    assert persisted_args["auth_token"] == "[REDACTED]"
    assert persisted_args["nested"]["client_secret"] == "[REDACTED]"
    assert persisted_args["text"] == "hello"


def test_it_10_4_4_storage_containment_outside_path_refusal(tmp_path: Path) -> None:
    """IT-10.4.4: traversal and absolute-outside paths raise StorageContainmentError; no escape."""
    # Arrange
    root_dir = tmp_path / "root"
    root_dir.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    storage = StorageManager(root_dir)
    traversal_paths = [
        "../escape.json",
        "../../outside.txt",
        "subdir/../../escaped_sub.json",
        "..\\win_escape.json",
    ]
    absolute_outside = outside_dir / "target.json"
    # Act & Assert 1: resolution containment
    for bad_path in traversal_paths:
        with pytest.raises(StorageContainmentError) as exc_info:
            storage.resolve(bad_path)
        assert exc_info.value.code == "TT-071"
    with pytest.raises(StorageContainmentError) as exc_info_abs:
        storage.resolve(absolute_outside)
    assert exc_info_abs.value.code == "TT-071"
    # Act & Assert 2: write containment plus filesystem invariant (no escape file created)
    for bad_path in traversal_paths:
        with pytest.raises(StorageContainmentError):
            storage.write_json(bad_path, {"hacked": True})
    with pytest.raises(StorageContainmentError):
        storage.write_json(absolute_outside, {"hacked": True})
    assert not (tmp_path / "escape.json").exists()
    assert not (tmp_path / "outside.txt").exists()
    assert not (root_dir.parent / "escaped_sub.json").exists()
    assert not (outside_dir / "target.json").exists()
    assert list(outside_dir.iterdir()) == []
