"""Frozen v1 schema fingerprinter (ADR-507).

Produces deterministic sha256:<64 hex> hashes over canonical JSON.
Frozen as algorithm v1 (fingerprint_version = 1); change requires a formal ADR.
"""

# CHANGELOG:
# - Phase 5 Sprint 1 Task 3: Created frozen v1 schema fingerprinter (sha256
#   over canonical JSON, key-order/whitespace invariant).

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from typing import Union

from taketurn.errors import SchemaInvalidError
from taketurn.instrument.models import ResourceDescriptor, ToolDescriptor

fingerprint_version: int = 1

FingerprintSubject = Union[ToolDescriptor, ResourceDescriptor]


def fingerprint(subject: ToolDescriptor | ResourceDescriptor) -> str:
    """Compute deterministic SHA-256 fingerprint over canonical JSON for a tool or resource.

    Algorithm v1 (ADR-507):
    - Tool subject: {"name": tool.name, "inputSchema": tool.input_schema}
    - Resource subject: {"uri": res.uri, "name": res.name, "mimeType": res.mime_type}
    - Canonical JSON: sorted keys at every depth, no whitespace, UTF-8 encoded.
    - Description and extra fields are excluded.
    - Non-finite numbers and non-object inputSchema raise SchemaInvalidError (TT-133).

    Args:
        subject: Tool or resource descriptor to fingerprint.

    Returns:
        "sha256:<64 hex>" string.

    Raises:
        TypeError: If subject is neither ToolDescriptor nor ResourceDescriptor.
        SchemaInvalidError: If validation fails (TT-133).
    """
    subject_dict, subject_name = build_canonical_subject(subject)
    canonical_bytes = canonical_json(subject_dict, subject_name)
    digest_hex = hashlib.sha256(canonical_bytes).hexdigest()
    return "sha256:" + digest_hex


def build_canonical_subject(
    subject: ToolDescriptor | ResourceDescriptor,
) -> tuple[dict[str, object], str]:
    """Construct the minimal subject dictionary for canonical hashing.

    Args:
        subject: Tool or resource descriptor.

    Returns:
        Tuple of (subject dict, subject name).

    Raises:
        TypeError: If subject is neither ToolDescriptor nor ResourceDescriptor.
        SchemaInvalidError: If tool.input_schema is not a mapping.
    """
    if isinstance(subject, ToolDescriptor):
        subject_name = subject.name
        if not isinstance(subject.input_schema, Mapping):
            raise SchemaInvalidError(
                subject_name, "inputSchema", "input_schema must be an object/dict"
            )
        tool_dict: dict[str, object] = {"name": subject.name, "inputSchema": subject.input_schema}
        return tool_dict, subject_name
    if isinstance(subject, ResourceDescriptor):
        subject_name = subject.name
        resource_dict: dict[str, object] = {
            "uri": subject.uri,
            "name": subject.name,
            "mimeType": subject.mime_type,
        }
        return resource_dict, subject_name
    raise TypeError("subject must be ToolDescriptor or ResourceDescriptor")


def validate_finite_json(data: object, subject_name: str, path: str = "") -> None:
    """Recursively validate that all numbers are finite and paths are well-formed.

    Args:
        data: JSON value to validate.
        subject_name: Subject name for diagnostics.
        path: Hierarchical JSON path tracker.

    Raises:
        SchemaInvalidError: If any float is NaN, Infinity, or -Infinity.
    """
    if data is None or isinstance(data, (bool, str, int)):
        return
    if isinstance(data, float):
        if math.isnan(data) or math.isinf(data):
            target = path if path else "$"
            raise SchemaInvalidError(
                subject_name,
                target,
                "Non-finite numbers (NaN/Infinity) are not permitted in schema",
            )
        return
    if isinstance(data, Mapping):
        for key, value in data.items():
            if not isinstance(key, str):
                raise SchemaInvalidError(subject_name, path, "Object keys must be strings")
            child = f"{path}.{key}" if path else key
            validate_finite_json(value, subject_name, child)
        return
    if isinstance(data, (list, tuple)):
        for idx, item in enumerate(data):
            validate_finite_json(item, subject_name, f"{path}[{idx}]")
        return
    target = path if path else "$"
    raise SchemaInvalidError(
        subject_name, target, f"Unsupported value type in schema: {type(data).__name__}"
    )


def canonical_json(data: object, subject_name: str) -> bytes:
    """Produce deterministic canonical JSON UTF-8 bytes for the given subject data.

    Validates finite floats, sorts keys by Unicode code point, strips whitespace.

    Args:
        data: Subject dictionary to serialize.
        subject_name: Subject name for diagnostics.

    Returns:
        Canonical JSON UTF-8 bytes.

    Raises:
        SchemaInvalidError: If any float is NaN, Infinity, or -Infinity.
    """
    validate_finite_json(data, subject_name, "")
    json_text = json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return json_text.encode("utf-8")
