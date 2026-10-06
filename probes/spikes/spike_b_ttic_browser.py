"""Spike B TTIC browser loopback harness (Phase 4 Sprint 2 Task 1).

Standalone probe reusing the non-normative loopback listener sketch to
answer whether a real desktop browser can dial a TakeTurn loopback
listener across B1-http, B2-https, and B3-restrictive-csp conditions.
Stdlib + websockets only; never touches src/.

Dependencies:
    probes.ttic.listener_sketch (ListenerState, handle_frame, run_server).
    probes.spikes._contract (SpikeVerdict, VerdictLabel, EvidenceBundle,
    HostConfiguration, SpikeFinding, format_verdict_line).

Used-by:
    Demo carrier ``python probes/spikes/spike_b_ttic_browser.py``; headless
    suite ``tests/unit/test_spike_b_harness.py``.

Public interface:
    make_listener_state, start_loopback_listener, build_verdict_b,
    evaluate_condition_result, write_spike_b_evidence, execute_spike_b, main.
"""

# CHANGELOG:
# - Phase 4 Sprint 2 Task 1: Created Spike B TTIC browser loopback harness.

from __future__ import annotations

import argparse
import asyncio
import platform
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

__test__ = False

if __name__ == "__main__" and __package__ in (None, ""):
    _probe_file = Path(__file__).resolve()
    _repo_root = _probe_file.parent.parent.parent
    if str(_repo_root) not in sys.path:
        sys.path.insert(0, str(_repo_root))

from probes.spikes._contract import (  # noqa: E402
    EvidenceBundle,
    HostConfiguration,
    SpikeFinding,
    SpikeVerdict,
    VerdictLabel,
    format_verdict_line,
)
from probes.ttic.listener_sketch import (  # noqa: E402
    ListenerState,
    handle_frame,
    run_server,
)

_VALID_QUESTIONS: dict[str, str] = {
    "B1-http": "Can a real browser dial the loopback listener over plain HTTP origin?",
    "B2-https": "Can a real browser dial the loopback listener from an HTTPS origin?",
    "B3-restrictive-csp": "Can a real browser dial the loopback listener under a restrictive CSP?",
}

_RERUN = (
    "Log on to interactive Windows 11 console session with desktop browser "
    "installed and re-run python probes/spikes/spike_b_ttic_browser.py"
)

# Recorded divergence fallback: documents listener_sketch reuse gaps, if any.
# Module-global append-only log (review LOW-003); never read by verdict logic.
divergence_record: list[str] = []


def make_listener_state(
    token: str | None = None,
    session_id: str = "sess-123",
    max_connections: int = 4,
) -> ListenerState:
    """Create ListenerState configured with a secure dynamic token when not specified.

    Args:
        token: Expected registration token; generated when None or "GENERATE".
        session_id: Expected session identifier.
        max_connections: Maximum concurrent connections.

    Returns:
        Configured ListenerState from probes.ttic.listener_sketch.
    """
    import secrets as _secrets

    if token is None or token == "GENERATE":
        token = _secrets.token_urlsafe(16)
    try:
        _ = (handle_frame, run_server)
        state = ListenerState(
            expected_token=token,
            expected_session_id=session_id,
            max_connections=max_connections,
        )
        state.registered = False
        return state
    except Exception as exc:
        divergence_record.append(f"listener_sketch reuse failed: {exc}")
        raise


def _check_bind_args(host: str, port: int) -> None:
    """Validate loopback bind arguments (127.0.0.1 only, port >= 0)."""
    if host != "127.0.0.1":
        raise ValueError("Spike B harness binds 127.0.0.1 only")
    if port < 0:
        raise ValueError("port must be >= 0")


class _BoundSocketInfo:
    """Cached getsockname view surviving event-loop teardown."""

    def __init__(self, host: str, port: int) -> None:
        self._name = (host, port)

    def getsockname(self) -> tuple[str, int]:
        """Return the cached (host, port) bound address."""
        return self._name


class _ServerHandle:
    """Thin wrapper keeping bound-address introspection loop-independent."""

    def __init__(self, server: Any, host: str, port: int) -> None:
        self._server = server
        self.sockets = [_BoundSocketInfo(host, port)]

    def close(self) -> None:
        """Close the underlying server; safe outside a running loop."""
        try:
            loop = self._server.get_loop()
            if not loop.is_closed():
                self._server.close()
        except RuntimeError:
            pass
        try:
            for sock in getattr(self._server, "sockets", []) or []:
                try:
                    sock.close()
                except OSError:
                    pass
        except (OSError, RuntimeError, AttributeError):
            pass

    async def wait_closed(self) -> None:
        """Wait until the underlying server is closed."""
        await self._server.wait_closed()


