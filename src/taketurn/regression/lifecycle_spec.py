"""LifecycleRow table spec — Phase 9 Sprint 1 Task 1 (ADR-901/902/904)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 1: Created 7-row LIFECYCLE_ROWS table spec.
from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

EXPECTED_ERROR_CODE_INVALID_PARAMS: Final[int] = -32602
EXPECTED_ERROR_CODE_UNKNOWN_TOOL: Final[int] = -32601
# IMPLEMENTATION DECISION: empty immutable mapping. Rationale: audit bans mutable
# module-level dicts; no consumer writes to this table. Alternatives: frozenset (wrong shape).
ERROR_CODE_OVERRIDES: Final[Mapping[str, int]] = MappingProxyType({})
LANGUAGES: Final[tuple[str, ...]] = ("csharp", "cpp", "python", "typescript", "java", "go", "rust")
TAKETURN_FIXTURE_PROFILE: Final[str] = "TAKETURN_FIXTURE_PROFILE"
PROFILE_BASELINE: Final[str] = "baseline"
PROFILE_NONE: Final[str] = "none"
DEFAULT_PROFILE: Final[str] = "baseline"
START_TIMEOUT_S: Final[float] = 15.0
READY_TIMEOUT_S: Final[float] = 10.0
CALL_TIMEOUT_S: Final[float] = 10.0
# Rows stay plain dicts: test_lifecycle_engine helpers assert isinstance(row, dict).
LIFECYCLE_ROWS: Final[tuple[dict[str, object], ...]] = (
    {
        "language": "csharp",
        "fixture_dir": "fixtures/ttic/csharp",
        "launch": ("dotnet", "run", "--project", "fixtures/ttic/csharp"),
        "toolchain": "dotnet",
        "valid_tool": "add",
        "valid_args": {"a": 2, "b": 3},
        "invalid_tool": "add",
        "invalid_args": {"a": "x"},
        "expected_error_code": -32602,
    },
    {
        "language": "cpp",
        "fixture_dir": "fixtures/ttic/cpp",
        "launch": ("python", "fixtures/ttic/cpp/run.py"),
        "toolchain": "cmake",
        "valid_tool": "add",
        "valid_args": {"a": 2, "b": 3},
        "invalid_tool": "add",
        "invalid_args": {"a": "x"},
        "expected_error_code": -32602,
    },
    {
        "language": "python",
        "fixture_dir": "fixtures/ttic/python",
        "launch": ("python", "fixtures/ttic/python/app.py"),
        "toolchain": "python",
        "valid_tool": "add",
        "valid_args": {"a": 2, "b": 3},
        "invalid_tool": "add",
        "invalid_args": {"a": "x"},
        "expected_error_code": -32602,
    },
    {
        "language": "typescript",
        "fixture_dir": "fixtures/ttic/typescript",
        "launch": ("node", "fixtures/ttic/typescript/app.js"),
        "toolchain": "node",
        "valid_tool": "add",
        "valid_args": {"a": 2, "b": 3},
        "invalid_tool": "add",
        "invalid_args": {"a": "x"},
        "expected_error_code": -32602,
    },
    {
        "language": "java",
        "fixture_dir": "fixtures/ttic/java",
        "launch": ("java", "-jar", "fixtures/ttic/java/app.jar"),
        "toolchain": "javac",
        "valid_tool": "add",
        "valid_args": {"a": 2, "b": 3},
        "invalid_tool": "add",
        "invalid_args": {"a": "x"},
        "expected_error_code": -32602,
    },
    {
        "language": "go",
        "fixture_dir": "fixtures/ttic/go",
        "launch": ("go", "run", "./fixtures/ttic/go"),
        "toolchain": "go",
        "valid_tool": "add",
        "valid_args": {"a": 2, "b": 3},
        "invalid_tool": "add",
        "invalid_args": {"a": "x"},
        "expected_error_code": -32602,
    },
    {
        "language": "rust",
        "fixture_dir": "fixtures/ttic/rust",
        "launch": ("cargo", "run", "--manifest-path", "fixtures/ttic/rust/Cargo.toml"),
        "toolchain": "cargo",
        "valid_tool": "add",
        "valid_args": {"a": 2, "b": 3},
        "invalid_tool": "add",
        "invalid_args": {"a": "x"},
        "expected_error_code": -32602,
    },
)
