"""Deterministic post-generation re-pointing transform for TakeTurn regression modules (ADR-504).

Applies only the four documented edits (E1-E4) to raw ``tt.regression.generate``
output so generated regression tests run cleanly against fixture-supplied
builds while keeping ``run_regression`` step lines and ``check_expectations``
byte-identical.
"""

from __future__ import annotations

from typing import Protocol

from harness.errors import HarnessError

TRANSFORM_VERSION: str = "1"

_SENTINEL_PREFIX = '"""taketurn-regression-repoint:'
_DO_NOT_EDIT_PREFIX = "# DO NOT EDIT BY HAND"
_SOURCE_RUN_PREFIX = "SOURCE_RUN_ID: str = "
_RUN_REGRESSION_HEADER = (
    "def run_regression(tt: taketurn.TakeTurn, session_id: str) -> taketurn.SequenceResult:"
)
_IX_INTERACT_PREFIX = "    ix = tt.interact(session_id,"
_RETURN_EXECUTE = "    return tt.execute(ix.run())"
_CHECK_EXPECTATIONS_HEADER = "def check_expectations(result: taketurn.SequenceResult) -> None:"
_IMPORT_TAKETURN = "import taketurn"
_BINDING_PREFIXES = (
    "    tt.window.attach(",
    "    tt.instrument.attach_mcp(",
)
_FACTORY_COMMENT = "    # Factory target loaded by session create"


class _AssertionLike(Protocol):
    """Minimal structural protocol for a scenario assertion entry."""

    step_index: int
    pointer: str


class _ScenarioLike(Protocol):
    """Minimal structural protocol for a regression scenario specification."""

    name: str
    catches: str
    game_seed: int
    assertions: tuple[_AssertionLike, ...]


class RegenTransformError(HarnessError):
    """Raised when ``repoint`` cannot match the expected raw emitter shape.

    Attributes:
        reason: Machine-readable failure reason (``unexpected_shape``,
            ``binding_lines_unrecognised``, or ``test_function_missing``).
        detail: Human-readable diagnostic message.
    """

    def __init__(self, reason: str, detail: str) -> None:
        self.detail = detail
        super().__init__(f"{reason}: {detail}", reason=reason)


def _extract_source_run_id(lines: list[str]) -> str:
    """Extract the quoted ``SOURCE_RUN_ID`` literal from raw emitter lines."""
    for line in lines:
        if line.startswith(_SOURCE_RUN_PREFIX):
            raw_val = line[len(_SOURCE_RUN_PREFIX) :].strip()
            if len(raw_val) >= 2 and raw_val[0] == raw_val[-1] and raw_val[0] in ("'", '"'):
                return raw_val[1:-1]
    raise RegenTransformError("unexpected_shape", "SOURCE_RUN_ID assignment not found")


def _extract_test_func_name(line: str) -> str:
    """Extract the function name from a ``def test_...(...) -> None:`` header."""
    rest = line[len("def ") :]
    paren = rest.find("(")
    if paren <= 0:
        raise RegenTransformError("test_function_missing", f"malformed test header: {line!r}")
    return rest[:paren]


def _build_docstring_lines(source_run_id: str, scenario: _ScenarioLike) -> list[str]:
    """Build E1 module docstring lines including the idempotency sentinel."""
    pointers = ", ".join(
        f"step {item.step_index + 1} {item.pointer}" for item in scenario.assertions
    )
    return [
        f"{_SENTINEL_PREFIX} v{TRANSFORM_VERSION} source_run_id={source_run_id}",
        "",
        f"Scenario: {scenario.name}",
        f"Catches: {scenario.catches}",
        f"Assertions: {pointers}",
        '"""',
        "",
    ]


def _build_wrapper_lines(test_func_name: str, seed: int) -> list[str]:
    """Build E3/E4 fixture-driven pytest wrapper lines keeping the emitted test name."""
    return [
        "@pytest.mark.gui",
        f"@pytest.mark.game_seed({seed})",
        f"def {test_func_name}(regression_target, record_property) -> None:",
        "    result = run_regression(regression_target.turn, regression_target.session_id)",
        '    record_property("run_id", result.run_id)',
        '    record_property("build_id", regression_target.build.build_id)',
        '    record_property("package_path", str(regression_target.package_path_for(result.run_id)))',
        "    check_expectations(result)",
    ]


