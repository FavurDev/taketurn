"""Spike C MCP integration harness (Phase 4 Sprint 2 Task 4).

Standalone probe exercising real MCP server integration against the pinned
mcp 2.2.0 SDK and the shipped ConnectionRegistry (C1 tool discovery, C2 tool
call, C3 resource list, C4 resource read, C5 unadvertised capability probe).

Dependencies:
    taketurn.connections, taketurn.models, taketurn.artifacts,
    probes.spikes._contract, probes.mcp.fixture_server,
    mcp 2.2.0 client (mcp.client).

Used-by:
    Demo carrier ``python probes/spikes/spike_c_mcp.py``; headless
    suite ``tests/unit/test_spike_c_harness.py``.

Public interface:
    register_mcp_connection, build_blocked_verdicts, redact_credentials,
    probe_c1_tool_discovery, probe_c2_tool_call, probe_c3_resource_list,
    probe_c4_resource_read, probe_c5_unadvertised_capability,
    write_spike_c_transcripts, run_spike_c, main.
"""

# CHANGELOG:
# - Phase 4 Sprint 2 Task 4: Created Spike C MCP integration harness (C1-C5).

from __future__ import annotations

import asyncio
import datetime
import json
import os
import re
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

if __name__ == "__main__" and __package__ in (None, ""):
    _probe_file = Path(__file__).resolve()
    _script_repo_root = _probe_file.parent.parent.parent
    if str(_script_repo_root) not in sys.path:
        sys.path.insert(0, str(_script_repo_root))

from probes.spikes._contract import (  # noqa: E402
    EvidenceBundle,
    HostConfiguration,
    SpikeVerdict,
    VerdictLabel,
    format_verdict_line,
)
from taketurn.artifacts import StorageManager  # noqa: E402
from taketurn.connections import ConnectionRegistry  # noqa: E402
from taketurn.models import ConnectionDefinition, ConnectionId  # noqa: E402

__test__ = False  # ADR-401: never pytest-collect spike harnesses.

EXPECTED_REVISION: str = "2026-07-28"
QUESTION_IDS: tuple[str, ...] = (
    "C1-tool-discovery",
    "C2-tool-call",
    "C3-resource-list",
    "C4-resource-read",
    "C5-unadvertised-capability",
)
DEFAULT_TIMEOUT_SECONDS: float = 5.0
PROBE_C5_TIMEOUT_SECONDS: float = 3.0

_QUESTIONS: tuple[tuple[str, str], ...] = (
    ("C1-tool-discovery", "Does tool discovery normalize without error against real MCP server?"),
    ("C2-tool-call", "Does tool call normalize without error against real MCP server?"),
    ("C3-resource-list", "Does resource listing normalize without error against real MCP server?"),
    ("C4-resource-read", "Does resource reading normalize without error against real MCP server?"),
    (
        "C5-unadvertised-capability",
        "Does unadvertised capability probe produce explicit refusal rather than hang?",
    ),
)

Provenance = Literal["third_party", "representative_fixture"]
Transport = Literal["streamable_http", "stdio"]

# Patchable transport seam (tests patch these module attributes with
# mock.patch.object(harness, "stdio_client"/"ClientSession", create=True)).
# None sentinel means "resolve the genuine mcp 2.2.0 SDK at call time".
stdio_client: Any = None
ClientSession: Any = None


def _resolve_stdio_client() -> Any:
    """Return the patched stdio_client seam or the genuine mcp 2.2.0 SDK symbol."""
    seam = globals().get("stdio_client")
    if seam is not None:
        return seam
    from mcp.client.stdio import stdio_client as _real  # noqa: PLC0415

    return _real


def _resolve_client_session() -> Any:
    """Return the patched ClientSession seam or the genuine mcp 2.2.0 SDK symbol."""
    seam = globals().get("ClientSession")
    if seam is not None:
        return seam
    from mcp.client.session import ClientSession as _real  # noqa: PLC0415

    return _real


async def _enter_async_cm(cm: Any) -> Any:
    """Enter an async context manager, tolerating awaitable factories."""
    if hasattr(cm, "__aenter__"):
        return await cm.__aenter__()
    if asyncio.iscoroutine(cm) or hasattr(cm, "__await__"):
        inner = await cm
        return await inner.__aenter__()
    raise TypeError(f"Transport did not return an async context manager: {cm!r}")


async def _exit_async_cm(cm: Any, exc_type: Any, exc: Any, tb: Any) -> None:
    """Exit an async context manager when possible."""
    exit_fn = getattr(cm, "__aexit__", None)
    if exit_fn is not None:
        await exit_fn(exc_type, exc, tb)


