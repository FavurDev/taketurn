# Known Limitations

## Local Linux Container (`tt-x11`) TTIC Contract Toolchains

- **Scope**: `tests/contract/test_ttic_matrix_go.py`, `tests/contract/test_ttic_matrix_csharp.py`, and the `go` / `csharp` rows of `tests/contract/test_ttic_lifecycle_matrix.py`.
- **Limitation**: The local `tt-x11` container image does not include the Go (`go`) or .NET 10 (`dotnet`) toolchains, so those contract tests fail with `FileNotFoundError` when `poetry run pytest tests/contract -q -rs` is run locally inside `tt-x11`.
- **CI Coverage**: The GitHub Actions `ttic-contract` job in `.github/workflows/ci.yml` installs both toolchains (`actions/setup-go@v5` and `actions/setup-dotnet@v4` with `dotnet-version: "10.0.x"`) on `ubuntu-22.04`. No tests are skipped or deselected.

## Origin/Main Push Refusal (TD-P8S1-2)

- **Scope**: pushing local commits to `origin/main` (remote `https://github.com/FavurDev/taketurn.git`) from this Windows host.
- **Limitation**: `git push origin main` is refused by the host Git credential helper; `git fetch` is refused identically, so the remote state cannot be verified from this host. The refusal (retried 2026-12-24, exit code 1) is quoted verbatim:

```
fatal: Can not use the 'cache' credential store on Windows due to lack of UNIX socket support in Git for Windows.
See https://aka.ms/gcm/credstores for more information.
error: cannot spawn cmd /c exit 1: No such file or directory
fatal: could not read Password for 'https://charlessolar@github.com': terminal prompts disabled
```

- **Workaround**: host credentials are not altered outside the repository. Local commits are made with explicit pathspecs; the push is retried once the host credential helper is repaired. Until then the Stage 2 head is not on `origin/main` and no GitHub Actions run exists for it.

## Windows and Linux Autoplayer Benchmarks Deferred to Post-Release

- **Scope**: the 20-seed Windows benchmark and the Linux benchmark legs (3 seeds on X11 in `tt-x11` and 1 seed on `selkies-wayland` in `tt-wayland`).
- **Limitation**: Both the Windows and Linux autoplayer benchmarks are deferred to post-release under Owner Directive 2026-12-23 Revision 3, section E (E1). No complete uncapped games exist for the 3 X11 seeds or the 1 `selkies-wayland` seed: a complete 2048 game requires roughly 510-544 s of window control, exceeding the operator's 120 s window-control budget (section E4).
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