"""Pure deterministic stdlib regression source emitter (Phase 8 Sprint 1 Task 3).

Raises:
    UnsupportedOperationError: If a step kind is not a known recorder verb
        (TT-153 refusal naming position and verb).
"""

# CHANGELOG:
# - Phase 8 Sprint 1 Task 3: Created pure deterministic emitter with internal spec types and line builders.
# - Phase 10 Sprint 1 Task 3: emitter ix.run() session-setup fix (D-18..D-24).

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from taketurn.errors import UnsupportedOperationError

GENERATOR_VERSION: int = 1


@dataclass(frozen=True, slots=True)
class EmittableStep:
    """Single emittable operation snapshot."""

    position: int
    family: str
    verb: str
    binding_ref: str | None
    args: tuple[tuple[str, Any], ...]
    before_ms: int
    after_ms: int
    timeout_ms: int | None
    origin: str | None


@dataclass(frozen=True, slots=True)
class ProvenanceEntry:
    """Per-binding provenance record."""

    binding_ref: str
    kind: str
    tool_fingerprint: str | None = None
    resource_fingerprint: str | None = None
    window_client_size: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class WindowTarget:
    """Window target binding."""

    binding_ref: str
    title: str | None = None
    process_id: int | None = None
    class_name: str | None = None


@dataclass(frozen=True, slots=True)
class InstrumentTarget:
    """Instrument target binding."""

    binding_ref: str
    connection_name: str = ""


@dataclass(frozen=True, slots=True)
class FactoryTarget:
    """Factory target binding."""

    binding_ref: str
    factory: str = ""


TargetSpec = WindowTarget | InstrumentTarget | FactoryTarget


@dataclass(frozen=True, slots=True)
class GenerationSpec:
    """Structured regression generation specification."""

    run_id: str
    interaction_id: str
    package_schema_version: str = "1"
    provenance: tuple[ProvenanceEntry, ...] = ()
    steps: tuple[EmittableStep, ...] = ()
    expectations: tuple[Any, ...] = ()
    targets: tuple[TargetSpec, ...] = ()
    session_mode: str = "create"
    test_name: str = "test_regression"


def _lit(value: Any) -> str:
    """Render a literal deterministically.

    Args:
        value: Scalar or container value to render.

    Returns:
        Deterministic Python literal source.

    Raises:
        UnsupportedOperationError: If the value is not representable (TT-153).
    """
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return repr(value)
    if isinstance(value, (list, tuple)):
        rendered = [_lit(element) for element in value]
        joined = ", ".join(rendered)
        if isinstance(value, list):
            return "[" + joined + "]"
        if len(rendered) == 1:
            return "(" + joined + ",)"
        return "(" + joined + ")"
    if isinstance(value, Mapping):
        items: list[str] = []
        for key in sorted(value.keys(), key=str):
            if not isinstance(key, str):
                raise UnsupportedOperationError(
                    reason="unsupported_dict_key", position=None, verb=None
                )
            items.append(repr(key) + ": " + _lit(value[key]))
        return "{" + ", ".join(items) + "}"
    raise UnsupportedOperationError(
        reason="unsupported_literal: " + type(value).__name__, position=None, verb=None
    )


def _header(spec: GenerationSpec) -> list[str]:
    """Emit provenance header comment lines.

    Args:
        spec: Generation specification.

    Returns:
        Header comment lines plus a trailing blank line.
    """
    lines: list[str] = []
    lines.append("# taketurn-regression: version=1")
    lines.append("# taketurn-regression: source_run_id=" + spec.run_id)
    lines.append("# taketurn-regression: interaction_id=" + spec.interaction_id)
    lines.append("# taketurn-regression: package_schema_version=" + spec.package_schema_version)
    for entry in sorted(spec.provenance, key=lambda e: e.binding_ref):
        prov = "# taketurn-regression: binding=" + entry.binding_ref + " kind=" + entry.kind
        if entry.tool_fingerprint is not None:
            prov += " tool_fp=" + entry.tool_fingerprint
        if entry.resource_fingerprint is not None:
            prov += " resource_fp=" + entry.resource_fingerprint
        if entry.window_client_size is not None:
            prov += (
                " client_size="
                + str(entry.window_client_size[0])
                + "x"
                + str(entry.window_client_size[1])
            )
        lines.append(prov)
    lines.append("# DO NOT EDIT BY HAND \u2014 regenerate via tt.regression.generate")
    lines.append("")
    return lines


