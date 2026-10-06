"""Profile optionality contract tests (Phase 9 Sprint 2 Task 4, IT-9.2.1..9.2.3).

Verifies the fixture profile switch: profile=none must advertise exactly
{echo, add} (IT-9.2.1), while the default profile honestly skips the
taketurn.reset / taketurn.state / taketurn.readiness probes with
capability-naming reasons when the fixture answers -32601 (IT-9.2.2/9.2.3).

Honest-outcome policy: a skip is recorded only on an extracted -32601 code
(any other error re-raises), and pytest.skip fires only after the finally
block has detached and reaped the fixture subprocess.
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

_SKIP_RESET_STATE = (
    "Python fixture lacks taketurn.reset / taketurn.state profile tools "
    "(-32601 Tool not found) per docs/ttic/baseline-profile.md (commit 12657ad)"
)
_SKIP_STATE_ONLY = (
    "Python fixture lacks taketurn.state profile tool "
    "(-32601 Tool not found) per docs/ttic/baseline-profile.md (commit 12657ad)"
)
_SKIP_READINESS = (
    "Python fixture lacks taketurn.readiness profile tool "
    "(-32601 Tool not found) per docs/ttic/baseline-profile.md (commit 12657ad)"
)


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
    """IT-9.2.2: default profile reset/state probes, honest skip on -32601."""
    # Arrange
    service = ttic_environment.service
    session_id = "sess-it922-default"
    env_vars = _fixture_env(service, session_id, profile=None)
    launcher = FixtureLauncher()
    fixture_dir = Path("fixtures/ttic/python")
    skip_reason: str | None = None
    bg_task: asyncio.Task[subprocess.CompletedProcess[str]] = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, fixture_dir, env_vars)
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND
        )
        assert handshake.protocol_version == "ttic/1"
        try:
            await asyncio.wait_for(
                service.call(session_id, "taketurn.reset", {"seed": 0}),
                timeout=_BOUND,
            )
        except Exception as exc:
            code = _extract_tool_error_code(exc)
            if code == -32601:
                skip_reason = _SKIP_RESET_STATE
            else:
                raise
        if skip_reason is None:
            try:
                state_result = await asyncio.wait_for(
                    service.call(session_id, "taketurn.state", {}), timeout=_BOUND
                )
            except Exception as exc:
                code = _extract_tool_error_code(exc)
                if code == -32601:
                    skip_reason = _SKIP_STATE_ONLY
                else:
                    raise
            else:
                # Assert
                assert state_result is not None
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
    if skip_reason is not None:
        pytest.skip(skip_reason)


async def test_it923_default_profile_readiness(
    ttic_environment: TticEnvironment,
) -> None:
    """IT-9.2.3: default profile readiness probe, honest skip on -32601."""
    # Arrange
    service = ttic_environment.service
    session_id = "sess-it923-readiness"
    env_vars = _fixture_env(service, session_id, profile=None)
    launcher = FixtureLauncher()
    fixture_dir = Path("fixtures/ttic/python")
    skip_reason: str | None = None
    bg_task: asyncio.Task[subprocess.CompletedProcess[str]] = asyncio.create_task(
        asyncio.to_thread(launcher.launch_and_reap, fixture_dir, env_vars)
    )
    try:
        # Act
        handshake = await asyncio.wait_for(
            service.await_ttic(session_id, timeout_ms=10000), timeout=_BOUND
        )
        assert handshake.protocol_version == "ttic/1"
        try:
            readiness = await asyncio.wait_for(
                service.call(session_id, "taketurn.readiness", {}), timeout=_BOUND
            )
        except Exception as exc:
            code = _extract_tool_error_code(exc)
            if code == -32601:
                skip_reason = _SKIP_READINESS
            else:
                raise
        else:
            # Assert
            assert readiness.structured is not None
            assert readiness.structured.get("ready") is True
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
    if skip_reason is not None:
        pytest.skip(skip_reason)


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
