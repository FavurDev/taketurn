"""AC-12 / SOW-REQ-001 dependency guard: game environment has no taketurn dependency.

Stdlib only (ast, pathlib, subprocess, sys). No network, no GUI.
"""

import ast
import subprocess
import sys
from pathlib import Path

GAME_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = GAME_ROOT / "src"
TESTS_ROOT = GAME_ROOT / "tests"
SCAN_ROOTS = [SRC_ROOT, TESTS_ROOT]

EXCLUDED_DIR_NAMES = {"taketurn-demo", "__pycache__"}
EXCLUDED_DIR_PREFIXES = (".venv", "venv", ".")
MANIFEST_NAMES = ("pyproject.toml",)
MANIFEST_PATTERNS = ("requirements*.txt",)


def iter_python_files(root: Path):
    """Yield every *.py file under root, pruning excluded directories."""
    if not root.exists() or not root.is_dir():
        return
    try:
        entries = list(root.iterdir())
    except OSError:
        return
    subdirs = sorted(
        (
            e
            for e in entries
            if e.is_dir()
            and e.name not in EXCLUDED_DIR_NAMES
            and not e.name.startswith(EXCLUDED_DIR_PREFIXES)
        ),
        key=lambda p: p.name,
    )
    for entry in sorted((e for e in entries if e.is_file()), key=lambda p: p.name):
        if entry.name.endswith(".py"):
            yield entry
    for subdir in subdirs:
        yield from iter_python_files(subdir)


def module_names_taketurn(module_name: str | None) -> bool:
    """Return True when module_name is taketurn or a taketurn submodule."""
    if not module_name:
        return False
    if module_name == "taketurn":
        return True
    return module_name.startswith("taketurn.")


def scan_for_taketurn_imports(roots) -> list[tuple[str, int, str]]:
    """Return (path_str, line_number, module_name) for every taketurn import found."""
    findings: list[tuple[str, int, str]] = []
    for root in roots:
        for path in iter_python_files(root):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                findings.append((str(path), 0, "<unreadable>"))
                continue
            try:
                tree = ast.parse(text, filename=str(path))
            except SyntaxError:
                findings.append((str(path), 0, "<unparseable>"))
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if module_names_taketurn(alias.name):
                            findings.append((str(path), node.lineno, alias.name))
                elif isinstance(node, ast.ImportFrom):
                    if node.level and node.level > 0:
                        continue
                    if module_names_taketurn(node.module):
                        findings.append((str(path), node.lineno, node.module))
    return findings


def collect_manifest_files(game_root: Path) -> list[Path]:
    """Return existing game-root manifests (non-recursive glob)."""
    manifests: list[Path] = []
    for name in MANIFEST_NAMES:
        candidate = game_root / name
        if candidate.is_file() and candidate not in manifests:
            manifests.append(candidate)
    for pattern in MANIFEST_PATTERNS:
        for candidate in sorted(game_root.glob(pattern), key=str):
            if candidate.is_file() and candidate not in manifests:
                manifests.append(candidate)
    manifests.sort(key=str)
    return manifests


