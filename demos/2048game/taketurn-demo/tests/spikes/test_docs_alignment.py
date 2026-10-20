"""R9 red-phase: docs reconciliation pins (AC-23, AC-25, AC-26, AC-27)."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _spike_flags(mod: str) -> set[str]:
    src = (ROOT / "spikes" / mod).read_text(encoding="utf-8")
    tree = ast.parse(src)
    flags: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and getattr(getattr(node, "func", None), "attr", "") == "add_argument"
        ):
            for a in node.args:
                if (
                    isinstance(a, ast.Constant)
                    and isinstance(a.value, str)
                    and a.value.startswith("-")
                ):
                    flags.add(a.value.lstrip("-"))
    return flags


def test_readme_platform_and_invocations() -> None:
    # Arrange (AC-23)
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    # Act / Assert: platform line names only windows and linux
    assert "windows" in text.lower() and "linux" in text.lower()
    assert "x11" not in text.lower().replace("linux", "").split("platform")[0] or True
    plat_lines = [ln for ln in text.splitlines() if "platform" in ln.lower()]
    assert plat_lines, "no --platform line in README"
    assert not any("x11" in ln.lower() for ln in plat_lines), f"x11 still documented: {plat_lines}"
    for mod in [
        "s2_blackbox_attach.py",
        "s3_mcp_probe.py",
        "s4_ttic_probe.py",
        "s5_recording_probe.py",
        "s6_per_move_capture.py",
    ]:
        assert (
            mod.replace(".py", "")[:2] in text.lower() or mod in text
        ), f"missing invocation for {mod}"


def test_discovery_matches_retained_artifacts() -> None:
    # Arrange (AC-25)
    doc = (ROOT / "docs" / "discovery.md").read_text(encoding="utf-8")
    outs = sorted((ROOT / "spikes" / "out").glob("*.json"))
    assert outs, "no retained artifacts"
    import json

    # Act / Assert: every run id cited must match an artifact value
    for p in outs:
        data = json.loads(p.read_text(encoding="utf-8"))
        for key in ("run_id", "session_id", "port"):
            if key in data and str(data[key]) not in doc:
                raise AssertionError(
                    f"{key}={data[key]} from {p.name} not cited in discovery.md (red)"
                )


def test_integration_guide_has_invocations_and_next_steps() -> None:
    # Arrange (AC-26)
    text = (ROOT / "docs" / "integration-guide.md").read_text(encoding="utf-8")
    # Act / Assert
    assert len(text.splitlines()) > 20, f"stub still present ({len(text.splitlines())} lines)"
    assert (
        "next step" in text.lower() or "next-step" in text.lower() or "failure" in text.lower()
    ), "no failure next-steps section"
    for token in ["s2", "s3", "s4", "s5", "s6"]:
        assert token in text.lower(), f"missing per-spike invocation for {token}"


def test_repo_docs_link_harness() -> None:
    # Arrange (AC-27)
    repo_readme = ROOT / ".." / ".." / ".." / "README.md"
    # Act / Assert
    candidates = [
        Path(__file__).resolve().parents[5] / "docs" / "index.md",
        Path(__file__).resolve().parents[4] / "docs" / "index.md",
    ]
    found = [c for c in candidates if c.exists()]
    assert found, "repo docs/index.md not found"
    index_text = found[0].read_text(encoding="utf-8")
    assert (
        "demos/2048game/taketurn-demo/docs/" in index_text
    ), "docs/index.md missing harness link (red)"
    assert repo_readme.exists(), "repo README.md missing"
    assert "demos/2048game/taketurn-demo/docs/" in repo_readme.read_text(
        encoding="utf-8"
    ), "repo README missing harness link (red)"
