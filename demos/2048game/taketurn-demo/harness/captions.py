"""Pure timeline caption derivation for the Phase 7 catalogue pipeline (ADR-706)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from harness.errors import CatalogueError

SEPARATOR: Final[str] = " · "
SCHEMA_VERSION_SUPPORTED: Final[int] = 1
MOVE_CAP_LIMITATION: Final[str] = "60-move cap"


def _is_int(value: Any) -> bool:
    """Return True when value is an int and not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_screenshot_op(op: Mapping[str, Any] | None) -> bool:
    """Return True when op is an observe/screenshot operation."""
    return op is not None and op.get("family") == "observe" and op.get("verb") == "screenshot"


def _validate_schema(package: Mapping[str, Any], spec: Any) -> Mapping[str, Any]:
    """Validate that package carries a RunPackage v1 manifest document."""
    manifest = package.get("manifest")
    if not isinstance(manifest, Mapping):
        raise CatalogueError(
            "package has no manifest document",
            reason="unsupported_package_schema",
            clip_id=spec.clip_id,
        )
    version = manifest.get("package_schema_version")
    if not (_is_int(version) and version == SCHEMA_VERSION_SUPPORTED):
        raise CatalogueError(
            f"unsupported package_schema_version: {version}",
            reason="unsupported_package_schema",
            clip_id=spec.clip_id,
            run_id=manifest.get("run_id"),
        )
    return manifest


