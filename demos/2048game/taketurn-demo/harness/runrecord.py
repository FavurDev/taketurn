"""Per-run record model, atomic persistence, and stdout run-line formatting.

Implements the ``taketurn-demo/run-record/1`` schema with status immutability
on rewrite, atomic temp-file-plus-replace persistence, an injectable redaction
hook for failure messages, and the three-line stdout convention.
"""

from __future__ import annotations

import itertools
import json
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO, cast

from harness.errors import HarnessError

RUN_RECORD_SCHEMA: str = "taketurn-demo/run-record/1"
ALLOWED_STATUSES: tuple[str, ...] = ("passed", "failed")
FAILURE_KEYS: frozenset[str] = frozenset(("step", "error_type", "message"))
RECORDING_KEYS: frozenset[str] = frozenset(("requested", "used", "frame_count"))
RECORD_FIELD_ORDER: tuple[str, ...] = (
    "schema",
    "script",
    "clip",
    "platform",
    "run_id",
    "package_path",
    "status",
    "exit_code",
    "failure",
    "recording",
    "seed",
    "started_utc",
    "finished_utc",
    "taketurn_version",
)
_TMP_COUNTER = itertools.count(1)


@dataclass(frozen=True, kw_only=True)
class RunRecord:
    """Immutable per-run record persisted under ``<storage_root>/harness-records/``."""

    schema: str = RUN_RECORD_SCHEMA
    script: str
    clip: str
    platform: str
    run_id: str
    package_path: str
    status: str
    exit_code: int
    failure: dict[str, str] | None = None
    recording: dict[str, object]
    seed: int | None = None
    started_utc: str
    finished_utc: str
    taketurn_version: str
    children: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        """Validate schema, status, run_id safety, and nested object shapes."""
        if self.status not in ALLOWED_STATUSES:
            raise HarnessError(f"invalid status: {self.status}", reason="invalid_record")
        if self.schema != RUN_RECORD_SCHEMA:
            raise HarnessError(f"invalid schema: {self.schema}", reason="invalid_record")
        if (
            not isinstance(self.run_id, str)
            or not self.run_id
            or "/" in self.run_id
            or "\\" in self.run_id
            or ".." in self.run_id
        ):
            raise HarnessError(f"invalid run_id: {self.run_id}", reason="invalid_record")
        if self.failure is not None and (
            not isinstance(self.failure, dict) or set(self.failure.keys()) != FAILURE_KEYS
        ):
            raise HarnessError("invalid failure object", reason="invalid_record")
        if not isinstance(self.recording, dict) or set(self.recording.keys()) != RECORDING_KEYS:
            raise HarnessError("invalid recording object", reason="invalid_record")

    def to_dict(
        self,
        *,
        redact: Callable[[str], str] | None = None,
    ) -> dict[str, object]:
        """Serialize the record to an ordered JSON-ready dictionary.

        Args:
            redact: Optional callable applied to ``failure["message"]`` when
                ``failure`` is present.

        Returns:
            Dictionary containing the 14 architecture fields plus ``children``
            when set.
        """
        failure_copy: dict[str, str] | None
        if self.failure is not None:
            failure_copy = dict(self.failure)
            if redact is not None:
                failure_copy["message"] = redact(failure_copy["message"])
        else:
            failure_copy = None

        result: dict[str, object] = {
            "schema": self.schema,
            "script": self.script,
            "clip": self.clip,
            "platform": self.platform,
            "run_id": self.run_id,
            "package_path": self.package_path,
            "status": self.status,
            "exit_code": self.exit_code,
            "failure": failure_copy,
            "recording": dict(self.recording),
            "seed": self.seed,
            "started_utc": self.started_utc,
            "finished_utc": self.finished_utc,
            "taketurn_version": self.taketurn_version,
        }
        if self.children is not None:
            result["children"] = list(self.children)
        return result

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> RunRecord:
        """Construct a validated :class:`RunRecord` from a JSON mapping.

        Args:
            data: Mapping containing every field in ``RECORD_FIELD_ORDER``.

        Returns:
            Validated :class:`RunRecord` instance.

        Raises:
            HarnessError: With ``reason="invalid_record"`` if ``data`` is not
                a mapping, is missing a required field, or fails validation.
        """
        if not isinstance(data, Mapping):
            raise HarnessError("record data must be a mapping", reason="invalid_record")
        for field_name in RECORD_FIELD_ORDER:
            if field_name not in data:
                raise HarnessError(
                    f"missing record field: {field_name}",
                    reason="invalid_record",
                )

        raw_children = data.get("children")
        children: tuple[str, ...] | None
        if raw_children is None:
            children = None
        elif isinstance(raw_children, (list, tuple)):
            children = tuple(str(item) for item in raw_children)
        else:
            raise HarnessError("invalid children field", reason="invalid_record")

        raw_failure = data["failure"]
        failure = dict(raw_failure) if isinstance(raw_failure, dict) else raw_failure
        raw_recording = data["recording"]
        recording = dict(raw_recording) if isinstance(raw_recording, dict) else raw_recording

        return cls(
            schema=cast(str, data["schema"]),
            script=cast(str, data["script"]),
            clip=cast(str, data["clip"]),
            platform=cast(str, data["platform"]),
            run_id=cast(str, data["run_id"]),
            package_path=cast(str, data["package_path"]),
            status=cast(str, data["status"]),
            exit_code=cast(int, data["exit_code"]),
            failure=cast(dict[str, str] | None, failure),
            recording=cast(dict[str, object], recording),
            seed=cast(int | None, data["seed"]),
            started_utc=cast(str, data["started_utc"]),
            finished_utc=cast(str, data["finished_utc"]),
            taketurn_version=cast(str, data["taketurn_version"]),
            children=children,
        )


