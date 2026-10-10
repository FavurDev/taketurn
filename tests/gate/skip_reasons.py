"""ADR-007 honest skip-reason gate: closed skip vocabulary validator and collection hook."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import pytest

EXPECTED_PATTERN = (
    "^(ENVIRONMENT_LIMITED:(platform|display|toolchain|publish)|OPTIONAL_EXTRA:[a-z]+) - .+"
)

_COMPILED = re.compile(EXPECTED_PATTERN)

_ENV_QUALIFIERS = ("platform", "display", "toolchain", "publish")
_EXTRA_RE = re.compile(r"^[a-z]+$")


@dataclass(frozen=True)
class SkipReason:
    """Structured honest skip reason record.

    Args:
        category: High-level classification category.
        qualifier: Sub-category qualifier.
        detail: Non-empty explanatory description.
    """

    category: Literal["ENVIRONMENT_LIMITED", "OPTIONAL_EXTRA"]
    qualifier: str
    detail: str

    def wire_format(self) -> str:
        """Return the wire form ``<category>:<qualifier> - <detail>``."""
        return f"{self.category}:{self.qualifier} - {self.detail}"

    def validate(self) -> None:
        """Validate category, qualifier, and detail.

        Raises:
            ValueError: If any field is non-conforming.
        """
        if self.category not in ("ENVIRONMENT_LIMITED", "OPTIONAL_EXTRA"):
            raise ValueError(
                f"Invalid category {self.category!r}. Expected pattern: {EXPECTED_PATTERN}"
            )
        if self.category == "ENVIRONMENT_LIMITED":
            if self.qualifier not in _ENV_QUALIFIERS:
                raise ValueError(
                    f"Invalid qualifier {self.qualifier!r} for ENVIRONMENT_LIMITED; "
                    f"must be one of platform, display, toolchain, publish. "
                    f"Expected pattern: {EXPECTED_PATTERN}"
                )
        else:
            if not _EXTRA_RE.match(self.qualifier):
                raise ValueError(
                    f"Invalid qualifier {self.qualifier!r} for OPTIONAL_EXTRA; "
                    f"must be lowercase alphabetic extra name. Expected pattern: {EXPECTED_PATTERN}"
                )
        if not self.detail or not self.detail.strip():
            raise ValueError(f"Detail must be non-empty. Expected pattern: {EXPECTED_PATTERN}")


def validate_skip_reason(reason: str) -> SkipReason:
    """Parse and validate a wire-format skip reason.

    Args:
        reason: Wire-format reason string.

    Returns:
        Parsed SkipReason instance.

    Raises:
        ValueError: If the reason is not a string or does not match the pattern.
    """
    if reason is None or not isinstance(reason, str):
        raise ValueError(f"Invalid skip reason {reason!r}. Expected pattern: {EXPECTED_PATTERN}")
    if not _COMPILED.match(reason):
        raise ValueError(f"Invalid skip reason {reason!r}. Expected pattern: {EXPECTED_PATTERN}")
    prefix, detail = reason.split(" - ", 1)
    category, qualifier = prefix.split(":", 1)
    instance = SkipReason(category=category, qualifier=qualifier, detail=detail)  # type: ignore[arg-type]
    instance.validate()
    return instance


def pytest_collection_modifyitems(
    session: pytest.Session, config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Enforce closed skip-reason vocabulary across collected items.

    Args:
        session: Active pytest session.
        config: Active pytest config.
        items: Collected test items (not reordered).

    Raises:
        pytest.UsageError: If any skip/skipif/xfail marker reason is non-conforming.
    """
    for item in items:
        for marker in item.iter_markers(name="skip"):
            if "reason" in marker.kwargs:
                reason_val = marker.kwargs["reason"]
            elif len(marker.args) >= 1:
                reason_val = marker.args[0]
            else:
                reason_val = None
            if reason_val is None:
                raise pytest.UsageError(
                    f"Test '{item.nodeid}' has skip marker without a reason. "
                    f"Must match pattern: {EXPECTED_PATTERN}"
                )
            try:
                validate_skip_reason(reason_val)
            except ValueError as err:
                raise pytest.UsageError(
                    f"Test '{item.nodeid}' has non-conforming skip reason '{reason_val}'. "
                    f"Reason: {err}. Must match pattern: {EXPECTED_PATTERN}"
                ) from err
        for marker in item.iter_markers(name="skipif"):
            if "reason" in marker.kwargs:
                reason_val = marker.kwargs["reason"]
            elif len(marker.args) >= 2:
                reason_val = marker.args[1]
            else:
                reason_val = None
            if reason_val is None:
                raise pytest.UsageError(
                    f"Test '{item.nodeid}' has skipif marker without a reason. "
                    f"Must match pattern: {EXPECTED_PATTERN}"
                )
            try:
                validate_skip_reason(reason_val)
            except ValueError as err:
                raise pytest.UsageError(
                    f"Test '{item.nodeid}' has non-conforming skipif reason '{reason_val}'. "
                    f"Reason: {err}. Must match pattern: {EXPECTED_PATTERN}"
                ) from err
        for marker in item.iter_markers(name="xfail"):
            if "reason" in marker.kwargs:
                reason_val = marker.kwargs["reason"]
            elif len(marker.args) >= 1:
                reason_val = marker.args[0]
            else:
                reason_val = None
            if reason_val is None:
                raise pytest.UsageError(
                    f"Test '{item.nodeid}' has xfail marker without a reason. "
                    f"Must match pattern: {EXPECTED_PATTERN}"
                )
            try:
                validate_skip_reason(reason_val)
            except ValueError as err:
                raise pytest.UsageError(
                    f"Test '{item.nodeid}' has non-conforming xfail reason '{reason_val}'. "
                    f"Reason: {err}. Must match pattern: {EXPECTED_PATTERN}"
                ) from err