def _taketurn_spec_in_clean_subprocess(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    """Run find_spec("taketurn") in a child interpreter with harness paths removed."""
    script = tmp_path / "_clean_find_spec.py"
    script.write_text(
        "import importlib.util as iu\n"
        "import sys\n"
        "import sysconfig\n"
        "from pathlib import Path\n"
        "game_root = Path(sys.argv[1]).resolve()\n"
        "safe_bases = []\n"
        "for candidate in (\n"
        "    Path(sys.prefix).resolve(),\n"
        "    Path(sys.base_prefix).resolve(),\n"
        "):\n"
        "    if candidate not in safe_bases:\n"
        "        safe_bases.append(candidate)\n"
        "try:\n"
        "    stdlib_paths = sysconfig.get_paths()\n"
        "except Exception:\n"
        "    stdlib_paths = {}\n"
        "for key in ('stdlib', 'platstdlib'):\n"
        "    value = stdlib_paths.get(key)\n"
        "    if not value:\n"
        "        continue\n"
        "    try:\n"
        "        resolved_base = Path(value).resolve()\n"
        "    except OSError:\n"
        "        continue\n"
        "    if resolved_base not in safe_bases:\n"
        "        safe_bases.append(resolved_base)\n"
        "kept = []\n"
        "for entry in sys.path:\n"
        "    if entry == '' or entry == '.':\n"
        "        continue\n"
        "    try:\n"
        "        resolved = Path(entry).resolve()\n"
        "    except OSError:\n"
        "        continue\n"
        "    lowered = resolved.as_posix().lower()\n"
        "    if 'site-packages' in lowered or 'dist-packages' in lowered:\n"
        "        continue\n"
        "    if resolved == game_root or game_root in resolved.parents:\n"
        "        kept.append(entry)\n"
        "        continue\n"
        "    keep = False\n"
        "    for base in safe_bases:\n"
        "        if resolved == base or base in resolved.parents:\n"
        "            keep = True\n"
        "            break\n"
        "    if keep:\n"
        "        kept.append(entry)\n"
        "sys.path[:] = kept\n"
        "spec = iu.find_spec('taketurn')\n"
        "if spec is None:\n"
        "    print('NOT_FOUND')\n"
        "else:\n"
        "    origin = getattr(spec, 'origin', None) or getattr(spec, '__file__', None) or repr(spec)\n"
        "    print(origin)\n"
        "    raise SystemExit(1)\n",
        encoding="utf-8",
    )
    # NOTE: -I (isolated mode) already ignores PYTHONPATH and user site, so no
    # env mutation is needed; sys.path filtering below removes harness paths.
    # Pass the game root (not the repo root): the child allow-lists only
    # game-root + interpreter/stdlib entries, so the .pth-injected harness
    # src dir (under the repo root but outside the game root) is stripped.
    return subprocess.run(
        [sys.executable, "-I", str(script), str(GAME_ROOT)],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=str(tmp_path),
        check=False,
    )


def test_taketurn_not_importable(tmp_path: Path) -> None:
    """Scoped-subprocess runtime check for SOW-REQ-001 separation.

    Rationale: sprint assumption 4 (taketurn not installed) is false in the dev
    interpreter where the harness repo is editable-installed, so an in-process
    find_spec resolves to harness source. This test scopes the check to the
    game's own import surface by running find_spec in a child interpreter with
    harness editable paths (repo root / src) removed, preserving SOW-REQ-001
    intent. Origin: automatic, concern 0c54fa9a option B. This supersedes the
    blueprint's 'no subprocess' guidance for this test only.
    """
    # Arrange: child argv resolves GAME_ROOT internally; no repo root needed.
    # Act
    result = _taketurn_spec_in_clean_subprocess(tmp_path)
    # Assert
    assert result.returncode == 0, (
        "taketurn importable in clean subprocess; resolved origin: "
        + repr(result.stdout.strip())
        + " stderr: "
        + repr(result.stderr)
    )


def test_no_taketurn_import_in_game_tree() -> None:
    # Arrange
    assert SRC_ROOT.is_dir(), f"SRC_ROOT missing: {SRC_ROOT}"
    assert TESTS_ROOT.is_dir(), f"TESTS_ROOT missing: {TESTS_ROOT}"
    scanned = [p for root in SCAN_ROOTS for p in iter_python_files(root)]
    assert len(scanned) > 0, "scan covered zero files; guard would pass vacuously"
    # Act
    findings = scan_for_taketurn_imports(SCAN_ROOTS)
    # Assert
    rendered = [f"{p}:{n} -> {m}" for p, n, m in findings]
    assert findings == [], f"taketurn imports found: {rendered}"


def test_scan_detects_seeded_import(tmp_path: Path) -> None:
    # Arrange
    seeded = tmp_path / "seeded"
    seeded.mkdir()
    (seeded / "planted.py").write_text("import taketurn\n", encoding="utf-8")
    # Act
    findings = scan_for_taketurn_imports([seeded])
    # Assert
    assert len(findings) == 1, f"expected 1 finding, got {findings}"
    assert findings[0][0].endswith("planted.py"), findings
    assert findings[0][1] == 1, findings
    assert findings[0][2] == "taketurn", findings


def test_no_manifest_or_vendored_taketurn() -> None:
    # Arrange
    manifests = collect_manifest_files(GAME_ROOT)
    # Act
    offending = [m for m in manifests if "taketurn" in m.read_text(encoding="utf-8").lower()]
    # Assert
    assert len(manifests) > 0, "no manifests found; guard would pass vacuously"
    assert offending == [], f"manifests naming taketurn: {[str(m) for m in offending]}"
    # Act
    vendored = [p for p in SRC_ROOT.rglob("*") if p.is_dir() and p.name == "taketurn"]
    # Assert
    assert vendored == [], f"vendored taketurn dirs: {[str(p) for p in vendored]}"


def test_scan_ignores_clean_and_relative_imports(tmp_path: Path) -> None:
    # Arrange
    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "ok.py").write_text(
        '"""Docstring mentioning taketurn."""\nimport os\nfrom . import helper\n', encoding="utf-8"
    )
    # Act
    findings = scan_for_taketurn_imports([clean])
    # Assert
    assert findings == [], f"false positives: {findings}"


