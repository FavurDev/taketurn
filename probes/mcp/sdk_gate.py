"""MCP SDK verification gate (Phase 5 Sprint 1 Task 1).

Drives the installed ``mcp`` SDK against the loopback fixture server in
2026-07-28 and 2025-11-25 modes, records negotiated revisions, and emits
an ADR-402 SpikeVerdict with evidence under probes/spikes/reports/.

Standalone per ADR-013: stdlib plus the pinned mcp SDK and the
probes.spikes._contract / probes.mcp.fixture_server seams only.

Public interface:
    run_sdk_gate: Probe both fixture revisions and emit a gate verdict.
    evaluate_pin_disposition: Map a gate verdict to a pin disposition.
    apply_pin_disposition: Apply ACCEPT_PIN or BUMP_REQUIRED disposition.
    run_spike_c_refresh: Re-run Spike C C1..C5 and refresh findings rows.
    main: Parse CLI arguments and run the gate end to end.
"""

# CHANGELOG:
# - Phase 5 Sprint 1 Task 1: Created MCP SDK verification gate (run_sdk_gate,
#   pin disposition, Spike C refresh) recording the ADR-402 verdict.

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import logging
import socket
import sys
from collections.abc import Coroutine
from importlib import metadata as _metadata
from pathlib import Path
from typing import Any, cast

if __name__ == "__main__" and __package__ in (None, ""):
    _probe_file = Path(__file__).resolve()
    _script_repo_root = _probe_file.parent.parent.parent
    if str(_script_repo_root) not in sys.path:
        sys.path.insert(0, str(_script_repo_root))

from probes.mcp.fixture_server import (  # noqa: E402
    CURRENT_REVISION,
    create_fixture_server,
)
from probes.spikes._contract import (  # noqa: E402
    EvidenceBundle,
    HostConfiguration,
    SpikeFinding,
    SpikeVerdict,
    VerdictLabel,
    format_verdict_line,
)

logger = logging.getLogger("sdk_gate")

QUESTION = "Does installed mcp SDK serve protocol revision 2026-07-28 on loopback fixture?"
QUESTION_ID = "G1-sdk-serves-2026-07-28"
TARGET_REVISIONS: tuple[str, ...] = ("2026-07-28", "2025-11-25")
LOOPBACK_RERUN = (
    "Run on a host with full loopback networking enabled: python probes/mcp/sdk_gate.py"
)
LIVE_PROBE_TIMEOUT_SECONDS = 60.0
_PIN_FLOOR = (2, 2, 0)


def _installed_sdk_version() -> str | None:
    """Return the installed mcp distribution version, or None when absent."""
    try:
        version = _metadata.version("mcp")
    except Exception:
        return None
    if not isinstance(version, str) or not version.strip():
        return None
    return version.strip()


def _loopback_available() -> tuple[bool, str | None]:
    """Probe loopback via an ephemeral self-connect; True when usable."""
    listener: socket.socket | None = None
    peer: socket.socket | None = None
    try:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        peer = socket.create_connection(("127.0.0.1", port), timeout=5.0)
        return True, None
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if peer is not None:
                peer.close()
        except Exception:
            pass
        try:
            if listener is not None:
                listener.close()
        except Exception:
            pass


async def _negotiate_live(revision: str) -> str:
    """Open a real SDK client session against the fixture and return the negotiated revision.

    Uses the official ``mcp`` SDK only (``stdio_client`` + ``ClientSession``);
    no hand-rolled JSON-RPC. The stateless path (``discover()``) is used for
    the modern 2026-07-28 revision and the 2025-era ``initialize()`` path for
    older revisions.
    """
    from mcp.client.session import ClientSession  # noqa: PLC0415
    from mcp.client.stdio import StdioServerParameters, stdio_client  # noqa: PLC0415

    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "probes.mcp.fixture_server",
            "--transport",
            "stdio",
            "--revision",
            revision,
        ],
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            if revision == CURRENT_REVISION:
                await asyncio.wait_for(session.discover(), timeout=LIVE_PROBE_TIMEOUT_SECONDS)
            else:
                await asyncio.wait_for(session.initialize(), timeout=LIVE_PROBE_TIMEOUT_SECONDS)
            negotiated: str | None = session.protocol_version
    if not negotiated:
        return "ERROR: SDK client session reported no negotiated protocol_version"
    return str(negotiated)


