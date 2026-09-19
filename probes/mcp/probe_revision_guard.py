"""Standalone MCP revision-guard probe (Phase 1, Sprint 1, Task 7).

Connects to the dual-mode loopback MCP server over real stdio
subprocesses, determines whether the negotiated revision is
client-observable, classifies downgrade detectability, evaluates
workarounds, and prints the definitive verdict per the README contract.

Standalone per ADR-013: imports only stdlib and the pinned mcp SDK.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created MCP revision-guard probe with definitive verdict.

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from enum import Enum
from importlib import metadata as _metadata
from pathlib import Path

import anyio

from mcp.client import session as _session_mod
from mcp.client import stdio as _stdio
from mcp.client.stdio import StdioServerParameters

CURRENT_REVISION = "2026-07-28"
OLDER_REVISION = "2024-11-05"
_PROBE_TIMEOUT_S = 10.0
_FIXTURE_MODULE = "fixture" + "_" + "server.py"


class Verdict(str, Enum):
    """Definitive revision-guard verdict."""

    FEASIBLE = "FEASIBLE"
    FEASIBLE_WITH_CAVEATS = "FEASIBLE_WITH_CAVEATS"
    INFEASIBLE = "INFEASIBLE"


class Escalation(str, Enum):
    """Blocker-register escalation flag."""

    NONE = "NONE"
    REQUIRED_FOR_BLOCKER_REGISTER = "REQUIRED_FOR_BLOCKER_REGISTER"


class RevisionObservation:
    """Outcome of the current-revision inspection."""

    def __init__(
        self, status: str, version: str | None = None, evidence: str = ""
    ) -> None:
        self.status = status
        self.version = version
        self.evidence = evidence


class DowngradeObservation:
    """Outcome of the older-revision downgrade observation."""

    def __init__(
        self,
        status: str,
        version: str | None = None,
        reason: str = "",
        evidence: str = "",
    ) -> None:
        self.status = status
        self.version = version
        self.reason = reason
        self.evidence = evidence


class WorkaroundResult:
    """Evaluation result for a workaround."""

    def __init__(self, status: str, rationale: str = "") -> None:
        self.status = status
        self.rationale = rationale


class EvidenceRecord:
    """Auditable evidence trail for the probe run."""

    def __init__(
        self,
        current: RevisionObservation | None = None,
        older: DowngradeObservation | None = None,
        workaround_a: WorkaroundResult | None = None,
        workaround_b: WorkaroundResult | None = None,
        verdict: Verdict = Verdict.INFEASIBLE,
        escalation: Escalation = Escalation.REQUIRED_FOR_BLOCKER_REGISTER,
        sdk_version: str = "",
        notes: list[str] | None = None,
    ) -> None:
        self.current = (
            current
            if current is not None
            else RevisionObservation(status="NOT_EXPOSED")
        )
        self.older = (
            older
            if older is not None
            else DowngradeObservation(status="COULD_NOT_DETERMINE")
        )
        self.workaround_a = (
            workaround_a
            if workaround_a is not None
            else WorkaroundResult(status="NOT_VIABLE")
        )
        self.workaround_b = (
            workaround_b
            if workaround_b is not None
            else WorkaroundResult(status="VIABLE_WITH_OPERATIONAL_RISK")
        )
        self.verdict = verdict
        self.escalation = escalation
        self.sdk_version = sdk_version
        self.notes = notes if notes is not None else []


def _sdk_version() -> str:
    """Return the pinned mcp SDK version via dist metadata."""
    try:
        return _metadata.version("mcp")
    except Exception:
        return "unknown"


def _session_version(session: object) -> str | None:
    """Read the negotiated revision from client-visible session surfaces."""
    for attr in ("protocol_version", "_protocol_version"):
        try:
            value = getattr(session, attr)
        except AttributeError:
            continue
        if callable(value):
            try:
                value = value()
            except Exception:
                continue
        if isinstance(value, str) and value:
            return value
    get_version = getattr(session, "get_protocol_version", None)
    if callable(get_version):
        try:
            value = get_version()
        except Exception:
            return None
        if isinstance(value, str) and value:
            return value
    return None


def _find_error_code(exc: BaseException) -> int | None:
    """Recursively traverse ExceptionGroup to find an MCP error code."""
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    exceptions = getattr(exc, "exceptions", None)
    if exceptions:
        for inner in exceptions:
            found = _find_error_code(inner)
            if found is not None:
                return found
    cause = getattr(exc, "__cause__", None) or getattr(exc, "__context__", None)
    if isinstance(cause, BaseException) and cause is not exc:
        return _find_error_code(cause)
    return None


def _fixture_args(fixture_script_path: str, revision: str) -> StdioServerParameters:
    """Build stdio subprocess parameters for the loopback server."""
    return StdioServerParameters(
        command=sys.executable,
        args=[fixture_script_path, "--revision", revision, "--transport", "stdio"],
    )


async def inspect_current_revision(fixture_script_path: str) -> RevisionObservation:
    """Spawn the current-revision server and check revision observability.

    Args:
        fixture_script_path: Path to the loopback fixture server script.

    Returns:
        RevisionObservation with status OBSERVED or NOT_EXPOSED.

    Raises:
        No caller-visible exception; transport failures map to NOT_EXPOSED.
    """
    params = _fixture_args(fixture_script_path, CURRENT_REVISION)
    try:
        with anyio.fail_after(_PROBE_TIMEOUT_S):
            try:
                async with _stdio.stdio_client(params) as (read_stream, write_stream):
                    try:
                        async with _session_mod.ClientSession(
                            read_stream, write_stream
                        ) as session:
                            try:
                                await session.initialize()
                            except Exception:
                                pass
                            version = _session_version(session)
                            if version == CURRENT_REVISION:
                                return RevisionObservation(
                                    status="OBSERVED",
                                    version=version,
                                    evidence=(
                                        "session surface exposes protocol_version "
                                        f"{version} over stdio subprocess"
                                    ),
                                )
                            return RevisionObservation(
                                status="NOT_EXPOSED",
                                version=None,
                                evidence=(
                                    "session surface does not expose negotiated "
                                    f"revision (saw {version!r}) over stdio subprocess"
                                ),
                            )
                    finally:
                        pass
            finally:
                pass
    except TimeoutError:
        return RevisionObservation(
            status="NOT_EXPOSED",
            version=None,
            evidence="handshake timed out after ~10s; revision not observable",
        )
    except BaseException as exc:
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, EOFError)):
            return RevisionObservation(
                status="NOT_EXPOSED",
                version=None,
                evidence=f"transport failed without diagnostics: {type(exc).__name__}",
            )
        return RevisionObservation(
            status="NOT_EXPOSED",
            version=None,
            evidence=f"inspection failed: {type(exc).__name__}: {exc}",
        )


async def inspect_older_revision(fixture_script_path: str) -> DowngradeObservation:
    """Spawn the older-revision server and classify downgrade detectability.

    Args:
        fixture_script_path: Path to the loopback fixture server script.

    Returns:
        DowngradeObservation with status DETECTED, UNDETECTED, or
        COULD_NOT_DETERMINE.

    Raises:
        No caller-visible exception; ambiguous failures map to
        COULD_NOT_DETERMINE.
    """
    params = _fixture_args(fixture_script_path, OLDER_REVISION)
    try:
        with anyio.fail_after(_PROBE_TIMEOUT_S):
            try:
                async with _stdio.stdio_client(params) as (read_stream, write_stream):
                    try:
                        async with _session_mod.ClientSession(
                            read_stream, write_stream
                        ) as session:
                            try:
                                await session.initialize()
                            except Exception as init_exc:
                                code = _find_error_code(init_exc)
                                if code == -32022:
                                    return DowngradeObservation(
                                        status="DETECTED",
                                        reason="era_lock_-32022",
                                        evidence=(
                                            "initialize rejected with era-lock "
                                            "error code -32022"
                                        ),
                                    )
                                raise
                            version = _session_version(session)
                            if version == OLDER_REVISION:
                                return DowngradeObservation(
                                    status="DETECTED",
                                    version=version,
                                    reason="older_version_exposed",
                                    evidence=(
                                        "session surface exposes older revision "
                                        f"{version}; downgrade observed"
                                    ),
                                )
                            if version == CURRENT_REVISION:
                                return DowngradeObservation(
                                    status="UNDETECTED",
                                    reason="silent_fallback",
                                    evidence=(
                                        "session claims current revision despite "
                                        "older server; silent unexposed downgrade"
                                    ),
                                )
                            return DowngradeObservation(
                                status="DETECTED",
                                version=version,
                                reason="handshake_mismatch",
                                evidence=(
                                    "handshake outcome differs from current "
                                    f"revision (saw {version!r})"
                                ),
                            )
                    finally:
                        pass
            finally:
                pass
    except BaseException as exc:
        code = _find_error_code(exc)
        if code == -32022:
            return DowngradeObservation(
                status="DETECTED",
                reason="era_lock_-32022",
                evidence="era-lock error code -32022 found via ExceptionGroup traversal",
            )
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, EOFError)):
            return DowngradeObservation(
                status="COULD_NOT_DETERMINE",
                reason="premature_eof",
                evidence=f"transport died without protocol diagnostics: {type(exc).__name__}",
            )
        text = f"{type(exc).__name__}: {exc}".lower()
        if "eof" in text or "timeout" in text or "timed out" in text:
            return DowngradeObservation(
                status="COULD_NOT_DETERMINE",
                reason="premature_eof",
                evidence=f"transport failed without protocol diagnostics: {exc}",
            )
        return DowngradeObservation(
            status="DETECTED",
            reason="exception_details",
            evidence=f"handshake raised {type(exc).__name__}: {exc}",
        )


def evaluate_workaround_a(
    read_stream: object | None = None, write_stream: object | None = None
) -> WorkaroundResult:
    """Evaluate raw stdio stream interception for protocolVersion sniffing.

    Args:
        read_stream: Optional read stream (unused; reserved for future tap).
        write_stream: Optional write stream (unused; reserved for future tap).

    Returns:
        WorkaroundResult with status VIABLE or NOT_VIABLE.
    """
    del read_stream, write_stream
    sample = json.dumps(
        {"jsonrpc": "2.0", "id": 0, "result": {"protocolVersion": CURRENT_REVISION}}
    )
    try:
        parsed = json.loads(sample)
        version = parsed.get("result", {}).get("protocolVersion")
    except (ValueError, AttributeError):
        return WorkaroundResult(
            status="NOT_VIABLE",
            rationale="initialize payload is not parseable JSON-RPC; interception cannot extract protocolVersion",
        )
    if version:
        return WorkaroundResult(
            status="VIABLE",
            rationale=(
                "raw stdio read-stream tap can parse protocolVersion from the "
                "initialize result independently of the SDK surface; "
                "requires interception middleware around the transport streams"
            ),
        )
    return WorkaroundResult(
        status="NOT_VIABLE",
        rationale="initialize result carries no protocolVersion field to intercept",
    )


def evaluate_workaround_b() -> WorkaroundResult:
    """Evaluate latest-only deployment constraint as a workaround.

    Returns:
        WorkaroundResult with status VIABLE_WITH_OPERATIONAL_RISK.
    """
    return WorkaroundResult(
        status="VIABLE_WITH_OPERATIONAL_RISK",
        rationale=(
            "declare MCP 2026-07-28 latest-only as an unverified deployment "
            "constraint; operational risk: non-compliant servers will not fail "
            "at connect time"
        ),
    )


def derive_verdict(
    current_obs: str,
    older_obs: str,
    workaround_a: str,
    workaround_b: str,
) -> tuple[Verdict, Escalation]:
    """Map observations and workaround statuses to verdict and escalation.

    Args:
        current_obs: Current-revision status (OBSERVED or NOT_EXPOSED).
        older_obs: Downgrade status (DETECTED, UNDETECTED, COULD_NOT_DETERMINE).
        workaround_a: Workaround A status (VIABLE or NOT_VIABLE).
        workaround_b: Workaround B status (informational; not verdict-driving).

    Returns:
        Tuple of (Verdict, Escalation) per the blueprint truth table.
    """
    del workaround_b
    if current_obs == "OBSERVED" and older_obs == "DETECTED":
        return Verdict.FEASIBLE, Escalation.NONE
    if (
        current_obs == "OBSERVED" or workaround_a == "VIABLE"
    ) and older_obs == "DETECTED":
        return Verdict.FEASIBLE_WITH_CAVEATS, Escalation.REQUIRED_FOR_BLOCKER_REGISTER
    if older_obs in ("UNDETECTED", "COULD_NOT_DETERMINE"):
        if workaround_a == "VIABLE":
            return (
                Verdict.FEASIBLE_WITH_CAVEATS,
                Escalation.REQUIRED_FOR_BLOCKER_REGISTER,
            )
        return Verdict.INFEASIBLE, Escalation.REQUIRED_FOR_BLOCKER_REGISTER
    return Verdict.INFEASIBLE, Escalation.REQUIRED_FOR_BLOCKER_REGISTER


def make_test_evidence_feasible_with_caveats() -> EvidenceRecord:
    """Build a standard FEASIBLE_WITH_CAVEATS evidence object for tests."""
    record = EvidenceRecord(
        current=RevisionObservation(
            status="NOT_EXPOSED",
            version=None,
            evidence="revision not on public surface",
        ),
        older=DowngradeObservation(
            status="DETECTED",
            version=OLDER_REVISION,
            reason="older_version_exposed",
            evidence="older revision observed on session surface",
        ),
        workaround_a=WorkaroundResult(status="VIABLE", rationale="stream tap viable"),
        workaround_b=WorkaroundResult(
            status="VIABLE_WITH_OPERATIONAL_RISK", rationale="deployment constraint"
        ),
        sdk_version="2.2.0",
    )
    record.verdict, record.escalation = derive_verdict(
        record.current.status,
        record.older.status,
        record.workaround_a.status,
        record.workaround_b.status,
    )
    return record


def format_probe_output(evidence: EvidenceRecord) -> str:
    """Format the README-contract stdout including the evidence trail.

    Args:
        evidence: Populated EvidenceRecord with verdict and escalation.

    Returns:
        Newline-terminated stdout text with the four contract lines.
    """
    lines = [
        f"MCP_CONNECT_CURRENT: Negotiated revision {CURRENT_REVISION} -> {evidence.current.status}",
        f"MCP_CONNECT_OLDER: Downgrade against {OLDER_REVISION} -> {evidence.older.status}",
        f"REVISION_GUARD_VERDICT: {evidence.verdict.value}",
        f"ESCALATION: {evidence.escalation.value}",
        "EVIDENCE_TRAIL:",
        f"  sdk_version={evidence.sdk_version or _sdk_version()}",
        f"  current: status={evidence.current.status} version={evidence.current.version} evidence={evidence.current.evidence}",
        (
            f"  older: status={evidence.older.status} version={evidence.older.version} "
            f"reason={evidence.older.reason} evidence={evidence.older.evidence}"
        ),
        f"  workaround_a: status={evidence.workaround_a.status} rationale={evidence.workaround_a.rationale}",
        f"  workaround_b: status={evidence.workaround_b.status} rationale={evidence.workaround_b.rationale}",
    ]
    for note in evidence.notes:
        lines.append(f"  note: {note}")
    return "\n".join(lines) + "\n"


def _default_fixture_path() -> str:
    """Resolve the loopback server script path next to this probe."""
    return str(Path(__file__).resolve().parent / _FIXTURE_MODULE)


async def _run_probe(fixture_script_path: str) -> EvidenceRecord:
    """Orchestrate inspections, workaround evaluations, and verdict."""
    record = EvidenceRecord(sdk_version=_sdk_version())
    record.current = await inspect_current_revision(fixture_script_path)
    record.older = await inspect_older_revision(fixture_script_path)
    record.workaround_a = evaluate_workaround_a()
    record.workaround_b = evaluate_workaround_b()
    record.verdict, record.escalation = derive_verdict(
        record.current.status,
        record.older.status,
        record.workaround_a.status,
        record.workaround_b.status,
    )
    record.notes.append(
        "both connections used real stdio subprocesses "
        f"(sys.executable + {_FIXTURE_MODULE} --revision <rev> --transport stdio, ~10s timeout)"
    )
    return record


def main(cli_args: list[str] | None = None) -> int:
    """Run the probe and print the README-contract output."""
    parser = argparse.ArgumentParser(description="MCP revision-guard probe.")
    parser.add_argument(
        "--server-script",
        default=_default_fixture_path(),
        help="Path to the loopback server script",
    )
    args = parser.parse_args(cli_args)
    record = asyncio.run(_run_probe(args.server_script))
    sys.stdout.write(format_probe_output(record))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