def _imports(spec: GenerationSpec) -> list[str]:
    """Emit module-level import lines.

    Args:
        spec: Generation specification.

    Returns:
        Import lines plus a trailing blank line.
    """
    lines: list[str] = []
    lines.append("from __future__ import annotations")
    lines.append("")
    lines.append("import os")
    lines.append("import tempfile")
    lines.append("import taketurn")
    needs_pointer = False
    needs_factory = False
    for exp in spec.expectations:
        if getattr(exp, "pointer", None) is not None:
            needs_pointer = True
    for target in spec.targets:
        if isinstance(target, FactoryTarget):
            needs_factory = True
    if needs_pointer and needs_factory:
        lines.append("from taketurn.regression import load_factory, resolve_pointer")
    elif needs_pointer:
        lines.append("from taketurn.regression import resolve_pointer")
    elif needs_factory:
        lines.append("from taketurn.regression import load_factory")
    lines.append("")
    return lines


def _target_block(spec: GenerationSpec) -> list[str]:
    """Emit target binding statements from recorded target snapshots.

    Args:
        spec: Generation specification.

    Returns:
        Indented binding statements.

    Raises:
        UnsupportedOperationError: For unknown target kinds (TT-153).
    """
    lines: list[str] = []
    for target in sorted(spec.targets, key=lambda t: t.binding_ref):
        if isinstance(target, WindowTarget):
            kwargs: list[str] = []
            if target.title is not None:
                kwargs.append("title=" + _lit(target.title))
            if target.process_id is not None:
                kwargs.append("process_id=" + _lit(target.process_id))
            if target.class_name is not None:
                kwargs.append("class_name=" + _lit(target.class_name))
            joined = ", ".join(kwargs)
            if joined:
                lines.append("    tt.window.attach(session_id, " + joined + ")")
            else:
                lines.append("    tt.window.attach(session_id)")
        elif isinstance(target, InstrumentTarget):
            lines.append(
                "    tt.instrument.attach_mcp(session_id, connection="
                + _lit(target.connection_name)
                + ")"
            )
        elif isinstance(target, FactoryTarget):
            lines.append("    # Factory target loaded by session create")
        else:
            raise UnsupportedOperationError(reason="unknown_target_kind", position=None, verb=None)
    return lines


def _snapshot_attach_line(snapshot: Any) -> str:
    """Emit a window attach statement from a recorded WindowTargetSnapshot.

    Args:
        snapshot: Recorded target snapshot with title/process_id/class_name.

    Returns:
        Indented attach statement.
    """
    kwargs: list[str] = []
    title = getattr(snapshot, "title", None)
    process_id = getattr(snapshot, "process_id", None)
    class_name = getattr(snapshot, "class_name", None)
    if title is not None:
        kwargs.append("title=" + _lit(title))
    if process_id is not None:
        kwargs.append("process_id=" + _lit(process_id))
    if class_name is not None:
        kwargs.append("class_name=" + _lit(class_name))
    joined = ", ".join(kwargs)
    if joined:
        return "    tt.window.attach(session_id, " + joined + ")"
    return "    tt.window.attach(session_id)"


def _emit_snapshot_module(snapshot: Any) -> str:
    """Emit a minimal regression module bound to a recorded target snapshot.

    Args:
        snapshot: Recorded WindowTargetSnapshot to attach.

    Returns:
        LF-only module source ending with a single newline.
    """
    run_id = getattr(snapshot, "binding_ref", "snapshot") or "snapshot"
    lines: list[str] = []
    lines.append("SOURCE_RUN_ID: str = " + _lit(str(run_id)))
    lines.append("")
    lines.append("")
    lines.append(
        "def run_regression(tt: taketurn.TakeTurn, session_id: str) -> taketurn.SequenceResult:"
    )
    lines.append(_snapshot_attach_line(snapshot))
    # IMPLEMENTATION DECISION: emit tt.interact without a label kwarg.
    # Rationale: TakeTurn.interact has no label parameter (session_id, *,
    # max_steps, max_runtime_ms, evidence, recording); emitting label= made
    # every generated module unrunnable (TypeError, D-18..D-24). The
    # regression run id remains in SOURCE_RUN_ID and provenance headers.
    # Alternatives: add label to interact (public API change, forbidden).
    lines.append(
        "    ix = tt.interact(session_id,"
        + ', evidence=taketurn.EvidencePolicy(retention="always"))'
    )
    # IMPLEMENTATION DECISION: execute the finalized Interaction, not the
    # builder. Rationale: TakeTurn.execute takes an Interaction snapshot;
    # InteractionBuilder.run() finalizes it (D-18..D-24 root cause, same as
    # the label kwarg above). Alternatives: none (only finalizer path).
    lines.append("    return tt.execute(ix.run())")
    lines.append("")
    return "\n".join(lines) + "\n"


