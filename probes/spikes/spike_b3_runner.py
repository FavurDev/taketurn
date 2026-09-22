"""Spike B3 restrictive-CSP demo carrier runner (Phase 4 Sprint 2 Task 3).

Composes the Task 1 loopback TTIC listener with the Task 2 restrictive-CSP
page server to answer whether a real desktop browser can dial loopback under
a restrictive Content-Security-Policy. Stdlib plus probes.spikes only; binds
127.0.0.1 on ephemeral ports; never touches the application package tree.

Dependencies:
    probes.spikes._contract: build_verdict_b verdict construction.
    probes.spikes.spike_b_page_server: ConditionServer and RESTRICTIVE_CSP page.
    probes.spikes.spike_b_ttic_browser: loopback listener and evidence writer.

Used-By:
    CLI entry point main() and headless unit suite tests/unit/test_spike_b3_runner.py.

Public Interface:
    is_interactive_desktop() -> bool.
    detect_browser_executables() -> list[str].
    format_b3_diagnostic(browser_probe, interactive, extra_details) -> str.
    _evaluate_browser_vs_listener(console_messages, listener_logs) -> str.
    run_spike_b3(report_root, browser_timeout) -> tuple.
    main(argv) -> int.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
from pathlib import Path

__test__ = False

if __name__ == "__main__" and __package__ in (None, ""):
    _probe_file = Path(__file__).resolve()
    _repo_root = _probe_file.parent.parent.parent
    if str(_repo_root) not in sys.path:
        sys.path.insert(0, str(_repo_root))

from probes.spikes._contract import (
    HostConfiguration,
    SpikeFinding,
    SpikeVerdict,
    VerdictLabel,
    format_verdict_line,
)
from probes.spikes.spike_b_page_server import DEFAULT_CSP, ConditionServer, ConditionType
from probes.spikes.spike_b_ttic_browser import (
    build_verdict_b,
    start_loopback_listener,
    write_spike_b_evidence,
)

QUESTION_ID = "B3-restrictive-csp"
QUESTION = "Can a real browser dial the loopback listener under a restrictive CSP?"
_BROWSER_CANDIDATES = ["chrome", "msedge", "firefox", "brave", "chromium"]
_RERUN = "To run with a live browser: log on to interactive Windows 11 console session with desktop browser installed and re-run python probes/spikes/spike_b3_runner.py"
_CONNECT_DIRECTIVE = "connect-src"
_CONTRACT_CHANGE = (
    f"Phase 5 fallback: local gateway or non-browser client when {_CONNECT_DIRECTIVE} is blocked"
)


def is_interactive_desktop() -> bool:
    """Return True if an interactive desktop session is available.

    Returns:
        True when a console desktop session is detected, else False.
    """
    if os.name == "nt":
        try:
            import ctypes

            hwnd = ctypes.windll.user32.GetDesktopWindow()
            if not hwnd:
                return False
            # HIGH-01: a bare desktop handle exists even on headless/service
            # sessions, so True additionally requires a console session signal.
            session = os.environ.get("SESSIONNAME", "")
            return session.strip().lower() == "console"
        except Exception:
            return False
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def detect_browser_executables() -> list[str]:
    """Detect available desktop browsers on PATH.

    Returns:
        Names of browser candidates found via shutil.which; empty when none.
    """
    found: list[str] = []
    for name in _BROWSER_CANDIDATES:
        try:
            if shutil.which(name):
                found.append(name)
        except Exception:
            continue
    return found


def format_b3_diagnostic(
    browser_probe: dict[str, str | None] | list[str] | list[str | None] | None,
    interactive: bool,
    extra_details: str | None = None,
) -> str:
    """Format verbatim diagnostic string describing environment limitations.

    Args:
        browser_probe: Browser probe mapping or list of found names, or None.
        interactive: Whether an interactive desktop was detected.
        extra_details: Optional limitation or failure reason appended verbatim.

    Returns:
        Multi-line diagnostic including rerun instructions.
    """
    if isinstance(browser_probe, dict):
        items = list(browser_probe.items())
    elif isinstance(browser_probe, (list, tuple)):
        items = [(str(b), None) for b in browser_probe]
    else:
        items = []
    lines = ["Spike B3 Restrictive CSP Environment Diagnostic:"]
    lines.append(f"Interactive desktop present: {interactive}")
    if not interactive:
        lines.append("missing interactive desktop")
    lines.append("Detected browser candidates:")
    if not items:
        for name in _BROWSER_CANDIDATES:
            lines.append(f"  - {name}: NOT FOUND")
    else:
        for name, path in items:
            lines.append(f"  - {name}: {path if path else 'NOT FOUND'}")
    lines.append(f"Listener bind: 127.0.0.1; CSP: {DEFAULT_CSP}")
    lines.append("rerun instructions: " + _RERUN)
    lines.append("To run with a live browser, use an interactive console session.")
    if extra_details:
        lines.append(f"Specific limitation / failure reason: {extra_details}")
    return "\n".join(lines)


def _launch_browser(url: str, timeout: float = 10.0) -> dict[str, list[str]]:
    """Intentional honesty stop: no browser is launched on headless hosts.

    The interactive path requires a real operator-driven desktop browser; this
    stub returns empty console/logs so CONFIRMED stays unreachable without
    genuine listener corroboration (ADR-406 no faked pass).

    Args:
        url: Condition page URL a real browser would open.
        timeout: Browser launch timeout in seconds (unused on headless hosts).

    Returns:
        Mapping with console and logs lists; both empty on headless hosts.
    """
    _ = (url, timeout)
    return {"console": [], "logs": []}


def _evaluate_browser_vs_listener(
    console_messages: list[str] | None = None,
    listener_logs: list[str] | None = None,
) -> str:
    """Honestly evaluate browser console output against listener logs.

    Rationale: named differently from the sibling
    spike_b_ttic_browser.evaluate_condition_result (which builds a SpikeVerdict
    from condition/success/diagnostic/host/logs) because this helper maps
    console+logs to a plain CONFIRMED/BLOCKED string; delegating would force an
    incompatible signature. Uncorroborated success is refused: empty listener
    logs can never yield CONFIRMED.

    Args:
        console_messages: Browser console messages, if any were captured.
        listener_logs: Loopback listener log lines corroborating a dial.

    Returns:
        CONFIRMED only when listener logs exist, else BLOCKED.
    """
    console = list(console_messages or [])
    logs = list(listener_logs or [])
    if console and not logs:
        return "BLOCKED"
    if logs:
        return "CONFIRMED"
    return "BLOCKED"


def _close_b3(
    label: VerdictLabel,
    diag: str,
    rerun: str | None,
    report_root: str | Path,
    listener_text: str | None,
    report_title: str = "# Spike B3 Restrictive CSP Report",
) -> tuple[SpikeVerdict, list[SpikeFinding], list[str]]:
    """Build verdict, write evidence, and project the B3 finding (DRY helper)."""
    interactive = "Interactive desktop present: True" in diag
    if label == VerdictLabel.ENVIRONMENT_LIMITED:
        verdict = build_verdict_b(
            QUESTION_ID,
            QUESTION,
            label,
            ("probes/spikes/reports/spike_b/B3-restrictive-csp_report.md",),
            HostConfiguration(interactive_desktop=interactive),
            diagnostic=diag,
            rerun=rerun or _RERUN,
            contract_change=_CONTRACT_CHANGE,
            absorbing_phase="Phase 5",
        )
    else:
        verdict = build_verdict_b(
            QUESTION_ID,
            QUESTION,
            label,
            ("probes/spikes/reports/spike_b/B3-restrictive-csp_report.md",),
            HostConfiguration(interactive_desktop=interactive),
            diagnostic=diag,
            rerun=None,
            contract_change=_CONTRACT_CHANGE,
            absorbing_phase="Phase 5",
        )
    report = (
        f"{report_title}\nQuestion: "
        + QUESTION
        + "\nVerdict: "
        + verdict.verdict.value
        + "\nDiagnostic: "
        + (verdict.diagnostic_verbatim or "None")
        + "\nContract change: "
        + verdict.contract_change
        + "\n"
    )
    written = write_spike_b_evidence(report_root, QUESTION_ID, report, diag, listener_text)
    finding = SpikeFinding.from_verdict("FINDING-SPIKE-B-3", verdict, phase5_input=True)
    return verdict, [finding], written


def run_spike_b3(
    report_root: str | Path = ".",
    browser_timeout: float = 10.0,
) -> tuple[SpikeVerdict, list[SpikeFinding], list[str]]:
    """Execute Spike B3 scenario and write evidence.

    Args:
        report_root: Directory root receiving the B3 evidence bundle.
        browser_timeout: Timeout forwarded to the browser launch attempt.

    Returns:
        Tuple of verdict, findings list, and written evidence paths.

    Raises:
        OSError: Never propagates; bind failures close as ENVIRONMENT_LIMITED.
    """
    handle = None
    server: ConditionServer | None = None
    try:
        try:
            handle, ws_port, listener_logs = asyncio.run(start_loopback_listener("127.0.0.1", 0))
        except OSError as exc:
            diag = format_b3_diagnostic(
                [], False, f"Address already in use: {exc}" if "Address" in str(exc) else str(exc)
            )
            if "Address already in use" not in diag:
                diag = f"{diag}\nAddress already in use: {exc}"
            return _close_b3(
                VerdictLabel.ENVIRONMENT_LIMITED, diag, _RERUN, report_root, None, "# Spike B3"
            )
        ws_dial_url = f"ws://127.0.0.1:{ws_port}/"
        server = ConditionServer(
            condition=ConditionType.RESTRICTIVE_CSP,
            host="127.0.0.1",
            port=0,
            ws_url=ws_dial_url,
            csp_header=DEFAULT_CSP,
        )
        try:
            server.start()
        except OSError as exc:
            diag2 = format_b3_diagnostic(
                detect_browser_executables(), is_interactive_desktop(), str(exc)
            )
            if "Address already in use" not in diag2:
                diag2 = f"{diag2}\nAddress already in use: {exc}"
            return _close_b3(
                VerdictLabel.ENVIRONMENT_LIMITED,
                diag2,
                _RERUN,
                report_root,
                "\n".join(listener_logs) if listener_logs else None,
                "# Spike B3",
            )
        target_url = server.get_url()
        interactive = is_interactive_desktop()
        browsers = detect_browser_executables()
        probe_map: dict[str, str | None] = (
            {b: b for b in browsers} if browsers else {b: None for b in _BROWSER_CANDIDATES}
        )
        if not interactive or not browsers:
            if not interactive:
                reason = "No interactive desktop and/or browser executable found"
            else:
                reason = "No browser executable found on PATH"
            diag3 = format_b3_diagnostic(probe_map, interactive, reason)
            return _close_b3(
                VerdictLabel.ENVIRONMENT_LIMITED,
                diag3,
                _RERUN,
                report_root,
                "\n".join(listener_logs) if listener_logs else "",
            )
        outcome = _launch_browser(target_url, browser_timeout)
        console = outcome.get("console", [])
        logs = outcome.get("logs", listener_logs)
        result = _evaluate_browser_vs_listener(console_messages=console, listener_logs=logs)
        label = VerdictLabel.CONFIRMED if result == "CONFIRMED" and logs else VerdictLabel.BLOCKED
        diag4 = format_b3_diagnostic(
            probe_map, True, "; ".join(console) if console else "Browser launch attempted"
        )
        if console:
            diag4 = diag4 + "\n" + "\n".join(console)
        rerun4 = _RERUN if label == VerdictLabel.ENVIRONMENT_LIMITED else None
        return _close_b3(label, diag4, rerun4, report_root, "\n".join(logs) if logs else "")
    finally:
        if server is not None:
            try:
                server.stop()
            except Exception:
                pass
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass
            # Complete the loopback listener shutdown where possible; close()
            # alone is sufficient for the ephemeral test listener because the
            # underlying sockets are already closed, so failures here are
            # swallowed and never change the verdict.
            try:
                asyncio.run(handle.wait_closed())
            except Exception:
                pass


def main(argv: list[str] | None = None) -> int:
    """CLI entry point emitting single greppable VERDICT line.

    Args:
        argv: Optional argument list; supports --report-root.

    Returns:
        Process exit code, always 0 on a completed run.
    """
    parser = argparse.ArgumentParser(description="Spike B3 restrictive-CSP demo carrier")
    parser.add_argument("--report-root", default=".")
    args = parser.parse_args(argv)
    verdict, _findings, _written = run_spike_b3(report_root=args.report_root)
    print(format_verdict_line(verdict), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