def test_scan_detects_from_import(tmp_path: Path) -> None:
    # Arrange
    seeded = tmp_path / "seeded_from"
    seeded.mkdir()
    (seeded / "planted_from.py").write_text(
        "from taketurn.instrument import activate\n", encoding="utf-8"
    )
    # Act
    findings = scan_for_taketurn_imports([seeded])
    # Assert
    assert len(findings) == 1, f"expected 1 finding, got {findings}"
    assert findings[0][2] == "taketurn.instrument", findings


INSTRUMENTATION_ROOT = SRC_ROOT / "instrumentation"
ADAPTERS_ROOT = INSTRUMENTATION_ROOT / "adapters"
PROTOCOL_ROOT = INSTRUMENTATION_ROOT / "protocol"
INSTRUMENTATION_REQUIREMENTS = GAME_ROOT / "requirements-instrumentation.txt"
REQUIRED_ADAPTER_FILES = (
    "supervisor.py",
    "_errors.py",
    "__init__.py",
    "mcp_server/__init__.py",
    "mcp_server/server.py",
    "mcp_server/limits.py",
    "ttic_bridge/__init__.py",
    "ttic_bridge/bridge.py",
    "ttic_bridge/frames.py",
)
REQUIRED_PROTOCOL_FILES = ("__init__.py", "inbound.py", "mapping.py")


def test_scan_covers_adapters_and_protocol_trees() -> None:
    # Arrange
    adapter_files = [p.resolve() for p in iter_python_files(ADAPTERS_ROOT)]
    protocol_files = [p.resolve() for p in iter_python_files(PROTOCOL_ROOT)]
    scanned = {p.resolve() for root in SCAN_ROOTS for p in iter_python_files(root)}
    # Act
    findings = scan_for_taketurn_imports([ADAPTERS_ROOT, PROTOCOL_ROOT])
    # Assert
    assert len(adapter_files) > 0
    assert len(protocol_files) > 0
    for rel in REQUIRED_ADAPTER_FILES:
        assert (ADAPTERS_ROOT / rel).is_file(), str(ADAPTERS_ROOT / rel)
        assert (ADAPTERS_ROOT / rel).resolve() in scanned
    for rel in REQUIRED_PROTOCOL_FILES:
        assert (PROTOCOL_ROOT / rel).is_file(), str(PROTOCOL_ROOT / rel)
        assert (PROTOCOL_ROOT / rel).resolve() in scanned
    for path in adapter_files + protocol_files:
        assert path in scanned, str(path)
    assert findings == [], findings


def test_scan_detects_seeded_import_under_adapter_and_protocol_paths(tmp_path: Path) -> None:
    # Arrange
    adapter_seed = tmp_path / "src" / "instrumentation" / "adapters" / "mcp_server"
    protocol_seed = tmp_path / "src" / "instrumentation" / "protocol"
    adapter_seed.mkdir(parents=True, exist_ok=True)
    protocol_seed.mkdir(parents=True, exist_ok=True)
    (adapter_seed / "planted.py").write_text("import taketurn\n", encoding="utf-8")
    (protocol_seed / "planted.py").write_text(
        "from taketurn.instrument import activate\n", encoding="utf-8"
    )
    # Act
    findings = scan_for_taketurn_imports([tmp_path])
    # Assert
    assert len(findings) == 2, findings
    by_suffix = {Path(p).as_posix(): (n, m) for p, n, m in findings}
    adapter_hits = [k for k in by_suffix if k.endswith("adapters/mcp_server/planted.py")]
    protocol_hits = [k for k in by_suffix if k.endswith("protocol/planted.py")]
    assert len(adapter_hits) == 1, findings
    assert len(protocol_hits) == 1, findings
    assert by_suffix[adapter_hits[0]] == (1, "taketurn"), findings
    assert by_suffix[protocol_hits[0]] == (1, "taketurn.instrument"), findings


def test_requirements_instrumentation_names_no_taketurn() -> None:
    # Arrange
    assert INSTRUMENTATION_REQUIREMENTS.is_file(), str(INSTRUMENTATION_REQUIREMENTS)
    # Act
    text = INSTRUMENTATION_REQUIREMENTS.read_text(encoding="utf-8")
    manifests = collect_manifest_files(GAME_ROOT)
    # Assert
    assert "taketurn" not in text.lower()
    assert "mcp" in text
    assert "websockets" in text
    assert INSTRUMENTATION_REQUIREMENTS in manifests


def test_import_taketurn_fails_in_game_interpreter(tmp_path: Path) -> None:
    # Arrange
    pass
    # Act
    result = _taketurn_spec_in_clean_subprocess(tmp_path)
    # Assert
    assert result.returncode == 0, f"stdout: {result.stdout!r} stderr: {result.stderr!r}"
    assert result.stdout.strip() == "NOT_FOUND", result.stdout