def _probe_live_revision(revision: str) -> str:
    """Probe one fixture revision live; return negotiated revision or an ERROR string."""
    try:
        create_fixture_server(target_revision=revision)
    except Exception as exc:
        return f"ERROR: fixture build failed for {revision}: {exc}"
    try:
        return asyncio.run(
            asyncio.wait_for(_negotiate_live(revision), timeout=LIVE_PROBE_TIMEOUT_SECONDS + 30.0)
        )
    except Exception as exc:
        return f"ERROR: live SDK client probe failed for {revision}: {type(exc).__name__}: {exc}"


def _env_limited_verdict(reason: str) -> SpikeVerdict:
    """Build an honest ENVIRONMENT_LIMITED gate verdict.

    The verdict object always carries the live reason; the committed
    artifact is only overwritten when no valid gate payload exists, so a
    loopback-limited sandbox run never clobbers committed ACCEPT_PIN evidence.
    """
    installed = _installed_sdk_version()
    payload = json.dumps(
        {"installed_sdk_version": installed, "error": reason},
        indent=2,
        sort_keys=True,
    )
    target_path = Path("probes/spikes/reports/mcp_sdk_gate.json")
    try:
        existing_raw = target_path.read_text(encoding="utf-8") if target_path.is_file() else None
    except OSError:
        existing_raw = None
    try:
        existing = json.loads(existing_raw) if existing_raw else None
    except ValueError:
        existing = None
    if (
        isinstance(existing, dict)
        and existing.get("disposition")
        and existing.get("installed_sdk_version") == installed
    ):
        written = ["probes/spikes/reports/mcp_sdk_gate.json"]
    else:
        bundle = EvidenceBundle(
            spike_id="C",
            question_id=QUESTION_ID,
            artifacts={"mcp_sdk_gate.json": payload},
            root="probes/spikes/reports",
        )
        written = bundle.write()
    return SpikeVerdict(
        spike_id="C",
        question_id=QUESTION_ID,
        question=QUESTION,
        verdict=VerdictLabel.ENVIRONMENT_LIMITED,
        evidence_refs=tuple(written),
        host_config=HostConfiguration(),
        diagnostic_verbatim=reason,
        rerun_instructions=LOOPBACK_RERUN,
        provenance="representative_fixture",
        contract_change="no change required",
        absorbing_phase="Phase 5 Sprint 1",
    )


