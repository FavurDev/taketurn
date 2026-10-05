"""Profile optionality red-phase tests (Phase 9 Sprint 1 Task 8)."""

from __future__ import annotations

import os
from pathlib import Path
from types import MappingProxyType

import pytest

from taketurn.regression import lifecycle_spec
from taketurn.regression.profiles import AVAILABLE_PROFILES, ProfileSelection, resolve_profile


def test_resolve_profile_unset_returns_default() -> None:
    # Arrange
    env: dict[str, str] = {}
    # Act
    result = resolve_profile(env)
    # Assert
    assert result.name == lifecycle_spec.DEFAULT_PROFILE == "baseline"
    assert result.tools == frozenset({"echo", "add", "taketurn.readiness", "taketurn.state", "taketurn.reset"})


def test_resolve_profile_empty_or_whitespace_returns_default() -> None:
    # Arrange
    env = {lifecycle_spec.TAKETURN_FIXTURE_PROFILE: "  \t\n "}
    # Act
    result = resolve_profile(env)
    # Assert
    assert result.name == lifecycle_spec.DEFAULT_PROFILE


def test_resolve_profile_empty_string_returns_default() -> None:
    # Arrange
    env = {lifecycle_spec.TAKETURN_FIXTURE_PROFILE: ""}
    # Act
    result = resolve_profile(env)
    # Assert
    assert result.name == lifecycle_spec.DEFAULT_PROFILE


def test_resolve_profile_baseline() -> None:
    # Arrange
    env = {lifecycle_spec.TAKETURN_FIXTURE_PROFILE: "baseline"}
    # Act
    result = resolve_profile(env)
    # Assert
    assert result.name == "baseline"
    assert result.tools == frozenset({"echo", "add", "taketurn.readiness", "taketurn.state", "taketurn.reset"})
    assert len(result.tools) == 5


def test_resolve_profile_none() -> None:
    # Arrange
    env = {lifecycle_spec.TAKETURN_FIXTURE_PROFILE: "none"}
    # Act
    result = resolve_profile(env)
    # Assert
    assert result.name == "none"
    assert result.tools == frozenset({"echo", "add"})


def test_resolve_profile_whitespace_padded_valid_name() -> None:
    # Arrange
    env = {lifecycle_spec.TAKETURN_FIXTURE_PROFILE: "  none  "}
    # Act
    result = resolve_profile(env)
    # Assert
    assert result.name == "none"


def test_resolve_profile_unavailable_raises_value_error() -> None:
    # Arrange
    env = {lifecycle_spec.TAKETURN_FIXTURE_PROFILE: "custom"}
    # Act / Assert
    with pytest.raises(ValueError, match="custom"):
        resolve_profile(env)
    try:
        resolve_profile(env)
    except ValueError as exc:
        assert "baseline" in str(exc)
        assert "none" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_constants_identity() -> None:
    # Arrange
    from taketurn.regression import profiles

    # Act
    spec_source = Path(lifecycle_spec.__file__).read_text(encoding="utf-8") if lifecycle_spec.__file__ else ""
    profile_source = Path(profiles.__file__).read_text(encoding="utf-8") if profiles.__file__ else ""
    # Assert
    assert lifecycle_spec.PROFILE_BASELINE == "baseline"
    assert lifecycle_spec.PROFILE_NONE == "none"
    assert lifecycle_spec.DEFAULT_PROFILE == "baseline"
    assert isinstance(ProfileSelection(name="baseline", tools=frozenset({"echo"})), ProfileSelection)
    assert '"baseline" =' not in profile_source or "PROFILE_BASELINE" in profile_source
    assert spec_source != ""


def test_available_profiles_mapping_proxy() -> None:
    # Arrange
    proxy = AVAILABLE_PROFILES
    # Act / Assert
    assert isinstance(proxy, MappingProxyType)
    with pytest.raises(TypeError):
        proxy["x"] = frozenset()  # type: ignore[index]


def test_resolve_profile_injected_env_purity() -> None:
    # Arrange
    before = dict(os.environ)
    env = {lifecycle_spec.TAKETURN_FIXTURE_PROFILE: "none"}
    # Act
    resolve_profile(env)
    # Assert
    assert dict(os.environ) == before
