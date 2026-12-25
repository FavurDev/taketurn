# Known Limitations

## Post-Release Deferrals (Owner Directive Revision 3, Section E)

The following items are **deferred to post-release (owner directive Revision 3, section E)**:

- **Autoplayer benchmarks (E1 — SOW.8–SOW.22)**: 20-seed Windows benchmark and Linux benchmark legs (3 seeds on X11 in `tt-x11`, 1 seed on `selkies-wayland` in `tt-wayland`) — deferred to post-release (owner directive Revision 3, section E).
- **Presentation clip cuts and README gallery (E2/E3 — SOW.31–SOW.32)**: presentation clip cuts, contact-sheet gallery, and README clip/gallery claims — deferred to post-release (owner directive Revision 3, section E).
- **Complete uncapped 2048 games (E4)**: full uncapped 2048 autoplayer games (~510–544 s of window control, exceeding the operator's 120 s window-control budget) — deferred to post-release (owner directive Revision 3, section E).
- **Carried-over scope and open question**: Phase 8 Milestone 3 (`P8.6`–`P8.9`), Phase 7 `P7.1`–`P7.3`, and open question `oq-13ee327a` — deferred to post-release (owner directive Revision 3, section E).

## Phase 9 Sprint 1 `tt-x11` Mypy Leg (`QAC-1.1000008`)

- **Scope**: `QAC-1.1000008` local `tt-x11` container `mypy --strict src` leg.
- **Limitation**: Disclosed unverified in Phase 9 Sprint 1 because `mypy --strict src` was not executed separately inside the local `tt-x11` container.
- **CI Coverage**: GitHub Actions `lint-type` and `ci` jobs execute `mypy --strict src` on Linux and passed in run `51734266424`.

## Local Linux Container (`tt-x11`) TTIC Contract Toolchains

- **Scope**: `tests/contract/test_ttic_matrix_go.py`, `tests/contract/test_ttic_matrix_csharp.py`, and the `go` / `csharp` rows of `tests/contract/test_ttic_lifecycle_matrix.py`.
- **Limitation**: The local `tt-x11` container image does not include the Go (`go`) or .NET 10 (`dotnet`) toolchains, so those contract tests fail with `FileNotFoundError` when `poetry run pytest tests/contract -q -rs` is run locally inside `tt-x11`.
- **CI Coverage**: The GitHub Actions `ttic-contract` job in `.github/workflows/ci.yml` installs both toolchains (`actions/setup-go@v5` and `actions/setup-dotnet@v4` with `dotnet-version: "10.0.x"`) on `ubuntu-22.04`. No tests are skipped or deselected.

## Origin/Main Push Refusal (TD-P8S1-2 — Resolved)

- **Scope**: pushing local commits to `origin/main` (remote `https://github.com/FavurDev/taketurn.git`) from this Windows host.
- **Historical Limitation**: On 2026-12-24, `git push origin main` and `git fetch` were initially refused by the host Git credential helper (`fatal: Can not use the 'cache' credential store on Windows due to lack of UNIX socket support in Git for Windows`).
- **Resolution**: Resolved on 2026-12-24 once Favur respected the host credential store. Local commits (including `55fc762` and `6103692`) were pushed to `origin/main` and GitHub Actions runs execute normally on the pushed heads.

## Windows and Linux Autoplayer Benchmarks Deferred to Post-Release

- **Scope**: the 20-seed Windows benchmark and the Linux benchmark legs (3 seeds on X11 in `tt-x11` and 1 seed on `selkies-wayland` in `tt-wayland`).
- **Limitation**: Both the Windows and Linux autoplayer benchmarks are deferred to post-release (owner directive Revision 3, section E). No complete uncapped games exist for the 3 X11 seeds or the 1 `selkies-wayland` seed: a complete 2048 game requires roughly 510-544 s of window control, exceeding the operator's 120 s window-control budget (section E4).
- **Retained Artifacts**: `demos/2048game/taketurn-demo/autoplayer/results/2026-12-24-x11.json` records bounded runs only (3 seeds, both policies, 6 games, each capped at `--max-moves 60`, `stop_reason: max_moves`; not complete games). `demos/2048game/taketurn-demo/autoplayer/results/2026-12-24-selkies-wayland.json` records seed 1 with `status: error` (`stop_reason: window_not_found`) from before the `DISPLAY` inheritance fix in `src/taketurn/window/adapters/selkies_wayland.py`. No further benchmark games are run before the public release.

## Windows-Only Probe and Direct3D Fixture Tests Deselected on Linux

The following tests mock Win32 `user32` / Direct3D11 `ctypes` bindings that are unavailable on Linux and are marked with `@pytest.mark.windows` (deselected by `-m "... and not windows ..."` in `test-linux-headless`; executed on Windows in `test-windows-headless`):

| Test | Reason |
| --- | --- |
| `tests/test_bounds_and_dpi_probe.py::test_t4_02_fixture_window_lifecycle_and_class_name` | Win32 `user32`/D3D `ctypes` bindings unavailable on Linux |
| `tests/test_bounds_and_dpi_probe.py::test_t4_03_bounds_axis_output_format_and_delta` | Win32 `user32`/D3D `ctypes` bindings unavailable on Linux |
| `tests/test_bounds_and_dpi_probe.py::test_t4_04_coordinate_roundtrip_zero_tolerance` | Win32 `user32`/D3D `ctypes` bindings unavailable on Linux |
| `tests/test_bounds_and_dpi_probe.py::test_t4_05_dpi_awareness_scale_factor_calculation` | Win32 `user32`/D3D `ctypes` bindings unavailable on Linux |
| `tests/test_bounds_and_dpi_probe.py::test_t4_07_verdict_lines_match_readme_contract` | Win32 `user32`/D3D `ctypes` bindings unavailable on Linux |
| `tests/test_bounds_and_dpi_probe.py::test_t4_09_edge_cases_and_fallbacks` | Win32 `user32`/D3D `ctypes` bindings unavailable on Linux |
| `tests/gui/fixtures/test_direct3d_fixture.py::test_mocked_d3d_device_creation_failure_raises_typed_error` | Win32 `user32`/D3D `ctypes` bindings unavailable on Linux |
| `tests/unit/test_windows_adapter.py::test_setwindowpos_and_allowsetforegroundwindow_accept_sentinel_constants_under_real_prototypes` | Win32 `user32` `ctypes` prototypes; 32-bit `DWORD` sentinel semantics only on Windows |

## Phase 1 Throwaway Spike Removal (TD-P9S1-1 / SOW.24)

- **Scope**: `demos/2048game/taketurn-demo/spikes/` and `demos/2048game/taketurn-demo/tests/spikes/` (55 files, 14,449 deletions), removed in commit `580bbcc` per `SOW.24`.
- **Reason**: The Phase 1 spikes and their spike tests were throwaway prototypes that depended on an uncommitted `spikes/out` golden set and on a `.venv-spike` interpreter that the CI `game-suite` job does not provision. Consequently, they failed collection and runtime in GitHub Actions CI run `51680587102` (29 failed, 6 errors).
- **CI and Local Verification**: The CI `game-suite` job sets `FAVUR2048_GAME_PYTHON` to the Poetry interpreter instead; `.venv-spike` defaults elsewhere are preserved. After the removal, the `game-suite` command collects and passes locally in shards:
  - `pytest --collect-only`: 2,136 collected, 0 errors.
  - `harness`: 775 passed, 1 xfailed.
  - `autoplayer` / `conformance` / `docs` / `generated` / `demo` / `tools`: 335 passed.
  - `2048game/tests/instrumentation`: 600 passed.
  - `2048game/tests` (top-level): 423 passed, 2 skipped.
- **Historical References**: References to the removed spikes in `CHANGELOG.md` files, `docs/findings.md`, `docs/discovery.md`, `docs/evidence/**`, and `harness/secret_scan_baseline.json` are retained unchanged as records of past work.

## Pre-Publish Install Commands and `tt-x11` Poetry Commands (Phase 9 Sprint 2 Task 6)

- **Scope**: `pip install taketurn`, `pip install "taketurn[mcp]"`, `pip install "taketurn[ttic]"`, `pip install "taketurn[media]"`, `pip install "taketurn[all]"`, `pip install taketurn==<prior_version>`, and `poetry add taketurn` in `README.md` and `demos/2048game/taketurn-demo/docs/integration-guide.md` ("Integrate your own app"); `poetry install`, `poetry install --extras ttic`, and `poetry run pytest` inside the local `tt-x11` container.
- **Reason (PyPI install commands)**: TakeTurn `1.0.0` has not yet been published to PyPI (publishing is owner-triggered after release sign-off). Local clean-install verification installs from the locally built wheel (`dist/taketurn-1.0.0-py3-none-any.whl`) instead.
- **Invocation shape (`tt-x11` Poetry commands)**: `poetry` (`Poetry (version 2.1.2)`) is installed in `tt-x11` on user `abc`'s login `PATH` and requires the Container Execution Contract's login-shell invocation shape (`docker exec -u abc -w /workspace tt-x11 bash -lc "..."`). The earlier `poetry: not found` failure (`docker-ea237a`) was a non-login-shell invocation-shape artifact (`docker exec -u abc -e DISPLAY=:1 tt-x11 poetry --version` without `bash -lc`). Under `bash -lc`, `poetry --version` (`docker-487df1`, exit 0) and `poetry install` (`docker-dd793d`, exit 0) succeed, and `poetry run pytest tests/contract -q -rs` (`docker-0cc8db`, `70 passed, 7 failed, 10 skipped`) runs as documented in the "Local Linux Container (`tt-x11`) TTIC Contract Toolchains" section above (failing only on the missing Go/.NET toolchains).
