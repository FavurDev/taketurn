"""Harness-side public-facade RunPackage recorder (ADR-802).

Records one RunPackage for an already-attached session using only the injected
public TakeTurn facade. Stdlib + ``harness.errors`` only; never imports
``taketurn``, ``scripts``, or ``tests``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.errors import HarnessError


@dataclass(frozen=True)
class RecordedPackage:
    """Identity and status of a RunPackage recorded through the public facade."""

    run_id: str
    package_path: str
    labels: tuple[str, ...]
    status: str


def _extract_tt_code(exc: BaseException) -> str | None:
    """Extract a TakeTurn error code (e.g. ``TT-145``) from an exception or its cause."""
    candidate = getattr(exc, "code", None)
    if isinstance(candidate, str) and candidate:
        return candidate
    cause = getattr(exc, "__cause__", None)
    if cause is not None:
        candidate = getattr(cause, "code", None)
        if isinstance(candidate, str) and candidate:
            return candidate
    candidate = getattr(exc, "tt_code", None)
    if isinstance(candidate, str) and candidate:
        return candidate
    return None


def record_observation_package(
    turn: Any,
    session_id: str,
    labels: Sequence[str],
    *,
    between: Sequence[Callable[[Any], None]] | None = None,
    recording: Any = None,
    evidence: Any = None,
) -> RecordedPackage:
    """Record one RunPackage for an attached session using only the injected public facade.

    Builds a single interaction with one ``observe.screenshot(label=...)`` per
    label in order (optionally interleaving ``between[i](builder)`` after each
    preceding screenshot), executes it once without retry, resolves the run
    through ``turn.runs.load(run_id)``, and emits
    ``PACKAGE_RECORDED RUN_ID=<id> LABELS=<k>``.

    Args:
        turn: Injected public TakeTurn facade instance.
        session_id: Attached window session identifier.
        labels: Non-empty sequence of non-blank screenshot label strings.
        between: Optional sequence of ``len(labels) - 1`` callables invoked as
            ``between[i](builder)`` immediately after ``labels[i]``'s screenshot.
        recording: Optional recording policy forwarded to ``turn.interact`` when not ``None``.
        evidence: Optional evidence policy forwarded to ``turn.interact`` when not ``None``.

    Returns:
        Frozen :class:`RecordedPackage` with ``run_id``, ``package_path``,
        ``labels``, and ``status``.

    Raises:
        HarnessError: With ``reason="invalid_label"`` if ``labels`` is empty or
            contains a blank/non-string entry; ``reason="invalid_arguments"`` if
            ``between`` length does not equal ``len(labels) - 1``; or
            ``reason="package_record_failed"`` (preserving ``tt_code``) if any
            facade call fails or ``execute`` returns no ``run_id``.
    """
    label_list = list(labels)
    if not label_list:
        raise HarnessError("labels must be a non-empty sequence", reason="invalid_label")
    for label in label_list:
        if not isinstance(label, str) or not label.strip():
            raise HarnessError("label must be a non-empty string", reason="invalid_label")

    if between is not None and len(between) != len(label_list) - 1:
        raise HarnessError(
            "between must have exactly len(labels) - 1 entries",
            reason="invalid_arguments",
        )

    try:
        if recording is None and evidence is None:
            builder = turn.interact(session_id)
        else:
            builder = turn.interact(session_id, recording=recording, evidence=evidence)

        for index, label in enumerate(label_list):
            builder.observe.screenshot(label=label)
            if between is not None and index < len(label_list) - 1:
                between[index](builder)

        interaction = builder.run()
        result = turn.execute(interaction)

        run_id = str(getattr(result, "run_id", "") or "")
        if not run_id:
            raise HarnessError("execute returned no run_id", reason="package_record_failed")

        package = turn.runs.load(run_id)
    except HarnessError:
        raise
    except Exception as exc:
        tt_code = _extract_tt_code(exc)
        raise HarnessError(
            f"package recording failed: {exc}",
            reason="package_record_failed",
            tt_code=tt_code,
        ) from exc

    package_path = ""
    explicit = getattr(package, "package_path", None)
    if isinstance(explicit, str) and explicit:
        package_path = explicit
    else:
        config = getattr(turn, "config", None)
        storage_root = getattr(config, "storage_root", None)
        if storage_root is not None:
            package_path = str(Path(storage_root) / "runs" / run_id)

    status = ""
    package_status = getattr(package, "status", None)
    if isinstance(package_status, str) and package_status:
        status = package_status
    else:
        result_status = getattr(result, "status", None)
        if isinstance(result_status, str) and result_status:
            status = result_status

    print(f"PACKAGE_RECORDED RUN_ID={run_id} LABELS={len(label_list)}", flush=True)
    return RecordedPackage(
        run_id=run_id,
        package_path=package_path,
        labels=tuple(label_list),
        status=status,
    )
