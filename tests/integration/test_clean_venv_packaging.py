"""Red-phase packaging integration suite (Sprint 1 Task 8, TEST-PKG-01..05 + 08)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]


_REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_pyproject() -> dict:
    """Load the project pyproject.toml mapping."""
    # Arrange helper
    path = _REPO_ROOT / "pyproject.toml"
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _venv_python(venv_dir: Path) -> Path:
    """Return the venv interpreter path for this platform."""
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _create_clean_venv(venv_dir: Path) -> Path:
    """Create a clean venv and install the local wheel, returning the python exe."""
    # Arrange: isolated wheel build under tmp_path sibling dir (no repo artifacts).
    from tests.packaging.test_packaging_behaviour import (
        build_isolated_wheel,
        wait_for_venv_python,
    )

    wheel_dir = venv_dir.parent / f"{venv_dir.name}-wheel"
    wheel_dir.mkdir(parents=True, exist_ok=True)
    target_wheel = build_isolated_wheel(target_dir=wheel_dir)
    # Act
    r = subprocess.run(
        [sys.executable, "-m", "venv", str(venv_dir)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    python_exe = _venv_python(venv_dir)
    assert wait_for_venv_python(python_exe, timeout_seconds=10.0) is True
    r = subprocess.run(
        [str(python_exe), "-m", "pip", "install", str(target_wheel)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    # Assert helper returns exe
    return python_exe


def test_pyproject_toml_syntax_and_pep621_requires_python() -> None:
    # Arrange
    # Act
    data = _load_pyproject()
    # Assert
    assert data["project"]["requires-python"] == ">=3.13"
    assert data["tool"]["poetry"]["dependencies"]["python"] == "^3.13"
    assert "loguru>=0.7,<0.8" in data["project"]["dependencies"]
    assert "mcp" not in "".join(data["project"]["dependencies"])
    assert "mcp" in data["project"]["optional-dependencies"]
    assert "mcp==2.2.0" in data["project"]["optional-dependencies"]["mcp"]
    assert data["tool"]["poetry"]["dependencies"]["loguru"] == "^0.7"


def test_td003_dependency_declarations() -> None:
    # Arrange
    data = _load_pyproject()
    # Act
    runtime = data["project"]["dependencies"]
    poetry_runtime = data["tool"]["poetry"]["dependencies"]
    optional_deps = data["project"]["optional-dependencies"]
    ttic = optional_deps["ttic"]
    mcp = optional_deps["mcp"]
    dev = data["tool"]["poetry"]["group"]["dev"]["dependencies"]
    # Assert
    assert not any("websockets" in d for d in runtime)
    assert not any("jsonschema" in d for d in runtime)
    assert not any("mcp" in d for d in runtime)
    assert "websockets" not in poetry_runtime
    assert "jsonschema" not in poetry_runtime
    assert "mcp" not in poetry_runtime
    assert any("websockets" in d for d in ttic)
    assert any("jsonschema" in d for d in ttic)
    assert any("mcp==2.2.0" in d for d in mcp)
    assert "websockets" in dev
    assert "jsonschema" in dev


def test_wheel_build_contains_py_typed_and_metadata(tmp_path: Path) -> None:
    # Arrange
    from tests.packaging.test_packaging_behaviour import build_isolated_wheel

    wheel_dir = tmp_path / "wheel"
    wheel_dir.mkdir(parents=True, exist_ok=True)
    target_wheel = build_isolated_wheel(target_dir=wheel_dir)
    # Act
    with zipfile.ZipFile(target_wheel) as zf:
        namelist = zf.namelist()
        metas = [n for n in namelist if n.endswith("/METADATA")]
        content = zf.read(metas[0]).decode("utf-8") if metas else ""
    # Assert
    assert "taketurn/py.typed" in namelist
    assert "taketurn/__init__.py" in namelist
    assert "Requires-Python: >=3.13" in content
    assert "Requires-Dist: loguru" in content
    assert ("Requires-Dist: mcp (==2.2.0)" in content) or ("Requires-Dist: mcp == 2.2.0" in content)
    for line in content.splitlines():
        if line.startswith("Requires-Dist:") and ("websockets" in line or "jsonschema" in line):
            assert (
                "extra ==" in line
            ), "websockets/jsonschema must be extra-gated, never unconditional runtime deps"


def test_clean_venv_install_and_facade_import(tmp_path: Path) -> None:
    # Arrange
    python_exe = str(_create_clean_venv(tmp_path / "clean_venv"))
    # Act
    script = "import sys, taketurn; print([m for m in ('websockets', 'jsonschema', 'probes') if m in sys.modules])"
    r = subprocess.run([python_exe, "-c", script], capture_output=True, text=True, timeout=60)
    # Assert
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[]"


def test_clean_venv_facade_storage_root_initialization(tmp_path: Path) -> None:
    # Arrange
    store = tmp_path / "proof_storage"
    store.mkdir()
    python_exe = str(_create_clean_venv(tmp_path / "clean_venv"))
    # Act
    script = (
        "from taketurn import TakeTurn; "
        f"tt = TakeTurn(storage_root=r'{store}'); "
        "print(tt.config.storage_root)"
    )
    r = subprocess.run([python_exe, "-c", script], capture_output=True, text=True, timeout=60)
    # Assert
    assert r.returncode == 0, r.stderr
    assert (store / "connections").is_dir() is True
    assert (store / "sessions").is_dir() is True
    assert (store / "runs").is_dir() is True
    assert (store / "layout.json").is_file() is True
    assert json.loads((store / "layout.json").read_text(encoding="utf-8")) == {"layout_version": 1}


def test_clean_venv_fixtures_not_importable(tmp_path: Path) -> None:
    # Arrange
    python_exe = str(_create_clean_venv(tmp_path / "clean_venv"))
    # Act
    probe = (
        "import importlib, sys; "
        "mods = ['tests', 'tests.fixtures', 'tests.fixtures.fake_target', "
        "'fake_target', 'fake_mcp_target']; "
        "bad = []; "
        "exec('def _missing(m):\\n try:\\n  importlib.import_module(m)\\n  return False\\n"
        " except ModuleNotFoundError:\\n  return True\\n'); "
        "[bad.append(m) for m in mods if not _missing(m)]; "
        "print('unexpectedly importable:', bad); "
        "sys.exit(0 if not bad else 1)"
    )
    r = subprocess.run(
        [python_exe, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
    )
    # Assert
    assert r.returncode == 0, r.stderr + r.stdout


def test_clean_venv_transcript_artifact_structure() -> None:
    # Arrange
    path = _REPO_ROOT / "docs" / "discovery" / "phase-2-sprint-1-clean-venv-transcript.md"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "## Wheel Build" in content
    assert "## Clean Venv Creation" in content
    assert "## Package Installation" in content
    assert "## Facade Execution & Storage Layout Verification" in content
    assert "connections/" in content
    assert "sessions/" in content
    assert "runs/" in content
    assert "layout.json" in content
    assert '{"layout_version": 1}' in content


def test_clean_venv_wheel_installation_installs_runtime_deps(tmp_path: Path) -> None:
    # Arrange
    python_exe = str(_create_clean_venv(tmp_path / "clean_venv_deps"))
    # Act
    script = "import sys, taketurn, loguru; print([m for m in ('websockets', 'jsonschema') if m in sys.modules])"
    r = subprocess.run([python_exe, "-c", script], capture_output=True, text=True, timeout=60)
    # Assert
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[]"


def test_clean_venv_uses_isolated_build() -> None:
    # Arrange
    import inspect as _inspect

    import tests.integration.test_clean_venv_packaging as _mod

    # Act
    helper_src = _inspect.getsource(_mod._create_clean_venv)
    # Assert: helper must build isolated wheel under tmp_path, not read repo dist/
    assert (
        "build_isolated_wheel" in helper_src
    ), "clean-venv helper must use isolated tmp_path builds"
    assert "wait_for_venv_python" in helper_src, "clean-venv helper must use deadline polling"
    assert (
        'dist/"' not in helper_src
        and "'dist'" not in helper_src
        and "/dist" not in helper_src.replace("build_isolated_wheel", "")
    ), "helper must not reference repo dist/"