async def _await_maybe(value: Any) -> Any:
    """Await coroutine/awaitable values, passing through plain values."""
    if asyncio.iscoroutine(value) or hasattr(value, "__await__"):
        return await value
    return value


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _extract_revision(init_result: Any) -> str:
    """Extract the negotiated protocol revision from an initialize result.

    mcp 2.2.0 exposes it as snake_case ``protocol_version`` (pydantic alias
    for wire field ``protocolVersion``); older doubles may use either shape.
    """
    for attr in ("protocol_version", "protocolVersion"):
        try:
            value = getattr(init_result, attr, None)
        except Exception:
            continue
        # Accept only genuine string revisions; MagicMock doubles
        # auto-fabricate any attribute, so non-str values must be ignored
        # to avoid reading the wrong (fabricated) shape first.
        if isinstance(value, str) and value.strip():
            return value.strip()
    try:
        dumped = init_result.model_dump()
    except Exception:
        dumped = None
    if isinstance(dumped, dict):
        for key in ("protocol_version", "protocolVersion"):
            value = dumped.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return "<no protocol version reported>"


def register_mcp_connection(
    storage_root: str,
    name: str = "spike_c_server",
    endpoint: str = "http://127.0.0.1:8000/mcp",
    transport: Transport = "streamable_http",
) -> str:
    """Register MCP connection through shipped ConnectionRegistry and return connection_id.

    Args:
        storage_root: Storage root directory for the registry boundary.
        name: Connection name to register.
        endpoint: MCP server endpoint URL or stdio command.
        transport: Either streamable_http or stdio.

    Returns:
        String connection identifier (con_ + 32 hex chars).
    """
    storage_mgr = StorageManager(Path(storage_root))
    registry = ConnectionRegistry(storage_manager=storage_mgr)
    definition = ConnectionDefinition(
        connection_id=ConnectionId(""),
        name=name,
        provider_kind="mcp",
        transport=transport,
        endpoint=endpoint,
        created_at=datetime.datetime.now(datetime.timezone.utc),
        allow_remote=False,
        secret_ref=None,
        protocol_version=EXPECTED_REVISION,
    )
    connection_id = registry.register(definition=definition, replace=True)
    stored = registry.get(connection_id)
    if stored.name != name:
        raise ValueError(
            f"Connection registration mismatch: expected {name!r}, got {stored.name!r}"
        )
    return str(connection_id)


def build_blocked_verdicts(
    observed_revision: str,
    provenance: Provenance = "representative_fixture",
    host_config: HostConfiguration | None = None,
) -> list[SpikeVerdict]:
    """Return 5 BLOCKED SpikeVerdict records carrying verbatim observed revision.

    Args:
        observed_revision: Raw protocol revision reported by the server.
        provenance: Validated Spike C provenance label.
        host_config: Host record; defaults to a fresh HostConfiguration.

    Returns:
        Five BLOCKED verdicts, one per C question.
    """
    host = host_config if host_config is not None else HostConfiguration()
    verdicts: list[SpikeVerdict] = []
    for qid, question_text in _QUESTIONS:
        verdicts.append(
            SpikeVerdict(
                spike_id="C",
                question_id=qid,
                question=question_text,
                verdict=VerdictLabel.BLOCKED,
                evidence_refs=("probes/spikes/reports/spike_c/revision_mismatch.md",),
                host_config=host,
                diagnostic_verbatim=observed_revision,
                provenance=provenance,
                contract_change=(
                    "Block all Phase 5 MCP operations when server protocol "
                    "revision mismatches expected 2026-07-28"
                ),
                absorbing_phase="Phase 5",
            )
        )
    return verdicts


def _sdk_version() -> str:
    """Return the installed mcp SDK version via distribution metadata."""
    from importlib import metadata as _metadata  # noqa: PLC0415

    try:
        return _metadata.version("mcp")
    except Exception:
        return "unknown"


