"""Profile optionality contract tests (Phase 9 Sprint 3 Task 1, IT-9.2.1..9.2.4).

Verifies the fixture profile switch: profile=none must advertise exactly
{echo, add} (IT-9.2.1), while the default profile asserts real behavior for
taketurn.reset / taketurn.state (IT-9.2.2), taketurn.readiness (IT-9.2.3),
and the exact 5-tool advertisement set (IT-9.2.4).
"""

# CHANGELOG:
# - Phase 9 Sprint 2 Task 4 (T4 profile optionality): Created profile optionality contract tests.

from __future__ import annotations

import asyncio
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from taketurn.instrument.service import InstrumentService
from tests.contract.conftest import TticEnvironment
from tests.contract.launcher import FixtureLauncher

pytestmark = [pytest.mark.contract, pytest.mark.asyncio]

_BOUND = 10.0
_DETACH_BOUND = 5.0
_CODE_RE = re.compile(r"\[(-?\d+)\]")

_DEFAULT_TOOLS: set[str] = {"echo", "add", "taketurn.readiness", "taketurn.state", "taketurn.reset"}


def _fixture_env(
    service: InstrumentService, session_id: str, profile: str | None = None
) -> dict[str, str]:
    """Build fixture env with TTIC credentials and optional profile switch.

    Args:
        service: Live instrument service providing the TTIC endpoint.
        session_id: Session the fixture will register under.
        profile: Optional fixture profile name (e.g. "none"); when None the
            TAKETURN_FIXTURE_PROFILE variable is omitted.

    Returns:
        Environment mapping for the fixture subprocess.
    """
    endpoint = service.ttic_endpoint(session_id)
    env: dict[str, str] = {
        "TAKETURN_TTIC_URL": endpoint.url,
        "TAKETURN_TTIC_SESSION": str(session_id),
        "TAKETURN_TTIC_TOKEN": endpoint.reveal_token(),
    }
    if profile is not None:
        env["TAKETURN_FIXTURE_PROFILE"] = profile
    return env


def _extract_tool_error_code(exc: Exception) -> int | None:
    """Extract JSON-RPC error code from an exception.

    Args:
        exc: Exception raised by a tool call, possibly carrying a numeric
            ``code`` attribute or a "[code]" / "Tool not found" message.

    Returns:
        The extracted integer error code (e.g. -32601), or None when no
        code can be determined.
    """
    code_attr = getattr(exc, "code", None)
    if isinstance(code_attr, int):
        return code_attr
    text = str(exc) + " " + str(getattr(exc, "content", ""))
    match = _CODE_RE.search(text)
    if match is not None:
        return int(match.group(1))
    if "Tool not found" in text or "-32601" in text:
        return -32601
    return None


async def _reap(bg_task: asyncio.Task[subprocess.CompletedProcess[str]]) -> Any:
    """Detach-agnostic join of the background launcher task with bounded wait.

    Args:
        bg_task: Background task running the fixture launcher to completion.

    Returns:
        The completed process result of the fixture subprocess.
    """
    if not bg_task.done():
        completed = await asyncio.wait_for(asyncio.shield(bg_task), timeout=_BOUND)
    else:
        completed = bg_task.result()
    return completed


async def test_it921_profile_none_echo_add(ttic_environment: TticEnvironment) -> None:
    """IT-9.2.1: profile=none advertises exactly {echo, add} with add(2,3)->5."""
    # Arrange
    service = ttic_environment.service
    session_id = "sess-it921-none"
    env_vars = _fixture_env(service, session_id, profile="none")
    launcher = FixtureLauncher()
    fixture_dir = Path("fixtures/ttic/python")
    bg_task: asyncio.Task[subprocess.CompletedProcess[str]] = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, fixture_dir, env_vars)
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND
        )
        assert handshake.protocol_version == "ttic/1"
        tool_descriptors = await asyncio.wait_for(
            service.list_tools(session_id), timeout=_BOUND
        )
        # Assert
        tool_names = {t.name for t in tool_descriptors}
        assert tool_names == {"echo", "add"}
        add_result = await asyncio.wait_for(
            service.call(session_id, "add", {"a": 2, "b": 3}), timeout=_BOUND
        )
        assert add_result.is_error is False
        assert add_result.structured == {"sum": 5}
        assert add_result.content[0].text == "5"
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_DETACH_BOUND)
        except Exception:
            pass
        completed_proc = await _reap(bg_task)
        if not bg_task.done():
            bg_task.cancel()
            try:
                await bg_task
            except BaseException:
                pass
        assert completed_proc.returncode == 0


