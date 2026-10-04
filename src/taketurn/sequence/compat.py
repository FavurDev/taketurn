"""LiveSessionView builder and CompatibilityChecker (Phase 7 Sprint 3 Task 1)."""

# CHANGELOG:
# - Phase 8 Sprint 1 Task 1: Added TT-142 hint remediation line to render_drift output.

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import taketurn.instrument.fingerprints as _fingerprints
from taketurn.errors import (
    DriftItemProtocol,
    InstrumentationSchemaDriftError,
    ReplayBindingError,
    SequenceVersionError,
)
from taketurn.sequence.package import (
    BindingSnapshot,
    RunPackage,
    SubjectFingerprint,
    WindowTargetSnapshot,
)


@dataclass(frozen=True, slots=True)
class DriftItem:
    """Structural schema drift item record conforming to DriftItemProtocol.

    Attributes:
        provider_type: Normalized provider category ("mcp" or "ttic").
        subject_kind: Kind of subject ("tool" or "resource").
        subject_name: Identifier of the tool or resource URI.
        expected: Schema fingerprint recorded in the RunPackage.
        actual: Live provider schema fingerprint, or "<absent>".
    """

    provider_type: str
    subject_kind: Literal["tool", "resource"]
    subject_name: str
    expected: str
    actual: str


@dataclass(frozen=True, slots=True)
class LiveSessionView:
    """In-memory snapshot of target session state and provider schema fingerprints.

    Attributes:
        session_id: Unique identifier of the live session.
        state: Lifecycle state of the session (e.g. "active").
        window_target: Bound window snapshot if any, otherwise None.
        bindings: Tuple of live provider binding snapshots with fingerprints.
    """

    session_id: str
    state: str = "active"
    window_target: WindowTargetSnapshot | None = None
    bindings: tuple[BindingSnapshot, ...] = ()


def render_drift(items: Sequence[DriftItemProtocol]) -> str:
    """Render deterministic text lines for schema drift items.

    Args:
        items: Sequence of drift items (sorted or unsorted).

    Returns:
        Formatted deterministic drift report string with lines:
        "TT-142 instrumentation schema drift: <provider_type> <subject_kind> '<subject_name>' expected <expected> actual <actual>"
        followed by a trailing "hint: ..." remediation line.
    """
    if len(items) == 0:
        return ""
    sorted_items = sorted(
        items, key=lambda item: (item.provider_type, item.subject_kind, item.subject_name)
    )
    lines: list[str] = []
    for item in sorted_items:
        lines.append(
            "TT-142 instrumentation schema drift: "
            + item.provider_type
            + " "
            + item.subject_kind
            + " '"
            + item.subject_name
            + "' expected "
            + item.expected
            + " actual "
            + item.actual
        )
    lines.append(
        "hint: the bound instrument's tool/resource schema changed since recording"
        " \u2014 re-bind the expected provider version or re-record the run"
    )
    return "\n".join(lines)


async def build_live_session_view(
    session_id: str,
    *,
    session_state: str = "active",
    window_target: WindowTargetSnapshot | None = None,
    providers: Sequence[Any] = (),
    timeout_ms: int = 5000,
) -> LiveSessionView:
    """Assemble a LiveSessionView via pure read-only discovery queries.

    Issues only list_tools() and list_resources() against provided providers.
    Performs zero call_tool, zero read_resource, and zero storage/adapter writes.

    Args:
        session_id: Live session ID to inspect.
        session_state: Current session state (default "active").
        window_target: Pre-resolved WindowTargetSnapshot or None.
        providers: Sequence of bound provider instances or provider wrappers.
        timeout_ms: Per-query discovery timeout in milliseconds.

    Returns:
        Frozen LiveSessionView populated with live SubjectFingerprints.
    """
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("session_id must be a non-empty string")
    binding_snapshots: list[BindingSnapshot] = []
    for provider in providers:
        provider_type = getattr(provider, "provider_type", "mcp")
        provider_name = getattr(provider, "provider_name", getattr(provider, "name", "unknown"))
        label = str(provider_type) + ":" + str(provider_name)
        provider_version = getattr(provider, "provider_version", None)
        protocol_version = getattr(provider, "protocol_version", None)
        ttic_version = getattr(provider, "ttic_version", None)
        connection_id = getattr(provider, "connection_id", None)
        tools_list = await provider.list_tools(timeout_ms)
        tool_fingerprints: list[SubjectFingerprint] = []
        for tool_desc in tools_list:
            digest = _fingerprints.fingerprint(tool_desc)
            tool_fingerprints.append(
                SubjectFingerprint(kind="tool", name=str(tool_desc.name), fingerprint=digest)
            )
        tool_fingerprints.sort(key=lambda fp: fp.name)
        resources_list = await provider.list_resources(timeout_ms)
        resource_fingerprints: list[SubjectFingerprint] = []
        for res_desc in resources_list:
            digest = _fingerprints.fingerprint(res_desc)
            resource_fingerprints.append(
                SubjectFingerprint(kind="resource", name=str(res_desc.name), fingerprint=digest)
            )
        resource_fingerprints.sort(key=lambda fp: fp.name)
        raw_type = str(provider_type)
        typed: Literal["mcp", "ttic"] = "mcp" if raw_type != "ttic" else "ttic"
        binding_snapshots.append(
            BindingSnapshot(
                label=label,
                provider_type=typed,
                provider_name=str(provider_name),
                provider_version=provider_version,
                protocol_version=protocol_version,
                ttic_version=ttic_version,
                connection_id=connection_id,
                tools=tuple(tool_fingerprints),
                resources=tuple(resource_fingerprints),
            )
        )
    binding_snapshots.sort(key=lambda b: b.label)
    return LiveSessionView(
        session_id=session_id,
        state=session_state,
        window_target=window_target,
        bindings=tuple(binding_snapshots),
    )


