"""Headless lifecycle-matrix stdout runner (Phase 9 Sprint 1 Task 10).

Runs the 7-row TTIC lifecycle matrix and prints one summary line per row.

Phase 9 Sprint 2 Task 8 extension: also prints guidance_docs= and
profile_optionality= verdict lines (9 lines total).
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 10: Created headless lifecycle-matrix stdout runner.
# - Phase 10 Sprint 1 Task 3: defect-class remediation wiring (D-18..D-24 harness path).
from __future__ import annotations

import argparse
import asyncio
import re
import shutil
import sys
import threading
import types
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TextIO

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from taketurn.instrument.service import InstrumentService  # noqa: E402
from taketurn.instrument.ttic.listener import TticListener  # noqa: E402
from tools.lifecycle_models import LifecycleOutcome  # noqa: E402

SUMMARY_LINE_FORMAT = "{language}: {status} - {reason}"
EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_RUNNER_ERROR = 2


def probe_toolchain(toolchain: str) -> bool:
    """Check if the required toolchain executable is present on PATH.

    Args:
        toolchain: Executable name to probe (e.g., 'python', 'node').

    Returns:
        True if found via shutil.which (or toolchain is 'python'), else False.
    """
    if toolchain == "python":
        return True
    return shutil.which(toolchain) is not None


def format_row_summary(outcome: LifecycleOutcome) -> str:
    """Format a single matrix row outcome into a stdout summary line.

    Args:
        outcome: The LifecycleOutcome instance to format.

    Returns:
        A formatted one-line string summary.
    """
    language = outcome.language
    status = outcome.status
    reason = outcome.reason or ""
    if status == "PASS":
        display = reason if reason else "ok"
        return f"{language}: PASS - {display}"
    if status == "ENVIRONMENT_LIMITED":
        display = reason if reason else "toolchain not found"
        return f"{language}: ENVIRONMENT_LIMITED - {display}"
    if reason:
        display = reason
    else:
        failed = next((s for s in outcome.steps if not s.ok), None)
        if failed is not None:
            display = f"{failed.name} failed: {failed.detail}"
        else:
            display = "unknown lifecycle error"
    return f"{language}: FAIL - {display}"


def format_all_summaries(outcomes: Sequence[LifecycleOutcome]) -> list[str]:
    """Format all row outcomes in order.

    Args:
        outcomes: Sequence of LifecycleOutcome records.

    Returns:
        List of formatted string lines, one per outcome.
    """
    return [format_row_summary(outcome) for outcome in outcomes]


def evaluate_matrix_verdicts(
    outcomes: Sequence[LifecycleOutcome],
) -> tuple[int, list[str]]:
    """Evaluate matrix outcomes into exit code and failure messages.

    Args:
        outcomes: Sequence of LifecycleOutcome records.

    Returns:
        Tuple of exit code (0 unless any FAIL, then 1) and failure messages.
    """
    failure_messages: list[str] = []
    failed = False
    for outcome in outcomes:
        if outcome.status == "FAIL":
            failed = True
            failed_steps = [s for s in outcome.steps if not s.ok]
            if failed_steps:
                info = ", ".join(f"(step={s.name}, detail={s.detail})" for s in failed_steps)
                msg = f"Row '{outcome.language}' failed: {outcome.reason or 'step error'} [{info}]"
            else:
                msg = f"Row '{outcome.language}' failed: {outcome.reason or 'unknown error'}"
            failure_messages.append(msg)
    return (EXIT_FAILURE if failed else EXIT_SUCCESS, failure_messages)


class LiveTticEnvironment:
    """Host a live InstrumentService and TticListener on a background loop thread."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        """Initialize environment configuration.

        Args:
            host: Loopback interface address.
            port: Ephemeral port number (0 binds a free OS port).
        """
        self._host = host
        self._port = port
        self._ready_event = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._service: InstrumentService | None = None
        self._listener: TticListener | None = None
        self._listener_url: str | None = None

    def __enter__(self) -> tuple[InstrumentService, str, asyncio.AbstractEventLoop]:
        """Start the background loop, start the listener, return handles.

        Returns:
            Tuple of (service, listener_url, loop).
        """

        def _worker() -> None:
            new_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(new_loop)
            self._loop = new_loop
            self._ready_event.set()
            try:
                new_loop.run_forever()
            finally:
                pending = [t for t in asyncio.all_tasks(new_loop) if not t.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    new_loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                new_loop.run_until_complete(new_loop.shutdown_asyncgens())
                new_loop.run_until_complete(new_loop.shutdown_default_executor())
                new_loop.close()

        self._thread = threading.Thread(target=_worker, daemon=True)
        self._thread.start()
        if not self._ready_event.wait(timeout=5.0):
            raise RuntimeError("Failed to start background loop thread")
        assert self._loop is not None
        self._service = InstrumentService()
        self._listener = TticListener(service=self._service, host=self._host, port=self._port)
        start_future = asyncio.run_coroutine_threadsafe(self._listener.start(), self._loop)
        start_future.result(timeout=10.0)
        assert self._listener is not None
        self._listener_url = f"ws://127.0.0.1:{self._listener.port}/ttic/v1"
        return (self._service, self._listener_url, self._loop)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: types.TracebackType | None,
    ) -> None:
        """Stop the listener and shut down the background loop thread.

        Args:
            exc_type: Exception type from the with-block, if any.
            exc_val: Exception value from the with-block, if any.
            exc_tb: Traceback from the with-block, if any.
        """
        if self._listener is not None and self._loop is not None and self._loop.is_running():
            try:
                stop_future = asyncio.run_coroutine_threadsafe(self._listener.stop(), self._loop)
                stop_future.result(timeout=5.0)
            except Exception:
                pass
        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)


def run_lifecycle_matrix(
    workspace_root: Path | None = None,
    probe: Callable[[str], bool] | None = None,
    rows: Sequence[Mapping[str, Any]] | None = None,
) -> list[LifecycleOutcome]:
    """Execute the full TTIC lifecycle matrix sequentially.

    Args:
        workspace_root: Repository root; defaults to parents[1] of this module.
        probe: Toolchain presence callable; defaults to probe_toolchain.
        rows: Raw spec dicts; defaults to LIFECYCLE_ROWS.

    Returns:
        List of LifecycleOutcome instances, one per row.
    """
    from tools.lifecycle_spec import LIFECYCLE_ROWS
    from tests.contract.lifecycle_harness import LifecycleHarnessLauncher, adapt_spec_row, run_row

    if workspace_root is None:
        workspace_root = Path(__file__).resolve().parents[1]
    if probe is None:
        probe = probe_toolchain
    if rows is None:
        rows = LIFECYCLE_ROWS
    outcomes: list[LifecycleOutcome] = []
    with LiveTticEnvironment() as (service, listener_url, loop):
        launcher = LifecycleHarnessLauncher(
            service=service,
            listener_url=listener_url,
            loop=loop,
            workspace_root=workspace_root,
        )
        row_list = list(rows)
        total = len(row_list)
        for i, raw_row in enumerate(row_list, start=1):
            typed_row = adapt_spec_row(raw_row)
            sys.stderr.write(f"Running row {i}/{total}: {typed_row.language}...\n")
            sys.stderr.flush()
            outcomes.append(run_row(typed_row, launcher, probe))
    return outcomes


CheckStatus = Literal["PASS", "FAIL", "SKIP"]

_CODE_RE = re.compile(r"\[(-?\d+)\]")


@dataclass
class CheckOutcome:
    """Value model for supplementary (non-matrix) check results.

    Args:
        name: Check identifier (e.g. 'guidance_docs').
        status: Final verdict status.
        reason: Diagnostic explanation for FAIL/SKIP, else None.
    """

    name: str
    status: CheckStatus
    reason: str | None = None


def format_check_summary(outcome: CheckOutcome) -> str:
    """Format a check outcome into a single stdout line.

    Args:
        outcome: The CheckOutcome to format.

    Returns:
        '<name>=<status>' for clean PASS, else '<name>=<status> - <reason>'.
    """
    check_name = outcome.name
    check_status = outcome.status
    check_reason = outcome.reason
    if check_status == "PASS":
        if check_reason is not None and check_reason != "":
            return f"{check_name}={check_status} - {check_reason}"
        return f"{check_name}={check_status}"
    if check_status in ("SKIP", "FAIL"):
        if check_reason is not None and check_reason != "":
            return f"{check_name}={check_status} - {check_reason}"
        return f"{check_name}={check_status} - unknown reason"
    return f"{check_name}={check_status}"


def _extract_error_code(exc: BaseException) -> int | None:
    """Extract a JSON-RPC error code from an exception.

    Args:
        exc: Exception raised by a tool call.

    Returns:
        Integer error code (e.g. -32601) or None when undeterminable.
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


