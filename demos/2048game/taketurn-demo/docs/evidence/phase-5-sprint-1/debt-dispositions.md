# Phase 5 Sprint 1 Task 7 — Debt Dispositions

- **Date**: 2026-12-18
- **Host platform**: Windows 11 (AMD64), Python 3.13.17, Poetry 2.1.2
- **Scope**: Post-fix Windows clip re-runs (clips 01–07 and 10), ADR-501 `DebtDisposition` records for all eight Phase 4 carryover items, and regression suite verification.

## Windows clip re-runs

All eight clips were run sequentially from `demos/2048game/taketurn-demo` on Windows after Tasks 1–4 landed. These eight clip re-runs serve as the shared behavioural proof for the Win32 adapter, containment/launch, and `run_script` facade teardown changes.

| Clip | Command | Exit | RUN_ID | RUN_STATUS | process_results_id |
| --- | --- | --- | --- | --- | --- |
| clip_01_blackbox | `poetry run python -m scripts.clip_01_blackbox --platform windows` | 0 | `run_f23d5c995ff3ff64` | `passed` | `poetry-7c7d9b` |
| clip_02_ttic_setup | `poetry run python -m scripts.clip_02_ttic_setup --platform windows` | 0 | `run_4396864306fe37f8` | `passed` | `poetry-8a519d` |
| clip_03_mcp_setup | `poetry run python -m scripts.clip_03_mcp_setup --platform windows` | 0 | `run_801e25058b442017` | `passed` | `poetry-c0b76e` |
| clip_04_achievement | `poetry run python -m scripts.clip_04_achievement --platform windows` | 0 | `run_541f0b34431c8c2a` | `passed` | `poetry-a9ae04` |
| clip_05_twist | `poetry run python -m scripts.clip_05_twist --platform windows` | 0 | `run_eaba208273ff9f93` | `passed` | `poetry-2380e9` |
| clip_06_undo_gameover | `poetry run python -m scripts.clip_06_undo_gameover --platform windows` | 0 | `run_bf3fa678f1176223` | `passed` | `poetry-599ed8` |
| clip_07_package_tour | `poetry run python -m scripts.clip_07_package_tour --platform windows` | 0 | `run_415cd0a02028d936` | `passed` | `poetry-49f016` |
| clip_10_concurrency | `poetry run python -m scripts.clip_10_concurrency --platform windows` | 0 | `run_79bb7a941ec55b3d` | `passed` | `poetry-b18628` |

## DebtDispositions (ADR-501)

### 1. RF-1e2249de — `GetWindowTextLengthW` / `GetWindowTextW` 64-bit prototypes

- **item**: `RF-1e2249de` (TD-GP4-1 MEDIUM)
- **disposition**: `verified` (with sensitivity test landed in Task 1 commit `0df4468`, review `registry://code-reviews/phase-5-sprint-1-task-1-review.md` @ `mxtbevw24jvo` PASS)
- **evidence**:
  - `citation`: `src/taketurn/window/adapters/windows_types.py:60-61` and `src/taketurn/window/adapters/windows_enumeration.py:194-197` (both declare `HWND`-first `argtypes` and `c_int` `restype`)
  - `behavioural_test`: `tests/unit/test_windows_adapter.py::test_get_window_text_prototypes_declare_hwnd_and_int_restype` (`pytest-ba1bec`, 30 passed; prior red run `pytest-600341` → green `pytest-9af745` / `pytest-ba1bec`; live GUI title check `demos/2048game/taketurn-demo/tests/harness/test_attach_bind.py::test_enumerated_title_and_client_origin_match_bounds` in `pytest-7b9adb`, visual capture `obs_000002` saved to `demos/2048game/taketurn-demo/docs/img/phase5-s1-window.png`); shared live proof via the eight Windows clip re-runs above.
- **notes**: Prototypes were already declared on the 64-bit fast path; pinned by headless prototype test, live GUI attach test, and all eight Windows clip re-runs.

### 2. RF-7a21aac5 — `ClientToScreen` `POINT` byref prototype