def _write_revision_mismatch_evidence(
    observed_revision: str,
    provenance: Provenance,
    raw_init_result: Any,
    repo_root: str | None,
) -> list[str]:
    """Write revision-gate evidence (md + json) before returning BLOCKED verdicts.

    Args:
        observed_revision: Verbatim revision reported by the initialize surface.
        provenance: Validated Spike C provenance label.
        raw_init_result: Raw initialize result object for the machine transcript.
        repo_root: Repository root anchoring the bundle write.

    Returns:
        Repo-relative POSIX paths of written artifacts.
    """
    from mcp.types.version import HANDSHAKE_PROTOCOL_VERSIONS  # noqa: PLC0415

    handshake = sorted(HANDSHAKE_PROTOCOL_VERSIONS)
    in_handshake = EXPECTED_REVISION in HANDSHAKE_PROTOCOL_VERSIONS
    md_lines = [
        "# Spike C revision mismatch",
        "",
        f"expected_revision: {EXPECTED_REVISION}",
        f"observed_revision: {observed_revision}",
        f"provenance: {provenance}",
        f"sdk_version: {_sdk_version()}",
        f"sdk_handshake_versions: {', '.join(handshake)}",
        f"expected_in_sdk_handshake_list: {in_handshake}",
        "",
        "## Provenance",
        "",
        "Observed from the live initialize result via _extract_revision "
        "(protocol_version / protocolVersion attribute, then model_dump).",
        "",
        "## Serialized initialize result",
        "",
        "```json",
        json.dumps(_serialize(raw_init_result), indent=2, sort_keys=True, ensure_ascii=False),
        "```",
        "",
        "## Phase 5 finding",
        "",
        (
            "The fixture banner claims the requested revision, but the "
            "fixture_server revision_override_middleware only activates when the "
            "target revision is in the installed SDK's HANDSHAKE_PROTOCOL_VERSIONS. "
            f"Installed mcp 2.2.0 negotiates up to {handshake[-1] if handshake else 'unknown'}; "
            f"{EXPECTED_REVISION} is not in that list, so the server presents the SDK "
            "default revision and BLOCKED is the honest verdict — a genuine Phase 5 "
            "input (pin vs protocol-era skew), not a harness bug."
            if not in_handshake
            else (
                "The observed revision differs from expected despite SDK support; "
                "treat as a genuine negotiation finding for Phase 5."
            )
        ),
        "",
        "## Rerun",
        "",
        "Run `python probes/spikes/spike_c_mcp.py` with the loopback fixture at "
        f"--revision {EXPECTED_REVISION} once the pinned SDK negotiates it.",
    ]
    md_text = "\n".join(md_lines) + "\n"
    json_payload: dict[str, Any] = {
        "operation": "revision-gate",
        "raw_response": _serialize(raw_init_result),
        "normalized_shape": {
            "expected_revision": EXPECTED_REVISION,
            "observed_revision": observed_revision,
        },
        "provenance": provenance,
        "timestamp": _utc_now(),
    }
    raw_json = json.dumps(json_payload, indent=2, sort_keys=True, ensure_ascii=False)
    if _revision_mismatch_semantics_match(
        repo_root, observed_revision, provenance, raw_init_result
    ):
        return [
            "probes/spikes/reports/spike_c/revision_mismatch.md",
            "probes/spikes/reports/spike_c/revision_mismatch.json",
        ]
    bundle = EvidenceBundle(
        spike_id="C",
        question_id="C5-unadvertised-capability",
        artifacts={
            "spike_c/revision_mismatch.md": redact_credentials(md_text),
            "spike_c/revision_mismatch.json": redact_credentials(raw_json),
        },
        root="probes/spikes/reports",
    )
    return list(bundle.write(base_dir=repo_root))


def _revision_mismatch_semantics_match(
    repo_root: str | None,
    observed_revision: str,
    provenance: Provenance,
    raw_init_result: Any,
) -> bool:
    """Return True when the committed mismatch evidence is semantically identical.

    Compares normalized_shape, operation, provenance, and raw_response while
    ignoring the volatile timestamp, so live re-runs do not churn bytes.
    """
    try:
        root = Path(repo_root) if repo_root else _repo_root()
        target = root / "probes" / "spikes" / "reports" / "spike_c" / "revision_mismatch.json"
        if not target.is_file():
            return False
        existing = json.loads(target.read_text(encoding="utf-8"))
        if existing.get("operation") != "revision-gate":
            return False
        if existing.get("provenance") != provenance:
            return False
        shape = existing.get("normalized_shape", {})
        if shape.get("observed_revision") != observed_revision:
            return False
        if shape.get("expected_revision") != EXPECTED_REVISION:
            return False
        existing_raw = json.loads(json.dumps(existing.get("raw_response"), sort_keys=True))
        new_raw = json.loads(json.dumps(_serialize(raw_init_result), sort_keys=True))
        return existing_raw == new_raw
    except (OSError, ValueError, AttributeError):
        return False


REDACTION_MASK: str = "[REDACTED]"

_TOKEN_PATTERN = re.compile(r"tok_[A-Za-z0-9_\-]{8,}")
_BEARER_PATTERN = re.compile(r"Bearer\s+[A-Za-z0-9_\-\.~\+\/=]+")


def redact_credentials(text: str) -> str:
    """Mask tok_/Bearer credentials in logs and transcripts (probe-local seam).

    Args:
        text: Raw text possibly containing credentials.

    Returns:
        Sanitized text with secrets masked.
    """
    # IMPLEMENTATION DECISION: probe-local stdlib regex seam (tok_/Bearer only).
    # Rationale: probe isolation forbids private taketurn._logging imports.
    # Alternatives: delegating to _redact_string (private import — rejected).
    if not text or not isinstance(text, str):
        return text
    redacted = _TOKEN_PATTERN.sub(REDACTION_MASK, text)
    return _BEARER_PATTERN.sub("Bearer " + REDACTION_MASK, redacted)


