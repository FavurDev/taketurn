"""Red-phase TDD suite for TT-130..TT-139 instrumentation error band (TEST 1..17).

Correction applied: InstrumentationError inherits code TT-001 from TakeTurnError.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import taketurn.errors as errors_module
from taketurn.errors import (
    CapabilityNotAdvertisedError,
    EndpointPolicyError,
    InstrumentTimeoutError,
    InstrumentUnavailableError,
    InstrumentationError,
    PayloadTooLargeError,
    ProtocolVersionUnsupportedError,
    ProtocolViolationError,
    SchemaInvalidError,
    TakeTurnError,
    TticAuthRejectedError,
    ToolCallFailedError,
)


def test_instrumentation_error_base() -> None:
    # Arrange
    msg = "Test base failure"
    # Act
    err = InstrumentationError(msg)
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert isinstance(err, Exception) is True
    assert err.code == "TT-001"
    assert err.message == "Test base failure"
    assert "[TT-001] Test base failure" in str(err)


def test_tt130_instrument_unavailable_error_fields() -> None:
    # Arrange
    session_id = "ses_abc123"
    kind = "mcp"
    endpoint = "http://127.0.0.1:8000"
    reason = "Connection refused"
    # Act
    err = InstrumentUnavailableError(
        session_id=session_id, kind=kind, endpoint=endpoint, reason=reason
    )
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-130"
    assert err.session_id == "ses_abc123"
    assert err.kind == "mcp"
    assert err.endpoint == "http://127.0.0.1:8000"
    assert err.reason == "Connection refused"
    assert "[TT-130]" in str(err)
    assert "ses_abc123" in str(err)
    assert "mcp" in str(err)
    assert "Connection refused" in str(err)


def test_tt131_endpoint_policy_error_fields() -> None:
    # Arrange
    host = "192.168.1.50"
    opt_in_flag = "allow_remote"
    msg = "Remote connections disallowed"
    # Act
    err = EndpointPolicyError(host=host, opt_in_flag=opt_in_flag, message=msg)
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert err.code == "TT-131"
    assert err.host == "192.168.1.50"
    assert err.opt_in_flag == "allow_remote"
    assert "[TT-131]" in str(err)
    assert "192.168.1.50" in str(err)
    assert "allow_remote" in str(err)


def test_tt132_protocol_version_unsupported_error_fields() -> None:
    # Arrange
    provider = "mcp"
    offered = "2025-06-18"
    required = "2026-07-28 or 2025-11-25"
    # Act
    err = ProtocolVersionUnsupportedError(provider=provider, offered=offered, required=required)
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-132"
    assert err.provider == "mcp"
    assert err.offered == "2025-06-18"
    assert err.required == "2026-07-28 or 2025-11-25"
    assert "[TT-132]" in str(err)
    assert "2025-06-18" in str(err)
    assert "2026-07-28 or 2025-11-25" in str(err)


def test_tt132_protocol_version_list_versions() -> None:
    # Arrange
    provider = "ttic"
    offered = [2, 3]
    required = [1]
    # Act
    err = ProtocolVersionUnsupportedError(provider=provider, offered=offered, required=required)
    # Assert
    assert err.offered == [2, 3]
    assert err.required == [1]
    assert "[2, 3]" in str(err)
    assert "[1]" in str(err)


def test_tt133_schema_invalid_error_fields() -> None:
    # Arrange
    subject_name = "test_tool"
    json_path = "properties.count.type"
    reason = "Must be integer"
    # Act
    err = SchemaInvalidError(subject_name=subject_name, json_path=json_path, reason=reason)
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert err.code == "TT-133"
    assert err.subject_name == "test_tool"
    assert err.json_path == "properties.count.type"
    assert err.reason == "Must be integer"
    assert "[TT-133]" in str(err)
    assert "test_tool" in str(err)
    assert "properties.count.type" in str(err)


def test_tt134_ttic_auth_rejected_error_fields() -> None:
    # Arrange
    session_id = "ses_secure_99"
    attempt_count = 2
    msg = "Invalid token"
    # Act
    err = TticAuthRejectedError(session_id=session_id, attempt_count=attempt_count, message=msg)
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert err.code == "TT-134"
    assert err.session_id == "ses_secure_99"
    assert err.attempt_count == 2
    assert not hasattr(err, "token")
    assert not hasattr(err, "secret")
    assert "[TT-134]" in str(err)
    assert "ses_secure_99" in str(err)
    assert "attempt 2" in str(err)


def test_tt135_protocol_violation_error_fields() -> None:
    # Arrange
    op = "tools/call"
    detail = "Missing id field in JSON-RPC envelope"
    call_info = "call_id=42"
    # Act
    err = ProtocolViolationError(
        operation=op, detail=detail, attributable=True, call_info=call_info
    )
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert err.code == "TT-135"
    assert err.operation == "tools/call"
    assert err.detail == "Missing id field in JSON-RPC envelope"
    assert err.attributable is True
    assert err.call_info == "call_id=42"
    assert "[TT-135]" in str(err)
    assert "tools/call" in str(err)
    assert "call_id=42" in str(err)


def test_tt136_payload_too_large_error_fields() -> None:
    # Arrange
    size = 1500000
    limit = 1048576
    context = "TTIC frame"
    # Act
    err = PayloadTooLargeError(size=size, limit=limit, context=context)
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert err.code == "TT-136"
    assert err.size == 1500000
    assert err.limit == 1048576
    assert err.context == "TTIC frame"
    assert "[TT-136]" in str(err)
    assert "1500000" in str(err)
    assert "1048576" in str(err)
    assert "TTIC frame" in str(err)


def test_tt137_instrument_timeout_error_fields() -> None:
    # Arrange
    op = "tools/call:calculate"
    elapsed_ms = 5023.4
    timeout_ms = 5000
    # Act
    err = InstrumentTimeoutError(operation=op, elapsed_ms=elapsed_ms, timeout_ms=timeout_ms)
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert err.code == "TT-137"
    assert err.operation == "tools/call:calculate"
    assert err.elapsed_ms == 5023.4
    assert err.timeout_ms == 5000
    assert "[TT-137]" in str(err)
    assert "tools/call:calculate" in str(err)
    assert "5023.4 ms" in str(err)
    assert "5000 ms" in str(err)


def test_tt138_tool_call_failed_error_bounds_content() -> None:
    # Arrange
    tool_name = "format_disk"
    long_content = "X" * 3000
    # Act
    err = ToolCallFailedError(tool_name=tool_name, content=long_content, is_error=True)
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert err.code == "TT-138"
    assert err.tool_name == "format_disk"
    assert err.is_error is True
    assert len(err.content) <= 2048
    assert err.content.endswith("...")
    assert "[TT-138]" in str(err)
    assert "format_disk" in str(err)


def test_tt138_tool_call_failed_error_short_content() -> None:
    # Arrange
    tool_name = "read_file"
    short_content = "File not found"
    # Act
    err = ToolCallFailedError(tool_name=tool_name, content=short_content, is_error=True)
    # Assert
    assert err.content == "File not found"
    assert "[TT-138] Tool 'read_file' execution failed: File not found" in str(err)


def test_tt139_capability_not_advertised_error_fields() -> None:
    # Arrange
    capability = "resources"
    provider = "mcp"
    op = "resources/list"
    # Act
    err = CapabilityNotAdvertisedError(capability=capability, provider=provider, operation=op)
    # Assert
    assert isinstance(err, InstrumentationError) is True
    assert err.code == "TT-139"
    assert err.capability == "resources"
    assert err.provider == "mcp"
    assert err.operation == "resources/list"
    assert "[TT-139]" in str(err)
    assert "resources" in str(err)
    assert "mcp" in str(err)
    assert "resources/list" in str(err)


def test_all_tt13x_catchable_as_instrumentation_error() -> None:
    # Arrange
    errs: list[InstrumentationError] = [
        InstrumentUnavailableError(session_id="s", kind="mcp"),
        EndpointPolicyError(host="h"),
        ProtocolVersionUnsupportedError(provider="mcp", offered="a", required="b"),
        SchemaInvalidError(subject_name="s", json_path="p"),
        TticAuthRejectedError(session_id="s"),
        ProtocolViolationError(operation="op", detail="d"),
        PayloadTooLargeError(size=2, limit=1),
        InstrumentTimeoutError(operation="op", elapsed_ms=1.0, timeout_ms=1),
        ToolCallFailedError(tool_name="t", content="c"),
        CapabilityNotAdvertisedError(capability="c", provider="p"),
    ]
    # Act / Assert
    for err in errs:
        caught = False
        try:
            raise err
        except InstrumentationError:
            caught = True
        assert caught is True


def test_all_tt13x_catchable_as_taketurn_error() -> None:
    # Arrange
    errs: list[TakeTurnError] = [
        InstrumentUnavailableError(session_id="s", kind="mcp"),
        EndpointPolicyError(host="h"),
        ProtocolVersionUnsupportedError(provider="mcp", offered="a", required="b"),
        SchemaInvalidError(subject_name="s", json_path="p"),
        TticAuthRejectedError(session_id="s"),
        ProtocolViolationError(operation="op", detail="d"),
        PayloadTooLargeError(size=2, limit=1),
        InstrumentTimeoutError(operation="op", elapsed_ms=1.0, timeout_ms=1),
        ToolCallFailedError(tool_name="t", content="c"),
        CapabilityNotAdvertisedError(capability="c", provider="p"),
    ]
    # Act / Assert
    for err in errs:
        caught = False
        try:
            raise err
        except TakeTurnError:
            caught = True
        assert caught is True


def test_error_code_uniqueness_and_tt120_allocated() -> None:
    # Arrange
    members = inspect.getmembers(errors_module, inspect.isclass)
    # Act
    codes = [
        cls.code
        for _, cls in members
        if issubclass(cls, TakeTurnError)
        and cls is not TakeTurnError
        and cls.__module__ == errors_module.__name__
        and "code" in cls.__dict__
    ]
    # Assert
    for expected in [
        "TT-130",
        "TT-131",
        "TT-132",
        "TT-133",
        "TT-134",
        "TT-135",
        "TT-136",
        "TT-137",
        "TT-138",
        "TT-139",
    ]:
        assert expected in codes
    assert codes.count("TT-120") == 1
    assert len(codes) == len(set(codes))


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_errors_module_is_leaf_no_taketurn_imports() -> None:
    # Arrange
    source = (_REPO_ROOT / "src" / "taketurn" / "errors.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imports = [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
    # Assert
    assert len(imports) > 0
    for node in imports:
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "taketurn"
                assert not alias.name.startswith("taketurn.")
        else:
            assert node.level == 0
            assert node.module is not None
            assert node.module != "taketurn"
            assert not node.module.startswith("taketurn.")
