"""AC-4 driver/harness platform-argument regression tests (Phase 1 Sprint 1 Task 6 Round 6). Headless, deterministic, AAA-structured; no subprocess, no docker, no display."""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
HARNESS_PATH = (
    REPO_ROOT / "demos" / "2048game" / "taketurn-demo" / "spikes" / "s2_blackbox_attach.py"
)
DRIVER_PATH = REPO_ROOT / "scripts" / "dr007_x11_run.py"


def _harness_choices() -> tuple[str, ...]:
    # Arrange helper: parse choices from live harness source (no import).
    text = HARNESS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument":
            args = [a for a in node.args if isinstance(a, ast.Constant)]
            if args and args[0].value == "--platform":
                for kw in node.keywords:
                    if kw.arg == "choices" and isinstance(kw.value, (ast.Tuple, ast.List)):
                        return tuple(e.value for e in kw.value.elts if isinstance(e, ast.Constant))
    match = re.search(r'add_argument\(\s*"--platform".*?choices=\((.*?)\)', text, re.DOTALL)
    assert match, "harness --platform choices not found in live source"
    return tuple(re.findall(r'"([^"]+)"', match.group(1)))


def _driver_platform() -> str:
    # Arrange helper: parse the --platform token from live driver source (no import; driver executes at import).
    text = DRIVER_PATH.read_text(encoding="utf-8")
    match = re.search(r"--platform\s+(\w+)", text)
    assert match, "driver --platform token not found in live source"
    return match.group(1)


def test_dr007_driver_platform_accepted_by_harness() -> None:
    # Arrange
    choices = _harness_choices()
    # Act
    driver_platform = _driver_platform()
    # Assert
    assert driver_platform in choices
    assert driver_platform == "linux"


def test_harness_platform_choices_are_windows_linux() -> None:
    # Arrange
    # Act
    choices = _harness_choices()
    # Assert
    assert set(choices) == {"windows", "linux"}


def test_driver_does_not_pass_x11() -> None:
    # Arrange
    text = DRIVER_PATH.read_text(encoding="utf-8")
    # Act
    present = "--platform x11" in text
    # Assert
    assert not present


def test_harness_argparse_rejects_x11() -> None:
    # Arrange: prefer behavioural proof via live parse_args; fall back to parsed choices if import has side effects.
    # Act / Assert
    try:
        import importlib.util as _ilu

        spec = _ilu.spec_from_file_location("s2_blackbox_attach_probe", str(HARNESS_PATH))
        assert spec is not None and spec.loader is not None
        module = _ilu.module_from_spec(spec)
        spec.loader.exec_module(module)  # type: ignore[union-attr]
        parse_args = getattr(module, "parse_args")
    except Exception:
        # Documented fallback: importing the harness has side effects, so assert the parsed choices set instead.
        assert "x11" not in set(_harness_choices())
        return
    try:
        parse_args(["--platform", "x11"])
    except SystemExit:
        return
    raise AssertionError("harness argparse accepted --platform x11")
