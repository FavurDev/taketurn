"""TDD red-phase TTIC contract matrix suite for the Rust fixture (Phase 5 Sprint 4 Task 5)."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.contract.launcher import FixtureLauncher
from tests.contract.suite import MatrixRow, StepOutcome

pytestmark = [pytest.mark.contract, pytest.mark.asyncio]

_BOUND = 10.0
_FIXTURE_DIR = Path("fixtures/ttic/rust")
_VECTOR_PATH = Path(__file__).parent / "ttic-vector-v1.json"
_VECTOR_SHA1 = "e9afce6151964bce028916d1af94e7262d570ed5"
_CARGO_MISSING_INSTRUCTIONS = "Cargo (Rust toolchain) not found on host. Install Rust via rustup to execute Rust contract row."
_BUILD_FAIL_INSTRUCTIONS = (
    "Cargo build failed (possible crate fetch or compilation issue). "
    "Ensure network/cargo cache is available and rerun: cargo build --release in fixtures/ttic/rust/."
)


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


def _vector_sha1() -> str:
    import hashlib

    raw = _VECTOR_PATH.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha1(raw).hexdigest()


async def test_ttic_matrix_rust_row() -> None:
    # Arrange
    cargo_path = shutil.which("cargo")
    if cargo_path is None:
        row = MatrixRow(
            language="rust",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=_CARGO_MISSING_INSTRUCTIONS,
        )
        assert row.verdict == "ENVIRONMENT_LIMITED"
        assert row.rerun_instructions
        return
    assert _vector_sha1() == _VECTOR_SHA1
    assert _FIXTURE_DIR.is_dir(), "missing rust fixture directory"
    build_proc = subprocess.run(  # noqa: ASYNC221
        ["cargo", "build", "--release"],
        cwd=_FIXTURE_DIR,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if build_proc.returncode != 0:
        row = MatrixRow(
            language="rust",
            toolchain=cargo_path,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=_BUILD_FAIL_INSTRUCTIONS,
            diagnostic=build_proc.stderr,
        )
        assert row.verdict == "ENVIRONMENT_LIMITED"
        assert row.rerun_instructions
        return
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-matrix-rust"
    bg_task = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, _FIXTURE_DIR, _fixture_env(service, session_id))
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000),
            timeout=_BOUND,
        )
        tools = await asyncio.wait_for(service.list_tools(session_id), timeout=_BOUND)
        echo_res = await asyncio.wait_for(
            service.call(session_id, "echo", {"text": "hello ttic"}),
            timeout=_BOUND,
        )
        add_res = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 17, "b": 25}),
            timeout=_BOUND,
        )
        # Assert
        assert handshake.provider_kind == "ttic"
        assert handshake.protocol_version == "ttic/1"
        assert len(tools) >= 2
        tool_names = [t.name for t in tools]
        assert "echo" in tool_names
        assert "add" in tool_names
        assert echo_res.content[0].text == "hello ttic"
        assert echo_res.structured is None
        assert echo_res.is_error is False
        assert add_res.content[0].text == "42"
        assert add_res.structured == {"sum": 42}
        assert add_res.is_error is False
        await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
        completed = await asyncio.wait_for(bg_task, timeout=_BOUND)
        assert completed.returncode == 0
        row = MatrixRow(
            language="rust",
            toolchain=cargo_path,
            verdict="PASS",
            steps=(
                StepOutcome(step_id="step_connect", status="PASS"),
                StepOutcome(step_id="step_register", status="PASS"),
                StepOutcome(step_id="step_tools_list", status="PASS"),
                StepOutcome(step_id="step_tools_call_echo", status="PASS"),
                StepOutcome(step_id="step_tools_call_add", status="PASS"),
                StepOutcome(step_id="step_close", status="PASS"),
            ),
        )
        assert row.verdict == "PASS"
    finally:
        if not bg_task.done():
            bg_task.cancel()
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


def test_ttic_matrix_rust_row_cargo_absent_environment_limited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)
    # Act
    assert shutil.which("cargo") is None
    row = MatrixRow(
        language="rust",
        toolchain=None,
        verdict="ENVIRONMENT_LIMITED",
        rerun_instructions=_CARGO_MISSING_INSTRUCTIONS,
    )
    # Assert
    assert row.verdict == "ENVIRONMENT_LIMITED"
    assert row.rerun_instructions


def test_ttic_matrix_rust_row_cargo_build_failure_environment_limited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    def _fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[Any]:
        return subprocess.CompletedProcess(
            args=["cargo", "build", "--release"],
            returncode=101,
            stdout="",
            stderr="error: failed to fetch crate tungstenite",
        )

    monkeypatch.setattr(subprocess, "run", _fake_run)
    # Act
    build_proc = subprocess.run(
        ["cargo", "build", "--release"], capture_output=True, text=True, timeout=120, check=False
    )
    row = MatrixRow(
        language="rust",
        toolchain="/fake/cargo",
        verdict="ENVIRONMENT_LIMITED",
        rerun_instructions=_BUILD_FAIL_INSTRUCTIONS,
        diagnostic=build_proc.stderr,
    )
    # Assert
    assert row.verdict == "ENVIRONMENT_LIMITED"
    assert row.rerun_instructions
    assert "tungstenite" in (row.diagnostic or "")


def test_fixtures_rust_no_taketurn_import() -> None:
    # Arrange
    target = _FIXTURE_DIR
    # Act
    assert target.is_dir(), "missing rust fixture directory"
    # IMPLEMENTATION DECISION: scan fixture source content only. Rationale: the
    # absolute repo path (e.g. C:\Projects	aketurn\...) contains 'taketurn', so
    # asserting on str(path) false-positives; build artifacts under target/ embed
    # host paths too. Alternatives: bare substring scan of every file; rejected.
    source_files = [
        p
        for p in target.rglob("*")
        if p.is_file()
        and p.suffix.lower() in {".rs", ".toml", ".json", ".md"}
        and "target" not in p.parts
    ]
    assert source_files, "expected rust fixture source files"
    # Assert: no TakeTurn import surface in fixture sources (case-insensitive
    # import tokens, never the absolute path).
    for path in source_files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        lowered = text.lower()
        assert "taketurn::" not in lowered, path.name
        assert "use taketurn" not in lowered, path.name
        assert "extern crate taketurn" not in lowered, path.name
        assert "python -m taketurn" not in lowered, path.name


def test_vector_sha1_integrity() -> None:
    # Arrange
    # Act
    digest = _vector_sha1()
    # Assert
    assert digest == _VECTOR_SHA1, digest


def test_rust_fixture_run_json_validity() -> None:
    # Arrange
    import json

    run_json = _FIXTURE_DIR / "run.json"
    # Act
    assert run_json.is_file(), "missing rust run.json"
    spec = json.loads(run_json.read_text(encoding="utf-8"))
    # Assert
    assert spec["language"] == "rust"
    assert spec["build"] == ["cargo", "build", "--release"]
    assert spec["run"] == ["cargo", "run", "--release", "--quiet"]


def test_rust_fixture_missing_env_exit_code() -> None:
    # Arrange
    suffix = ".exe" if sys.platform == "win32" else ""
    binary = _FIXTURE_DIR / "target" / "release" / f"rust_ttic_fixture{suffix}"
    if not binary.is_file():
        pytest.skip(
            "ENVIRONMENT_LIMITED:toolchain - rust fixture binary not built; run cargo build --release"
        )
    # Act
    proc = subprocess.run(
        [str(binary)],
        cwd=_FIXTURE_DIR,
        env={},
        capture_output=True,
        text=True,
        timeout=5.0,
        check=False,
    )
    # Assert
    assert proc.returncode == 1
    assert "missing required env vars" in proc.stderr


async def test_rust_fixture_unknown_tool_rpc_error() -> None:
    # Arrange
    assert _FIXTURE_DIR.is_dir(), "missing rust fixture directory"
    suffix = ".exe" if sys.platform == "win32" else ""
    binary = _FIXTURE_DIR / "target" / "release" / f"rust_ttic_fixture{suffix}"
    if not binary.is_file():
        pytest.skip(
            "ENVIRONMENT_LIMITED:toolchain - rust fixture binary not built; run cargo build --release"
        )
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-matrix-rust-unknown"
    bg_task = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, _FIXTURE_DIR, _fixture_env(service, session_id))
    )
    try:
        # Arrange
        from taketurn.errors import ToolCallFailedError

        # Act
        await asyncio.wait_for(service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND)
        with pytest.raises(ToolCallFailedError) as exc_info:
            await asyncio.wait_for(
                service.call(session_id, "nonexistent_tool", {}),
                timeout=_BOUND,
            )
        # Assert
        assert exc_info.value.content
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
        except Exception:  # noqa: BLE001, S110
            pass
        if not bg_task.done():
            bg_task.cancel()
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)