- **item**: `RF-7a21aac5` (TD-GP4-1 MEDIUM)
- **disposition**: `verified` (with sensitivity test landed in Task 1 commit `0df4468`, review `registry://code-reviews/phase-5-sprint-1-task-1-review.md` @ `mxtbevw24jvo` PASS)
- **evidence**:
  - `citation`: `src/taketurn/window/adapters/windows_types.py:62` (`ClientToScreen` declares `c_void_p` second argument) and `src/taketurn/window/adapters/windows_input.py:426` (`client_to_screen_impl` passes `ctypes.byref(pt)`)
  - `behavioural_test`: `tests/unit/test_windows_adapter.py::test_client_to_screen_prototype_accepts_caller_point` (`pytest-ba1bec`, 30 passed; live GUI independent `GetWindowInfo` `rcClient` origin check in `demos/2048game/taketurn-demo/tests/harness/test_attach_bind.py::test_enumerated_title_and_client_origin_match_bounds`, `pytest-7b9adb`); shared live proof via the eight Windows clip re-runs above.
- **notes**: Prototype and caller already matched; pinned by headless contract test and live GUI independent `rcClient` origin comparison.

### 3. TD-P4S3-2 — `windows_input.py` `wScan`/extended-key, `scan` shadowing (`RF-b2c128f8`), and `ctypes.ArgumentError` (`RF-79950050`)

- **item**: `TD-P4S3-2` (`RF-b2c128f8`, `RF-79950050`)
- **disposition**: `fixed` (Task 1 commit `0df4468`, review `registry://code-reviews/phase-5-sprint-1-task-1-review.md` @ `mxtbevw24jvo` PASS)
- **evidence**:
  - `red_run`: `pytest-600341` (raw `ctypes.ArgumentError` escaped `send_key_impl` before fix)
  - `green_run`: `pytest-9af745` / `pytest-ba1bec` (30 passed across `tests/unit/test_windows_adapter.py` and `tests/unit/test_windows_adapter_input.py`)
  - `citation`: `src/taketurn/window/adapters/windows_input.py:263-294` (`_resolve_scan_and_flags` verified), `:331-343` (`_send_key_input_impl` loop-target rename fixing `RF-b2c128f8`), `:399-400` (`send_key_impl` mapping `ctypes.ArgumentError` to `InputRejectedError` fixing `RF-79950050`)
  - `behavioural_test`: `tests/unit/test_windows_adapter_input.py::test_send_key_argument_error_maps_to_typed_error_naming_key` and `tests/unit/test_windows_adapter_input.py:108-158,253-263`; shared live proof via the eight Windows clip re-runs above (notably `clip_06_undo_gameover` physical `u` undo key `poetry-599ed8`).
- **notes**: `_resolve_scan_and_flags` `wScan`/extended-key logic verified already correct; the two real defects (`RF-b2c128f8` loop-target shadowing and `RF-79950050` uncaught `ctypes.ArgumentError`) were fixed red-first in Task 1.

### 4. RF-60fcac38 — Integration guide MCP tool JSON schemas

- **item**: `RF-60fcac38` (TD-GP4-1 MEDIUM)
- **disposition**: `verified` (Task 4 commit `9f25bfc`)
- **evidence**:
  - `citation`: `demos/2048game/taketurn-demo/docs/integration-guide.md` MCP tool/resource catalog matches `demos/2048game/src/instrumentation/core/tools.py` (7 tools, 2 resources) bidirectionally
  - `behavioural_test`: `demos/2048game/taketurn-demo/tests/docs/test_integration_guide_tool_schemas.py` (`pytest-0c87a1`: 7 passed including seeded-drift negative checks; `pytest-b39294`: `contract_live` 1 passed against live `tools/list`).
- **notes**: No guide text edit was needed; bidirectional schema-drift guard and live `tools/list` check pin the contract.

### 5. RF-21d582db — POSIX parent-crash orphan gap in containment