def _serialize(value: Any, _depth: int = 0) -> Any:
    """Best-effort JSON-safe serialization of an SDK result object."""
    if type(value).__module__.startswith("unittest.mock"):
        return f"<mock:{type(value).__name__}>"
    if _depth > 6:
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(k): _serialize(v, _depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(v, _depth + 1) for v in value]
    if hasattr(value, "model_dump"):
        try:
            return _serialize(value.model_dump(), _depth + 1)
        except Exception:
            pass
    if hasattr(value, "__dict__"):
        try:
            return _serialize(dict(vars(value)), _depth + 1)
        except Exception:
            pass
    try:
        json.dumps(value)
        return value
    except Exception:
        return str(value)


def get_evidence_timestamp() -> str:
    """Return deterministic evidence timestamp when the seam is set.

    Returns:
        Value of TAKETURN_EVIDENCE_TIMESTAMP when non-empty, else live UTC now.
    """
    env_val = os.environ.get("TAKETURN_EVIDENCE_TIMESTAMP")
    if env_val is not None and env_val.strip():
        return env_val.strip()
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _utc_now() -> str:
    return get_evidence_timestamp()


async def probe_c1_tool_discovery(
    session: Any,
    provenance: Provenance,
    host_config: HostConfiguration,
) -> tuple[SpikeVerdict, dict[str, Any]]:
    """Exercise C1 tool discovery, returning SpikeVerdict and transcript dict.

    Args:
        session: Live pinned-SDK client session exposing list_tools().
        provenance: Validated Spike C provenance label.
        host_config: Host configuration recorded on the verdict.

    Returns:
        Tuple of the CONFIRMED SpikeVerdict and the transcript dict.

    Raises:
        asyncio.TimeoutError: If list_tools() exceeds the default timeout.
    """
    raw_result = await asyncio.wait_for(session.list_tools(), timeout=DEFAULT_TIMEOUT_SECONDS)
    tools = getattr(raw_result, "tools", []) or []
    normalized: dict[str, Any] = {
        "tools": [
            {
                "name": getattr(t, "name", ""),
                "description": getattr(t, "description", ""),
                "input_schema": getattr(t, "inputSchema", getattr(t, "input_schema", {})),
            }
            for t in tools
        ]
    }
    transcript: dict[str, Any] = {
        "operation": "C1-tool-discovery",
        "raw_response": _serialize(raw_result),
        "normalized_shape": normalized,
        "provenance": provenance,
        "timestamp": _utc_now(),
    }
    verdict = SpikeVerdict(
        spike_id="C",
        question_id="C1-tool-discovery",
        question="Does tool discovery normalize without error against real MCP server?",
        verdict=VerdictLabel.CONFIRMED,
        evidence_refs=("probes/spikes/reports/spike_c/c1_tool_discovery.json",),
        host_config=host_config,
        provenance=provenance,
        contract_change="no change required",
        absorbing_phase="none",
    )
    return verdict, transcript


async def probe_c2_tool_call(
    session: Any,
    provenance: Provenance,
    host_config: HostConfiguration,
    tool_name: str = "echo_tool",
    tool_args: dict[str, Any] | None = None,
) -> tuple[SpikeVerdict, dict[str, Any]]:
    """Exercise C2 tool call, returning SpikeVerdict and transcript dict.

    Args:
        session: Live pinned-SDK client session exposing call_tool().
        provenance: Validated Spike C provenance label.
        host_config: Host configuration recorded on the verdict.
        tool_name: Tool name to invoke.
        tool_args: Tool arguments; defaults to a probe message.

    Returns:
        Tuple of the CONFIRMED SpikeVerdict and the transcript dict.

    Raises:
        asyncio.TimeoutError: If call_tool() exceeds the default timeout.
    """
    args = dict(tool_args) if tool_args is not None else {"message": "taketurn_probe_test"}
    raw_result = await asyncio.wait_for(
        session.call_tool(name=tool_name, arguments=args), timeout=DEFAULT_TIMEOUT_SECONDS
    )
    normalized: dict[str, Any] = {
        "is_error": getattr(raw_result, "isError", getattr(raw_result, "is_error", False)),
        "content": _serialize(getattr(raw_result, "content", None)),
        "structured_content": _serialize(
            getattr(
                raw_result, "structuredContent", getattr(raw_result, "structured_content", None)
            )
        ),
    }
    transcript: dict[str, Any] = {
        "operation": "C2-tool-call",
        "tool_name": tool_name,
        "tool_arguments": args,
        "raw_response": _serialize(raw_result),
        "normalized_shape": normalized,
        "provenance": provenance,
        "timestamp": _utc_now(),
    }
    verdict = SpikeVerdict(
        spike_id="C",
        question_id="C2-tool-call",
        question="Does tool call normalize without error against real MCP server?",
        verdict=VerdictLabel.CONFIRMED,
        evidence_refs=("probes/spikes/reports/spike_c/c2_tool_call.json",),
        host_config=host_config,
        provenance=provenance,
        contract_change="no change required",
        absorbing_phase="none",
    )
    return verdict, transcript