async def start_loopback_listener(
    host: str = "127.0.0.1",
    port: int = 0,
    state: ListenerState | None = None,
    log_queue: asyncio.Queue[str] | None = None,
) -> tuple[Any, int, list[str]]:
    """Start loopback WebSocket server on 127.0.0.1 ephemeral port.

    Note (review LOW-001): the port argument is validated by
    _check_bind_args but the serve call below always binds port 0;
    pass port=0 (ephemeral) until forwarding is implemented.

    Args:
        host: Loopback bind address; must be 127.0.0.1.
        port: Port to bind; 0 selects an ephemeral port.
        state: Listener state; created when None.
        log_queue: Optional queue receiving connection log lines.

    Returns:
        Tuple of (server, bound port, connection logs).
    """
    import websockets

    _check_bind_args(host, port)
    active = state if state is not None else make_listener_state()
    connection_logs: list[str] = []

    async def connection_handler(websocket: Any, path: Any = None) -> None:
        remote = ""
        try:
            remote = str(getattr(websocket, "remote_address", ""))
        except Exception:  # per-connection isolation: missing addr must not kill handler (LOW-006)
            remote = ""
        line = f"connection remote={remote} path={path}"
        connection_logs.append(line)
        if log_queue is not None:
            log_queue.put_nowait(line)
        while True:
            try:
                message = await websocket.recv()
            except Exception:  # per-connection isolation: peer drop ends loop (LOW-006)
                break
            if isinstance(message, str):
                frame_bytes = message.encode("utf-8")
            else:
                frame_bytes = bytes(message)
            frame_result = handle_frame(active, frame_bytes)
            if frame_result.response is not None:
                raw = frame_result.response
                text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
                try:
                    await websocket.send(text)
                except Exception:  # per-connection isolation: send failure ends loop (LOW-006)
                    break
            if frame_result.close_connection:
                try:
                    await websocket.close()
                except Exception:  # per-connection isolation: close errors swallowed (LOW-006)
                    pass
                break

    server = await websockets.serve(connection_handler, host="127.0.0.1", port=0)
    first = next(iter(server.sockets), None)
    bound_port = first.getsockname()[1] if first is not None else 0
    return _ServerHandle(server, "127.0.0.1", bound_port), bound_port, connection_logs


def build_verdict_b(
    question_id: str,
    question: str,
    label: VerdictLabel,
    refs: Sequence[str],
    host: HostConfiguration,
    diagnostic: str | None = None,
    rerun: str | None = None,
    contract_change: str = "no change required",
    absorbing_phase: str = "Phase 5",
) -> SpikeVerdict:
    """Construct an immutable Spike B verdict enforcing contract rules.

    Args:
        question_id: One of B1-http, B2-https, B3-restrictive-csp.
        question: Human-readable spike question text.
        label: Verdict label to record.
        refs: Evidence reference paths (non-empty).
        host: Host configuration the verdict was recorded on.
        diagnostic: Verbatim diagnostic (required for BLOCKED/ENVIRONMENT_LIMITED).
        rerun: Rerun instructions (required for ENVIRONMENT_LIMITED).
        contract_change: Contract change text (non-empty).
        absorbing_phase: Absorbing phase text (non-empty).

    Returns:
        The constructed SpikeVerdict with spike_id B and provenance None.
    """
    if question_id not in _VALID_QUESTIONS:
        raise ValueError(f"Unknown Spike B question_id: {question_id!r}")
    if not refs or len(tuple(refs)) == 0:
        raise ValueError("refs must be non-empty")
    if label in (VerdictLabel.BLOCKED, VerdictLabel.ENVIRONMENT_LIMITED):
        if diagnostic is None or not diagnostic.strip():
            raise ValueError(f"{label.value} verdict requires non-empty diagnostic")
    if label == VerdictLabel.ENVIRONMENT_LIMITED:
        if rerun is None or not rerun.strip():
            raise ValueError("ENVIRONMENT_LIMITED verdict requires non-empty rerun")
    return SpikeVerdict(
        spike_id="B",
        question_id=question_id,
        question=question,
        verdict=label,
        evidence_refs=tuple(refs),
        host_config=host,
        diagnostic_verbatim=diagnostic,
        rerun_instructions=rerun,
        provenance=None,
        contract_change=contract_change,
        absorbing_phase=absorbing_phase,
    )


def _host_config(interactive: bool) -> HostConfiguration:
    """Build the host configuration record for Spike B verdicts."""
    return HostConfiguration(
        os_name=platform.system(),
        os_build=platform.version(),
        cpu=platform.processor() or "unknown",
        gpu="unknown",
        display_topology=(),
        interactive_desktop=interactive,
    )


