"""Fixture profile environment switch (Phase 9 Sprint 1 Task 8, ADR-904)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 8: Created fixture profile environment switch.
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from taketurn.regression.lifecycle_spec import (
    DEFAULT_PROFILE,
    PROFILE_BASELINE,
    PROFILE_NONE,
    TAKETURN_FIXTURE_PROFILE,
)


@dataclass(frozen=True)
class ProfileSelection:
    """Selected fixture tool profile.

    Attributes:
        name: Profile name ('baseline' or 'none').
        tools: Immutable set of tool names advertised by the profile.
    """

    name: str
    tools: frozenset[str]


_BASELINE_TOOLS: Final[frozenset[str]] = frozenset(
    {"echo", "add", "taketurn.readiness", "taketurn.state", "taketurn.reset"}
)
_NONE_TOOLS: Final[frozenset[str]] = frozenset({"echo", "add"})

AVAILABLE_PROFILES: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {PROFILE_BASELINE: _BASELINE_TOOLS, PROFILE_NONE: _NONE_TOOLS}
)


def resolve_profile(env: Mapping[str, str] | None = None) -> ProfileSelection:
    """Resolve the fixture tool profile from an environment mapping.

    Args:
        env: Environment mapping to read; uses os.environ when None.

    Returns:
        ProfileSelection for the resolved profile name and its toolset.

    Raises:
        ValueError: If the requested profile name is not available.
    """
    lookup_env: Mapping[str, str] = os.environ if env is None else env
    raw = lookup_env.get(TAKETURN_FIXTURE_PROFILE)
    if raw is None or raw.strip() == "":
        target_name = DEFAULT_PROFILE
    else:
        target_name = raw.strip()
    if target_name not in AVAILABLE_PROFILES:
        valid_names = sorted(AVAILABLE_PROFILES.keys())
        raise ValueError(
            "Unknown fixture profile '" + target_name + "'; available profiles: " + str(valid_names)
        )
    return ProfileSelection(name=target_name, tools=AVAILABLE_PROFILES[target_name])
