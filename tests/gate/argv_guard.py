"""Gate argv deselection guard (TD-515 split)."""

from __future__ import annotations

import sys

FORBIDDEN_EXACT_FLAGS: tuple[str, ...] = (
    "-k",
    "-m",
    "--deselect",
    "--ignore",
    "--ignore-glob",
    "-c",
)
FORBIDDEN_PREFIXES: tuple[str, ...] = (
    "-k=",
    "-m=",
    "--deselect=",
    "--ignore=",
    "--ignore-glob=",
    "-c=",
)

# Documented CI / pyproject.toml platform-marker expressions that select the
# headless platform slice rather than deselecting arbitrary tests.
ALLOWED_PLATFORM_MARKER_EXPRESSIONS: frozenset[str] = frozenset(
    {
        "not gui and not linux and not interactive and not contract_live",
        "not gui and not windows and not d3d and not interactive and not contract_live",
        "not gui and not windows and not linux and not d3d and not contract",
        "not gui and not linux and not interactive and not contract_live and not selkies",
        "linux or gui",
    }
)


def check_argv_for_deselection_flags(args: list[str]) -> list[str]:
    """Detect deselection flags in an argv-style argument list.

    Args:
        args: Command-line style argument list to inspect.

    Returns:
        List of violation descriptions; empty when no forbidden flag is present.
    """
    violations: list[str] = []
    for index, arg in enumerate(args):
        if arg == "-m" and index + 1 < len(args):
            if args[index + 1] in ALLOWED_PLATFORM_MARKER_EXPRESSIONS:
                continue
        if arg.startswith("-m="):
            if arg[3:] in ALLOWED_PLATFORM_MARKER_EXPRESSIONS:
                continue
        if arg in FORBIDDEN_EXACT_FLAGS:
            violations.append("Found forbidden flag: " + arg)
        elif any(arg.startswith(prefix) for prefix in FORBIDDEN_PREFIXES):
            violations.append("Found forbidden flag prefix: " + arg)
        elif arg == "-o":
            if index + 1 < len(args):
                val = args[index + 1]
                if "addopts" in val and any(
                    token in val for token in ("-k", "-m", "--ignore", "--deselect")
                ):
                    violations.append("Found forbidden addopts override in -o: " + val)
    return violations


def verify_no_deselection_in_process(args: list[str] | None = None) -> None:
    """Assert the current pytest invocation carries no deselection flags.

    Args:
        args: Optional argv-style list; defaults to ``sys.argv``.

    Raises:
        AssertionError: If any forbidden deselection flag is present.
    """
    argv = list(args) if args is not None else sys.argv
    violations = check_argv_for_deselection_flags(argv)
    assert violations == [], "Pytest run carries deselection flags: " + str(violations)
