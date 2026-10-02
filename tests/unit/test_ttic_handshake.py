"""Red-phase unit tests for TTIC registration, token, and version handling (TEST 1..14)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.errors import (
    ProtocolVersionUnsupportedError,
    ProtocolViolationError,
    SessionClosedError,
    SessionNotFoundError,
    TticAuthRejectedError,
)
from taketurn.instrument.ttic.handshake import HandshakeSuccess, TticHandshake
from taketurn.session import SessionRegistry
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.manual_clock import ManualClock


def _registry(tmp_path: Path) -> SessionRegistry:
    storage = StorageManager(tmp_path)
    return SessionRegistry(storage_manager=storage, clock=ManualClock())


def _register_frame(session_id: str, token: str, protocol_version: object = 1) -> str:
    params: dict[str, object] = {
        "sessionId": session_id,
        "token": token,
        "protocolVersion": protocol_version,
    }
    return json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": params},
        separators=(",", ":"),
    )


def _wire_of(exc: BaseException) -> str:
    wire = getattr(exc, "error_wire", None)
    assert isinstance(wire, str), "expected exception to carry error_wire str"
    return wire


def _session_with_token(registry: SessionRegistry, key: str) -> tuple[str, str]:
    session_id = str(registry.create(FakeTarget(target_key=key)))
    token = str(registry.get(session_id).token.unwrap())  # type: ignore[union-attr]
    return session_id, token


def _invalid_token_wire() -> str:
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {
                "code": -32000,
                "message": "registration rejected: invalid token",
                "data": {"reason": "invalid token"},
            },
        },
        separators=(",", ":"),
    )


def test_01_register_success_records_metadata(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id, token = _session_with_token(registry, "t1")
    handshake = TticHandshake(registry)
    frame = _register_frame(session_id, token)
    # Act
    result, wire = handshake.handle_register(frame)
    # Assert
    assert isinstance(result, HandshakeSuccess)
    assert result.session_id == session_id
    record = registry.get(session_id)  # type: ignore[arg-type]
    assert record.metadata["instrumentation"]["ttic_version"] == 1
    assert record.metadata["instrumentation"]["ttic_application"]["name"] == "unnamed"
    assert record.metadata["instrumentation"]["ttic_application"]["version"] == "0.0.0"


def test_02_token_rejections_are_byte_identical(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id, _ = _session_with_token(registry, "t1")
    handshake = TticHandshake(registry)
    expected = _invalid_token_wire()
    frames = [
        _register_frame(session_id, "foreign-token"),
        _register_frame(session_id, "wrong-token"),
        _register_frame("ses_unknown", "any-token"),
    ]
    # Act
    wires: list[str] = []
    for frame in frames:
        with pytest.raises(TticAuthRejectedError):
            handshake.handle_register(frame)
        try:
            handshake.handle_register(frame)
        except TticAuthRejectedError as exc:
            wires.append(_wire_of(exc))
    # Assert
    assert len(wires) == 3
    for wire in wires:
        assert wire == expected


def test_03_unsupported_version_rejected_with_supported_hint(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id, token = _session_with_token(registry, "t1")
    handshake = TticHandshake(registry)
    frame = _register_frame(session_id, token, protocol_version=2)
    expected = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {
                "code": -32600,
                "message": "unsupported major version 2; supported version: 1",
                "data": {"supported": 1},
            },
        },
        separators=(",", ":"),
    )
    # Act
    with pytest.raises(ProtocolVersionUnsupportedError) as exc_info:
        handshake.handle_register(frame)
    # Assert
    assert exc_info.value.code == "TT-132"
    assert exc_info.value.provider == "ttic"
    assert exc_info.value.offered == "2"
    assert exc_info.value.required == "1"
    assert _wire_of(exc_info.value) == expected


def test_04_session_conflict_rejected(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id, token = _session_with_token(registry, "t1")
    handshake = TticHandshake(registry, active_bindings={session_id})
    frame = _register_frame(session_id, token)
    expected = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {
                "code": -32001,
                "message": "session conflict: credentials already bound",
                "data": {"sessionId": session_id},
            },
        },
        separators=(",", ":"),
    )
    # Act
    with pytest.raises(TticAuthRejectedError) as exc_info:
        handshake.handle_register(frame)
    # Assert
    assert exc_info.value.code == "TT-134"
    assert _wire_of(exc_info.value) == expected


def test_05_invalid_first_frames_rejected(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    handshake = TticHandshake(registry)
    wrong_method = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, separators=(",", ":")
    )
    missing_method = json.dumps({"jsonrpc": "2.0", "id": 1, "params": {}}, separators=(",", ":"))
    not_json = "{not json"
    # Act
    with pytest.raises(ProtocolViolationError) as e1:
        handshake.handle_register(wrong_method)
    wire1 = _wire_of(e1.value)
    with pytest.raises(ProtocolViolationError) as e2:
        handshake.handle_register(missing_method)
    wire2 = _wire_of(e2.value)
    with pytest.raises(ProtocolViolationError) as e3:
        handshake.handle_register(not_json)
    wire3 = _wire_of(e3.value)
    # Assert
    assert json.loads(wire1)["error"]["code"] == -32600
    assert json.loads(wire2)["error"]["code"] == -32600
    assert json.loads(wire3)["error"]["code"] == -32700
    assert e1.value.code == "TT-135"


def test_06_record_instrumentation_persists_and_missing_session_errors(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id = str(registry.create(FakeTarget(target_key="t1")))
    metadata = {"protocol": "ttic/1", "application": "app", "applicationVersion": "1.0.0"}
    # Act
    registry.record_instrumentation(session_id, metadata)  # type: ignore[attr-defined]
    # Assert
    record = registry.get(session_id)  # type: ignore[arg-type]
    assert record.metadata["instrumentation"] == metadata
    # Act: unknown session raises TT-080
    with pytest.raises(SessionNotFoundError) as exc_info:
        registry.record_instrumentation("ses_unknown", metadata)  # type: ignore[attr-defined]
    # Assert
    assert exc_info.value.code == "TT-080"


def test_07_record_instrumentation_closed_session_raises_and_token_key_rejected(
    tmp_path: Path,
) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id = str(registry.create(FakeTarget(target_key="t1")))
    registry.close(session_id)  # type: ignore[arg-type]
    # Act
    with pytest.raises(SessionClosedError) as exc_info:
        registry.record_instrumentation(session_id, {"protocol": "ttic/1"})  # type: ignore[attr-defined]
    # Assert
    assert exc_info.value.code == "TT-081"
    # Arrange: token-key variants raise ValueError and leave metadata unmodified
    session_id2 = str(registry.create(FakeTarget(target_key="t2")))
    before = dict(registry.get(session_id2).metadata)  # type: ignore[arg-type]
    # Act + Assert
    for bad in [None, "", 123]:
        with pytest.raises(ValueError):
            registry.record_instrumentation(session_id2, {"token": bad})  # type: ignore[attr-defined]
    assert registry.get(session_id2).metadata == before  # type: ignore[arg-type]


def test_08_unknown_fields_discarded_by_allowlist(tmp_path: Path) -> None:
    # Arrange: AC-3 allowlist — extra params must NOT reach persisted telemetry.
    registry = _registry(tmp_path)
    session_id, token = _session_with_token(registry, "t1")
    handshake = TticHandshake(registry)
    params = {
        "sessionId": session_id,
        "token": token,
        "protocolVersion": 1,
        "extraField": "drop-me",
    }
    frame = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": params},
        separators=(",", ":"),
    )
    # Act
    result, _ = handshake.handle_register(frame)
    # Assert: only allowlisted keys persisted; the extra field is discarded.
    assert isinstance(result, HandshakeSuccess)
    record = registry.get(session_id)  # type: ignore[arg-type]
    assert set(record.metadata["instrumentation"].keys()) == {"ttic_version", "ttic_application"}
    assert "extraField" not in record.metadata["instrumentation"]


def test_09_empty_token_rejected(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id = str(registry.create(FakeTarget(target_key="t1")))
    handshake = TticHandshake(registry)
    frame = _register_frame(session_id, "")
    expected = _invalid_token_wire()
    # Act
    with pytest.raises(TticAuthRejectedError) as exc_info:
        handshake.handle_register(frame)
    # Assert
    assert _wire_of(exc_info.value) == expected


def test_10_protocol_version_type_errors_rejected(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id, token = _session_with_token(registry, "t1")
    handshake = TticHandshake(registry)
    # Act + Assert
    for bad_version in ["1", 1.0, True]:
        frame = _register_frame(session_id, token, protocol_version=bad_version)
        with pytest.raises(ProtocolVersionUnsupportedError) as exc_info:
            handshake.handle_register(frame)
        assert json.loads(_wire_of(exc_info.value))["error"]["code"] == -32600
        assert json.loads(_wire_of(exc_info.value))["error"]["data"] == {"supported": 1}


def test_11_missing_session_id_rejected(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    handshake = TticHandshake(registry)
    expected = _invalid_token_wire()
    params: dict[str, object] = {"token": "any-token", "protocolVersion": 1}
    missing = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": params},
        separators=(",", ":"),
    )
    empty_params: dict[str, object] = {"sessionId": "", "token": "any-token", "protocolVersion": 1}
    empty = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": empty_params},
        separators=(",", ":"),
    )
    # Act
    with pytest.raises(TticAuthRejectedError) as e1:
        handshake.handle_register(missing)
    with pytest.raises(TticAuthRejectedError) as e2:
        handshake.handle_register(empty)
    # Assert
    assert _wire_of(e1.value) == expected
    assert _wire_of(e2.value) == expected


def test_12_application_defaults_applied(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id, token = _session_with_token(registry, "t1")
    handshake = TticHandshake(registry)
    frame = _register_frame(session_id, token)
    # Act
    result, _ = handshake.handle_register(frame)
    # Assert
    assert isinstance(result, HandshakeSuccess)
    record = registry.get(session_id)  # type: ignore[arg-type]
    assert record.metadata["instrumentation"]["ttic_version"] == 1
    assert record.metadata["instrumentation"]["ttic_application"]["name"] == "unnamed"
    assert record.metadata["instrumentation"]["ttic_application"]["version"] == "0.0.0"


def test_13_closed_session_token_rejected_with_identical_bytes(tmp_path: Path) -> None:
    # Arrange
    registry = _registry(tmp_path)
    session_id, token = _session_with_token(registry, "t1")
    registry.close(session_id)  # type: ignore[arg-type]
    handshake = TticHandshake(registry)
    frame = _register_frame(session_id, token)
    expected = _invalid_token_wire()
    # Act
    with pytest.raises(TticAuthRejectedError) as exc_info:
        handshake.handle_register(frame)
    # Assert
    assert _wire_of(exc_info.value) == expected


def test_14_handshake_module_has_no_websockets_import() -> None:
    # Arrange
    path = Path("src/taketurn/instrument/ttic/handshake.py")
    # Act
    if not path.exists():
        pytest.fail("handshake.py does not exist yet (red phase)")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    # Assert
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "websockets"
                assert not alias.name.startswith("websockets.")
        elif isinstance(node, ast.ImportFrom):
            assert node.module != "websockets"
            assert not (node.module or "").startswith("websockets.")


def test_register_overlength_frame_boundary_and_error_wire(tmp_path: Path) -> None:
    # Arrange
    import json as _json

    from taketurn.errors import PayloadTooLargeError
    from taketurn.instrument.ttic import wire as _wire

    registry = _registry(tmp_path)
    handshake = TticHandshake(registry)
    limit = _wire.DEFAULT_MAX_MESSAGE_BYTES

    def _padded_frame(total_bytes: int) -> str:
        base_params: dict[str, object] = {
            "sessionId": "ses_boundary",
            "token": "tok",
            "protocolVersion": 1,
        }
        base = _json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": base_params},
            separators=(",", ":"),
        )
        pad_len = total_bytes - len(base.encode("utf-8"))
        assert pad_len >= 0
        params = dict(base_params)
        params["pad"] = "p" * pad_len
        frame = _json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": params},
            separators=(",", ":"),
        )
        # Adjust for JSON escaping overhead so the byte length is exact.
        actual = len(frame.encode("utf-8"))
        if actual != total_bytes:
            params["pad"] = "p" * (pad_len + (total_bytes - actual))
            frame = _json.dumps(
                {"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": params},
                separators=(",", ":"),
            )
        assert len(frame.encode("utf-8")) == total_bytes
        return frame

    at_limit = _padded_frame(limit)
    over_limit = _padded_frame(limit + 1)
    # Act: frame of exactly max bytes must not raise PayloadTooLargeError.
    try:
        handshake.handle_register(at_limit)
    except PayloadTooLargeError:
        pytest.fail("frame of exactly max_message_bytes must not raise PayloadTooLargeError")
    except Exception:
        pass
    # Act & Assert: frame of max+1 raises PayloadTooLargeError with error_wire.
    with pytest.raises(PayloadTooLargeError) as exc_info:
        handshake.handle_register(over_limit)
    # Assert
    wire_text = getattr(exc_info.value, "error_wire", None)
    assert isinstance(wire_text, str)
    decoded = _json.loads(wire_text)
    assert decoded["error"]["code"] in (-32600, -32700)


# --- Gauntlet d21023f6 AC-3: handshake instrumentation allowlist (red phase) ---


def test_15_handshake_persists_only_allowlisted_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: session with a valid token; register frame carries extra params
    # and extra application descriptor fields.
    registry = _registry(tmp_path)
    session_id, token = _session_with_token(registry, "t1")
    handshake = TticHandshake(registry)
    captured: dict[str, object] = {}
    real_record = registry.record_instrumentation

    def _spy(session_id_arg: object, instrumentation: object) -> object:
        captured["instrumentation"] = dict(instrumentation)  # type: ignore[arg-type]
        return real_record(session_id_arg, instrumentation)  # type: ignore[arg-type]

    monkeypatch.setattr(registry, "record_instrumentation", _spy)
    params: dict[str, object] = {
        "sessionId": session_id,
        "token": token,
        "protocolVersion": 1,
        "customParam": "drop-me",
        "debugInfo": {"level": 9},
        "application": {"name": "app", "version": "1.2.3", "extraField": "drop-me", "debug": True},
    }
    frame = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": params},
        separators=(",", ":"),
    )
    # Act
    result, _ = handshake.handle_register(frame)
    # Assert: only the allowlisted keys are persisted.
    assert isinstance(result, HandshakeSuccess)
    recorded = captured["instrumentation"]
    assert isinstance(recorded, dict)
    assert set(recorded.keys()) == {
        "ttic_version",
        "ttic_application",
    }, f"extras leaked into instrumentation: {sorted(recorded.keys())}"
    assert recorded["ttic_application"] == {"name": "app", "version": "1.2.3"}
