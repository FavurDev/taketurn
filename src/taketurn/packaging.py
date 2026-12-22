"""Single-sourced package version derived from installed metadata."""

from taketurn import get_library_version

PACKAGE_NAME: str = "taketurn"
PACKAGE_VERSION: str = get_library_version()


def taketurn_version() -> str:
    """Return the installed TakeTurn package version from importlib.metadata."""
    return get_library_version()


EXTRA_MCP: str = "mcp"
EXTRA_TTIC: str = "ttic"
EXTRA_ALL: str = "all"
MCP_PIN: str = "mcp==2.2.0"
TTIC_DEP_WEBSOCKETS: str = "websockets>=13.0,<14.0"
TTIC_DEP_JSONSCHEMA: str = "jsonschema>=4.23,<5.0"
BASE_DEP_LOGURU: str = "loguru>=0.7,<0.8"