def _step_line(step: EmittableStep) -> str:
    """Emit a single recorder call line.

    Args:
        step: Emittable step snapshot.

    Returns:
        Indented recorder call source line.

    Raises:
        UnsupportedOperationError: For unknown family or verb (TT-153).
    """
    args_dict: dict[str, Any] = dict(step.args)
    timing = ["before_ms=" + _lit(step.before_ms), "after_ms=" + _lit(step.after_ms)]
    if step.family == "window":
        if step.verb == "key":
            return "    ix.window.key(" + _lit(args_dict["key"]) + ", " + ", ".join(timing) + ")"
        if step.verb == "key_down":
            return (
                "    ix.window.key_down(" + _lit(args_dict["key"]) + ", " + ", ".join(timing) + ")"
            )
        if step.verb == "key_up":
            return "    ix.window.key_up(" + _lit(args_dict["key"]) + ", " + ", ".join(timing) + ")"
        if step.verb == "type_text":
            return (
                "    ix.window.type_text("
                + _lit(args_dict["text"])
                + ", "
                + ", ".join(timing)
                + ")"
            )
        if step.verb == "hotkey":
            return (
                "    ix.window.hotkey(" + _lit(args_dict["keys"]) + ", " + ", ".join(timing) + ")"
            )
        if step.verb == "click":
            at_val = args_dict.get("at")
            btn_val = args_dict.get("button", "left")
            return (
                "    ix.window.click(at="
                + _lit(at_val)
                + ", button="
                + _lit(btn_val)
                + ", "
                + ", ".join(timing)
                + ")"
            )
        if step.verb == "double_click":
            at_val = args_dict.get("at")
            btn_val = args_dict.get("button", "left")
            return (
                "    ix.window.double_click(at="
                + _lit(at_val)
                + ", button="
                + _lit(btn_val)
                + ", "
                + ", ".join(timing)
                + ")"
            )
        if step.verb == "move":
            return "    ix.window.move(at=" + _lit(args_dict["at"]) + ", " + ", ".join(timing) + ")"
        if step.verb == "pointer_down":
            at_val = args_dict.get("at")
            btn_val = args_dict.get("button", "left")
            return (
                "    ix.window.pointer_down(at="
                + _lit(at_val)
                + ", button="
                + _lit(btn_val)
                + ", "
                + ", ".join(timing)
                + ")"
            )
        if step.verb == "pointer_up":
            at_val = args_dict.get("at")
            btn_val = args_dict.get("button", "left")
            return (
                "    ix.window.pointer_up(at="
                + _lit(at_val)
                + ", button="
                + _lit(btn_val)
                + ", "
                + ", ".join(timing)
                + ")"
            )
        if step.verb == "drag":
            return (
                "    ix.window.drag(start="
                + _lit(args_dict["start"])
                + ", end="
                + _lit(args_dict["end"])
                + ", button="
                + _lit(args_dict.get("button", "left"))
                + ", "
                + ", ".join(timing)
                + ")"
            )
        if step.verb == "scroll":
            return (
                "    ix.window.scroll(delta="
                + _lit(args_dict["delta"])
                + ", at="
                + _lit(args_dict.get("at"))
                + ", "
                + ", ".join(timing)
                + ")"
            )
        raise UnsupportedOperationError(
            reason="unknown_window_verb", position=step.position, verb=step.verb
        )
    if step.family == "observe":
        if step.verb == "screenshot":
            label_val = args_dict.get("label")
            if label_val is not None:
                return (
                    "    ix.observe.screenshot(label="
                    + _lit(label_val)
                    + ", "
                    + ", ".join(timing)
                    + ")"
                )
            return "    ix.observe.screenshot(" + ", ".join(timing) + ")"
        if step.verb == "crop":
            return (
                "    ix.observe.crop(source_op_id="
                + _lit(args_dict["source_op_id"])
                + ", region="
                + _lit(args_dict["region"])
                + ", "
                + ", ".join(timing)
                + ")"
            )
        raise UnsupportedOperationError(
            reason="unknown_observe_verb", position=step.position, verb=step.verb
        )
    if step.family == "instrument":
        timeout_ms = step.timeout_ms if step.timeout_ms is not None else 5000
        timing.append("timeout_ms=" + _lit(timeout_ms))
        if step.verb == "call":
            return (
                "    ix.instrument.call(name="
                + _lit(args_dict["name"])
                + ", arguments="
                + _lit(args_dict.get("arguments", {}))
                + ", "
                + ", ".join(timing)
                + ")"
            )
        if step.verb == "read":
            return (
                "    ix.instrument.read(uri="
                + _lit(args_dict["uri"])
                + ", "
                + ", ".join(timing)
                + ")"
            )
        if step.verb == "list_tools":
            return "    ix.instrument.list_tools(" + ", ".join(timing) + ")"
        if step.verb == "list_resources":
            return "    ix.instrument.list_resources(" + ", ".join(timing) + ")"
        raise UnsupportedOperationError(
            reason="unknown_instrument_verb", position=step.position, verb=step.verb
        )
    if step.family == "timing":
        if step.verb == "wait":
            return (
                "    ix.wait(duration_ms="
                + _lit(args_dict.get("duration_ms", 0))
                + ", "
                + ", ".join(timing)
                + ")"
            )
        raise UnsupportedOperationError(
            reason="unknown_timing_verb", position=step.position, verb=step.verb
        )
    raise UnsupportedOperationError(
        reason="unknown_family", position=step.position, verb=step.family
    )