def run_guidance_docs_check(workspace_root: Path | None = None) -> CheckOutcome:
    """Verify TTIC guidance docs in-process via pure helpers.

    Args:
        workspace_root: Repository root; defaults to parents[1] of this module.

    Returns:
        CheckOutcome named 'guidance_docs' (PASS, or FAIL with reason).
    """
    from tests.unit.test_ttic_guidance_docs import (
        check_authoring_guide_languages,
        extract_fixture_advertised_tools,
        has_recommended_non_mandatory_label,
        verify_cited_paths,
    )

    if workspace_root is None:
        workspace_root = Path(__file__).resolve().parents[1]
    issues: list[str] = []
    profile_path = workspace_root / "docs/ttic/baseline-profile.md"
    guide_path = workspace_root / "docs/ttic/authoring-guide.md"
    fixture_py_path = workspace_root / "fixtures/ttic/python/app.py"
    if not profile_path.exists():
        issues.append("baseline-profile.md missing")
    if not guide_path.exists():
        issues.append("authoring-guide.md missing")
    if not fixture_py_path.exists():
        issues.append("fixtures/ttic/python/app.py missing")
    if issues:
        return CheckOutcome(name="guidance_docs", status="FAIL", reason="; ".join(issues))
    profile_text = profile_path.read_text(encoding="utf-8")
    guide_text = guide_path.read_text(encoding="utf-8")
    profile_unresolved = verify_cited_paths(profile_text, repo_root=workspace_root)
    if profile_unresolved:
        issues.append(f"unresolved citations in baseline-profile.md: {profile_unresolved}")
    guide_unresolved = verify_cited_paths(guide_text, repo_root=workspace_root)
    if guide_unresolved:
        issues.append(f"unresolved citations in authoring-guide.md: {guide_unresolved}")
    missing_languages = check_authoring_guide_languages(guide_text)
    if missing_languages:
        issues.append(f"missing language sections: {missing_languages}")
    has_label = has_recommended_non_mandatory_label(profile_text)
    if not has_label:
        issues.append("missing RECOMMENDED / NON-MANDATORY status label in baseline-profile.md")
    fixture_tools = extract_fixture_advertised_tools(fixture_py_path)
    if "echo" not in fixture_tools or "add" not in fixture_tools:
        issues.append("fixture missing required echo/add tools")
    if "echo" not in profile_text or "add" not in profile_text:
        issues.append("baseline profile does not document echo/add tools")
    if issues:
        return CheckOutcome(name="guidance_docs", status="FAIL", reason="; ".join(issues))
    return CheckOutcome(name="guidance_docs", status="PASS", reason=None)


