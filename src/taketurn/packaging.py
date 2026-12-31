"""Single-sourced package version derived from installed metadata."""

from __future__ import annotations

import importlib.metadata
import tomllib
from importlib.metadata import PackageNotFoundError
from pathlib import Path

PACKAGE_NAME: str = "taketurn"


def taketurn_version() -> str:
    """Return the TakeTurn package version from installed metadata or pyproject.toml.

    Returns:
        Version string from ``importlib.metadata`` or, for an uninstalled source
        checkout, from ``[project].version`` in ``pyproject.toml``.

    Raises:
        RuntimeError: If neither package metadata nor ``pyproject.toml`` resolves.
    """
    try:
        installed = importlib.metadata.version(PACKAGE_NAME)
        if isinstance(installed, str) and installed:
            return installed
    except (PackageNotFoundError, ValueError):
        pass
    try:
        for parent in Path(__file__).resolve().parents:
            candidate = parent / "pyproject.toml"
            if candidate.is_file():
                with candidate.open("rb") as fh:
                    data = tomllib.load(fh)
                parsed = data.get("project", {}).get("version")
                if isinstance(parsed, str) and parsed:
                    return parsed
                break
    except (OSError, ValueError):
        pass
    raise RuntimeError(
        "Unable to determine taketurn version: package metadata not found and pyproject.toml not found"
    )


PACKAGE_VERSION: str = taketurn_version()

EXTRA_MCP: str = "mcp"
EXTRA_TTIC: str = "ttic"
EXTRA_ALL: str = "all"
MCP_DEP: str = "mcp>=2.4.1,<3.0"
TTIC_DEP_WEBSOCKETS: str = "websockets>=13.0,<14.0"
TTIC_DEP_JSONSCHEMA: str = "jsonschema>=4.23,<5.0"
BASE_DEP_LOGURU: str = "loguru>=0.7,<0.8"