- **item**: `RF-21d582db` (TD-GP4-1 MEDIUM)
- **disposition**: `fixed` (headless proof landed; live Linux proof **UNVERIFIED**)
- **evidence**:
  - `citation`: `demos/2048game/taketurn-demo/harness/_pdeath_shim.py` and `demos/2048game/taketurn-demo/harness/containment.py` (Linux `PR_SET_PDEATHSIG` exec shim and fail-closed containment)
  - `behavioural_test`: `demos/2048game/taketurn-demo/tests/harness/test_containment_posix.py` (headless unit proof)
  - `live_linux_proof`: **UNVERIFIED** — see `demos/2048game/taketurn-demo/docs/evidence/phase-5-linux/linux-route-record.md` (`ac7_verdict: b`; Docker route closed at D2, WSL2 route closed at W4; no live Linux X11 route opened on this Windows host).
- **notes**: Headless POSIX shim and containment wiring are implemented and tested; live Linux execution remains honestly unverified per the Task 6 route record.

### 6. RF-d06a18b4 — `containment.assign()` return value ignored

- **item**: `RF-d06a18b4` (TD-GP4-1 MEDIUM)
- **disposition**: `fixed` (Task 2 commit `dd06b1e` for `harness/launch.py`; remainder `RF-7e4f0747` at `tests/conformance/_launch.py:238` noted)
- **evidence**:
  - `red_run`: `pytest-449a30` (12 failed on pre-fix code)
  - `green_run`: `pytest-e3daa7` (40 passed across `demos/2048game/taketurn-demo/tests/harness/test_launch_headless.py` and `demos/2048game/taketurn-demo/tests/harness/test_containment.py`)
  - `behavioural_test`: `tests/harness/test_launch_headless.py` and `tests/harness/test_containment.py`; shared live proof via the eight Windows clip re-runs above.
- **notes**: `harness/launch.py` now checks `containment.assign()` fail-closed before starting reader threads. Conformance launcher site `tests/conformance/_launch.py:238` (`RF-7e4f0747`) remains tracked as a Task 2 review MEDIUM awaiting sprint-review disposition.

### 7. RF-43aed9ad — `launch_game` public parameter type annotations

- **item**: `RF-43aed9ad` (TD-GP4-1 MEDIUM)
- **disposition**: `verified` (Task 2 commit `dd06b1e`)
- **evidence**:
  - `citation`: `demos/2048game/taketurn-demo/harness/launch.py` (`launch_game` signature already carries full public parameter annotations)
  - `behavioural_test`: `demos/2048game/taketurn-demo/tests/harness/test_launch_headless.py` (`pytest-e3daa7`, 40 passed).
- **notes**: Verified already present with no signature change required.

### 8. TD-P4S3-1 — `run_script` leaves third `TakeTurn` facade unshut for synthetic parent records

- **item**: `TD-P4S3-1` (Phase 4 Sprint 3 Task 2 MEDIUM)
- **disposition**: `fixed` (Task 3 commit `0bfb694`)
- **evidence**:
  - `red_run`: `pytest-bdbdfe` (4 failed / 13 passed on pre-fix code)
  - `green_run`: `pytest-f6a12c` (39 passed across `tests/harness/test_script_facade_shutdown.py`, `tests/harness/test_script_signals.py`, and `tests/harness/test_failure_class_e.py`)
  - `behavioural_test`: `demos/2048game/taketurn-demo/tests/harness/test_script_facade_shutdown.py`; shared live proof via `clip_10_concurrency` (`poetry-b18628`, `RUN_ID=run_79bb7a941ec55b3d`, `RUN_STATUS=passed`) and the other seven Windows clip re-runs above.
- **notes**: `ScriptContext` tracks facade ownership (`_turn_owned`) and `_shutdown_owned_facade(ctx)` runs in `__exit__` `finally` on every exit path; `_resolve_package_path` short-circuits for session-less synthetic records.

## Regression suites

| Suite | Working directory | Command | Exit | Passed | Failed | Skipped / Deselected | process_results_id |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Harness headless suite | `demos/2048game/taketurn-demo` | `pytest tests/harness -q -m "not gui"` | 0 | 280 | 0 | 0 skipped (39 deselected) | `pytest-aeea67` |
| Game suite | `demos/2048game` | `pytest tests -q` | 0 | 976 | 0 | 0 skipped | `pytest-e4e000` |