class CompatibilityChecker:
    """Pure synchronous pre-flight compatibility verifier with zero I/O."""

    @staticmethod
    def check(pkg: RunPackage, live: LiveSessionView) -> None:
        """Enforce the fixed 4-stage compatibility verification order.

        Order:
        1. Package schema version (TT-140 SequenceVersionError).
        2. Window target requirement (TT-143 ReplayBindingError kind='window_target').
        3. Instrument provider bindings (TT-143 ReplayBindingError kind='instrument_binding').
        4. Schema fingerprint equality (TT-142 InstrumentationSchemaDriftError).

        Args:
            pkg: Frozen RunPackage to be replayed.
            live: LiveSessionView representing the replay target environment.

        Returns:
            None if all checks pass.

        Raises:
            SequenceVersionError: If package_schema_version is unsupported (TT-140).
            ReplayBindingError: If window target or provider binding is missing/ambiguous (TT-143).
            InstrumentationSchemaDriftError: If live schemas drift from recorded fingerprints (TT-142).
        """
        from taketurn.sequence.package import SUPPORTED_PACKAGE_VERSIONS

        version = pkg.package_schema_version
        if version not in SUPPORTED_PACKAGE_VERSIONS:
            raise SequenceVersionError(
                found=version,
                supported=tuple(sorted(SUPPORTED_PACKAGE_VERSIONS)),
            )
        requires_window = pkg.replay_config.requires_window_target
        if not requires_window:
            for op in pkg.operations:
                if op.family in ("window", "observe"):
                    requires_window = True
                    break
        if requires_window and live.window_target is None:
            raise ReplayBindingError(kind="window_target", name="window_target")
        live_bindings_map: dict[str, list[BindingSnapshot]] = {}
        for b in live.bindings:
            live_bindings_map.setdefault(b.label, []).append(b)
        for label, bindings_list in live_bindings_map.items():
            if len(bindings_list) > 1:
                raise ReplayBindingError(kind="instrument_binding", name=label + " (ambiguous)")
        required_labels: set[str] = set(pkg.replay_config.required_bindings)
        if not required_labels:
            for op in pkg.operations:
                if op.family == "instrument":
                    args: Mapping[str, Any] = op.args
                    provider_val = args.get("provider") or args.get("binding")
                    if isinstance(provider_val, str) and provider_val:
                        required_labels.add(provider_val)
            if not required_labels and pkg.bindings:
                for b in pkg.bindings:
                    required_labels.add(b.label)
        for req_label in sorted(required_labels):
            if req_label not in live_bindings_map or len(live_bindings_map[req_label]) == 0:
                raise ReplayBindingError(kind="instrument_binding", name=req_label)
        drift_items: list[DriftItem] = []
        pkg_bindings_map: dict[str, BindingSnapshot] = {}
        for b in pkg.bindings:
            pkg_bindings_map[b.label] = b
        for req_label in sorted(required_labels):
            if req_label not in pkg_bindings_map:
                continue
            pkg_binding = pkg_bindings_map[req_label]
            live_binding = live_bindings_map[req_label][0]
            provider_type = pkg_binding.provider_type
            live_tools = {t.name: t.fingerprint for t in live_binding.tools}
            for stored_tool in pkg_binding.tools:
                if stored_tool.name not in live_tools:
                    drift_items.append(
                        DriftItem(
                            provider_type=provider_type,
                            subject_kind="tool",
                            subject_name=stored_tool.name,
                            expected=stored_tool.fingerprint,
                            actual="<absent>",
                        )
                    )
                elif live_tools[stored_tool.name] != stored_tool.fingerprint:
                    drift_items.append(
                        DriftItem(
                            provider_type=provider_type,
                            subject_kind="tool",
                            subject_name=stored_tool.name,
                            expected=stored_tool.fingerprint,
                            actual=live_tools[stored_tool.name],
                        )
                    )
            live_resources = {r.name: r.fingerprint for r in live_binding.resources}
            for stored_res in pkg_binding.resources:
                if stored_res.name not in live_resources:
                    drift_items.append(
                        DriftItem(
                            provider_type=provider_type,
                            subject_kind="resource",
                            subject_name=stored_res.name,
                            expected=stored_res.fingerprint,
                            actual="<absent>",
                        )
                    )
                elif live_resources[stored_res.name] != stored_res.fingerprint:
                    drift_items.append(
                        DriftItem(
                            provider_type=provider_type,
                            subject_kind="resource",
                            subject_name=stored_res.name,
                            expected=stored_res.fingerprint,
                            actual=live_resources[stored_res.name],
                        )
                    )
        if len(drift_items) > 0:
            drift_items.sort(
                key=lambda item: (item.provider_type, item.subject_kind, item.subject_name)
            )
            raise InstrumentationSchemaDriftError(drift_items=tuple(drift_items))  # type: ignore[arg-type]
