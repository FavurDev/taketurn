# Known Limitations

## Local Linux Container (`tt-x11`) TTIC Contract Toolchains

- **Scope**: `tests/contract/test_ttic_matrix_go.py`, `tests/contract/test_ttic_matrix_csharp.py`, and the `go` / `csharp` rows of `tests/contract/test_ttic_lifecycle_matrix.py`.
- **Limitation**: The local `tt-x11` container image does not include the Go (`go`) or .NET 10 (`dotnet`) toolchains, so those contract tests fail with `FileNotFoundError` when `poetry run pytest tests/contract -q -rs` is run locally inside `tt-x11`.
- **CI Coverage**: The GitHub Actions `ttic-contract` job in `.github/workflows/ci.yml` installs both toolchains (`actions/setup-go@v5` and `actions/setup-dotnet@v4` with `dotnet-version: "10.0.x"`) on `ubuntu-22.04`. No tests are skipped or deselected.
