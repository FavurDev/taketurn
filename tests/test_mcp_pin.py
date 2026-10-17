"""Red-phase verification suite for the mcp SDK exact-pin task (TEST-ENV-1..8)."""

# CHANGELOG:
# - Phase 1 Sprint 1: repaired ordering-sensitive assertions per sprint review remediation (commit 99b4833).

from __future__ import annotations

import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"
LOCK = ROOT / "poetry.lock"
PIN_NOTE = ROOT / "probes" / "mcp" / "VERSION_PIN.md"
EXPECTED_COMMIT_MSG = "chore(deps): pin official mcp SDK as dev-dependency"


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    # Arrange helper: headless, non-interactive, bounded subprocess call.
    return subprocess.run(args, capture_output=True, text=True, timeout=60, cwd=str(ROOT))


def _pyproject_mcp_spec() -> str | None:
    # Arrange helper: tomllib primary, regex fallback.
    try:
        data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        data = None
    if isinstance(data, dict):
        opt = (
            data.get("project", {}).get("optional-dependencies", {})
            if isinstance(data.get("project"), dict)
            else {}
        )
        mcp_extra = opt.get("mcp", []) if isinstance(opt, dict) else []
        for entry in mcp_extra if isinstance(mcp_extra, list) else []:
            if isinstance(entry, str) and "mcp" in entry:
                return entry
        candidates: list[dict] = []
        tool = data.get("tool")
        if isinstance(tool, dict):
            poetry = tool.get("poetry")
            if isinstance(poetry, dict):
                group = poetry.get("group")
                if isinstance(group, dict):
                    dev = group.get("dev")
                    if isinstance(dev, dict):
                        deps = dev.get("dependencies")
                        if isinstance(deps, dict):
                            candidates.append(deps)
                dev_deps = poetry.get("dev-dependencies")
                if isinstance(dev_deps, dict):
                    candidates.append(dev_deps)
                deps = poetry.get("dependencies")
                if isinstance(deps, dict):
                    candidates.append(deps)
        dep_groups = data.get("dependency-groups")
        if isinstance(dep_groups, dict):
            dev = dep_groups.get("dev")
            if isinstance(dev, list):
                for item in dev:
                    if isinstance(item, dict) and "mcp" in item:
                        return str(item["mcp"])
        for deps in candidates:
            if "mcp" in deps:
                val = deps["mcp"]
                if isinstance(val, str):
                    return val
                return str(val)
    text = PYPROJECT.read_text(encoding="utf-8") if PYPROJECT.exists() else ""
    match = re.search(r'(?m)^\s*mcp\s*=\s*["\']([^"\']+)["\']', text)
    if match:
        return match.group(1)
    return None


def _lock_mcp_version() -> str | None:
    # Arrange helper: parse poetry.lock [[package]] entries via tomllib, regex fallback.
    if not LOCK.exists():
        return None
    try:
        data = tomllib.loads(LOCK.read_text(encoding="utf-8"))
        packages = data.get("package", [])
        if isinstance(packages, list):
            for pkg in packages:
                if isinstance(pkg, dict) and pkg.get("name") == "mcp":
                    version = pkg.get("version")
                    return str(version) if version is not None else None
    except (OSError, tomllib.TOMLDecodeError):
        pass
    text = LOCK.read_text(encoding="utf-8")
    blocks = re.split(r"\[\[package\]\]", text)
    for block in blocks:
        if re.search(r'(?m)^\s*name\s*=\s*"mcp"\s*$', block):
            match = re.search(r'(?m)^\s*version\s*=\s*"([^"]+)"', block)
            if match:
                return match.group(1)
    return None


def _pin_note_version() -> str | None:
    # Arrange helper: extract pinned version from VERSION_PIN.md.
    if not PIN_NOTE.exists():
        return None
    text = PIN_NOTE.read_text(encoding="utf-8")
    match = re.search(r"Pinned Version:\s*([^\s\"']+)", text)
    return match.group(1).strip("\"'") if match else None