def _assertion_lines(expectations: Sequence[Any]) -> list[str]:
    """Render structural assertion lines via duck-typing.

    Args:
        expectations: Structural expectation items.

    Returns:
        Indented assert statements.

    Raises:
        UnsupportedOperationError: For unsupported expectation kinds (TT-153).
    """
    lines: list[str] = []
    if len(expectations) == 0:
        lines.append("    pass")
        return lines
    for exp in expectations:
        idx = exp.step - 1
        describe = getattr(exp, "describe", None)
        if callable(describe):
            desc = exp.describe()
        else:
            desc = "Step " + str(exp.step)
        if getattr(exp, "status", None) is not None:
            msg = _lit("Expectation failed at step " + str(exp.step) + ": " + desc)
            lines.append(
                "    assert result.steps["
                + str(idx)
                + "].status == "
                + _lit(exp.status)
                + ", "
                + msg
            )
        elif getattr(exp, "pointer", None) is not None:
            ptr = _lit(exp.pointer)
            msg = _lit("Expectation failed at step " + str(exp.step) + ": " + desc)
            if getattr(exp, "equals", None) is not None:
                lines.append(
                    "    assert resolve_pointer(result.steps["
                    + str(idx)
                    + "].value, "
                    + ptr
                    + ") == "
                    + _lit(exp.equals)
                    + ", "
                    + msg
                )
            elif getattr(exp, "contains", None) is not None:
                lines.append(
                    "    assert "
                    + _lit(exp.contains)
                    + " in str(resolve_pointer(result.steps["
                    + str(idx)
                    + "].value, "
                    + ptr
                    + ")), "
                    + msg
                )
            else:
                raise UnsupportedOperationError(reason="unsupported_expectation_kind")
        elif getattr(exp, "present", None) is True:
            msg = _lit("Observation missing at step " + str(exp.step) + ": " + desc)
            lines.append(
                "    assert result.steps[" + str(idx) + "].observation is not None, " + msg
            )
            if getattr(exp, "width", None) is not None:
                lines.append(
                    "    assert result.steps["
                    + str(idx)
                    + "].observation.width == "
                    + _lit(exp.width)
                    + ", "
                    + msg
                )
            if getattr(exp, "height", None) is not None:
                lines.append(
                    "    assert result.steps["
                    + str(idx)
                    + "].observation.height == "
                    + _lit(exp.height)
                    + ", "
                    + msg
                )
        else:
            raise UnsupportedOperationError(reason="unsupported_expectation_kind")
    return lines


