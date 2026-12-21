"""Findings-register completeness and audit-schema tests (Phase 7 Sprint 2 Task 3).

Parses ``docs/findings.md`` (accepting both ``## <ID>`` legacy headings and
``### <ID>`` new headings) and validates every audited ID from
``docs/evidence/phase-7-sprint-2/findings-audit.json`` against the four-field
FindingEntry contract (Status, Run ID, Platform, numbered Steps).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tests.docs.test_integration_guide_commands import demo_root

AUDIT_SCHEMA: str = "taketurn-demo/findings-audit/1"
REQUIRED_FIELDS: tuple[str, ...] = ("Status", "Run ID", "Platform", "Steps")
VALID_STATUSES: frozenset[str] = frozenset(
    {"open", "resolved", "accepted-limitation", "unresolved"},
)
VALID_KINDS: frozenset[str] = frozenset({"taketurn", "documentation", "sourcing"})
MANDATED_IDS: frozenset[str] = frozenset(
    {
        "F-P5-01",
        "F-P5-02",
        "F-P5-03",
        "F-P6-01",
        "F-P6-02",
        "DR-021",
        "F-033",
        "F-P7-01",
        "F-P7-02",
        "F-P7-03",
    },
)

_ID_HEADING_RE: re.Pattern[str] = re.compile(
    r"^(#{2,3})\s+((?:F|DR)-[A-Za-z0-9-]+)(?:\s|$)",
)
_ANY_HEADING_RE: re.Pattern[str] = re.compile(r"^(#{1,6})\s+")
_FIELD_LABEL_RE: re.Pattern[str] = re.compile(r"^\s*-\s+\*\*[^*]+\*\*:")
_NUMBERED_STEP_RE: re.Pattern[str] = re.compile(r"(?:^|\s)\d+[.)]\s+\S")
_NA_REASON_RE: re.Pattern[str] = re.compile(
    r"^n/a\s*(?:—|--|-)\s*(\S.*)$",
    re.IGNORECASE,
)


def _register_path() -> Path:
    """Return the committed findings register path."""
    return demo_root() / "docs" / "findings.md"


def _audit_path() -> Path:
    """Return the committed Phase 7 Sprint 2 findings audit JSON path."""
    return demo_root() / "docs" / "evidence" / "phase-7-sprint-2" / "findings-audit.json"


def _parse_findings_with_duplicates(text: str) -> tuple[dict[str, str], list[str]]:
    """Split register text into ID -> raw entry body and list duplicate IDs.

    Args:
        text: Full Markdown contents of the findings register.

    Returns:
        A tuple ``(entries, duplicates)`` where ``entries`` maps each first-seen
        finding ID to its LF-normalised entry body (heading line included) and
        ``duplicates`` lists any repeated IDs in encounter order.
    """
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalised.split("\n")

    headings: list[tuple[int, int, str]] = []
    for idx, line in enumerate(lines):
        match = _ID_HEADING_RE.match(line)
        if match is not None:
            level = len(match.group(1))
            entry_id = match.group(2)
            headings.append((idx, level, entry_id))

    entries: dict[str, str] = {}
    duplicates: list[str] = []
    for start_idx, level, entry_id in headings:
        end_idx = len(lines)
        for cursor in range(start_idx + 1, len(lines)):
            candidate = lines[cursor]
            if _ID_HEADING_RE.match(candidate) is not None:
                end_idx = cursor
                break
            heading_match = _ANY_HEADING_RE.match(candidate)
            if heading_match is not None and len(heading_match.group(1)) <= level:
                end_idx = cursor
                break

        body = "\n".join(lines[start_idx:end_idx])
        if entry_id in entries:
            duplicates.append(entry_id)
        else:
            entries[entry_id] = body

    return entries, duplicates


def parse_findings(text: str) -> dict[str, str]:
    """Split register Markdown into a mapping of finding ID to raw entry body.

    Accepts both level-2 (``## <ID>``) and level-3 (``### <ID>``) ID headings.

    Args:
        text: Full Markdown contents of the findings register.

    Returns:
        Mapping of finding ID to its LF-normalised entry body (heading included).
    """
    entries, _ = _parse_findings_with_duplicates(text)
    return entries


def extract_field(entry_text: str, field_name: str) -> str | None:
    """Extract the value of a bold list field from a finding entry body.

    Folds any indented continuation lines immediately following the label line
    into a single space-separated string.

    Args:
        entry_text: Raw Markdown body for a single finding entry.
        field_name: Bold label name (e.g. ``"Status"``, ``"Platform"``).

    Returns:
        The extracted field value (possibly empty string if the label has no
        value), or ``None`` if the field label is absent.
    """
    normalised = entry_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalised.split("\n")
    label_prefix = f"- **{field_name}**:"

    for idx, line in enumerate(lines):
        stripped = line.lstrip()
        if not stripped.startswith(label_prefix):
            continue

        label_indent = len(line) - len(stripped)
        first_part = stripped[len(label_prefix) :].strip()
        parts: list[str] = [first_part] if first_part else []

        for next_line in lines[idx + 1 :]:
            if not next_line.strip():
                break
            next_indent = len(next_line) - len(next_line.lstrip())
            if next_indent > label_indent and _FIELD_LABEL_RE.match(next_line) is None:
                parts.append(next_line.strip())
            else:
                break

        return " ".join(parts).strip()

    return None


def steps_are_numbered(value: str) -> bool:
    """Return True when a Steps value contains at least one numbered item.

    Args:
        value: Extracted ``Steps`` field value.

    Returns:
        ``True`` if ``value`` contains a numbered item such as ``1. `` or ``2) ``.
    """
    if not value or not value.strip():
        return False
    return _NUMBERED_STEP_RE.search(value.strip()) is not None


def load_audit(path: Path) -> dict[str, Any]:
    """Read and minimally validate the findings-audit JSON file.

    Args:
        path: Path to ``findings-audit.json``.

    Returns:
        Parsed audit dictionary.

    Raises:
        AssertionError: If the file is missing, invalid JSON, or violates the
            ``taketurn-demo/findings-audit/1`` schema structure.
    """
    if not path.exists():
        raise AssertionError(f"Findings audit file not found: {path}")

    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise AssertionError(f"Invalid findings audit JSON at {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise AssertionError(f"Findings audit root must be a JSON object: {path}")
    if data.get("schema") != AUDIT_SCHEMA:
        raise AssertionError(
            f"Findings audit at {path} has schema {data.get('schema')!r}; expected {AUDIT_SCHEMA!r}",
        )

    entries = data.get("entries")
    if not isinstance(entries, list) or not entries:
        raise AssertionError(f"Findings audit at {path} must have a non-empty 'entries' list")

    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise AssertionError(f"Findings audit entry[{index}] at {path} must be an object")
        entry_id = entry.get("id")
        if not isinstance(entry_id, str) or not entry_id.strip():
            raise AssertionError(f"Findings audit entry[{index}] at {path} has empty or non-string 'id'")
        kind = entry.get("kind")
        if kind not in VALID_KINDS:
            raise AssertionError(
                f"Findings audit entry {entry_id!r} at {path} has invalid kind {kind!r}; "
                f"expected one of {sorted(VALID_KINDS)}",
            )

    return data


def validate_register(
    entries: dict[str, str],
    audit: dict[str, Any],
    *,
    duplicates: Sequence[str] = (),
) -> list[str]:
    """Validate parsed register entries against the audit expected-ID set.

    Args:
        entries: Mapping of finding ID to raw entry body from ``parse_findings``.
        audit: Parsed audit dictionary from ``load_audit``.
        duplicates: Optional sequence of duplicate finding IDs detected during parsing.

    Returns:
        List of human-readable violation strings; each violation names the
        offending entry or ID. Empty list means the register is valid.
    """
    violations: list[str] = []

    for dup_id in duplicates:
        violations.append(f"{dup_id}: duplicate entry heading")

    for audit_entry in audit["entries"]:
        entry_id: str = audit_entry["id"]
        if entry_id not in entries:
            violations.append(f"missing entry for audited ID {entry_id}")
            continue

        body = entries[entry_id]
        for field in REQUIRED_FIELDS:
            value = extract_field(body, field)
            if value is None or not value.strip():
                violations.append(f"{entry_id}: missing or empty {field}")

        status = extract_field(body, "Status")
        if status is not None and status.strip() and status.strip().lower() not in VALID_STATUSES:
            violations.append(f"{entry_id}: invalid Status '{status.strip()}'")

        run_id = extract_field(body, "Run ID")
        if run_id is not None and run_id.strip():
            kind = audit_entry.get("kind", "taketurn")
            stripped_run_id = run_id.strip()
            if stripped_run_id.lower().startswith("n/a"):
                if kind == "taketurn":
                    violations.append(f"{entry_id}: Run ID may be n/a only for non-taketurn findings")
                elif _NA_REASON_RE.match(stripped_run_id) is None:
                    violations.append(f"{entry_id}: Run ID n/a requires a reason")

        steps = extract_field(body, "Steps")
        if steps is not None and steps.strip() and not steps_are_numbered(steps):
            violations.append(f"{entry_id}: Steps must be a numbered reproduction")

    return violations


def test_register_contains_every_audited_id_with_four_fields() -> None:
    """T1 (AC-1, integration): committed findings.md covers every audited ID with four fields."""
    # Arrange
    register_text = _register_path().read_text(encoding="utf-8")
    audit = load_audit(_audit_path())
    audit_ids = {entry["id"] for entry in audit["entries"]}

    # Act
    entries, duplicates = _parse_findings_with_duplicates(register_text)
    violations = validate_register(entries, audit, duplicates=duplicates)

    # Assert
    assert not violations, "Findings register violations:\n" + "\n".join(violations)
    assert audit_ids.issubset(entries.keys()), f"Audited IDs missing from register: {sorted(audit_ids - entries.keys())}"
    for required_id in ("F-P6-01", "F-P6-02", "F-P7-01", "F-P7-02"):
        assert required_id in entries, f"Required ID {required_id} absent from parsed findings"


def test_seeded_entry_missing_platform_fails_naming_entry() -> None:
    """T2 (AC-2, unit): seeded entry missing Platform fails naming the entry and field."""
    # Arrange
    fragment = (
        "### F-P7-99 — seeded\n\n"
        "- **Status**: open\n"
        "- **Run ID**: run_x\n"
        "- **Steps**: 1. do a thing\n"
    )
    audit: dict[str, Any] = {
        "schema": AUDIT_SCHEMA,
        "entries": [{"id": "F-P7-99", "kind": "taketurn"}],
    }

    # Act
    violations = validate_register(parse_findings(fragment), audit)

    # Assert
    assert any("F-P7-99" in v and "Platform" in v for v in violations), (
        f"Expected violation naming F-P7-99 and Platform, got: {violations}"
    )


def test_seeded_audit_id_absent_from_register_fails_naming_id() -> None:
    """T3 (AC-2, unit): seeded audit ID absent from register fails naming the ID."""
    # Arrange
    fragment = (
        "### F-P7-98 — seeded\n\n"
        "- **Status**: open\n"
        "- **Run ID**: run_x\n"
        "- **Platform**: windows 11\n"
        "- **Steps**: 1. step\n"
    )
    audit: dict[str, Any] = {
        "schema": AUDIT_SCHEMA,
        "entries": [{"id": "F-P7-77", "kind": "taketurn"}],
    }

    # Act
    violations = validate_register(parse_findings(fragment), audit)

    # Assert
    assert any("F-P7-77" in v and "missing" in v for v in violations), (
        f"Expected violation naming F-P7-77 and missing, got: {violations}"
    )


def test_seeded_empty_status_fails_naming_entry() -> None:
    """T4 (AC-2, unit): seeded entry with empty Status fails naming the entry."""
    # Arrange
    fragment = (
        "### F-P7-96 — seeded\n\n"
        "- **Status**: \n"
        "- **Run ID**: run_x\n"
        "- **Platform**: windows 11\n"
        "- **Steps**: 1. step\n"
    )
    audit: dict[str, Any] = {
        "schema": AUDIT_SCHEMA,
        "entries": [{"id": "F-P7-96", "kind": "taketurn"}],
    }

    # Act
    violations = validate_register(parse_findings(fragment), audit)

    # Assert
    assert any("F-P7-96" in v and "Status" in v for v in violations), (
        f"Expected violation naming F-P7-96 and Status, got: {violations}"
    )


def test_seeded_invalid_status_fails_naming_entry() -> None:
    """T5 (AC-2, unit): seeded entry with invalid Status fails naming the entry."""
    # Arrange
    fragment = (
        "### F-P7-95 — seeded\n\n"
        "- **Status**: maybe\n"
        "- **Run ID**: run_x\n"
        "- **Platform**: windows 11\n"
        "- **Steps**: 1. step\n"
    )
    audit: dict[str, Any] = {
        "schema": AUDIT_SCHEMA,
        "entries": [{"id": "F-P7-95", "kind": "taketurn"}],
    }

    # Act
    violations = validate_register(parse_findings(fragment), audit)

    # Assert
    assert any("F-P7-95" in v and "invalid Status" in v for v in violations), (
        f"Expected violation naming F-P7-95 and invalid Status, got: {violations}"
    )


def test_seeded_unnumbered_steps_fails_naming_entry() -> None:
    """T6 (AC-2, unit): seeded entry with unnumbered Steps fails naming the entry."""
    # Arrange
    fragment = (
        "### F-P7-94 — seeded\n\n"
        "- **Status**: open\n"
        "- **Run ID**: run_x\n"
        "- **Platform**: windows 11\n"
        "- **Steps**: run the script and observe\n"
    )
    audit: dict[str, Any] = {
        "schema": AUDIT_SCHEMA,
        "entries": [{"id": "F-P7-94", "kind": "taketurn"}],
    }

    # Act
    violations = validate_register(parse_findings(fragment), audit)

    # Assert
    assert any("F-P7-94" in v and "Steps" in v for v in violations), (
        f"Expected violation naming F-P7-94 and Steps, got: {violations}"
    )


def test_seeded_run_id_na_rejected_for_taketurn_kind() -> None:
    """T7 (AC-2, unit): n/a Run ID rejected for taketurn kind, accepted with reason for documentation."""
    # Arrange
    fragment = (
        "### F-P7-93 — seeded\n\n"
        "- **Status**: open\n"
        "- **Run ID**: n/a — no package\n"
        "- **Platform**: windows 11\n"
        "- **Steps**: 1. inspect the output\n"
    )
    taketurn_audit: dict[str, Any] = {
        "schema": AUDIT_SCHEMA,
        "entries": [{"id": "F-P7-93", "kind": "taketurn"}],
    }
    doc_audit: dict[str, Any] = {
        "schema": AUDIT_SCHEMA,
        "entries": [{"id": "F-P7-93", "kind": "documentation"}],
    }
    entries = parse_findings(fragment)

    # Act
    taketurn_violations = validate_register(entries, taketurn_audit)
    doc_violations = validate_register(entries, doc_audit)

    # Assert
    assert any("F-P7-93" in v and "Run ID" in v for v in taketurn_violations), (
        f"Expected Run ID violation for taketurn kind, got: {taketurn_violations}"
    )
    assert not any("Run ID" in v for v in doc_violations), (
        f"Expected no Run ID violation for documentation kind, got: {doc_violations}"
    )


def test_audit_schema_and_mandated_ids() -> None:
    """T8 (AC-1 support, unit): committed audit JSON satisfies schema and includes mandated IDs."""
    # Arrange
    audit = load_audit(_audit_path())

    # Act
    ids = {entry["id"] for entry in audit["entries"]}
    sources = audit.get("sources")

    # Assert
    assert MANDATED_IDS.issubset(ids), f"Missing mandated IDs from audit: {sorted(MANDATED_IDS - ids)}"
    assert isinstance(sources, list) and len(sources) > 0, "Audit 'sources' must be a non-empty list"
    for entry in audit["entries"]:
        source_record = entry.get("source_record")
        assert isinstance(source_record, str) and source_record.strip(), (
            f"Audit entry {entry['id']} must have a non-empty 'source_record'"
        )


def test_parser_accepts_level_two_and_level_three_headings() -> None:
    """T9 (AC-1 support, unit): parser accepts both ## and ### ID headings and isolates bodies."""
    # Arrange
    fragment = (
        "## F-P5-01 — legacy\n\n"
        "- **Status**: resolved\n"
        "- **Run ID**: run_legacy\n"
        "- **Platform**: windows 11\n"
        "- **Steps**: 1. legacy step\n\n"
        "### F-P7-01 — new\n\n"
        "- **Status**: open\n"
        "- **Run ID**: run_new\n"
        "- **Platform**: windows 11\n"
        "- **Steps**: 1. new step\n"
    )

    # Act
    entries = parse_findings(fragment)

    # Assert
    assert "F-P5-01" in entries and "F-P7-01" in entries
    assert "run_legacy" in entries["F-P5-01"] and "run_new" not in entries["F-P5-01"]
    assert "run_new" in entries["F-P7-01"] and "run_legacy" not in entries["F-P7-01"]


def test_f_p7_02_kind_is_sourcing_not_documentation() -> None:
    """T10 (TD-P7S2-2): F-P7-02 is classified as sourcing, not documentation."""
    # Arrange
    audit = load_audit(_audit_path())

    # Act
    entry = next((item for item in audit["entries"] if item.get("id") == "F-P7-02"), None)

    # Assert
    assert entry is not None, "F-P7-02 entry missing from findings-audit.json"
    assert entry["kind"] == "sourcing"
    assert entry["kind"] != "documentation"