def run_profile_optionality_check(
    workspace_root: Path | None = None, timeout: float = 10.0
) -> CheckOutcome:
    """Verify the Python fixture in none-profile mode over loopback.

    Args:
        workspace_root: Repository root; defaults to parents[1] of this module.
        timeout: Per-call wait budget in seconds.

    Returns:
        CheckOutcome named 'profile_optionality' (PASS, SKIP on -32601, else FAIL).
    """
    from tests.contract.launcher import FixtureLauncher

    if workspace_root is None:
        workspace_root = Path(__file__).resolve().parents[1]
    session_id = "sess-runner-optionality-none"
    fixture_dir = workspace_root / "fixtures/ttic/python"
    if not (fixture_dir / "app.py").exists():
        return CheckOutcome(
            name="profile_optionality",
            status="FAIL",
            reason="fixtures/ttic/python/app.py missing",
        )
    skip_reason: str | None = None
    fail_reason: str | None = None
    with LiveTticEnvironment() as (service, _listener_url, loop):
        endpoint = service.ttic_endpoint(session_id)
        env_vars: dict[str, str] = {
            "TAKETURN_TTIC_URL": endpoint.url,
            "TAKETURN_TTIC_SESSION": session_id,
            "TAKETURN_TTIC_TOKEN": endpoint.reveal_token(),
            "TAKETURN_FIXTURE_PROFILE": "none",
        }
        launcher = FixtureLauncher(timeout_seconds=30.0)
        launch_outcomes: list[Any] = []

        def _launch_and_capture() -> None:
            launch_outcomes.append(launcher.launch_and_reap(fixture_dir, env_vars))

        bg_thread = threading.Thread(target=_launch_and_capture, daemon=True)
        bg_thread.start()
        try:
            handshake = asyncio.run_coroutine_threadsafe(
                service.await_ttic(session_id, timeout_ms=10000), loop
            ).result(timeout=timeout)
            if handshake.protocol_version != "ttic/1":
                fail_reason = f"unexpected protocol version: {handshake.protocol_version}"
            else:
                tool_descriptors = asyncio.run_coroutine_threadsafe(
                    service.list_tools(session_id), loop
                ).result(timeout=timeout)
                tool_names = {t.name for t in tool_descriptors}
                if tool_names != {"echo", "add"}:
                    fail_reason = f"unexpected tools in none mode: {tool_names}"
                else:
                    add_result = asyncio.run_coroutine_threadsafe(
                        service.call(session_id, "add", {"a": 2, "b": 3}), loop
                    ).result(timeout=timeout)
                    if add_result.is_error:
                        fail_reason = f"add(2,3) returned error: {add_result}"
                    elif add_result.structured != {"sum": 5}:
                        fail_reason = f"add(2,3) structured sum mismatch: {add_result.structured}"
        # BLE001 justified: futures surface arbitrary fixture/transport errors as
        # generic Exceptions; classification happens via _extract_error_code below.
        except Exception as exc:  # noqa: BLE001
            err_code = _extract_error_code(exc)
            if err_code == -32601:
                skip_reason = "Python fixture lacks requested capability (-32601 Tool not found)"
            else:
                fail_reason = f"Execution failure: {exc}"
        finally:
            # BLE001 justified: detach is best-effort cleanup; the error is
            # recorded into fail_reason instead of being silently swallowed.
            try:  # noqa: S110
                asyncio.run_coroutine_threadsafe(service.detach(session_id), loop).result(
                    timeout=timeout
                )
            except Exception as detach_exc:  # noqa: BLE001
                if fail_reason is None and skip_reason is None:
                    fail_reason = f"detach failed: {detach_exc}"
            bg_thread.join(timeout=timeout)
            if fail_reason is None and skip_reason is None:
                for outcome in launch_outcomes:
                    returncode = getattr(outcome, "returncode", 0)
                    if returncode != 0:
                        fail_reason = f"fixture exited with returncode {returncode}"
                        break
    if fail_reason is not None:
        return CheckOutcome(name="profile_optionality", status="FAIL", reason=fail_reason)
    if skip_reason is not None:
        return CheckOutcome(name="profile_optionality", status="SKIP", reason=skip_reason)
    return CheckOutcome(name="profile_optionality", status="PASS", reason=None)