def _test_function(spec: GenerationSpec) -> list[str]:
    """Emit the ADR-807 test function.

    Args:
        spec: Generation specification.

    Returns:
        Test function lines.

    Raises:
        UnsupportedOperationError: For unsupported session modes (TT-153).
    """
    lines: list[str] = []
    lines.append("def " + spec.test_name + "() -> None:")
    lines.append(
        '    storage_root = os.environ.get("TAKETURN_STORAGE_ROOT") or tempfile.mkdtemp(prefix="tt-regression-")'
    )
    lines.append("    tt = taketurn.TakeTurn(storage_root=storage_root)")
    factory_target: FactoryTarget | None = None
    for target in spec.targets:
        if isinstance(target, FactoryTarget):
            factory_target = target
    lines.append("    session_id = None")
    if spec.session_mode == "create":
        if factory_target is not None:
            lines.append("    target_obj = load_factory(" + _lit(factory_target.factory) + ")()")
            lines.append("    session_id = tt.sessions.create(target=target_obj)")
    elif spec.session_mode == "attach":
        lines.append('    session_id = os.environ.get("TAKETURN_SESSION_ID")')
        lines.append("    if not session_id:")
        lines.append(
            '        raise RuntimeError("TAKETURN_SESSION_ID environment variable required for attach mode")'
        )
        lines.append("    tt.sessions.attach(session_id)")
    else:
        raise UnsupportedOperationError(reason="unsupported_session_mode")
    lines.append("    try:")
    lines.append("        if session_id is not None:")
    lines.append("            result = run_regression(tt, session_id)")
    lines.append("        else:")
    lines.append("            result = tt.runs.load(SOURCE_RUN_ID)")
    lines.append(
        "        with tt.regression.failure_evidence(result, source_run_id=SOURCE_RUN_ID):"
    )
    lines.append("            check_expectations(result)")
    lines.append("    finally:")
    lines.append("        if session_id is not None:")
    lines.append("            try:")
    lines.append("                tt.release_all(session_id)")
    lines.append("            except Exception:")
    lines.append("                pass")
    if spec.session_mode == "create":
        lines.append("            try:")
        lines.append("                tt.sessions.close(session_id)")
        lines.append("            except Exception:")
        lines.append("                pass")
    elif spec.session_mode == "attach":
        lines.append("            try:")
        lines.append("                tt.sessions.detach(session_id)")
        lines.append("            except Exception:")
        lines.append("                pass")
    lines.append("        tt.shutdown()")
    return lines


def emit_module(spec: GenerationSpec | Any) -> str:
    """Emit a complete regression test module.

    Args:
        spec: Generation specification, or a recorded WindowTargetSnapshot
            for snapshot-bound emission.

    Returns:
        LF-only module source ending with a single newline.
    """
    if not isinstance(spec, GenerationSpec):
        return _emit_snapshot_module(spec)
    all_lines: list[str] = []
    all_lines.extend(_header(spec))
    all_lines.extend(_imports(spec))
    all_lines.append("SOURCE_RUN_ID: str = " + _lit(spec.run_id))
    all_lines.append("")
    all_lines.append("")
    all_lines.append(
        "def run_regression(tt: taketurn.TakeTurn, session_id: str) -> taketurn.SequenceResult:"
    )
    all_lines.extend(_target_block(spec))
    all_lines.append(
        "    ix = tt.interact(session_id,"
        + ' evidence=taketurn.EvidencePolicy(retention="always"))'
    )
    for step in sorted(spec.steps, key=lambda s: s.position):
        all_lines.append(_step_line(step))
    all_lines.append("    return tt.execute(ix.run())")
    all_lines.append("")
    all_lines.append("")
    all_lines.append("def check_expectations(result: taketurn.SequenceResult) -> None:")
    all_lines.extend(_assertion_lines(spec.expectations))
    all_lines.append("")
    all_lines.append("")
    all_lines.extend(_test_function(spec))
    all_lines.append("")
    return "\n".join(all_lines)
