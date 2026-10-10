"""Live skip-reason hook verification (Gauntlet 14a66799 Round 2, Test 1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.gate import skip_reasons

_REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeMarker:
    def __init__(self, *args, **kwargs) -> None:
        self.args = args
        self.kwargs = kwargs


class _FakeItem:
    def __init__(self, markers: dict[str, list[_FakeMarker]], nodeid: str = "fake::test") -> None:
        self._markers = markers
        self.nodeid = nodeid

    def iter_markers(self, name: str):
        return iter(self._markers.get(name, []))


def _item_with_skip(reason_present: bool, reason: str | None) -> _FakeItem:
    if not reason_present:
        return _FakeItem({"skip": [_FakeMarker()]})
    return _FakeItem({"skip": [_FakeMarker(reason)]})


def test_live_collection_hook_accepts_valid_environment_skip() -> None:
    # Arrange
    item = _item_with_skip(True, "ENVIRONMENT_LIMITED:platform - Linux not supported")
    # Act
    skip_reasons.pytest_collection_modifyitems(session=None, config=None, items=[item])
    # Assert: no error raised; hook registered live via tests/conftest.py
    conftest = _REPO_ROOT / "tests" / "conftest.py"
    assert conftest.is_file(), "tests/conftest.py must register the live collection hook"
    text = conftest.read_text(encoding="utf-8")
    assert "pytest_collection_modifyitems" in text
    assert "skip_reasons" in text


def test_live_collection_hook_rejects_unclassified_skip() -> None:
    # Arrange
    item = _item_with_skip(True, "Temporary debug skip")
    # Act / Assert
    with pytest.raises(pytest.UsageError, match="Must match pattern"):
        skip_reasons.pytest_collection_modifyitems(session=None, config=None, items=[item])


def test_live_collection_hook_rejects_missing_reason() -> None:
    # Arrange
    item = _item_with_skip(False, None)
    # Act / Assert
    with pytest.raises(pytest.UsageError, match="skip marker without a reason"):
        skip_reasons.pytest_collection_modifyitems(session=None, config=None, items=[item])