async def probe_c3_resource_list(
    session: Any,
    provenance: Provenance,
    host_config: HostConfiguration,
) -> tuple[SpikeVerdict, dict[str, Any]]:
    """Exercise C3 resource listing, returning SpikeVerdict and transcript dict.

    Args:
        session: Live pinned-SDK client session exposing list_resources().
        provenance: Validated Spike C provenance label.
        host_config: Host configuration recorded on the verdict.

    Returns:
        Tuple of the CONFIRMED SpikeVerdict and the transcript dict.

    Raises:
        asyncio.TimeoutError: If list_resources() exceeds the default timeout.
    """
    raw_result = await asyncio.wait_for(session.list_resources(), timeout=DEFAULT_TIMEOUT_SECONDS)
    resources = getattr(raw_result, "resources", []) or []
    normalized: dict[str, Any] = {
        "resources": [
            {
                "uri": str(getattr(r, "uri", "")),
                "name": getattr(r, "name", ""),
                "description": getattr(r, "description", ""),
                "mimeType": getattr(r, "mimeType", getattr(r, "mime_type", "")),
            }
            for r in resources
        ]
    }
    transcript: dict[str, Any] = {
        "operation": "C3-resource-list",
        "raw_response": _serialize(raw_result),
        "normalized_shape": normalized,
        "provenance": provenance,
        "timestamp": _utc_now(),
    }
    verdict = SpikeVerdict(
        spike_id="C",
        question_id="C3-resource-list",
        question="Does resource listing normalize without error against real MCP server?",
        verdict=VerdictLabel.CONFIRMED,
        evidence_refs=("probes/spikes/reports/spike_c/c3_resource_list.json",),
        host_config=host_config,
        provenance=provenance,
        contract_change="no change required",
        absorbing_phase="none",
    )
    return verdict, transcript


async def probe_c4_resource_read(
    session: Any,
    provenance: Provenance,
    host_config: HostConfiguration,
    uri: str = "fixture://info",
) -> tuple[SpikeVerdict, dict[str, Any]]:
    """Exercise C4 resource read, returning SpikeVerdict and transcript dict.

    Args:
        session: Live pinned-SDK client session exposing read_resource().
        provenance: Validated Spike C provenance label.
        host_config: Host configuration recorded on the verdict.
        uri: Resource URI to read.

    Returns:
        Tuple of the CONFIRMED SpikeVerdict and the transcript dict.

    Raises:
        asyncio.TimeoutError: If read_resource() exceeds the default timeout.
    """
    raw_result = await asyncio.wait_for(
        session.read_resource(uri=uri), timeout=DEFAULT_TIMEOUT_SECONDS
    )
    normalized: dict[str, Any] = {"contents": _serialize(getattr(raw_result, "contents", None))}
    transcript: dict[str, Any] = {
        "operation": "C4-resource-read",
        "uri": uri,
        "raw_response": _serialize(raw_result),
        "normalized_shape": normalized,
        "provenance": provenance,
        "timestamp": _utc_now(),
    }
    verdict = SpikeVerdict(
        spike_id="C",
        question_id="C4-resource-read",
        question="Does resource reading normalize without error against real MCP server?",
        verdict=VerdictLabel.CONFIRMED,
        evidence_refs=("probes/spikes/reports/spike_c/c4_resource_read.json",),
        host_config=host_config,
        provenance=provenance,
        contract_change="no change required",
        absorbing_phase="none",
    )
    return verdict, transcript


_REFUSAL_KEYWORDS: tuple[str, ...] = (
    "unsupported",
    "unknown method",
    "not found",
    "method not found",
    "-32601",
)