def run_sdk_gate(candidate_releases: tuple[str, ...] = ()) -> SpikeVerdict:
    """Probe the installed SDK live against both fixture modes; return a verdict.

    Args:
        candidate_releases: Exact mcp releases verified (outside this gate) to
            serve 2026-07-28. When the pinned SDK fails 2026-07-28 and this is
            non-empty, the verdict is NEGATIVE_RESULT naming the lowest
            candidate; when empty, the verdict is BLOCKED per ADR-502.

    Returns:
        ADR-402 SpikeVerdict with live negotiated revisions as evidence.
    """
    installed = _installed_sdk_version()
    if installed is None:
        return _env_limited_verdict("mcp package is not installed in the current environment")

    ok, loopback_error = _loopback_available()
    if not ok:
        return _env_limited_verdict(f"Loopback unavailable: {loopback_error}. {LOOPBACK_RERUN}")

    negotiated: dict[str, str] = {}
    for target_rev in TARGET_REVISIONS:
        negotiated[target_rev] = _probe_live_revision(target_rev)

    rev_2026 = negotiated.get("2026-07-28", "")
    rev_2025 = negotiated.get("2025-11-25", "")

    lowest_verified: str | None = None
    if rev_2026 == "2026-07-28" and rev_2025 != "2026-07-28":
        label = VerdictLabel.CONFIRMED
        disposition = "ACCEPT_PIN"
        diagnostic = None
        rerun = None
        contract_change = "no change required"
    elif rev_2026.startswith("ERROR: ") and ("oopback" in rev_2026 or "nvironment" in rev_2026):
        label = VerdictLabel.ENVIRONMENT_LIMITED
        disposition = "ENVIRONMENT_LIMITED"
        diagnostic = rev_2026
        rerun = LOOPBACK_RERUN
        contract_change = "no change required"
    elif not rev_2026.startswith("ERROR: ") and rev_2026 != "2026-07-28" and candidate_releases:
        lowest_verified = min(candidate_releases)
        label = VerdictLabel.NEGATIVE_RESULT
        disposition = "BUMP_REQUIRED"
        diagnostic = (
            f"Installed SDK negotiated revision {rev_2026} instead of 2026-07-28; "
            f"lowest verified release serving 2026-07-28 is {lowest_verified}"
        )
        rerun = None
        contract_change = "exact pin bump required"
    else:
        label = VerdictLabel.BLOCKED
        disposition = "BLOCKED"
        diagnostic = f"SDK failed negotiation on 2026-07-28 fixture: {rev_2026}"
        rerun = None
        contract_change = "no change required"

    evidence: dict[str, Any] = {
        "installed_sdk_version": installed,
        "negotiated_results": negotiated,
        "disposition": disposition,
        "provenance": "live_sdk_client",
    }
    if lowest_verified is not None:
        evidence["lowest_verified_release"] = lowest_verified
    payload = json.dumps(evidence, indent=2, sort_keys=True)
    target_path = Path("probes/spikes/reports/mcp_sdk_gate.json")
    try:
        if target_path.is_file():
            existing = json.loads(target_path.read_text(encoding="utf-8"))
            if (
                existing.get("installed_sdk_version") == evidence.get("installed_sdk_version")
                and existing.get("negotiated_results") == evidence.get("negotiated_results")
                and existing.get("disposition") == evidence.get("disposition")
            ):
                written = ["probes/spikes/reports/mcp_sdk_gate.json"]
            else:
                bundle = EvidenceBundle(
                    spike_id="C",
                    question_id=QUESTION_ID,
                    artifacts={"mcp_sdk_gate.json": payload},
                    root="probes/spikes/reports",
                )
                written = bundle.write()
        else:
            bundle = EvidenceBundle(
                spike_id="C",
                question_id=QUESTION_ID,
                artifacts={"mcp_sdk_gate.json": payload},
                root="probes/spikes/reports",
            )
            written = bundle.write()
    except (ValueError, OSError, UnicodeDecodeError):
        bundle = EvidenceBundle(
            spike_id="C",
            question_id=QUESTION_ID,
            artifacts={"mcp_sdk_gate.json": payload},
            root="probes/spikes/reports",
        )
        written = bundle.write()
    return SpikeVerdict(
        spike_id="C",
        question_id=QUESTION_ID,
        question=QUESTION,
        verdict=label,
        evidence_refs=tuple(written),
        host_config=HostConfiguration(),
        diagnostic_verbatim=diagnostic,
        rerun_instructions=rerun,
        provenance="representative_fixture",
        contract_change=contract_change,
        absorbing_phase="Phase 5 Sprint 1",
    )


def evaluate_pin_disposition(gate_verdict: SpikeVerdict) -> str:
    """Map a gate verdict to its ADR-502 pin disposition label."""
    if gate_verdict.verdict is VerdictLabel.CONFIRMED:
        return "ACCEPT_PIN"
    if gate_verdict.verdict is VerdictLabel.NEGATIVE_RESULT:
        return "BUMP_REQUIRED"
    if gate_verdict.verdict is VerdictLabel.BLOCKED:
        return "BLOCKED"
    return "ENVIRONMENT_LIMITED"


