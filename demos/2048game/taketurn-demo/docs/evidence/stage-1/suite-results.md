# Stage 1 suite results

Task 2 of Phase 8 Sprint 1. Commit tested: `61f82d2` (origin/main, the commit Task 1 pushed).
All three suites ran to completion on Windows in this repository's Poetry environment; none was capped or killed.

## Local suites

| Suite | Command (run from) | Passed | Failed | Skipped |
| --- | --- | --- | --- | --- |
| Library (repository root) | `poetry run pytest -v` | 5315 | 0 | 0 |
| 2048 game (`demos/2048game`) | `poetry run pytest -v` | 377 | 0 | 0 |
| TakeTurn demo (`demos/2048game/taketurn-demo`) | `poetry run pytest -v` | 2364 | 0 | 0 |

The library suite was run twice. The first run had 2 failures, both in the no-taketurn-import scanners. They were fixed in this task and the suite was re-run in full; the table gives the second run.

## Fix made in this task

Two scanners failed because the ignored directory `fixtures/ttic/cpp/build-linux/` contains a CMake log with the Poetry virtualenv path, which includes the word "taketurn". Stage 1 introduced that directory through the platform-scoped build directory in `fixtures/ttic/cpp/run.py`. The fix excludes only generated build-output directories (`build`, `build-*`) from the two scanners; fixture source files and build-definition files are still scanned. A covering test was added.

- `tests/contract/test_no_taketurn_import.py`: `scan_directory` and the new test `test_generated_build_artifacts_excluded`
- `tests/contract/test_ttic_matrix_cpp.py`: `test_fixtures_cpp_no_taketurn_import`

## GitHub Actions

Run `19886053799` on commit `61f82d2`: conclusion **success**.

| Job | Runner | Result |
| --- | --- | --- |
| `ci` | ubuntu-latest, Python 3.13, Poetry | success |
| `windows-gui` | windows-latest, Python 3.13, Poetry | success |

## Failures still open

None. No test fails in any of the three suites.

Known limitations that are not failures of these suites (recorded in `docs/known-limitations.md`): the Go and C# TTIC contract tests do not run in the tt-x11 container because those toolchains are absent there.

## LOW review findings carried, not reworked

From the code review of the scanner fix (verdict PASS):
- The `build-` prefix is broader than the generated `build-<platform>` pattern; no fixture source directory has that prefix today.
- The prune rule is duplicated in the two scanners.
- `tests/contract/test_ttic_matrix_cpp.py` line 213 has a stale `@pytest.mark.asyncio` marker on a synchronous test (pre-existing).
