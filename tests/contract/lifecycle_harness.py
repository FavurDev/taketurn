"""Lifecycle matrix harness (Phase 9 Sprint 1 Task 3).

Bridges the synchronous Task 2 run_lifecycle engine to the asynchronous live
InstrumentService/TticListener without modifying the engine or spec.

Public surface (shared with Task 4 — keep stable and documented):
    adapt_spec_row, LifecycleHarnessLauncher, HarnessFixtureClient,
    HarnessFixtureSession, run_row.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 3: Created sync/async lifecycle matrix harness.
from __future__ import annotations

import asyncio
import itertools
import json
import os
import re
import subprocess
import sys
import warnings
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from taketurn.instrument.service import InstrumentService
from tools.lifecycle_engine import FixtureError, run_lifecycle
from tools.lifecycle_models import LifecycleOutcome, LifecycleRow

__all__ = [
    "HarnessFixtureClient",
    "HarnessFixtureSession",
    "LifecycleHarnessLauncher",
    "adapt_spec_row",
    "run_row",
]

_CODE_RE = re.compile(r"\[(-?\d+)\]")
_BUILD_TIMEOUT_S = 180.0
_CONNECT_TIMEOUT_S = 30.0
_LIST_TIMEOUT_S = 30.0
_CLOSE_TIMEOUT_S = 15.0
_BAD_TOKEN_WAIT_S = 30.0


def _extract_code(text: str) -> int | None:
    """Parse a '[code] message' prefix, returning the code or None.

    Args:
        text: Exception text possibly containing a '[code] message' prefix.

    Returns:
        The parsed integer code, or None when no prefix is present.
    """
    match = _CODE_RE.search(text or "")
    return int(match.group(1)) if match else None


def _submit_to_loop(loop: asyncio.AbstractEventLoop, coro: Any, timeout: float) -> Any:
    """Dispatch a coroutine to the loop thread and wait for its result.

    Args:
        loop: Driving event loop running in another thread.
        coro: Coroutine to run on the driving event loop.
        timeout: Maximum seconds to wait for the result.

    Returns:
        The coroutine result.

    Raises:
        TimeoutError: When the wait exceeds timeout.
    """
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout)


def _reap_process(proc: Any, timeout: float = 3.0) -> None:
    """Best-effort terminate-then-kill reap of a subprocess handle.

    Args:
        proc: Subprocess handle to reap.
        timeout: Per-signal wait bound in seconds.
    """
    try:
        if proc.poll() is not None:
            return
    except Exception:
        pass
    for action in ("terminate", "kill"):
        try:
            if proc.poll() is not None:
                return
            getattr(proc, action)()
            proc.wait(timeout=timeout)
            return
        except Exception:
            continue
    try:
        proc.wait(timeout=1.0)
    except Exception:
        pass


def _build_fixture(cmd: list[str], cwd: Path) -> None:
    """Compile a fixture before it starts, so the connect timeout covers only the run.

    Args:
        cmd: Launch command, as it will be spawned.
        cwd: Folder the launch command runs in.

    Raises:
        FixtureError: When the build fails.
    """
    if cmd[:2] == ["cargo", "run"]:
        build = ["cargo", "build", *cmd[2:]]
    elif cmd[:2] == ["go", "run"]:
        build = ["go", "build", "-o", os.devnull, *cmd[2:]]
    elif cmd[:3] == ["dotnet", "run", "--project"]:
        build = ["dotnet", "build", *cmd[3:]]
    elif cmd[-1].endswith("cpp/run.py"):
        build = [*cmd, "--build-only"]
    else:
        return
    done = subprocess.run(
        build, cwd=cwd, capture_output=True, text=True, timeout=_BUILD_TIMEOUT_S, check=False
    )
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()[:400]
        raise FixtureError(-32000, f"{build[0]} build failed (rc={done.returncode}): {detail}")


def adapt_spec_row(raw: Mapping[str, Any]) -> LifecycleRow:
    """Adapt a raw LIFECYCLE_ROWS dict into a typed LifecycleRow.

    Args:
        raw: Plain spec dict with language, fixture_dir, launch, toolchain,
            valid_tool, valid_args, invalid_tool, invalid_args, and
            expected_error_code keys.

    Returns:
        LifecycleRow with tools_expected={'echo', 'add'}, a valid add call
        expecting {'sum': 5}, and the spec's invalid call/error code.
    """
    valid_args = dict(raw["valid_args"])
    return LifecycleRow(
        language=str(raw["language"]),
        fixture_dir=Path(str(raw["fixture_dir"])),
        launch=tuple(str(part) for part in raw["launch"]),
        toolchain=str(raw["toolchain"]),
        tools_expected=frozenset({"echo", "add"}),
        valid_call=(
            str(raw["valid_tool"]),
            valid_args,
            {"sum": valid_args["a"] + valid_args["b"]},
        ),
        invalid_call=(str(raw["invalid_tool"]), dict(raw["invalid_args"])),
        expected_error_code=int(raw["expected_error_code"]),
    )


class HarnessFixtureClient:
    """Sync FixtureClient over the async InstrumentService via cross-thread dispatch."""

    def __init__(
        self,
        service: InstrumentService,
        loop: asyncio.AbstractEventLoop,
        session_id: str,
        process: subprocess.Popen[str],
    ) -> None:
        """Store the backing service, driving loop, session id, and process handle."""
        self._service = service
        self._loop = loop
        self._session_id = session_id
        self._process = process

    def _submit(self, coro: Any, timeout: float) -> Any:
        """Dispatch a coroutine to the loop thread and wait for its result.

        Args:
            coro: Coroutine to run on the driving event loop.
            timeout: Maximum seconds to wait for the result.

        Returns:
            The coroutine result.

        Raises:
            TimeoutError: When the wait exceeds timeout.
        """
        return _submit_to_loop(self._loop, coro, timeout)

    def list_tools(self) -> list[str]:
        """Return advertised tool names via the backing service.

        Returns:
            Tool names advertised for this session.
        """
        tools = self._submit(self._service.list_tools(self._session_id), _LIST_TIMEOUT_S)
        return [tool.name for tool in tools]

    def call_tool(self, tool: str, args: Mapping[str, Any], timeout_s: float) -> Any:
        """Call a tool; raises FixtureError carrying the fixture's JSON-RPC code.

        Raises:
            FixtureError: When the fixture answers with a JSON-RPC error frame.
            TimeoutError: When the call exceeds timeout_s.
        """
        try:
            result = self._submit(
                self._service.call(self._session_id, tool, dict(args)),
                timeout_s,
            )
        except FixtureError:
            raise
        except Exception as exc:
            code = _extract_code(str(exc) + " " + str(getattr(exc, "content", "")))
            raise FixtureError(code if code is not None else -1, str(exc)) from exc
        if result.structured is not None:
            return dict(result.structured)
        try:
            return json.loads(result.content[0].text)
        except (IndexError, AttributeError, ValueError) as exc:
            raise FixtureError(-1, f"unparseable tool result: {exc!r}") from exc

    def close(self) -> None:
        """Detach the session binding; the fixture then exits on server close.

        Side Effects:
            Detaches the session; teardown failures are swallowed.
        """
        try:
            self._submit(self._service.detach(self._session_id), _CLOSE_TIMEOUT_S)
        except Exception as exc:
            warnings.warn(f"lifecycle harness detach failed: {exc!r}", stacklevel=2)

    def is_alive(self) -> bool:
        """Return True while the fixture subprocess is still running.

        Returns:
            True while the fixture subprocess is still running.
        """
        return self._process.poll() is None


class HarnessFixtureSession:
    """Engine FixtureSession holding a client plus the launched process."""

    def __init__(self, process: subprocess.Popen[str], client: HarnessFixtureClient | None) -> None:
        """Store the launched process and its client (None for bad-token sessions)."""
        self._process = process
        self._client = client

    @property
    def client(self) -> Any:
        """Fixture-facing client for this session.

        Returns:
            The session client, or None for bad-token sessions.
        """
        return self._client

    @property
    def process(self) -> Any:
        """Launched process handle tracked for reaping.

        Returns:
            The launched subprocess handle.
        """
        return self._process


class LifecycleHarnessLauncher:
    """LifecycleLauncher spawning fixtures with workspace-relative resolution."""

    def __init__(
        self,
        service: InstrumentService,
        listener_url: str,
        loop: asyncio.AbstractEventLoop,
        workspace_root: Path,
    ) -> None:
        """Store the service, listener URL, driving loop, and workspace root."""
        self._service = service
        self._listener_url = listener_url
        self._loop = loop
        self._workspace_root = workspace_root
        self._sessions = itertools.count(1)

    def _submit(self, coro: Any, timeout: float) -> Any:
        """Dispatch a coroutine to the loop thread and wait for its result.

        Args:
            coro: Coroutine to run on the driving event loop.
            timeout: Maximum seconds to wait for the result.

        Returns:
            The coroutine result.

        Raises:
            TimeoutError: When the wait exceeds timeout.
        """
        return _submit_to_loop(self._loop, coro, timeout)

    @staticmethod
    def _reap_now(proc: subprocess.Popen[str]) -> None:
        """Best-effort terminate-then-kill reap of a locally owned process.

        Args:
            proc: Locally owned subprocess handle to reap.
        """
        _reap_process(proc, timeout=3.0)

    def launch(
        self, cmd: tuple[str, ...], cwd: Path | None = None, *, bad_token: bool = False
    ) -> HarnessFixtureSession:
        """Launch a fixture session with dynamic TTIC credentials.

        The spec launch tuple is workspace-relative, so the subprocess always
        spawns with cwd=workspace_root; the engine-passed cwd is accepted for
        seam compatibility. Bad-token launches wait for the refused process
        to exit before returning (the engine polls immediately after return).

        Raises:
            FixtureError: When registration times out (process reaped first).
        """
        _ = cwd
        session_id = f"sess-matrix-{next(self._sessions)}"
        endpoint = self._service.ttic_endpoint(session_id)
        env = dict(os.environ)
        env["TAKETURN_TTIC_URL"] = endpoint.url or self._listener_url
        env["TAKETURN_TTIC_SESSION"] = str(session_id)
        env["TAKETURN_TTIC_TOKEN"] = "invalid_token_xyz" if bad_token else endpoint.reveal_token()
        spawn_cmd = list(cmd)
        spawn_cwd = self._workspace_root
        # IMPLEMENTATION DECISION: module-aware cwd for `go run <pkgdir>`.
        # Rationale: a nested go.mod makes `go run ./fixtures/ttic/go` fail
        # from the workspace root ("cannot find main module"); running from
        # the package dir with "." preserves the spec's intent with zero
        # engine changes. Alternatives: GO111MODULE=off (breaks module deps).
        if spawn_cmd and spawn_cmd[0] in ("python", "python3"):
            spawn_cmd[0] = sys.executable
        if (
            len(spawn_cmd) >= 3
            and spawn_cmd[0] == "go"
            and spawn_cmd[1] == "run"
            and (self._workspace_root / spawn_cmd[2] / "go.mod").is_file()
        ):
            spawn_cwd = self._workspace_root / spawn_cmd[2]
            spawn_cmd[2] = "."
        _build_fixture(spawn_cmd, spawn_cwd)
        proc = subprocess.Popen(
            spawn_cmd,
            cwd=spawn_cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if bad_token:
            try:
                proc.wait(timeout=_BAD_TOKEN_WAIT_S)
            except Exception:
                pass
            return HarnessFixtureSession(process=proc, client=None)
        try:
            self._submit(
                self._service.await_ttic(session_id, timeout_ms=30000),
                _CONNECT_TIMEOUT_S,
            )
        except Exception as exc:
            _reap_process(proc)
            stderr_tail = ""
            try:
                if proc.stderr is not None:
                    stderr_tail = proc.stderr.read().strip()[:400]
            except Exception:
                pass
            suffix = f" (stderr: {stderr_tail})" if stderr_tail else ""
            raise FixtureError(-32000, f"registration timed out: {exc!r}{suffix}") from exc
        client = HarnessFixtureClient(self._service, self._loop, session_id, proc)
        return HarnessFixtureSession(process=proc, client=client)

    def reap(self, proc: Any, timeout: float = 5.0) -> None:
        """Reap a launched process via terminate-then-kill with bounded waits.

        Args:
            proc: Launched subprocess handle to reap.
            timeout: Per-signal wait bound in seconds.
        """
        _reap_process(proc, timeout=timeout)


def run_row(
    row: LifecycleRow,
    launcher: LifecycleHarnessLauncher,
    probe: Callable[[str], bool],
) -> LifecycleOutcome:
    """Execute one matrix row over the frozen run_lifecycle engine.

    Args:
        row: Lifecycle specification adapted via adapt_spec_row.
        launcher: Harness launcher bridging subprocesses to the service.
        probe: Toolchain availability probe.

    Returns:
        LifecycleOutcome with an honest PASS/FAIL/ENVIRONMENT_LIMITED status.
    """
    return run_lifecycle(row, launcher=launcher, probe=probe)