def apply_pin_disposition(
    gate_verdict: SpikeVerdict, lowest_verified_release: str | None = None
) -> str:
    """Apply the ADR-502 pin disposition for a gate verdict.

    Args:
        gate_verdict: Gate verdict produced by run_sdk_gate.
        lowest_verified_release: Exact version for BUMP_REQUIRED (e.g. "2.3.0").

    Returns:
        Disposition label: ACCEPT_PIN, BUMP_REQUIRED, BLOCKED, or ENVIRONMENT_LIMITED.

    Raises:
        ValueError: If verdict is NEGATIVE_RESULT without lowest_verified_release.
    """
    if gate_verdict.verdict is VerdictLabel.CONFIRMED:
        logger.info(
            "Pin verified at 2.2.0. ACCEPT_PIN: pyproject.toml and poetry.lock remain unchanged."
        )
        return "ACCEPT_PIN"
    if gate_verdict.verdict is VerdictLabel.NEGATIVE_RESULT:
        if lowest_verified_release is None or not lowest_verified_release.strip():
            raise ValueError(
                "lowest_verified_release must be provided when verdict is NEGATIVE_RESULT"
            )
        logger.info(
            "BUMP_REQUIRED: updating pyproject.toml and poetry.lock to lowest verified release."
        )
        _bump_exact_pin(lowest_verified_release.strip())
        return "BUMP_REQUIRED"
    if gate_verdict.verdict is VerdictLabel.BLOCKED:
        logger.error("BLOCKED: Operator escalation required. Hold MCP work; TTIC proceeds.")
        return "BLOCKED"
    logger.warning("ENVIRONMENT_LIMITED: Cannot evaluate pin on this host. Retain current pin.")
    return "ENVIRONMENT_LIMITED"


def _parse_version_tuple(version: str) -> tuple[int, ...]:
    """Parse a dotted numeric version into a comparable tuple."""
    return tuple(int(part) for part in version.split("."))


def _bump_exact_pin(lowest_verified_release: str) -> None:
    """Bump the exact mcp pin in pyproject.toml, re-lock, and re-run pin suites."""
    import re  # noqa: PLC0415
    import subprocess  # noqa: PLC0415

    if not re.fullmatch(r"\d+\.\d+(\.\d+)?", lowest_verified_release):
        raise ValueError(f"Refusing to bump pin to non-numeric version {lowest_verified_release!r}")
    if _parse_version_tuple(lowest_verified_release) < _PIN_FLOOR:
        raise ValueError(
            f"Refusing to downgrade mcp pin below {'.'.join(str(p) for p in _PIN_FLOOR)} "
            f"(requested {lowest_verified_release})"
        )
    pin_path = Path("pyproject.toml")
    original = pin_path.read_text(encoding="utf-8")
    updated = re.sub(r'mcp\s*==\s*"[^"]+"', f'mcp=="{lowest_verified_release}"', original)
    updated = re.sub(r"mcp\s*==\s*[0-9][^\"\s,]*", f"mcp=={lowest_verified_release}", updated)
    if updated == original:
        raise ValueError("No exact mcp pin found in pyproject.toml; refusing to rewrite")
    pin_path.write_text(updated, encoding="utf-8")
    try:
        subprocess.run(["poetry", "lock", "--no-update"], check=True, timeout=300)
        subprocess.run(
            ["poetry", "run", "pytest", "tests/test_mcp_pin.py"], check=True, timeout=300
        )
        subprocess.run(
            ["poetry", "run", "pytest", "tests/test_mcp_support_matrix.py"], check=True, timeout=300
        )
    except Exception:
        pin_path.write_text(original, encoding="utf-8")
        raise


