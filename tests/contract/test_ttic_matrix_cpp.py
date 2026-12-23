"""Red-phase C++ TTIC contract row tests (Phase 5 Sprint 4 Task 2)."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

from taketurn.instrument.service import InstrumentService
from taketurn.instrument.ttic.listener import TticListener
from tests.contract.launcher import FixtureLauncher
from tests.contract.suite import MatrixRow, StepOutcome, load_contract_vector

pytestmark = [pytest.mark.contract, pytest.mark.asyncio]

_BOUND = 10.0
_FIXTURE_DIR = Path("fixtures/ttic/cpp")
_PLACEHOLDER_FP = "sha256:" + "0" * 64


def _make_service() -> InstrumentService:
    return InstrumentService()


async def _start_listener(service: InstrumentService) -> TticListener:
    listener = TticListener(service=service, host="127.0.0.1", port=0)
    await asyncio.wait_for(listener.start(), timeout=_BOUND)
    return listener


def _fixture_env(service: InstrumentService, session_id: str) -> dict[str, str]:
    endpoint = service.ttic_endpoint(session_id)
    return {
        "TAKETURN_TTIC_URL": endpoint.url,
        "TAKETURN_TTIC_SESSION": str(session_id),
        "TAKETURN_TTIC_TOKEN": endpoint.reveal_token(),
    }


def _run_cmake_build() -> subprocess.CompletedProcess[str] | None:
    """Run cmake configure+build; return failing result or None on success."""
    cfg = subprocess.run(
        ["cmake", "-B", "build", "-S", "."],
        cwd=_FIXTURE_DIR,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if cfg.returncode != 0:
        return cfg
    bld = subprocess.run(
        ["cmake", "--build", "build", "--config", "Release"],
        cwd=_FIXTURE_DIR,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if bld.returncode != 0:
        return bld
    return None


def _env_limited_row(toolchain: str | None, instructions: str) -> MatrixRow:
    return MatrixRow(
        language="cpp",
        toolchain=toolchain,
        verdict="ENVIRONMENT_LIMITED",
        rerun_instructions=instructions,
    )


async def _run_cpp_row() -> MatrixRow:
    # Arrange
    cmake_path = shutil.which("cmake")
    # Act: toolchain probe
    if cmake_path is None:
        row = _env_limited_row(
            None,
            "Install CMake 3.20+ and MSVC/Clang compiler: https://cmake.org/download/",
        )
        assert row.verdict == "ENVIRONMENT_LIMITED"
        return row
    # Act: build pre-check
    failure = await asyncio.to_thread(_run_cmake_build)
    if failure is not None:
        excerpt = ((failure.stderr or "") + "\n" + (failure.stdout or "")).strip()[:2000]
        row = _env_limited_row(
            cmake_path,
            "C++ fixture build failed. Verify MSVC/C++17 compiler installation. "
            f"Build log excerpt:\n{excerpt}",
        )
        assert row.verdict == "ENVIRONMENT_LIMITED"
        return row
    # Arrange: live listener
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-matrix-cpp"
    bg = asyncio.create_task(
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
            service.call(session_id, "echo", {"text": "hello cpp"}),
            timeout=_BOUND,
        )
        add_res = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 20, "b": 22}),
            timeout=_BOUND,
        )
        # Assert
        assert handshake.provider_kind == "ttic"
        assert handshake.protocol_version == "ttic/1"
        assert len(tools) >= 2
        names = {t.name for t in tools}
        assert "echo" in names
        assert "add" in names
        assert echo_res.content[0].text == "hello cpp"
        assert echo_res.structured is None
        assert add_res.content[0].text == "42"
        assert add_res.structured == {"sum": 42}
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
        await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
        completed = await asyncio.wait_for(bg, timeout=_BOUND)
        assert completed.returncode == 0
        row = MatrixRow(
            language="cpp",
            toolchain=cmake_path,
            verdict="PASS",
            steps=tuple(
                StepOutcome(step_id=s, status="PASS")
                for s in (
                    "step_connect",
                    "step_register",
                    "step_tools_list",
                    "step_tools_call_echo",
                    "step_tools_call_add",
                    "step_close",
                )
            ),
        )
        assert row.verdict == "PASS"
        return row
    finally:
        if not bg.done():
            bg.cancel()
        await asyncio.wait_for(listener.stop(), timeout=_BOUND)


async def test_ttic_matrix_cpp_row() -> None:
    # Arrange / Act / Assert
    await _run_cpp_row()


async def test_cpp_row_environment_limited_on_cmake_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setattr(
        shutil, "which", lambda name: None if name == "cmake" else shutil.which(name)
    )
    # Act
    row = await _run_cpp_row()
    # Assert
    assert row.verdict == "ENVIRONMENT_LIMITED"
    assert row.rerun_instructions


async def test_cpp_row_environment_limited_on_build_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    def _fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=cast("str | list[str]", args),
            returncode=1,
            stdout="",
            stderr="fake cmake error log",
        )

    monkeypatch.setattr(subprocess, "run", _fake_run)
    # Act
    row = await _run_cpp_row()
    # Assert
    assert row.verdict == "ENVIRONMENT_LIMITED"
    assert row.rerun_instructions is not None
    assert "fake cmake error log" in row.rerun_instructions


def test_fixtures_cpp_no_taketurn_import() -> None:
    # Arrange
    target = _FIXTURE_DIR
    # Act
    assert target.is_dir(), "missing cpp fixture dir"
    files = [
        p
        for p in target.rglob("*")
        if p.is_file()
        and not any(
            part == "build" or part.startswith("build-")
            for part in p.relative_to(target).parent.parts
        )
    ]
    assert files, "expected cpp fixture files"
    # Assert: case-sensitive scan
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "taketurn" not in text, path
        assert "python -m taketurn" not in text, path


def test_cpp_fixture_run_json_contract() -> None:
    # Arrange
    run_json = _FIXTURE_DIR / "run.json"
    # Act
    assert run_json.is_file(), "missing cpp run.json"
    spec = cast("dict[str, Any]", json.loads(run_json.read_text(encoding="utf-8")))
    # Assert
    assert spec.get("language") == "cpp"
    assert isinstance(spec.get("run"), list) and len(spec["run"]) > 0
    assert "build" in spec


def test_cpp_row_environment_limited_validation() -> None:
    # Arrange / Act / Assert
    with pytest.raises(ValueError):
        MatrixRow(
            language="cpp",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=None,
        )
    with pytest.raises(ValueError):
        MatrixRow(
            language="cpp",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions="   ",
        )
    row = MatrixRow(
        language="cpp",
        toolchain=None,
        verdict="ENVIRONMENT_LIMITED",
        rerun_instructions="Install CMake 3.20+",
    )
    assert row.verdict == "ENVIRONMENT_LIMITED"
