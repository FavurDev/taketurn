"""Red-phase tests for ADR-007 skip-reason gate (Phase 10 Sprint 1 Task 2).

Imports tests.gate.skip_reasons (not yet implemented) so all tests fail red.
Headless, deterministic, AAA-structured. No nested pytest subprocesses.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from _pytest.mark.expression import Expression

from tests.gate.skip_reasons import (
    EXPECTED_PATTERN,
    SkipReason,
    pytest_collection_modifyitems,
    validate_skip_reason,
)


class _FakeMark:
    """Synthetic pytest mark double."""

    def __init__(self, name: str, args: list, kwargs: dict) -> None:
        self.name = name
        self.args = args
        self.kwargs = kwargs


class _FakeItem:
    """Synthetic pytest.Item double with iter_markers support."""

    def __init__(self, nodeid: str, marks: list[_FakeMark]) -> None:
        self.nodeid = nodeid
        self._marks = marks

    def iter_markers(self, name: str | None = None):  # type: ignore[no-untyped-def]
        for mark in self._marks:
            if name is None or mark.name == name:
                yield mark


def create_fake_item(nodeid: str, markers: list[tuple[str, list, dict]]) -> _FakeItem:
    # Arrange: build mark doubles and item double.
    marks = [_FakeMark(name, args, kwargs) for name, args, kwargs in markers]
    # Act/Assert: return configured double.
    return _FakeItem(nodeid, marks)


def test_validate_skip_reason_accepts_environment_limited() -> None:
    # Arrange
    reasons = [
        "ENVIRONMENT_LIMITED:platform - Linux X11 required",
        "ENVIRONMENT_LIMITED:display - no interactive desktop",
        "ENVIRONMENT_LIMITED:toolchain - Rust toolchain not found",
        "ENVIRONMENT_LIMITED:publish - remote publishing blocked pending operator approval",
    ]
    expected_qualifiers = ["platform", "display", "toolchain", "publish"]
    # Act
    results = [validate_skip_reason(r) for r in reasons]
    # Assert
    for result, qualifier, reason in zip(results, expected_qualifiers, reasons):
        assert isinstance(result, SkipReason)
        assert result.category == "ENVIRONMENT_LIMITED"
        assert result.qualifier == qualifier
        assert result.detail == reason.split(" - ", 1)[1]
        assert result.wire_format() == reason


def test_validate_skip_reason_accepts_optional_extra() -> None:
    # Arrange
    reasons = [
        "OPTIONAL_EXTRA:mcp - mcp extra not installed",
        "OPTIONAL_EXTRA:ttic - websockets dependency required",
    ]
    # Act
    results = [validate_skip_reason(r) for r in reasons]
    # Assert
    assert results[0].category == "OPTIONAL_EXTRA"
    assert results[0].qualifier == "mcp"
    assert results[0].detail == "mcp extra not installed"
    assert results[1].qualifier == "ttic"
    assert results[1].detail == "websockets dependency required"


def test_validate_skip_reason_rejects_free_form() -> None:
    # Arrange
    invalid_reasons = [
        "skip on CI",
        "",
        "   ",
        "ENVIRONMENT_LIMITED:weather - rain",
        "OPTIONAL_EXTRA:MCP - uppercase invalid",
        "ENVIRONMENT_LIMITED:display",
        "ENVIRONMENT_LIMITED:display - ",
        "RANDOM_TAG:foo - bar",
    ]
    # Act & Assert
    for reason in invalid_reasons:
        with pytest.raises(ValueError, match="Expected pattern"):
            validate_skip_reason(reason)
        try:
            validate_skip_reason(reason)
        except ValueError as exc:
            assert EXPECTED_PATTERN in str(exc)


def test_hook_rejects_invalid_skip_reason() -> None:
    # Arrange
    bad_item = create_fake_item(
        "tests/unit/test_demo.py::test_foo",
        [("skip", ["broken free-form reason"], {})],
    )
    items = [bad_item]
    # Act & Assert
    with pytest.raises(pytest.UsageError) as exc_info:
        pytest_collection_modifyitems(session=None, config=None, items=items)  # type: ignore[arg-type]
    message = str(exc_info.value)
    assert "tests/unit/test_demo.py::test_foo" in message
    assert "broken free-form reason" in message
    assert EXPECTED_PATTERN in message


def test_hook_passes_conforming_items() -> None:
    # Arrange
    item1 = create_fake_item("tests/unit/test_a.py::test_1", [])
    item2 = create_fake_item(
        "tests/unit/test_b.py::test_2",
        [("skip", ["ENVIRONMENT_LIMITED:display - headless environment"], {})],
    )
    item3 = create_fake_item(
        "tests/unit/test_c.py::test_3",
        [("skipif", [True], {"reason": "OPTIONAL_EXTRA:mcp - missing mcp"})],
    )
    items = [item1, item2, item3]
    original = list(items)
    # Act
    pytest_collection_modifyitems(session=None, config=None, items=items)  # type: ignore[arg-type]
    # Assert
    assert len(items) == 3
    assert items == original


def test_hook_rejects_dormant_bad_skipif_reason() -> None:
    # Arrange
    dormant = create_fake_item(
        "tests/unit/test_dormant.py::test_dormant_skip",
        [("skipif", [False], {"reason": "dormant invalid reason"})],
    )
    items = [dormant]
    # Act & Assert
    with pytest.raises(pytest.UsageError) as exc_info:
        pytest_collection_modifyitems(session=None, config=None, items=items)  # type: ignore[arg-type]
    message = str(exc_info.value)
    assert "tests/unit/test_dormant.py::test_dormant_skip" in message
    assert "dormant invalid reason" in message


def test_pyproject_config_strict_markers_and_registrations() -> None:
    # Arrange
    text = Path("pyproject.toml").read_bytes()
    ini_options = tomllib.loads(text.decode("utf-8"))["tool"]["pytest"]["ini_options"]
    # Act
    testpaths = ini_options["testpaths"]
    addopts = ini_options["addopts"]
    markers = ini_options["markers"]
    # Assert
    assert testpaths == ["tests"]
    assert "--strict-markers" in addopts
    assert "not gui and not linux and not interactive and not contract_live" in addopts
    for name in ["interactive", "contract_live", "linux", "gui", "windows", "d3d", "contract"]:
        assert any(str(m).startswith(name + ":") for m in markers), f"marker {name} missing"


def test_xfail_marker_reason_validation_rejects_free_form() -> None:
    # Arrange
    bad = create_fake_item(
        "tests/unit/test_x.py::test_bad",
        [("xfail", ["broken free-form reason"], {})],
    )
    # Act & Assert
    with pytest.raises(pytest.UsageError) as exc_info:
        pytest_collection_modifyitems(session=None, config=None, items=[bad])  # type: ignore[arg-type]
    # Assert
    assert "broken free-form reason" in str(exc_info.value)


def test_xfail_marker_reason_validation_accepts_closed_vocab() -> None:
    # Arrange
    good = create_fake_item(
        "tests/unit/test_x.py::test_good",
        [("xfail", [], {"reason": "ENVIRONMENT_LIMITED:toolchain - toolchain unavailable"})],
    )
    items = [good]
    # Act
    pytest_collection_modifyitems(session=None, config=None, items=items)  # type: ignore[arg-type]
    # Assert
    assert len(items) == 1


def test_xfail_marker_missing_reason_rejected() -> None:
    # Arrange
    bad = create_fake_item("tests/unit/test_x.py::test_noreason", [("xfail", [], {})])
    # Act & Assert
    with pytest.raises(pytest.UsageError):
        pytest_collection_modifyitems(session=None, config=None, items=[bad])  # type: ignore[arg-type]


def test_default_marker_expression_excludes_interactive_and_platform_markers() -> None:
    # Arrange
    expr_str = "not gui and not linux and not interactive and not contract_live"
    expr = Expression.compile(expr_str)
    profiles = {
        "standard_unit": (set(), True),
        "interactive_example": ({"interactive"}, False),
        "linux_probe": ({"linux"}, False),
        "gui_test": ({"gui"}, False),
        "live_contract": ({"contract", "contract_live"}, False),
        "windows_unit": ({"windows"}, True),
    }
    # Act & Assert
    for marks, expected in profiles.values():
        # Arrange matcher per profile
        def matcher(name: str, marks: frozenset[str] = frozenset(marks)) -> bool:
            return name in marks

        # Act
        result = expr.evaluate(matcher)
        # Assert
        assert result is expected
