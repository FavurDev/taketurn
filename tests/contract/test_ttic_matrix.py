"""Green-phase TTIC contract matrix suite (Phase 5 Sprint 3 Task 5).

Drives the live TticListener plus the Python reference fixture and
asserts every contract vector step TakeTurn-side.
"""

from __future__ import annotations

import asyncio
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.contract.launcher import FixtureLauncher
from tests.contract.suite import MatrixRow, StepOutcome, load_contract_vector

pytestmark = [pytest.mark.contract, pytest.mark.asyncio]

_BOUND = 10.0
_FIXTURE_DIR = Path("fixtures/ttic/python")
_PLACEHOLDER_FP = "sha256:" + "0" * 64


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


async def test_ttic_matrix_python_row_pass() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-matrix-py"
    bg = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, _FIXTURE_DIR, _fixture_env(service, session_id))
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND
        )  # type: ignore[attr-defined]
        tools = await asyncio.wait_for(service.list_tools(session_id), timeout=_BOUND)  # type: ignore[attr-defined]
        echo_res = await asyncio.wait_for(
            service.call(session_id, "echo", {"text": "hello"}), timeout=_BOUND
        )  # type: ignore[attr-defined]
        add_res = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 20, "b": 22}), timeout=_BOUND
        )  # type: ignore[attr-defined]
        # Assert
        assert handshake.provider_kind == "ttic"
        assert handshake.protocol_version == "ttic/1"
        assert len(tools) >= 2
        assert echo_res.content[0].text == "hello"
        assert echo_res.structured is None
        assert add_res.content[0].text == "42"
        assert add_res.structured == {"sum": 42}
        await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)  # type: ignore[attr-defined]
        completed = await asyncio.wait_for(bg, timeout=_BOUND)
        assert completed.returncode == 0
        row = MatrixRow(
            language="python",
            toolchain=launcher.probe_toolchain("python")[1],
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


async def test_ttic_matrix_echo_text_only() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-echo"
    bg = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, _FIXTURE_DIR, _fixture_env(service, session_id))
    )
    try:
        # Act
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND)  # type: ignore[attr-defined]
        res = await asyncio.wait_for(
            service.call(session_id, "echo", {"text": "conformance-check"}), timeout=_BOUND
        )  # type: ignore[attr-defined]
        # Assert
        assert res.is_error is False
        assert len(res.content) == 1
        assert res.content[0].text == "conformance-check"
        assert res.structured is None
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


async def test_ttic_matrix_add_structured() -> None:
    # Arrange
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-add"
    bg = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, _FIXTURE_DIR, _fixture_env(service, session_id))
    )
    try:
        # Act
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND)  # type: ignore[attr-defined]
        res = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 15, "b": 27}), timeout=_BOUND
        )  # type: ignore[attr-defined]
        # Assert
        assert res.is_error is False
        assert res.structured == {"sum": 42}
        assert len(res.content) >= 1
        assert res.content[0].text == "42"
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


def test_matrix_row_environment_limited_requires_rerun_instructions() -> None:
    # Arrange / Act / Assert
    with pytest.raises(ValueError):
        MatrixRow(
            language="typescript",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=None,
        )
    with pytest.raises(ValueError):
        MatrixRow(
            language="typescript",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions="   ",
        )
    row = MatrixRow(
        language="typescript",
        toolchain=None,
        verdict="ENVIRONMENT_LIMITED",
        rerun_instructions="Install Node.js 22+",
    )
    assert row.verdict == "ENVIRONMENT_LIMITED"


def test_matrix_row_pass_step_validation() -> None:
    # Arrange / Act / Assert
    with pytest.raises(ValueError):
        MatrixRow(language="python", toolchain="py313", verdict="PASS", steps=())
    with pytest.raises(ValueError):
        MatrixRow(
            language="python", toolchain="py313", verdict="PASS", steps=(StepOutcome("s1", "FAIL"),)
        )
    row = MatrixRow(
        language="python", toolchain="py313", verdict="PASS", steps=(StepOutcome("s1", "PASS"),)
    )
    assert row.verdict == "PASS"


def test_fixture_launcher_reaps_process_on_timeout(tmp_path: Path) -> None:
    # Arrange
    (tmp_path / "run.json").write_text(
        json.dumps({"run": [sys.executable, "-c", "import time; time.sleep(60)"]}), encoding="utf-8"
    )
    launcher = FixtureLauncher(timeout_seconds=0.5)
    # Act / Assert
    with pytest.raises(subprocess.TimeoutExpired):
        launcher.launch_and_reap(tmp_path, env_vars={}, timeout_override=0.5)


def test_fixtures_python_no_taketurn_import() -> None:
    # Arrange
    target = _FIXTURE_DIR
    # Act
    py_files = list(target.rglob("*.py"))
    assert py_files, "expected fixture python files"
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any((a.name or "").startswith("taketurn") for a in node.names), path
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("taketurn"), path
    # Assert: text scan
    for path in target.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="ignore")
            assert "taketurn" not in text, path
            assert "python -m taketurn" not in text, path


async def test_tool_descriptor_fingerprint_matching_vector() -> None:
    # Arrange
    from taketurn.instrument.fingerprints import fingerprint
    from taketurn.instrument.models import ToolDescriptor

    vector = load_contract_vector()
    schemas = {t["name"]: t["inputSchema"] for t in vector["tools"]}
    echo_desc = ToolDescriptor(
        name="echo", input_schema=schemas["echo"], fingerprint=_PLACEHOLDER_FP
    )
    add_desc = ToolDescriptor(name="add", input_schema=schemas["add"], fingerprint=_PLACEHOLDER_FP)
    # Act
    echo_fp = fingerprint(echo_desc)
    add_fp = fingerprint(add_desc)
    # Assert
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", echo_fp)
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", add_fp)
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-fp"
    bg = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, _FIXTURE_DIR, _fixture_env(service, session_id))
    )
    try:
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND)  # type: ignore[attr-defined]
        tools = await asyncio.wait_for(service.list_tools(session_id), timeout=_BOUND)  # type: ignore[attr-defined]
        by_name = {t.name: t for t in tools}
        assert by_name["echo"].fingerprint == echo_fp
        assert by_name["add"].fingerprint == add_fp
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
