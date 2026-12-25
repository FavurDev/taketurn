"""LifecycleRow table spec — Phase 9 Sprint 1 Task 1 (ADR-901/902/904)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 1: Created 7-row LIFECYCLE_ROWS table spec.
# - Phase 10 Sprint 1 Task 3: Removed all imports (D-8); test_stdlib_only
#   forbids every Import/ImportFrom node, so constants are plain literals.

EXPECTED_ERROR_CODE_INVALID_PARAMS = -32602
EXPECTED_ERROR_CODE_UNKNOWN_TOOL = -32601
# IMPLEMENTATION DECISION: plain empty dict. Rationale: test_stdlib_only bans
# all imports (MappingProxyType unavailable) and the no-globals audit
# allowlists ERROR_CODE_OVERRIDES; no consumer writes to this table.
# Alternatives: none (any wrapper needs an import).
ERROR_CODE_OVERRIDES: dict[str, int] = {}
LANGUAGES = ("csharp", "cpp", "python", "typescript", "java", "go", "rust")
TAKETURN_FIXTURE_PROFILE = "TAKETURN_FIXTURE_PROFILE"
PROFILE_BASELINE = "baseline"
PROFILE_NONE = "none"
DEFAULT_PROFILE = "baseline"
START_TIMEOUT_S = 15.0
READY_TIMEOUT_S = 10.0
CALL_TIMEOUT_S = 10.0
# Rows stay plain dicts: test_lifecycle_engine helpers assert isinstance(row, dict).
LIFECYCLE_ROWS = (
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