async def probe_c5_unadvertised_capability(
    session: Any,
    provenance: Provenance,
    host_config: HostConfiguration,
    timeout_seconds: float = 3.0,
) -> tuple[SpikeVerdict, dict[str, Any]]:
    """Exercise C5 unadvertised capability with bounded wait, returning verdict and transcript.

    Args:
        session: Live pinned-SDK client session exposing send_request().
        provenance: Validated Spike C provenance label.
        host_config: Host configuration recorded on the verdict.
        timeout_seconds: Bounded wait for the single probe call; never retried.

    Returns:
        Tuple of the SpikeVerdict (CONFIRMED on explicit refusal,
        NEGATIVE_RESULT on hang) and the transcript dict.

    Raises:
        asyncio.TimeoutError: Converted internally to NEGATIVE_RESULT, not raised.
    """
    start = time.perf_counter()
    transcript: dict[str, Any]
    try:
        raw_result = await asyncio.wait_for(
            session.send_request("custom/discover", {}), timeout=timeout_seconds
        )
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        text = str(_serialize(raw_result)).lower()
        if "-32601" in text or any(k in text for k in _REFUSAL_KEYWORDS):
            transcript = {
                "operation": "C5-unadvertised-capability",
                "outcome": "EXPLICIT_REFUSAL",
                "raw_response": _serialize(raw_result),
                "verbatim_error": str(raw_result),
                "observed_wait_ms": elapsed_ms,
                "retried": False,
                "provenance": provenance,
                "timestamp": _utc_now(),
            }
            verdict = SpikeVerdict(
                spike_id="C",
                question_id="C5-unadvertised-capability",
                question="Does unadvertised capability probe produce explicit refusal "
                "rather than hang?",
                verdict=VerdictLabel.CONFIRMED,
                evidence_refs=("probes/spikes/reports/spike_c/c5_unadvertised_capability.json",),
                host_config=host_config,
                provenance=provenance,
                contract_change="no change required",
                absorbing_phase="none",
            )
            return verdict, transcript
        transcript = {
            "operation": "C5-unadvertised-capability",
            "outcome": "UNEXPECTED_RESPONSE",
            "raw_response": _serialize(raw_result),
            "observed_wait_ms": elapsed_ms,
            "retried": False,
            "provenance": provenance,
            "timestamp": _utc_now(),
        }
        verdict = SpikeVerdict(
            spike_id="C",
            question_id="C5-unadvertised-capability",
            question="Does unadvertised capability probe produce explicit refusal rather than hang?",
            verdict=VerdictLabel.NEGATIVE_RESULT,
            evidence_refs=("probes/spikes/reports/spike_c/c5_unadvertised_capability.json",),
            host_config=host_config,
            measured={"wait_ms": elapsed_ms},
            provenance=provenance,
            contract_change="Enforce strict request-level timeout on MCP custom requests in Phase 5",
            absorbing_phase="Phase 5",
        )
        return verdict, transcript
    except (asyncio.TimeoutError, TimeoutError):
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        transcript = {
            "operation": "C5-unadvertised-capability",
            "outcome": "HANG_TIMEOUT",
            "observed_wait_ms": elapsed_ms,
            "retried": False,
            "provenance": provenance,
            "timestamp": _utc_now(),
        }
        verdict = SpikeVerdict(
            spike_id="C",
            question_id="C5-unadvertised-capability",
            question="Does unadvertised capability probe produce explicit refusal rather than hang?",
            verdict=VerdictLabel.NEGATIVE_RESULT,
            evidence_refs=("probes/spikes/reports/spike_c/c5_unadvertised_capability.json",),
            host_config=host_config,
            measured={"wait_ms": elapsed_ms},
            provenance=provenance,
            contract_change="Enforce strict request-level timeout on MCP custom requests in Phase 5",
            absorbing_phase="Phase 5",
        )
        return verdict, transcript
    except Exception as err:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        # IMPLEMENTATION DECISION: CONFIRMED requires explicit refusal evidence
        # (refusal keyword or -32601 code). Rationale: any error mapping to
        # CONFIRMED fabricates a pass. Alternatives: always-CONFIRMED (rejected).
        err_text = str(err)
        lowered = err_text.lower()
        code = getattr(err, "code", None)
        is_refusal = (
            code == -32601 or "-32601" in lowered or any(k in lowered for k in _REFUSAL_KEYWORDS)
        )
        is_transport = any(
            t in lowered
            for t in ("transport", "connection", "broken pipe", "eof", "spawn", "subprocess")
        ) or isinstance(err, OSError)
        if is_refusal and not is_transport:
            transcript = {
                "operation": "C5-unadvertised-capability",
                "outcome": "EXPLICIT_REFUSAL",
                "raw_response": err_text,
                "verbatim_error": err_text,
                "observed_wait_ms": elapsed_ms,
                "retried": False,
                "provenance": provenance,
                "timestamp": _utc_now(),
            }
            verdict = SpikeVerdict(
                spike_id="C",
                question_id="C5-unadvertised-capability",
                question="Does unadvertised capability probe produce explicit refusal rather than hang?",
                verdict=VerdictLabel.CONFIRMED,
                evidence_refs=("probes/spikes/reports/spike_c/c5_unadvertised_capability.json",),
                host_config=host_config,
                provenance=provenance,
                contract_change="no change required",
                absorbing_phase="none",
            )
            return verdict, transcript
        if is_transport:
            transport_transcript: dict[str, Any] = {
                "operation": "C5-unadvertised-capability",
                "outcome": "TRANSPORT_FAILURE",
                "raw_response": err_text,
                "verbatim_error": err_text,
                "observed_wait_ms": elapsed_ms,
                "retried": False,
                "provenance": provenance,
                "timestamp": _utc_now(),
            }
            transport_verdict = SpikeVerdict(
                spike_id="C",
                question_id="C5-unadvertised-capability",
                question="Does unadvertised capability probe produce explicit refusal rather than hang?",
                verdict=VerdictLabel.ENVIRONMENT_LIMITED,
                evidence_refs=("probes/spikes/reports/spike_c/c5_unadvertised_capability.json",),
                host_config=host_config,
                diagnostic_verbatim=f"C5 transport failure: {err_text}",
                rerun_instructions=(
                    "Run python probes/spikes/spike_c_mcp.py with local Python environment "
                    "and mcp SDK available"
                ),
                provenance=provenance,
                contract_change="Ensure MCP loopback transport permissions in Phase 5",
                absorbing_phase="Phase 5",
            )
            return transport_verdict, transport_transcript
        negative_transcript: dict[str, Any] = {
            "operation": "C5-unadvertised-capability",
            "outcome": "UNEXPECTED_ERROR",
            "raw_response": err_text,
            "verbatim_error": err_text,
            "observed_wait_ms": elapsed_ms,
            "retried": False,
            "provenance": provenance,
            "timestamp": _utc_now(),
        }
        negative_verdict = SpikeVerdict(
            spike_id="C",
            question_id="C5-unadvertised-capability",
            question="Does unadvertised capability probe produce explicit refusal rather than hang?",
            verdict=VerdictLabel.NEGATIVE_RESULT,
            evidence_refs=("probes/spikes/reports/spike_c/c5_unadvertised_capability.json",),
            host_config=host_config,
            measured={"wait_ms": elapsed_ms},
            provenance=provenance,
            contract_change="Enforce strict request-level timeout on MCP custom requests in Phase 5",
            absorbing_phase="Phase 5",
        )
        return negative_verdict, negative_transcript