def evaluate_all_verdicts(
    matrix_outcomes: Sequence[LifecycleOutcome], check_outcomes: Sequence[CheckOutcome]
) -> tuple[int, list[str]]:
    """Evaluate matrix rows plus supplementary checks into exit code.

    Args:
        matrix_outcomes: The 7-row lifecycle outcomes.
        check_outcomes: Supplementary check outcomes.

    Returns:
        Tuple of exit code (1 iff any FAIL) and failure messages.
    """
    matrix_code, failure_messages = evaluate_matrix_verdicts(matrix_outcomes)
    any_fail = matrix_code != EXIT_SUCCESS
    for check in check_outcomes:
        if check.status == "FAIL":
            any_fail = True
            reason_text = check.reason if check.reason is not None else "unknown error"
            failure_messages.append(f"Check '{check.name}' failed: {reason_text}")
    final_exit_code = EXIT_FAILURE if any_fail else EXIT_SUCCESS
    return (final_exit_code, failure_messages)


def main(
    argv: Sequence[str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    *,
    matrix_runner: Callable[..., Sequence[LifecycleOutcome]] | None = None,
    guidance_checker: Callable[[Path], CheckOutcome] | None = None,
    optionality_checker: Callable[[Path], CheckOutcome] | None = None,
) -> int:
    """CLI entry point for the lifecycle matrix runner.

    Args:
        argv: Command-line args; defaults to sys.argv[1:].
        stdout: Stream for row summaries; defaults to sys.stdout.
        stderr: Stream for error diagnostics; defaults to sys.stderr.
        matrix_runner: Injectable matrix callable; defaults to run_lifecycle_matrix.
        guidance_checker: Injectable guidance check; defaults to run_guidance_docs_check.
        optionality_checker: Injectable optionality check; defaults to run_profile_optionality_check.

    Returns:
        Exit code (0 success, 1 test failure, 2 runner error).
    """
    if stdout is None:
        stdout = sys.stdout
    if stderr is None:
        stderr = sys.stderr
    parser = argparse.ArgumentParser(description="Run the TTIC lifecycle matrix.")
    parser.add_argument(
        "--workspace-root", default=None, help="Repository root anchoring fixtures and docs."
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    parsed_root = Path(args.workspace_root) if args.workspace_root else None
    workspace_arg: Path = (
        parsed_root if parsed_root is not None else Path(__file__).resolve().parents[1]
    )
    effective_matrix_runner = matrix_runner if matrix_runner is not None else run_lifecycle_matrix
    effective_guidance_checker = (
        guidance_checker if guidance_checker is not None else run_guidance_docs_check
    )
    effective_optionality_checker = (
        optionality_checker if optionality_checker is not None else run_profile_optionality_check
    )
    try:
        matrix_outcomes = list(effective_matrix_runner(workspace_root=parsed_root))
        for line in format_all_summaries(matrix_outcomes):
            stdout.write(line + "\n")
        docs_outcome = effective_guidance_checker(workspace_arg)
        stdout.write(format_check_summary(docs_outcome) + "\n")
        opt_outcome = effective_optionality_checker(workspace_arg)
        stdout.write(format_check_summary(opt_outcome) + "\n")
        stdout.flush()
        exit_code, failure_messages = evaluate_all_verdicts(
            matrix_outcomes, [docs_outcome, opt_outcome]
        )
        if exit_code != EXIT_SUCCESS:
            stderr.write("FAIL: Verification runner reported errors in one or more checks:\n")
            for msg in failure_messages:
                stderr.write(f"  - {msg}\n")
            stderr.flush()
        return exit_code
    except Exception as exc:
        stderr.write(f"FATAL: Unhandled runner error: {exc}\n")
        stderr.flush()
        return EXIT_RUNNER_ERROR


if __name__ == "__main__":
    sys.exit(main())