async def test_it922_default_profile_reset_and_state(
    ttic_environment: TticEnvironment,
) -> None:
    """IT-9.2.2: default profile reset returns reset=true and state matches initial."""
    # Arrange
    service = ttic_environment.service
    session_id = "sess-it922-default"
    env_vars = _fixture_env(service, session_id, profile=None)
    launcher = FixtureLauncher()
    fixture_dir = Path("fixtures/ttic/python")
    bg_task: asyncio.Task[subprocess.CompletedProcess[str]] = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, fixture_dir, env_vars)
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND
        )
        assert handshake.protocol_version == "ttic/1"
        reset_result = await asyncio.wait_for(
            service.call(session_id, "taketurn.reset", {"seed": 0}),
            timeout=_BOUND,
        )
        # Assert
        assert reset_result.is_error is False
        assert reset_result.structured == {"reset": True}
        # Act
        state_result_1 = await asyncio.wait_for(
            service.call(session_id, "taketurn.state", {}), timeout=_BOUND
        )
        # Assert
        assert state_result_1.is_error is False
        assert state_result_1.structured is not None
        initial_state = state_result_1.structured["state"]
        assert initial_state == {"counter": 0, "last_seed": 0, "initialized": True}
        # Act: consecutive call with no intervening mutation
        state_result_2 = await asyncio.wait_for(
            service.call(session_id, "taketurn.state", {}), timeout=_BOUND
        )
        # Assert
        assert state_result_2.structured is not None
        assert state_result_1.structured["state"] == state_result_2.structured["state"]
        # Act/Assert: invalid seeds produce -32602
        for bad_seed in ("invalid", True):
            try:
                await asyncio.wait_for(
                    service.call(session_id, "taketurn.reset", {"seed": bad_seed}),
                    timeout=_BOUND,
                )
            except Exception as exc:
                assert _extract_tool_error_code(exc) == -32602
            else:
                raise AssertionError(f"expected -32602 for seed={bad_seed!r}")
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_DETACH_BOUND)
        except Exception:
            pass
        completed_proc = await _reap(bg_task)
        if not bg_task.done():
            bg_task.cancel()
            try:
                await bg_task
            except BaseException:
                pass
        assert completed_proc.returncode == 0


async def test_it923_default_profile_readiness(
    ttic_environment: TticEnvironment,
) -> None:
    """IT-9.2.3: default profile readiness returns ready=true."""
    # Arrange
    service = ttic_environment.service
    session_id = "sess-it923-readiness"
    env_vars = _fixture_env(service, session_id, profile=None)
    launcher = FixtureLauncher()
    fixture_dir = Path("fixtures/ttic/python")
    bg_task: asyncio.Task[subprocess.CompletedProcess[str]] = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, fixture_dir, env_vars)
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND
        )
        assert handshake.protocol_version == "ttic/1"
        readiness = await asyncio.wait_for(
            service.call(session_id, "taketurn.readiness", {}), timeout=_BOUND
        )
        # Assert
        assert readiness.is_error is False
        assert readiness.structured == {"ready": True}
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_DETACH_BOUND)
        except Exception:
            pass
        completed_proc = await _reap(bg_task)
        if not bg_task.done():
            bg_task.cancel()
            try:
                await bg_task
            except BaseException:
                pass
        assert completed_proc.returncode == 0


async def test_it924_default_profile_advertised_tools(
    ttic_environment: TticEnvironment,
) -> None:
    """IT-9.2.4: default profile advertises exactly the 5 baseline tools."""
    # Arrange
    service = ttic_environment.service
    session_id = "sess-it924-tools"
    env_vars = _fixture_env(service, session_id, profile=None)
    launcher = FixtureLauncher()
    fixture_dir = Path("fixtures/ttic/python")
    bg_task: asyncio.Task[subprocess.CompletedProcess[str]] = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, fixture_dir, env_vars)
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND
        )
        assert handshake.protocol_version == "ttic/1"
        tool_descriptors = await asyncio.wait_for(
            service.list_tools(session_id), timeout=_BOUND
        )
        # Assert
        tool_names = {t.name for t in tool_descriptors}
        assert tool_names == _DEFAULT_TOOLS
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_DETACH_BOUND)
        except Exception:
            pass
        completed_proc = await _reap(bg_task)
        if not bg_task.done():
            bg_task.cancel()
            try:
                await bg_task
            except BaseException:
                pass
        assert completed_proc.returncode == 0


async def test_reaping_guarantee_on_all_outcomes(
    ttic_environment: TticEnvironment,
) -> None:
    """Reaping guarantee: fixture subprocess is reaped with returncode 0."""
    # Arrange
    service = ttic_environment.service
    session_id = "sess-reap-check"
    env_vars = _fixture_env(service, session_id)
    launcher = FixtureLauncher()
    fixture_dir = Path("fixtures/ttic/python")
    bg_task: asyncio.Task[subprocess.CompletedProcess[str]] = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, fixture_dir, env_vars)
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND
        )
        # Assert
        assert handshake is not None
    finally:
        try:
            await asyncio.wait_for(service.detach(session_id), timeout=_DETACH_BOUND)
        except Exception:
            pass
        completed = await asyncio.wait_for(bg_task, timeout=_BOUND)
        assert completed.returncode == 0


async def test_fixture_env_helper_profile_injection(
    ttic_environment: TticEnvironment,
) -> None:
    """Unit check: _fixture_env injects the profile switch only when set."""
    # Arrange
    service: InstrumentService = ttic_environment.service
    session_id = "test-session-123"
    # Act
    env_none = _fixture_env(service, session_id, profile="none")
    env_default = _fixture_env(service, session_id, profile=None)
    # Assert
    assert env_none["TAKETURN_FIXTURE_PROFILE"] == "none"
    assert "TAKETURN_FIXTURE_PROFILE" not in env_default
    for env in (env_none, env_default):
        assert "TAKETURN_TTIC_URL" in env
        assert "TAKETURN_TTIC_SESSION" in env
        assert "TAKETURN_TTIC_TOKEN" in env