def write_spike_c_transcripts(
    transcripts: Mapping[str, dict[str, Any]],
    repo_root: str | None = None,
) -> list[str]:
    """Write raw-beside-normalized transcripts under probes/spikes/reports/spike_c/.

    Args:
        transcripts: Mapping of transcript key to transcript payload dict.
        repo_root: Repository root anchoring the bundle write.

    Returns:
        Repo-relative POSIX paths of written artifacts.
    """
    artifact_map: dict[str, str] = {}
    for key, data in dict(transcripts).items():
        raw_json = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)
        artifact_map[f"spike_c/{key}.json"] = redact_credentials(raw_json)
    bundle = EvidenceBundle(
        spike_id="C",
        question_id="transcripts",
        artifacts=artifact_map,
        root="probes/spikes/reports",
    )
    written: list[str] = list(bundle.write(base_dir=repo_root))
    return written


async def run_spike_c(
    endpoint: str | None = None,
    transport: Transport = "streamable_http",
    storage_root: str | None = None,
    force_fixture: bool = False,
) -> list[SpikeVerdict]:
    """Execute complete Spike C harness sequence, emit VERDICT lines, return verdicts.

    Args:
        endpoint: Third-party MCP endpoint; None selects the loopback fixture.
        transport: Either streamable_http or stdio.
        storage_root: Storage root for connection registration.
        force_fixture: Force the loopback fixture even when endpoint is given.

    Returns:
        Five SpikeVerdict records, one per C question.
    """
    import tempfile  # noqa: PLC0415

    from mcp.client.stdio import StdioServerParameters  # noqa: PLC0415

    root = storage_root if storage_root is not None else tempfile.mkdtemp(prefix="spike_c_")
    host = HostConfiguration()
    if force_fixture or endpoint is None:
        provenance: Provenance = "representative_fixture"
        target_endpoint = endpoint if endpoint is not None else "fixture://loopback"
        gap_note = ""
    else:
        provenance = "third_party"
        target_endpoint = endpoint
        gap_note = ""

    def _env_limited(err: Exception, prov: Provenance) -> list[SpikeVerdict]:
        out: list[SpikeVerdict] = []
        for qid, question_text in _QUESTIONS:
            out.append(
                SpikeVerdict(
                    spike_id="C",
                    question_id=qid,
                    question=question_text,
                    verdict=VerdictLabel.ENVIRONMENT_LIMITED,
                    evidence_refs=("probes/spikes/reports/spike_c/environment_limit.md",),
                    host_config=host,
                    diagnostic_verbatim=f"MCP transport failure: {err!r}",
                    rerun_instructions=(
                        "Run python probes/spikes/spike_c_mcp.py with local "
                        "Python environment and mcp SDK available"
                    ),
                    provenance=prov,
                    contract_change=(
                        "Ensure MCP loopback transport or stdio subprocess permissions in Phase 5"
                    ),
                    absorbing_phase="Phase 5",
                )
            )
        return out

    async def _run_fixture(prov: Provenance, extra_gap: str) -> list[SpikeVerdict]:
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "probes.mcp.fixture_server",
                "--transport",
                "stdio",
                "--revision",
                EXPECTED_REVISION,
            ],
        )
        stdio_fn = _resolve_stdio_client()
        session_cls = _resolve_client_session()
        stdio_cm: Any = None
        session_cm: Any = None
        stdio_entered = False
        session_entered = False
        # IMPLEMENTATION DECISION: single try/finally owning both context exits.
        # Rationale: early returns must never orphan the stdio subprocess on Windows.
        # Alternatives: nested async with blocks (rejected — seams return
        # awaitable factories, not plain context managers).
        try:
            try:
                stdio_cm = stdio_fn(params)
                streams = await _enter_async_cm(stdio_cm)
                stdio_entered = True
            except Exception as err:
                limited = _env_limited(err, prov)
                for verdict in limited:
                    print(format_verdict_line(verdict), flush=True)
                return limited
            read_stream, write_stream = streams
            try:
                session_cm = session_cls(read_stream, write_stream)
                session = await _enter_async_cm(session_cm)
                session_entered = True
            except Exception as err:
                limited = _env_limited(err, prov)
                for verdict in limited:
                    print(format_verdict_line(verdict), flush=True)
                return limited
            try:
                raw_init = await asyncio.wait_for(
                    _await_maybe(session.initialize()), timeout=DEFAULT_TIMEOUT_SECONDS
                )
                observed = _extract_revision(raw_init)
                if observed != EXPECTED_REVISION:
                    anchor = storage_root if storage_root is not None else str(_repo_root())
                    _write_revision_mismatch_evidence(observed, prov, raw_init, anchor)
                    blocked = build_blocked_verdicts(observed, prov, host)
                    for verdict in blocked:
                        print(format_verdict_line(verdict), flush=True)
                    return blocked
                v1, t1 = await probe_c1_tool_discovery(session, prov, host)
                v2, t2 = await probe_c2_tool_call(session, prov, host)
                v3, t3 = await probe_c3_resource_list(session, prov, host)
                v4, t4 = await probe_c4_resource_read(session, prov, host)
                v5, t5 = await probe_c5_unadvertised_capability(
                    session, prov, host, timeout_seconds=PROBE_C5_TIMEOUT_SECONDS
                )
                transcripts: dict[str, dict[str, Any]] = {
                    "c1_tool_discovery": t1,
                    "c2_tool_call": t2,
                    "c3_resource_list": t3,
                    "c4_resource_read": t4,
                    "c5_unadvertised_capability": t5,
                }
                if extra_gap:
                    transcripts["gap_third_party_unreachable"] = {
                        "operation": "gap-note",
                        "raw_response": {"note": extra_gap},
                        "normalized_shape": {"note": extra_gap},
                        "provenance": prov,
                        "timestamp": _utc_now(),
                    }
                anchor = storage_root if storage_root is not None else str(_repo_root())
                write_spike_c_transcripts(transcripts, repo_root=anchor)
                verdicts = [v1, v2, v3, v4, v5]
                for verdict in verdicts:
                    print(format_verdict_line(verdict), flush=True)
                return verdicts
            except Exception as err:
                limited = _env_limited(err, prov)
                for verdict in limited:
                    print(format_verdict_line(verdict), flush=True)
                return limited
        finally:
            if session_entered:
                try:
                    await _exit_async_cm(session_cm, None, None, None)
                except Exception:
                    pass
            if stdio_entered:
                try:
                    await _exit_async_cm(stdio_cm, None, None, None)
                except Exception:
                    pass

    connection_id = register_mcp_connection(
        storage_root=root, name="spike_c_server", endpoint=target_endpoint, transport=transport
    )
    registry = ConnectionRegistry(storage_manager=StorageManager(Path(root)))
    _stored = registry.get(connection_id)
    _ = _stored
    if provenance == "representative_fixture":
        return await _run_fixture(provenance, gap_note)
    # Third-party endpoint supplied: stdio loopback cannot dial a remote URL, so
    # record the gap as an explicit design note and fall back to the fixture.
    fallback_note = (
        "Third-party endpoint not attempted over stdio loopback; falling back to "
        f"representative fixture. Untested endpoint: {target_endpoint}"
    )
    return await _run_fixture("representative_fixture", fallback_note)


def main() -> int:
    """Entry point for the Spike C harness.

    Returns:
        Process exit code (0 on success).
    """
    import asyncio as _asyncio  # noqa: PLC0415

    _asyncio.run(run_spike_c(force_fixture=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