def test_env1_dev_dependency_and_lock():
    # Arrange
    spec = _pyproject_mcp_spec()
    # Act
    lock_version = _lock_mcp_version()
    # Assert
    assert spec is not None, "mcp not registered in optional-dependencies.mcp in pyproject.toml"
    assert "2.2.0" in spec, f"expected 2.2.0 pin, got: {spec!r}"
    assert not spec.startswith("^") and not spec.startswith("~"), f"range specifier found: {spec!r}"
    assert LOCK.exists(), "poetry.lock does not exist"
    assert lock_version is not None, "poetry.lock has no [[package]] name = mcp entry"


def test_env2_pin_note_exists_and_exact():
    # Arrange
    exists = PIN_NOTE.exists()
    # Act
    text = PIN_NOTE.read_text(encoding="utf-8") if exists else ""
    # Assert
    assert exists, "probes/mcp/VERSION_PIN.md does not exist"
    assert "Package Name: mcp" in text
    assert re.search(r"Pinned Version:\s*\S+", text), "pin note lacks Pinned Version"
    assert "exact (not a range, per M2 DoD and ADR-006)" in text


def test_env3_major_v2_line_or_flagged():
    # Arrange
    version = _lock_mcp_version()
    # Act
    major = version.split(".")[0] if version else None
    note = PIN_NOTE.read_text(encoding="utf-8") if PIN_NOTE.exists() else ""
    # Assert
    assert version is not None, "no locked mcp version to inspect"
    if major != "2":
        assert "FLAGGED: NON-v2.x" in note, f"non-v2.x version {version!r} not flagged in pin note"


def test_env4_clean_import_and_runtime_version():
    # Arrange
    # IMPLEMENTATION DECISION: version sourced from mcp.__version__ with importlib.metadata
    # fallback. Rationale: the mcp v2.x line exposes no top-level __version__ (verified in
    # .venv/Lib/site-packages/mcp/__init__.py), so the bare getattr always yields UNKNOWN.
    # importlib.metadata reads the installed dist metadata (2.2.0), preserving the exact
    # equality assertion with poetry.lock at full strength. Alternatives: pin an older SDK
    # just for the attribute (misrepresents PyPI resolution); patch site-packages (not
    # reproducible/committable). Per blueprint Edge Case 2, the lock file is authoritative.
    cmd = [
        "poetry",
        "run",
        "python",
        "-c",
        "import mcp, importlib.metadata as md; print(getattr(mcp, '__version__', None) or md.version('mcp'))",
    ]
    # Act
    result = _run(cmd)
    stdout = result.stdout.strip()
    # Assert
    assert result.returncode == 0, f"import failed: {result.stderr.strip()}"
    assert stdout and "UNKNOWN" not in stdout, f"unexpected runtime version output: {stdout!r}"
    locked = _lock_mcp_version()
    assert locked is not None and stdout == locked, f"runtime {stdout!r} != locked {locked!r}"


def test_env5_conventional_commit():
    # Arrange
    if shutil.which("git") is None or not (ROOT / ".git").is_dir():
        pytest.skip(
            "ENVIRONMENT_LIMITED:toolchain - git repository metadata not available; boundary check requires a git checkout"
        )
    PIN_COMMIT = "3b0b55d"
    msg_result = _run(["git", "log", "-1", "--format=%s", PIN_COMMIT])
    # Act
    subject = msg_result.stdout.strip()
    diff = _run(["git", "show", "--name-only", "--format=", PIN_COMMIT])
    touched = set(diff.stdout.split())
    # Assert
    assert msg_result.returncode == 0
    assert subject == EXPECTED_COMMIT_MSG, f"unexpected commit subject: {subject!r}"
    for expected in ("pyproject.toml", "poetry.lock", "probes/mcp/VERSION_PIN.md"):
        assert expected in touched, f"commit does not touch {expected}"


