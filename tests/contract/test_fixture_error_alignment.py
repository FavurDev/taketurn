"""Fixture error-alignment red tests (Phase 9 Sprint 1 Task 3).

Drives the LIVE fixtures through the real TTIC listener + InstrumentService
and asserts invalid add args yield normalized JSON-RPC -32602 with the
 binding staying alive. Currently RED: fixtures crash/misbehave on invalid args.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 3: Created fixture error-alignment red tests.
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from taketurn.instrument.service import InstrumentService
from taketurn.instrument.ttic.listener import TticListener
from tests.contract.lifecycle_harness import _extract_code, _reap_process

pytestmark = [pytest.mark.contract, pytest.mark.asyncio]

_BOUND = 10.0
_EXPECTED_CODE = -32602


def _fixture_env(service: InstrumentService, session_id: str) -> dict[str, str]:
    endpoint = service.ttic_endpoint(session_id)
    return {
        "TAKETURN_TTIC_URL": endpoint.url,
        "TAKETURN_TTIC_SESSION": str(session_id),
        "TAKETURN_TTIC_TOKEN": endpoint.reveal_token(),
    }


def _resolve_run_cmd(fixture_dir: Path) -> list[str]:
    # Arrange: read run.json so the test survives the app.mjs -> app.js rename.
    spec: dict[str, Any] = json.loads((fixture_dir / "run.json").read_text(encoding="utf-8"))
    run_cmd = spec["run"]
    assert isinstance(run_cmd, list) and run_cmd, "run.json must define a 'run' list"
    resolved = [str(p).replace("${PYTHON}", sys.executable) for p in run_cmd]
    return resolved


def _reap(proc: subprocess.Popen[str] | None) -> None:
    if proc is None:
        return
    _reap_process(proc, timeout=3.0)


async def _launch_fixture(
    fixture_dir: Path, session_id: str, service: InstrumentService
) -> tuple[subprocess.Popen[str], TticListener]:
    # Arrange
    listener = TticListener(service=service, host="127.0.0.1", port=0)
    await asyncio.wait_for(listener.start(), timeout=_BOUND)
    cmd = _resolve_run_cmd(fixture_dir)
    env = dict(os.environ)
    env.update(_fixture_env(service, session_id))
    # Act: spawn fixture subprocess
    proc = subprocess.Popen(
        cmd, cwd=fixture_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND)
    except Exception:
        _reap(proc)
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)
        raise
    return proc, listener


async def _teardown(
    proc: subprocess.Popen[str] | None,
    listener: TticListener,
    session_id: str,
    service: InstrumentService,
) -> None:
    # Arrange N/A: cleanup path.
    # Act
    try:
        await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
    except Exception:
        pass
    finally:
        _reap(proc)
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def _call_expect_32602(
    service: InstrumentService, session_id: str, args: dict[str, Any]
) -> None:
    # Arrange N/A
    # Act
    try:
        result = await asyncio.wait_for(service.call(session_id, "add", args), timeout=_BOUND)
    except Exception as exc:
        code = _extract_code(str(exc) + " " + str(getattr(exc, "content", "")))
        # Assert
        assert code == _EXPECTED_CODE, f"expected -32602, got {code}: {exc!r}"
        return
    # Assert: success path is a red failure — invalid args must not succeed
    assert False, f"expected -32602 error but call succeeded with {result!r}"


async def test_python_fixture_returns_32602_on_invalid_args() -> None:
    # Arrange
    service = InstrumentService()
    session_id = "sess-align-py-invalid"
    proc, listener = await _launch_fixture(Path("fixtures/ttic/python"), session_id, service)
    try:
        # Act
        await _call_expect_32602(service, session_id, {"a": "x", "b": 10})
        # Assert: binding stays alive with a follow-up valid call
        valid = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 2, "b": 3}), timeout=_BOUND
        )
        assert valid.structured == {"sum": 5}
        assert proc.poll() is None
    finally:
        await _teardown(proc, listener, session_id, service)


async def test_python_fixture_rejects_boolean_args_as_invalid() -> None:
    # Arrange
    service = InstrumentService()
    session_id = "sess-align-py-bool"
    proc, listener = await _launch_fixture(Path("fixtures/ttic/python"), session_id, service)
    try:
        # Act
        await _call_expect_32602(service, session_id, {"a": True, "b": 10})
        # Assert: binding stays alive
        valid = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 2, "b": 3}), timeout=_BOUND
        )
        assert valid.structured == {"sum": 5}
        assert proc.poll() is None
    finally:
        await _teardown(proc, listener, session_id, service)


async def test_typescript_fixture_returns_32602_on_invalid_args() -> None:
    # Arrange
    if shutil.which("node") is None:
        pytest.skip("ENVIRONMENT_LIMITED: node toolchain not found")
    service = InstrumentService()
    session_id = "sess-align-ts-invalid"
    proc, listener = await _launch_fixture(Path("fixtures/ttic/typescript"), session_id, service)
    try:
        # Act
        await _call_expect_32602(service, session_id, {"a": "not_a_number", "b": 5})
        # Assert: binding stays alive
        valid = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 20, "b": 30}), timeout=_BOUND
        )
        assert valid.structured == {"sum": 50}
        assert proc.poll() is None
    finally:
        await _teardown(proc, listener, session_id, service)


async def test_typescript_fixture_rejects_nan_and_boolean_args() -> None:
    # Arrange
    if shutil.which("node") is None:
        pytest.skip("ENVIRONMENT_LIMITED: node toolchain not found")
    service = InstrumentService()
    session_id = "sess-align-ts-nanbool"
    proc, listener = await _launch_fixture(Path("fixtures/ttic/typescript"), session_id, service)
    try:
        # Act: NaN is not JSON-serializable; use a string + boolean pair of invalid calls
        await _call_expect_32602(service, session_id, {"a": "nan", "b": 1})
        await _call_expect_32602(service, session_id, {"a": True, "b": 1})
        # Assert: binding stays alive
        valid = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 20, "b": 30}), timeout=_BOUND
        )
        assert valid.structured == {"sum": 50}
        assert proc.poll() is None
    finally:
        await _teardown(proc, listener, session_id, service)