def _screenshot_ops(operations_doc: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Select screenshot operations in ascending position order."""
    items = operations_doc.get("items", []) if isinstance(operations_doc, Mapping) else []
    selected = [op for op in items if isinstance(op, Mapping) and _is_screenshot_op(op)]
    return sorted(selected, key=lambda op: op.get("position", 0))


def _label_for(op: Mapping[str, Any]) -> str:
    """Derive the frame label matching RunsFacade export rules."""
    raw = op.get("label")
    if not raw:
        args = op.get("args")
        raw = args.get("label") if isinstance(args, Mapping) else None
    if not raw:
        raw = op.get("operation_id")
    return str(raw)


def _render_action(op: Mapping[str, Any] | None, fallback_verb: str) -> str:
    """Render a deterministic action token from an operation verb and closed arg rules."""
    if op is None:
        return fallback_verb
    verb = str(op.get("verb", ""))
    args_raw = op.get("args")
    args: Mapping[str, Any] = args_raw if isinstance(args_raw, Mapping) else {}
    if verb in ("key", "key_down", "key_up"):
        key_val = args.get("key")
        if isinstance(key_val, str) and key_val:
            return f"{verb} {key_val}"
    if verb == "hotkey":
        keys_val = args.get("keys")
        if (
            isinstance(keys_val, Sequence)
            and not isinstance(keys_val, (str, bytes))
            and len(keys_val) > 0
        ):
            return "hotkey " + "+".join(str(k) for k in keys_val)
    if verb == "call":
        name_val = args.get("name")
        if isinstance(name_val, str) and name_val:
            return name_val
    if verb == "read":
        uri_val = args.get("uri")
        if isinstance(uri_val, str) and uri_val:
            return f"read {uri_val}"
    return verb


def _state_segments(package: Mapping[str, Any], screenshot_step_index: int) -> list[str]:
    """Emit Move/Score/Max segments from the nearest ok get_state step result."""
    steps_doc = package.get("steps")
    steps = steps_doc.get("items", []) if isinstance(steps_doc, Mapping) else []
    ops_doc = package.get("operations")
    ops_items = ops_doc.get("items", []) if isinstance(ops_doc, Mapping) else []
    ops_by_id: dict[Any, Mapping[str, Any]] = {
        op["operation_id"]: op
        for op in ops_items
        if isinstance(op, Mapping) and "operation_id" in op
    }

    candidates: list[Mapping[str, Any]] = []
    for step in steps:
        if not isinstance(step, Mapping) or not _is_int(step.get("index")):
            continue
        if step.get("status") != "ok" or not isinstance(step.get("value"), Mapping):
            continue
        op = ops_by_id.get(step.get("operation_id"))
        if op is None or op.get("family") != "instrument" or op.get("verb") != "call":
            continue
        args = op.get("args")
        if isinstance(args, Mapping) and args.get("name") == "get_state":
            candidates.append(step)

    if not candidates:
        return []

    preceding = [c for c in candidates if c["index"] <= screenshot_step_index]
    chosen = (
        max(preceding, key=lambda c: c["index"])
        if preceding
        else min(candidates, key=lambda c: c["index"])
    )
    value = chosen["value"]
    segments: list[str] = []
    for key, prefix in (("move", "Move "), ("score", "Score "), ("max", "Max ")):
        v = value.get(key)
        if _is_int(v):
            segments.append(f"{prefix}{v}")
    return segments


def _assertion_segment(package: Mapping[str, Any], screenshot_step_index: int) -> str | None:
    """Emit an optional assertion-outcome segment from steps at or before the screenshot."""
    steps_doc = package.get("steps")
    steps = steps_doc.get("items", []) if isinstance(steps_doc, Mapping) else []
    ops_doc = package.get("operations")
    ops_items = ops_doc.get("items", []) if isinstance(ops_doc, Mapping) else []
    ops_by_id: dict[Any, Mapping[str, Any]] = {
        op["operation_id"]: op
        for op in ops_items
        if isinstance(op, Mapping) and "operation_id" in op
    }

    ordered = sorted(
        (
            step
            for step in steps
            if isinstance(step, Mapping)
            and _is_int(step.get("index"))
            and step["index"] <= screenshot_step_index
        ),
        key=lambda s: s["index"],
        reverse=True,
    )
    for step in ordered:
        op = ops_by_id.get(step.get("operation_id"))
        if _is_screenshot_op(op):
            continue
        if step.get("status") != "ok":
            code = step.get("error_code") or "error"
            return f"fail {code}"
        if op is not None and op.get("family") == "instrument" and op.get("verb") == "call":
            args = op.get("args")
            name = str(args.get("name", "")) if isinstance(args, Mapping) else ""
            if name.startswith("assert"):
                return f"pass {name}"
    return None


def derive_captions(package: Mapping[str, Any], spec: Any) -> dict[str, str]:
    """Derive one caption per screenshot label in ascending operation order.

    Args:
        package: Six-part RunPackage v1 documents mapping (manifest, operations,
            steps, timeline, instrumentation, diagnostics).
        spec: Duck-typed ClipSpec providing ``clip_id`` and ``known_limitations``.

    Returns:
        Insertion-ordered mapping from screenshot label to formatted caption string.

    Raises:
        CatalogueError: With ``reason="unsupported_package_schema"`` if the package
            manifest is missing or not schema v1, or ``reason="no_screenshots"`` if
            the package contains zero screenshot operations.
    """
    manifest = _validate_schema(package, spec)
    operations_doc = package.get("operations")
    steps_doc = package.get("steps")
    ops = _screenshot_ops(operations_doc if isinstance(operations_doc, Mapping) else {})
    if not ops:
        raise CatalogueError(
            "package has no screenshot operations",
            reason="no_screenshots",
            clip_id=spec.clip_id,
            run_id=manifest.get("run_id"),
        )

    raw_ops = operations_doc.get("items", []) if isinstance(operations_doc, Mapping) else []
    all_ops = sorted(
        (op for op in raw_ops if isinstance(op, Mapping)),
        key=lambda op: op.get("position", 0),
    )
    raw_steps = steps_doc.get("items", []) if isinstance(steps_doc, Mapping) else []
    step_by_op: dict[Any, Mapping[str, Any]] = {}
    for step in raw_steps:
        if (
            isinstance(step, Mapping)
            and "operation_id" in step
            and step["operation_id"] not in step_by_op
        ):
            step_by_op[step["operation_id"]] = step

    n_steps = len(raw_steps)
    if n_steps == 0:
        n_steps = manifest.get("step_count") or 0

    captions: dict[str, str] = {}
    for shot in ops:
        label = _label_for(shot)
        step = step_by_op.get(shot.get("operation_id"))
        if step is not None and _is_int(step.get("index")):
            k = step["index"] + 1
            shot_step_index = step["index"]
        else:
            k = shot.get("position", 0)
            shot_step_index = shot.get("position", 1) - 1
        n = n_steps if n_steps > 0 else k

        shot_pos = shot.get("position", 0)
        preceding: Mapping[str, Any] | None = None
        for op in all_ops:
            if op.get("position", 0) < shot_pos and not _is_screenshot_op(op):
                preceding = op

        action = _render_action(preceding, str(shot.get("verb", "screenshot")))
        parts = [f"Clip {spec.clip_id}", f"step {k}/{n}", action]
        parts.extend(_state_segments(package, shot_step_index))
        assertion = _assertion_segment(package, shot_step_index)
        if assertion is not None:
            parts.append(assertion)
        captions[label] = SEPARATOR.join(parts)

    return captions


def derive_stop_reason(package: Mapping[str, Any], spec: Any) -> str:
    """Derive the final-frame stop-reason string for a RunPackage v1 document set.

    Args:
        package: Six-part RunPackage v1 documents mapping.
        spec: Duck-typed ClipSpec providing ``clip_id`` and ``known_limitations``.

    Returns:
        One of ``"PASSED"``, ``"STOPPED: 60-move cap"``, or
        ``"FAILED: <code> <short reason>[ (<limitation id>)]"``.

    Raises:
        CatalogueError: With ``reason="unsupported_package_schema"`` if the package
            manifest is missing, not schema v1, or has an unsupported ``status``.
    """
    manifest = _validate_schema(package, spec)
    status = manifest.get("status")
    limitations = tuple(spec.known_limitations or ())

    if status == "completed":
        if MOVE_CAP_LIMITATION in limitations:
            return f"STOPPED: {MOVE_CAP_LIMITATION}"
        return "PASSED"

    if status == "failed":
        diagnostics_raw = package.get("diagnostics")
        diagnostics: Mapping[str, Any] = (
            diagnostics_raw if isinstance(diagnostics_raw, Mapping) else {}
        )
        primary_code = diagnostics.get("primary_code")
        code: str | None = primary_code if isinstance(primary_code, str) and primary_code else None

        steps_doc = package.get("steps")
        raw_steps = steps_doc.get("items", []) if isinstance(steps_doc, Mapping) else []
        failing_op_id = manifest.get("failing_operation_id")

        failing_step: Mapping[str, Any] | None = None
        if failing_op_id is not None:
            for step in raw_steps:
                if isinstance(step, Mapping) and step.get("operation_id") == failing_op_id:
                    failing_step = step
                    break
        if failing_step is None:
            for step in raw_steps:
                if isinstance(step, Mapping) and step.get("status") == "failed":
                    failing_step = step
                    break

        if code is None and failing_step is not None:
            err_code = failing_step.get("error_code")
            if isinstance(err_code, str) and err_code:
                code = err_code
        if code is None:
            code = "UNKNOWN"

        primary_message = diagnostics.get("primary_message")
        message: str | None = (
            primary_message if isinstance(primary_message, str) and primary_message else None
        )
        if message is None:
            ops_doc = package.get("operations")
            raw_ops = ops_doc.get("items", []) if isinstance(ops_doc, Mapping) else []
            target_op_id = (
                failing_op_id
                if failing_op_id is not None
                else (failing_step.get("operation_id") if failing_step is not None else None)
            )
            failing_op: Mapping[str, Any] | None = None
            if target_op_id is not None:
                for op in raw_ops:
                    if isinstance(op, Mapping) and op.get("operation_id") == target_op_id:
                        failing_op = op
                        break
            message = _render_action(failing_op, code)

        limitation = next(
            (item for item in limitations if isinstance(item, str) and item.startswith("F-")), None
        )
        if limitation is not None:
            return f"FAILED: {code} {message} ({limitation})"
        return f"FAILED: {code} {message}"

    raise CatalogueError(
        f"unsupported package status: {status}",
        reason="unsupported_package_schema",
        clip_id=spec.clip_id,
        run_id=manifest.get("run_id"),
    )
