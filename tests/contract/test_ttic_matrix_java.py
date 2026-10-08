"""Red-phase Java TTIC contract matrix row (Phase 5 Sprint 4 Task 3).

Drives the live TticListener plus the Java reference fixture and
asserts every contract vector step TakeTurn-side. Red phase: the
fixtures/ttic/java/ directory does not exist yet, so tests fail.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

from taketurn.instrument.service import InstrumentService
from taketurn.instrument.ttic.listener import TticListener
from tests.contract.launcher import FixtureLauncher
from tests.contract.suite import MatrixRow, StepOutcome

pytestmark = [pytest.mark.contract, pytest.mark.asyncio]

_BOUND = 10.0
_FIXTURE_DIR = Path("fixtures/ttic/java")
_VECTOR_PATH = Path(__file__).parent / "ttic-vector-v1.json"
_VECTOR_SHA1 = "e9afce6151964bce028916d1af94e7262d570ed5"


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


async def test_ttic_matrix_java_row() -> None:
    # Arrange: probe javac
    javac_path = shutil.which("javac")
    # Act / Assert: absent path
    if javac_path is None:
        row = MatrixRow(
            language="java",
            toolchain=None,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=(
                "JDK 21+ with javac not found on host. Install JDK 21 to execute Java contract row."
            ),
        )
        assert row.verdict == "ENVIRONMENT_LIMITED"
        assert bool(row.rerun_instructions) is True
        return
    # Arrange: javac present, live path
    assert _FIXTURE_DIR.is_dir(), "missing java fixture dir"
    raw = _VECTOR_PATH.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha1(raw).hexdigest() == _VECTOR_SHA1
    run_spec = cast(
        "dict[str, Any]", json.loads((_FIXTURE_DIR / "run.json").read_text(encoding="utf-8"))
    )
    build_cmd = run_spec.get("build", ["python", "fixtures/ttic/java/package_jar.py"])
    # IMPLEMENTATION DECISION: run the builder from the repo root. Rationale: run.json
    # carries a repo-relative build argv (fixtures/ttic/java/package_jar.py) which does
    # not resolve when cwd is the fixture dir (python exits 2: can't open file).
    # Alternatives: rewrite argv[1:] to absolute paths; rejected to keep run.json authoritative.
    build_cwd = Path.cwd() if list(build_cmd)[:1] == ["python"] else _FIXTURE_DIR
    subprocess.run(list(build_cmd), cwd=build_cwd, check=True, capture_output=True)  # noqa: ASYNC221
    service = _make_service()
    listener = await _start_listener(service)
    launcher = FixtureLauncher()
    session_id = "sess-matrix-java"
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
        assert "echo" in tool_names and "add" in tool_names
        assert echo_res.content[0].text == "hello ttic"
        assert echo_res.structured is None
        assert echo_res.is_error is False
        assert add_res.content[0].text == "42"
        assert add_res.content[0].text != "42.0"
        assert add_res.structured == {"sum": 42}
        assert add_res.is_error is False
        await asyncio.wait_for(service.detach(session_id), timeout=_BOUND)
        completed = await asyncio.wait_for(bg, timeout=_BOUND)
        assert completed.returncode == 0
        row = MatrixRow(
            language="java",
            toolchain=javac_path,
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


def test_fixtures_java_no_taketurn_import() -> None:
    # Arrange
    target = _FIXTURE_DIR
    # Act
    assert target.is_dir(), "missing java fixture dir"
    files = [p for p in target.rglob("*") if p.is_file()]
    assert files, "expected fixture files in fixtures/ttic/java"
    # Assert
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "taketurn" not in text, f"Forbidden contiguous token 'taketurn' found in {path}"
        assert "python -m taketurn" not in text, (
            f"Forbidden token 'python -m taketurn' found in {path}"
        )


def test_java_run_json_structure() -> None:
    # Arrange
    path = _FIXTURE_DIR / "run.json"
    # Act
    spec = cast("dict[str, Any]", json.loads(path.read_text(encoding="utf-8")))
    # Assert
    assert spec.get("language") == "java"
    assert spec.get("build") == ["python", "fixtures/ttic/java/package_jar.py"]
    assert spec.get("run") == ["java", "-jar", "app.jar"]