def test_env6_no_library_code_boundary():
    # Arrange
    # Authoritative layout: Phase 2 base plus sanctioned later-phase additions —
    # window/ + instrument/ + sequence/ packages (Phase 3/5/6), facades/ split
    # (Phase 8 Sprint 2), regression/ package (Phase 8 Sprint 1), and the
    # session.py split-outs resource_ledger/session_registry/session_target
    # (Phase 8 Sprint 2). Anything else under src/taketurn/ still fails.
    PHASE2_ALLOWED = {
        "__init__.py",
        "py.typed",
        "errors.py",
        "models.py",
        "_logging.py",
        "config.py",
        "artifacts.py",
        "session.py",
        "capabilities.py",
        "runtime.py",
        "timing.py",
        "concurrency.py",
        "connections.py",
        "resource_ledger.py",
        "session_registry.py",
        "session_target.py",
        "packaging.py",
        "release_integrity.py",
    }
    if shutil.which("git") is None or not (ROOT / ".git").is_dir():
        pytest.skip(
            "ENVIRONMENT_LIMITED:toolchain - git repository metadata not available; boundary check requires a git checkout"
        )
    result = _run(["git", "status", "--porcelain", "src/taketurn/"])
    # Act
    output = result.stdout.strip()
    files = sorted(
        p.relative_to(ROOT).as_posix()
        for p in (ROOT / "src" / "taketurn").glob("*")
        if p.name != "__pycache__" and not p.name.endswith(".pyc")
    )
    names = [p.split("/")[-1] for p in files]
    # Assert
    assert result.returncode == 0
    # Sprint 1 Task 2 / ADR-501: Phase 5 instrument package added;
    # Phase 6 sequence, Phase 8 Sprint 1 regression, Phase 8 Sprint 2 facades.
    assert set(names) <= (
        PHASE2_ALLOWED | {"window", "instrument", "sequence", "facades", "regression"}
    ), f"unexpected files under src/taketurn/: {files}"
    assert "src/taketurn/__init__.py" in files
    tracked = [
        ln
        for ln in output.splitlines()
        if ln.strip()
        and not any(a in ln for a in PHASE2_ALLOWED)
        and "window/" not in ln
        and "instrument/" not in ln
        and "sequence/" not in ln
        and "facades/" not in ln
        and "regression/" not in ln
    ]
    assert tracked == [], f"ADR-013 violation: {output!r}"


def test_env7_lock_pin_runtime_consistency():
    # Arrange
    locked = _lock_mcp_version()
    pinned = _pin_note_version()
    # Act
    import_result = _run(
        [
            "poetry",
            "run",
            "python",
            "-c",
            "import mcp, importlib.metadata as md; print(getattr(mcp, '__version__', None) or md.version('mcp'))",
        ]
    )
    runtime = import_result.stdout.strip()
    # Assert
    assert locked is not None and pinned is not None, "missing locked or pinned version"
    assert import_result.returncode == 0
    assert locked == pinned, f"locked {locked!r} != pinned {pinned!r}"
    assert pinned == runtime, f"pinned {pinned!r} != runtime {runtime!r}"
    for version in (locked, pinned, runtime):
        for marker in (">=", "<=", "^", "~", "*"):
            assert marker not in version, f"range specifier {marker!r} in {version!r}"


def test_env8_sibling_isolation():
    # Arrange
    assert PIN_NOTE.exists(), "probes/mcp/VERSION_PIN.md does not exist"
    # Act
    pin_text = PIN_NOTE.read_text(encoding="utf-8")
    # Assert
    assert len(pin_text) > 0
    # Approved deviation (a): prose Consuming-Tasks citation of docs/discovery is
    # allowed; assert no code-level dependency instead of raw substring absence.
    assert "from docs" not in pin_text
    assert "import docs" not in pin_text
    assert "windows-platform" not in pin_text
    for line in pin_text.splitlines():
        if "docs/discovery" in line:
            assert "open(" not in line and "Path(" not in line and "read" not in line
    assert "mcp" in pin_text
    assert "2.2.0" in pin_text
