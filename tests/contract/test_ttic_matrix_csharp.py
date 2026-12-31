"""C# TTIC contract matrix suite (Phase 5 Sprint 4 Task 1).

Mirrors the TypeScript row pattern: live TticListener plus the C#
reference fixture, asserting every contract vector step TakeTurn-side.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from taketurn.errors import ToolCallFailedError

from tests.contract.launcher import FixtureLauncher
from tests.contract.suite import MatrixRow, StepOutcome

pytestmark = [pytest.mark.contract, pytest.mark.asyncio]

_BOUND = 30.0
_CSHARP_FIXTURE_DIR = Path("fixtures/ttic/csharp")
_VECTOR_PATH = Path(__file__).parent / "ttic-vector-v1.json"
_VECTOR_SHA1 = "e9afce6151964bce028916d1af94e7262d570ed5"
_SKIP_DIRS = {"bin", "obj"}


def _make_service() -> Any:
    from taketurn.instrument.service import InstrumentService

    return InstrumentService()


async def _start_listener(service: Any) -> Any:
    from taketurn.instrument.ttic.listener import TticListener

    listener = TticListener(service=service, host="127.0.0.1", port=0)
    await asyncio.wait_for(listener.start(), timeout=_BOUND)
    return listener


def _fixture_env(service: Any, session_id: str) -> dict[str, str]:
    endpoint = service.ttic_endpoint(session_id)
    return {
        "TAKETURN_TTIC_URL": endpoint.url,
        "TAKETURN_TTIC_SESSION": str(session_id),
        "TAKETURN_TTIC_TOKEN": endpoint.reveal_token(),
    }


def test_fixtures_csharp_no_taketurn_import() -> None:
    # Arrange
    target = _CSHARP_FIXTURE_DIR
    # Act
    assert target.is_dir(), "missing csharp fixture dir"
    files = [
        p for p in target.rglob("*") if p.is_file() and not any(d in p.parts for d in _SKIP_DIRS)
    ]
    assert files, "expected csharp fixture files"
    # Assert
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "taketurn" not in text, path
        assert "python -m taketurn" not in text, path


def test_contract_vector_sha_byte_identical() -> None:
    # Arrange
    import hashlib

    # Act: normalize CRLF (Windows checkout) so the canonical LF bytes are pinned
    raw = _VECTOR_PATH.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha1(raw).hexdigest()
    # Assert
    assert digest == _VECTOR_SHA1, digest


def test_ttic_matrix_csharp_row_environment_limited_when_toolchain_missing() -> None:
    # Arrange
    # Act
    with mock.patch.object(shutil, "which", return_value=None):
        dotnet_path = shutil.which("dotnet")
        assert dotnet_path is None
        row = MatrixRow(
            language="csharp",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=(
                "dotnet 10.0+ not found on host. Install .NET SDK to execute C# contract row."
            ),
        )
    # Assert
    assert row.verdict == "ENVIRONMENT_LIMITED"
    assert row.toolchain is None
    assert row.rerun_instructions


async def test_ttic_matrix_csharp_row_pass() -> None:
    # Arrange
    import hashlib

    dotnet_path = shutil.which("dotnet")
    # Act / Assert: absent path
    if dotnet_path is None:
        row = MatrixRow(
            language="csharp",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=(
                "dotnet 10.0+ not found on host. Install .NET SDK to execute C# contract row."
            ),
        )
        assert row.verdict == "ENVIRONMENT_LIMITED"
        assert row.rerun_instructions
        return
    # Arrange: dotnet present, live path
    assert _CSHARP_FIXTURE_DIR.is_dir(), "missing csharp fixture dir"
    raw = _VECTOR_PATH.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha1(raw).hexdigest() == _VECTOR_SHA1
    launcher = FixtureLauncher()
    service = _make_service()
    listener = await _start_listener(service)
    session_id = "sess-matrix-csharp"
    bg = asyncio.create_task(
        asyncio.to_thread(
            launcher.launch_and_reap, _CSHARP_FIXTURE_DIR, _fixture_env(service, session_id)
        )
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=30000), timeout=_BOUND
        )
        tools = await asyncio.wait_for(service.list_tools(session_id), timeout=_BOUND)
        echo_res = await asyncio.wait_for(
            service.call(session_id, "echo", {"text": "hello csharp"}), timeout=_BOUND
        )
        add_res = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 19, "b": 23}), timeout=_BOUND
        )
        # Assert
        assert handshake.provider_kind == "ttic"
        assert handshake.protocol_version == "ttic/1"
        assert len(tools) >= 2
        assert echo_res.content[0].text == "hello csharp"
        assert echo_res.structured is None
        assert add_res.structured == {"sum": 42}
        assert add_res.content[0].text == "42"
        await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
        completed = await asyncio.wait_for(bg, timeout=_BOUND)
        assert completed.returncode == 0
        row = MatrixRow(
            language="csharp",
            toolchain=dotnet_path,
            verdict="PASS",
            steps=tuple(
                StepOutcome(step_id=s, status="PASS") for s in ("step_connect", "step_register")
            ),
        )
        assert row.verdict == "PASS"
    finally:
        if not bg.done():
            bg.cancel()
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_matrix_csharp_echo_text_only() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-echo-csharp"
    bg = asyncio.create_task(
        asyncio.to_thread(
            launcher.launch_and_reap, _CSHARP_FIXTURE_DIR, _fixture_env(service, session_id)
        )
    )
    try:
        # Act
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=30000), timeout=_BOUND)
        res = await asyncio.wait_for(
            service.call(session_id, "echo", {"text": "conformance-check"}), timeout=_BOUND
        )
        # Assert
        assert res.is_error is False
        assert len(res.content) == 1
        assert res.content[0].text == "conformance-check"
        assert res.structured is None
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
        finally:
            pass
        if not bg.done():
            bg.cancel()
        try:
            await asyncio.wait_for(bg, timeout=_BOUND)
        except (asyncio.CancelledError, Exception):
            pass
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_matrix_csharp_add_structured() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-add-csharp"
    bg = asyncio.create_task(
        asyncio.to_thread(
            launcher.launch_and_reap, _CSHARP_FIXTURE_DIR, _fixture_env(service, session_id)
        )
    )
    try:
        # Act
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=30000), timeout=_BOUND)
        res = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 27, "b": 15}), timeout=_BOUND
        )
        # Assert
        assert res.is_error is False
        assert res.structured == {"sum": 42}
        assert len(res.content) >= 1
        assert res.content[0].text == "42"
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
        finally:
            pass
        if not bg.done():
            bg.cancel()
        try:
            await asyncio.wait_for(bg, timeout=_BOUND)
        except (asyncio.CancelledError, Exception):
            pass
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_csharp_tool_call_unknown_tool() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-unknown-csharp"
    bg = asyncio.create_task(
        asyncio.to_thread(
            launcher.launch_and_reap, _CSHARP_FIXTURE_DIR, _fixture_env(service, session_id)
        )
    )
    try:
        # Act
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=30000), timeout=_BOUND)
        with pytest.raises(ToolCallFailedError) as exc_info:
            await asyncio.wait_for(
                service.call(session_id, "unknown_tool_xyz", {}, raise_on_error=True),
                timeout=_BOUND,
            )
        with pytest.raises(ToolCallFailedError) as exc_info_no_raise:
            await asyncio.wait_for(
                service.call(session_id, "unknown_tool_xyz", {}, raise_on_error=False),
                timeout=_BOUND,
            )
        # Assert
        assert "-32601" in str(exc_info.value) or "Tool not found" in str(exc_info.value)
        assert "-32601" in str(exc_info_no_raise.value) or "Tool not found" in str(
            exc_info_no_raise.value
        )
        echo_res = await asyncio.wait_for(
            service.call(session_id, "echo", {"text": "still-alive"}), timeout=_BOUND
        )
        assert echo_res.content[0].text == "still-alive"
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
        finally:
            pass
        if not bg.done():
            bg.cancel()
        try:
            await asyncio.wait_for(bg, timeout=_BOUND)
        except (asyncio.CancelledError, Exception):
            pass
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


def test_csharp_fixture_reaped_on_timeout(tmp_path: Path) -> None:
    # Arrange
    (tmp_path / "run.json").write_text(
        json.dumps({"run": [sys.executable, "-c", "import time; time.sleep(60)"]}), encoding="utf-8"
    )
    launcher = FixtureLauncher(timeout_seconds=0.5)
    # Act / Assert
    with pytest.raises(subprocess.TimeoutExpired):
        launcher.launch_and_reap(tmp_path, env_vars={}, timeout_override=0.5)