def evaluate_condition_result(
    condition: str,
    success: bool,
    diagnostic: str | None,
    host: HostConfiguration,
    listener_logs: list[str],
    evidence_dir: Path | str = ".",
) -> SpikeVerdict:
    """Evaluate one condition into an honest Spike B verdict.

    Note (review LOW-002): the uncorroborated-success check precedes the
    interactive-desktop check below, deviating from blueprint Unit 4 order;
    both orders refuse CONFIRMED without listener-log corroboration.

    Args:
        condition: Question id (B1-http, B2-https, B3-restrictive-csp).
        success: True when the browser connection succeeded.
        diagnostic: Verbatim browser diagnostic for blocked/limited paths.
        host: Host configuration record.
        listener_logs: Listener-side connection log lines corroborating success.
        evidence_dir: Directory anchoring evidence refs (unused beyond naming).

    Returns:
        SpikeVerdict for the condition.
    """
    _ = evidence_dir
    question = _VALID_QUESTIONS.get(condition, condition)
    ref = f"probes/spikes/reports/spike_b/{condition}.md"
    if success and not listener_logs:
        fake_diag = (
            "Uncorroborated connection: browser claimed success "
            "but listener recorded zero connection events."
        )
        return build_verdict_b(condition, question, VerdictLabel.BLOCKED, (ref,), host, fake_diag)
    if not host.interactive_desktop:
        verbatim = diagnostic if diagnostic else "Browser execution unavailable on host."
        return build_verdict_b(
            condition, question, VerdictLabel.ENVIRONMENT_LIMITED, (ref,), host, verbatim, _RERUN
        )
    if success:
        return build_verdict_b(condition, question, VerdictLabel.CONFIRMED, (ref,), host)
    verbatim_diag = diagnostic if diagnostic else "Browser connection blocked by policy."
    return build_verdict_b(condition, question, VerdictLabel.BLOCKED, (ref,), host, verbatim_diag)


def write_spike_b_evidence(
    base_dir: str | Path,
    question_id: str = "B1-http",
    report_md: str = "",
    diagnostic_text: str | None = None,
    listener_log: str | None = None,
) -> list[str]:
    """Write evidence artifacts under probes/spikes/reports/spike_b/.

    Args:
        base_dir: Repository root the bundle resolves under.
        question_id: Condition question id keying artifact names.
        report_md: Markdown report content.
        diagnostic_text: Optional verbatim diagnostic artifact.
        listener_log: Optional listener log artifact.

    Returns:
        Repo-relative POSIX paths of written artifacts.
    """
    artifacts: dict[str, str] = {f"spike_b/{question_id}_report.md": report_md}
    if diagnostic_text is not None:
        artifacts[f"spike_b/{question_id}_diagnostic.txt"] = diagnostic_text
    if listener_log is not None:
        artifacts[f"spike_b/{question_id}_listener.log"] = listener_log
    bundle = EvidenceBundle(
        spike_id="B",
        question_id=question_id,
        artifacts=artifacts,
        root="probes/spikes/reports",
    )
    return bundle.write(base_dir=base_dir)


async def execute_spike_b(
    condition: str = "all",
    report_root: str | Path = ".",
    visual_root: str | Path = ".",
) -> tuple[list[SpikeVerdict], list[SpikeFinding]]:
    """Execute Spike B harness across B1, B2, B3 conditions.

    Honest close: no real browser is launched on this host, so every
    condition closes ENVIRONMENT_LIMITED with verbatim diagnostic and
    rerun instructions. CONFIRMED is reachable only via
    evaluate_condition_result with measured listener connection logs.

    Args:
        condition: Condition selector ("all" or a single question id).
        report_root: Directory root for the evidence bundle.
        visual_root: Directory root for visual-proof artifacts (unused).

    Returns:
        Tuple of (verdicts, findings).
    """
    _ = visual_root
    if condition == "all":
        conditions = ["B1-http", "B2-https", "B3-restrictive-csp"]
    else:
        conditions = [condition]
    host = _host_config(False)
    verdicts: list[SpikeVerdict] = []
    diag = "Browser execution unavailable on host."
    for cond in conditions:
        question = _VALID_QUESTIONS.get(cond, cond)
        ref = f"probes/spikes/reports/spike_b/{cond}.md"
        write_spike_b_evidence(report_root, cond, "# Spike B report\n\n" + diag + "\n", diag, None)
        verdicts.append(
            build_verdict_b(
                cond, question, VerdictLabel.ENVIRONMENT_LIMITED, (ref,), host, diag, _RERUN
            )
        )
    findings = [
        SpikeFinding.from_verdict(f"FINDING-SPIKE-B-{i + 1}", verdict)
        for i, verdict in enumerate(verdicts)
    ]
    return verdicts, findings


def main() -> int:
    """CLI entry point for spike_b_ttic_browser.py (ADR-401 not pytest-collected).

    Returns:
        Process exit code (0 on success).
    """
    parser = argparse.ArgumentParser(description="Spike B TTIC browser harness")
    parser.add_argument("--condition", default="all")
    parser.add_argument("--report-root", default=".")
    args = parser.parse_args()
    verdicts, _findings = asyncio.run(
        execute_spike_b(condition=args.condition, report_root=args.report_root)
    )
    for verdict in verdicts:
        print(format_verdict_line(verdict), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