def write_run_record(
    record: RunRecord,
    storage_root: Path | str,
    *,
    redact: Callable[[str], str] | None = None,
    replace: Callable[[str, str], None] | None = None,
) -> Path:
    """Atomically write ``record`` to ``<storage_root>/harness-records/<run_id>.json``.

    If the target file already exists, its ``status`` is checked: a matching
    status is an idempotent no-op returning the existing path, while a
    differing status or unreadable file raises ``HarnessError(reason="status_immutable")``.

    Args:
        record: Validated :class:`RunRecord` to persist.
        storage_root: Parent TakeTurn storage directory.
        redact: Optional callable forwarded to :meth:`RunRecord.to_dict`.
        replace: Optional atomic-replace callable (defaults to :func:`os.replace`).

    Returns:
        Path to the persisted JSON record file.

    Raises:
        HarnessError: With ``reason="status_immutable"`` if an existing record
            has a different status or cannot be parsed.
        OSError: If writing, syncing, or replacing the temp file fails.
    """
    records_dir = Path(storage_root) / "harness-records"
    records_dir.mkdir(parents=True, exist_ok=True)
    target = records_dir / f"{record.run_id}.json"

    if target.exists():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise HarnessError(
                f"existing record unreadable: {target}",
                reason="status_immutable",
            ) from exc
        existing_status = existing.get("status") if isinstance(existing, dict) else None
        if existing_status != record.status:
            raise HarnessError(
                f"record status is immutable: existing {existing_status}, new {record.status}",
                reason="status_immutable",
            )
        return target

    payload = json.dumps(record.to_dict(redact=redact), indent=2) + "\n"
    replace_fn = replace if replace is not None else os.replace
    tmp = records_dir / f".{record.run_id}.json.tmp-{os.getpid()}-{next(_TMP_COUNTER)}"

    try:
        with tmp.open("w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        replace_fn(str(tmp), str(target))
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise
    return target


def print_run_lines(
    *,
    run_id: str | None,
    package_path: str | Path | None,
    status: str,
    stream: TextIO | None = None,
) -> None:
    """Emit the three-line stdout run summary in fixed order.

    Args:
        run_id: TakeTurn run identifier, or ``None``/empty for ``"none"``.
        package_path: Run package directory path, or ``None``/empty for ``"none"``.
        status: Terminal run status (``"passed"`` or ``"failed"``).
        stream: Output text stream (defaults to :data:`sys.stdout`).

    Raises:
        HarnessError: With ``reason="invalid_status"`` before writing anything
            when ``status`` is not ``"passed"`` or ``"failed"``.
    """
    if status not in ALLOWED_STATUSES:
        raise HarnessError(f"invalid status: {status}", reason="invalid_status")

    target = stream if stream is not None else sys.stdout
    id_text = "none" if run_id is None or run_id == "" else str(run_id)
    pkg_text = "none" if package_path is None or str(package_path) == "" else str(package_path)

    target.write(f"RUN_ID={id_text}\n")
    target.write(f"RUN_PACKAGE={pkg_text}\n")
    target.write(f"RUN_STATUS={status}\n")
    target.flush()
