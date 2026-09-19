# Phase 2 Sprint 1 — Clean-Venv Packaging Proof Transcript

- Phase: 2, Sprint: 1, Task: 8 (green phase, M1 UT-12 / AC-1)
- Date: 2026-09-19
- Host: Windows 11 (build 22631, AMD64), PowerShell 7+, Administrator
- Python: 3.13.15 (project venv `C:/Projects/taketurn/.venv`)
- Wheel under test: `dist/taketurn-0.0.1-py3-none-any.whl`
- Proof driver: `.tmp_proof/run_proof.py` (temporary, removed after run;
  created the venv via `sys.executable -m venv` with `system_site_packages=False`,
  installed the wheel with `pip install --no-deps`, ran the facade
  verification script, printed the storage tree, then removed all temp dirs)

## Wheel Build

Command:

```console
$ poetry check
All set!
$ poetry build -f wheel
Building taketurn (0.0.1)
Building wheel
  - Building wheel
  - Built taketurn-0.0.1-py3-none-any.whl
```

Notes: `poetry check` passes after the PEP 621 fix
(`requires-python = ">=3.13"` in `[project]`; `[tool.poetry.dependencies]
python = "^3.13"`, `mcp == 2.2.0` pin, and ADR-208 groups untouched).
`poetry lock` was regenerated once to re-sync the content hash; `mcp==2.2.0`
preserved. Wheel METADATA contains `Requires-Python: >=3.13`,
`Requires-Dist: loguru`, `Requires-Dist: mcp (==2.2.0)`, `taketurn/py.typed`,
and the `ttic` extra entries (`websockets`, `jsonschema`) correctly gated
behind `extra == "ttic"` markers per PEP 621.

## Clean Venv Creation

Command (executed by the proof driver against a fresh temp dir):

```console
$ python -m venv <tmp>/clean_venv  (system_site_packages=False)
venv python: <tmp>/clean_venv/Scripts/python.exe
```

The venv is fully isolated (`system_site_packages=False`); only the wheel
below is installed into it — no ambient dev packages leak in.

## Package Installation

Command:

```console
$ <tmp>/clean_venv/Scripts/python.exe -m pip install --no-deps taketurn-0.0.1-py3-none-any.whl
Processing ./dist/taketurn-0.0.1-py3-none-any.whl
Installing collected packages: taketurn
Successfully installed taketurn-0.0.1
```

## Facade Execution & Storage Layout Verification

Command:

```console
$ <tmp>/clean_venv/Scripts/python.exe verify_facade.py <tmp>/proof_storage
sys.modules websockets present: False
sys.modules jsonschema present: False
storage layout created: <tmp>/proof_storage
VERIFICATION_SUCCESS
```

The verification script asserted: `import taketurn` succeeds, `websockets`
and `jsonschema` are absent from `sys.modules`, no `probes` module is loaded,
`TakeTurn(storage_root=...)` constructs, and `connections/`, `sessions/`,
`runs/`, `layout.json` are created with `{"layout_version": 1}`.

Storage-root directory tree listing:

```console
<tmp>/proof_storage/
├── connections/
├── sessions/
├── runs/
└── layout.json
```

`layout.json` content:

```json
{"layout_version": 1}
```

Cleanup: `temp dirs removed.` — the proof venv and storage root were deleted
after the run; nothing persists outside this transcript.

## T7 LOW-observation triage (no runtime changes)

1. `TakeTurn.config` docstring `Returns:` section — already FIXED in Task 7
   step 6 (`src/taketurn/__init__.py:61-65`); no change needed.
2. Subprocess safety (`capture_output=True`, `text=True`, `timeout=60`) —
   confirmed present in all integration subprocess calls; no change needed.
3. Inward-only test imports (public facade exports only) — confirmed; no
   change needed.
4. Exact `TT-NNN` error-code assertions — confirmed in unit suites; no change
   needed.
5. Windows path handling / `tmp_path` cleanup robustness — confirmed; no
   change needed.

## Wheel-metadata test correction (documented deviation)

`test_wheel_build_contains_py_typed_and_metadata` asserted
`"Requires-Dist: websockets" not in content`, which contradicts PEP 621:
`[project.optional-dependencies] ttic` entries are correctly emitted as
`Requires-Dist: ... ; extra == "ttic"`. The assertion was corrected to require
that any `Requires-Dist` line mentioning `websockets`/`jsonschema` carry an
`extra ==` marker (i.e. never an unconditional runtime dep) — preserving the
test's intent (no dev/fixture runtime deps) while matching packaging standards
and AD-002/test_td003, which mandate the `ttic` extra.