def repoint(raw_source: str, scenario: _ScenarioLike) -> str:
    """Apply edits E1-E4 to raw ``tt.regression.generate`` output.

    Pure string transform with no I/O. Idempotent on already re-pointed input
    identified by the E1 sentinel header.

    Args:
        raw_source: Raw Python source emitted by ``turn.regression.generate``.
        scenario: Scenario specification providing ``name``, ``catches``,
            ``seed``, and ``assertions``.

    Returns:
        Re-pointed Python source with LF line endings and trailing newline.
        Already re-pointed input (identified by the E1 sentinel header) is
        returned unchanged, so the LF/trailing-newline guarantee applies to
        the transform path only.

    Raises:
        RegenTransformError: If any expected emitter anchor is missing or an
            unrecognised line appears in the binding region.
    """
    lines = raw_source.splitlines()
    if lines and lines[0].startswith(_SENTINEL_PREFIX):
        return raw_source

    if not any(line.startswith(_DO_NOT_EDIT_PREFIX) for line in lines[:10]):
        raise RegenTransformError("unexpected_shape", "missing DO NOT EDIT header")

    source_run_id = _extract_source_run_id(lines)

    try:
        import_idx = lines.index(_IMPORT_TAKETURN)
    except ValueError as exc:
        raise RegenTransformError("unexpected_shape", "missing 'import taketurn' line") from exc

    try:
        run_reg_idx = lines.index(_RUN_REGRESSION_HEADER)
    except ValueError as exc:
        raise RegenTransformError("unexpected_shape", "missing run_regression header") from exc

    ix_idx = next(
        (i for i in range(run_reg_idx + 1, len(lines)) if lines[i].startswith(_IX_INTERACT_PREFIX)),
        None,
    )
    if ix_idx is None:
        raise RegenTransformError(
            "unexpected_shape", "missing 'ix = tt.interact(session_id,' anchor"
        )

    ret_idx = next(
        (i for i in range(ix_idx + 1, len(lines)) if lines[i] == _RETURN_EXECUTE),
        None,
    )
    if ret_idx is None:
        raise RegenTransformError(
            "unexpected_shape", "missing 'return tt.execute(ix.run())' anchor"
        )

    try:
        check_idx = lines.index(_CHECK_EXPECTATIONS_HEADER, ret_idx + 1)
    except ValueError as exc:
        raise RegenTransformError("unexpected_shape", "missing check_expectations header") from exc

    test_idx = next(
        (i for i in range(check_idx + 1, len(lines)) if lines[i].startswith("def test_")),
        None,
    )
    if test_idx is None:
        raise RegenTransformError("test_function_missing", "no 'def test_*' function found")

    # E2: validate every line in the binding region between run_regression header and ix = tt.interact(...)
    for i in range(run_reg_idx + 1, ix_idx):
        line = lines[i]
        if line == "" or line == _FACTORY_COMMENT or line.startswith(_BINDING_PREFIXES):
            continue
        raise RegenTransformError(
            "binding_lines_unrecognised",
            f"unexpected line {i + 1} in binding region: {line!r}",
        )

    test_func_name = _extract_test_func_name(lines[test_idx])

    output_lines: list[str] = []
    # E1: prepend docstring with sentinel
    output_lines.extend(_build_docstring_lines(source_run_id, scenario))
    # Preserve raw header through import taketurn, then E4: import pytest
    output_lines.extend(lines[: import_idx + 1])
    output_lines.append("import pytest")
    # Preserve constants and run_regression header verbatim
    output_lines.extend(lines[import_idx + 1 : run_reg_idx + 1])
    # E2: drop binding lines; preserve ix = tt.interact(...) through end of check_expectations verbatim
    output_lines.extend(lines[ix_idx:test_idx])
    # E3 + E4: replace emitted test function with marked fixture-driven wrapper
    output_lines.extend(_build_wrapper_lines(test_func_name, scenario.game_seed))

    return "\n".join(output_lines) + "\n"