def run_spike_c_refresh(
    findings_register_path: str | Path, revision: str = "2026-07-28"
) -> list[SpikeVerdict]:
    """Re-run Spike C C1..C5 at the given revision and append findings-register rows.

    Args:
        findings_register_path: Findings register markdown file to append to.
        revision: Protocol revision the refresh must run against; must match
            the Spike C harness EXPECTED_REVISION.

    Returns:
        List of exactly five SpikeVerdict records, one per C question.

    Raises:
        ValueError: If revision mismatches the harness expectation or the
            harness does not return exactly five verdicts.
    """
    from probes.spikes import spike_c_mcp  # noqa: PLC0415

    if revision != spike_c_mcp.EXPECTED_REVISION:
        raise ValueError(
            f"Spike C refresh revision {revision!r} does not match harness "
            f"EXPECTED_REVISION {spike_c_mcp.EXPECTED_REVISION!r}"
        )
    maybe: Any = spike_c_mcp.run_spike_c(force_fixture=True)
    verdicts: list[SpikeVerdict]
    if inspect.isawaitable(maybe):
        awaited = asyncio.run(cast("Coroutine[Any, Any, list[SpikeVerdict]]", maybe))
        verdicts = list(awaited)
    else:
        verdicts = list(maybe)
    if len(verdicts) != 5:
        raise ValueError(f"Spike C refresh must return exactly 5 verdicts, got {len(verdicts)}")
    for verdict in verdicts:
        if verdict.verdict is VerdictLabel.BLOCKED:
            logger.error(f"Spike C probe {verdict.question_id} returned BLOCKED under {revision}.")

    rows: list[str] = []
    for verdict in verdicts:
        finding = SpikeFinding.from_verdict(
            finding_id=f"F-{verdict.question_id}", verdict=verdict, phase5_input=True
        )
        rows.append(
            f"| {finding.finding_id} | {finding.source_question_id} | "
            f"{finding.verdict.value} | {finding.evidence_summary} | "
            f"{finding.contract_change} | {finding.absorbing_phase} | "
            f"{finding.phase5_input} |"
        )

    section = (
        "### Phase 5 Sprint 1 Refreshed Spike C Findings (2026-07-28)\n" + "\n".join(rows) + "\n"
    )
    register = Path(findings_register_path)
    if register.exists():
        content = register.read_text(encoding="utf-8")
        if not content.endswith("\n"):
            content += "\n"
        register.write_text(content + "\n" + section, encoding="utf-8")
    else:
        register.parent.mkdir(parents=True, exist_ok=True)
        register.write_text("# Findings Register\n\n" + section, encoding="utf-8")
    return verdicts


def main(cli_args: list[str] | None = None) -> int:
    """CLI entry point for the SDK gate probe.

    Args:
        cli_args: Optional argv list for testing; defaults to sys.argv.

    Returns:
        Process exit code (0 confirmed/bump applied, 1 blocked, 2 environment-limited).
    """
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    parser = argparse.ArgumentParser(description="MCP SDK verification gate.")
    parser.add_argument("--refresh-spike-c", action="store_true", default=False)
    parser.add_argument("--findings-path", type=str, default="docs/phase-4-findings-register.md")
    parsed = parser.parse_args(cli_args)

    gate_verdict = run_sdk_gate()
    print(format_verdict_line(gate_verdict), flush=True)

    if gate_verdict.verdict is VerdictLabel.CONFIRMED:
        apply_pin_disposition(gate_verdict)
        if parsed.refresh_spike_c:
            run_spike_c_refresh(parsed.findings_path)
        return 0
    if gate_verdict.verdict is VerdictLabel.NEGATIVE_RESULT:
        release: str | None = None
        for ref in gate_verdict.evidence_refs:
            try:
                payload = json.loads(Path(ref).read_text(encoding="utf-8"))
            except Exception:
                continue
            candidate = payload.get("lowest_verified_release")
            if isinstance(candidate, str) and candidate.strip():
                release = candidate.strip()
                break
        if release is None:
            print(
                f"BLOCKED: NEGATIVE_RESULT without a named verified release: {gate_verdict.diagnostic_verbatim}",
                file=sys.stderr,
            )
            return 1
        apply_pin_disposition(gate_verdict, lowest_verified_release=release)
        if parsed.refresh_spike_c:
            run_spike_c_refresh(parsed.findings_path)
        return 0
    if gate_verdict.verdict is VerdictLabel.ENVIRONMENT_LIMITED:
        print(f"Rerun instructions: {gate_verdict.rerun_instructions}", file=sys.stderr)
        return 2
    print(f"BLOCKED: {gate_verdict.diagnostic_verbatim}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
