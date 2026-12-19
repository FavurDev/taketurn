# Phase 5 Gate Index (Sprint 3 Task 5, P5.9 / P5.2)

Phase 5 (Regressions and Replay) close-out. This index maps each Phase 5 acceptance
criterion (AC-1..AC-9; criterion tags assume P5.<n> equals direction AC-<n>) to its
evidence with an honest status. Statuses are worker assessments at the time of
writing; sprint review owns acceptance.

## Location note

The sprint plan placed this index and the `invariants/` outputs under
`demos/2048game/taketurn-demo/docs/evidence/phase-5-sprint-3/`. The evidence-packaging
write policy in this session permitted reports only under a top-level `reports/`
directory, so the index and the four invariant outputs live at
`reports/phase-5-sprint-3/` instead. Content is unchanged by the relocation.

## Invariant checks run in this task (P5.9)

| Check | Command | Result | Evidence |
| --- | --- | --- | --- |
| Dependency guard + Sub-suite 3 | from `demos/2048game`: `pytest tests/instrumentation/test_dependency_guard.py tests/instrumentation/test_enablement_default.py -q` | 26 passed, 0 failed (pytest-ff306c) | `invariants/dependency-guard-subsuite3.txt` |
| Live MCP surface | from `demos/2048game/taketurn-demo`: the two `contract_live` tests `test_list_tools_returns_exact_registry_set` and `test_list_resources_returns_exact_registry_uris` in `tests/conformance/test_subsuite4_mcp.py` | 2 passed (pytest-3b33df); 8 tools incl. `get_capabilities`, resources exactly `game://state` + `game://achievements` | `invariants/mcp-surface.txt` |
| Frozen `src/game` | `git diff --stat 6e598b0 -- demos/2048game/src/game`; `git status --porcelain -- demos/2048game/src/game` | only `main.py`, +8 lines (git-da8e50); status empty (git-b72461) | `invariants/frozen-src-game.txt` |
| Headless regression after Tasks 1-4 | `pytest tests/harness tests/docs -m "not gui" -q` | 502 passed, 65 deselected (gui), 0 failed (pytest-2461fd) | `invariants/headless-regression.txt` |

No new test was added: the conformance suite already asserted the shipped surface.

## AC-1..AC-9

| AC | Requirement (short) | Status | Evidence |
| --- | --- | --- | --- |
| AC-1 (P5.1) | MCP SDK gate and normalized instrumentation surface | Accepted in Sprint 1; cited by review reference | `registry://sprints/phase-5-sprint-1-review.md` |
| AC-2 (P5.2) | Final `--phase5` secret scan: exit 0, zero findings, both controls detected | **Not met as specified.** Exit 1 with 41 hits; both controls detected; zero hits in run roots and evidence. See "Final secret scan" below | `demos/2048game/taketurn-demo/docs/evidence/phase-5-sprint-3/secret-scan-report.json` |
| AC-3 (P5.3) | Regression source recorder and generated modules | Accepted in Sprint 2; cited by review reference | `registry://sprints/phase-5-sprint-2-review.md` |
| AC-4 (P5.4) | Shipped-vs-patch regression matrix (Sub-suite 6) | Accepted in Sprint 2; cited by review reference | `registry://sprints/phase-5-sprint-2-review.md` |
| AC-5 (P5.5) | Clip 08 green on shipped, red on patch-1, exit 0 | Met per committed transcript: `VERDICT=green` then `VERDICT=red`, exit 0, parent `RUN_STATUS=passed` | `demos/2048game/taketurn-demo/docs/evidence/phase-5-sprint-3/clip08/` (console-transcript.txt, parent-record.json, child-*.json, run-packages.txt, tree-guard.txt, forced-failure.txt) |
| AC-6 (P5.6) | Clip 09 pass on shipped, drift on patch-1, exit 0 | **Not met as specified.** Committed transcript shows `drift` then `drift` and exit 1 (`RUN_STATUS=failed`). TakeTurn's structural compare reports `equivalent=true` on both stages (F-P5-03); the payload detector fires on shipped (1 divergence) and patch-1 (2). Cause: the `load_board` seeding path is unseeded because `harness/launch.py` drops the seed (`install_run(None, ...)` in `src/instrumentation/core/model_port.py`). A repair is planned under Task 3. | `demos/2048game/taketurn-demo/docs/evidence/phase-5-sprint-3/clip09/` (transcript.txt, comparison-shipped.json, comparison-patch-1.json); `docs/findings.md` F-P5-03 |
| AC-7 (P5.7) | Linux X11 route | Recorded as **branch (b)**: the route is closed, no Linux runs were made, and POSIX guide blocks are unverified on this host | `registry://sprints/phase-5-sprint-1-review.md`; `docs/evidence/phase-5-linux/linux-route-record.json` |
| AC-8 (P5.8) | Integration-guide Phase 5 sections with verbatim doc-command tests; findings review | Met per Task 4: headless doc-command blocks 27 passed (pytest-49923d), accuracy suite 8 passed (pytest-576439); GUI blocks recorded in `doc-commands/gui.txt`; findings.md holds F-P5-01, F-P5-02, F-P5-03 | `demos/2048game/taketurn-demo/docs/evidence/phase-5-sprint-3/doc-commands/`; `docs/findings.md` |
| AC-9 (P5.9) | Invariants: dependency guard, Sub-suite 3, tools/list surface, frozen `src/game` | Met: 26 passed; 2 passed; only `main.py` +8; status empty. **Wording deviation:** P5.9 says "7 tools"; the shipped surface is 8 tools including `get_capabilities` (F-035). The check asserts the shipped 8 and does not force 7. | `invariants/` (four files above) |

## Known open items (recorded, not masked)

- **Clip 09 drift-then-drift, exit 1** (AC-6): see above. Repair planned under Task 3.
- **Clip 08 dirty-tree exit-2 path** writes a parent RunRecord with status `passed`
  (RF-4c7225d3acf100c0643a). Not repaired in this task.
- **`taketurn_version` reads `"unknown"`** in clip records. Not repaired in this task.
- Ten modified tracked files that no task owns were present in the working tree during
  this task (three under `docs/evidence/phase-3-sprint-3/`, the phase-4-sprint-3
  `secret-scan-report.json`, and six phase-5-sprint-2 Sub-suite 6 report/XML files
  regenerated by Task 4's doc-command test). They were not committed, reverted or
  deleted.

## Final secret scan (P5.2)

**Disclosure:** the counts below were appended to this index *after* the scan ran. The edit is
count-only: exit code and counts, no secret strings. The scan report itself was not edited.

Command: the Python command profile rejects `--phase5` on `python -m`, so the recorded equivalent
is `python tmp/run_phase5_secret_scan.py` (a throwaway helper under `tmp/` that calls
`harness.secret_scan.main` with `--phase5` and `--out` pointing at the report path below).

| Field | Value |
| --- | --- |
| Profile | `phase5` |
| Files scanned | 6344 |
| Hits | 41 |
| Excluded identifier-shaped | 188 |
| TTIC-token control detected | true |
| MCP-bearer control detected | true |
| Exit code | 1 |
| Report | `demos/2048game/taketurn-demo/docs/evidence/phase-5-sprint-3/secret-scan-report.json` |

Run reference: `python-7b084e`.

**Status: not met as specified.** The criterion requires exit 0 with zero findings; the scan
exited 1 with 41 hits. Both positive controls were detected and no control was allowlisted. The
scanner and its target set were not modified in this task.

Where the hits are:

- **Run roots and evidence: zero hits.** No hit in the 5,261 files under the `.taketurn*` run
  roots (including the Sub-suite 6 basetemps and the clip 08/09 packages), nor in the 61 files
  under `docs/evidence/phase-4-*`, `docs/evidence/phase-5-*` and `docs/img/`.
- **Tracked source, test, lockfile and documentation files: all 41 hits.** By file:
  `harness/instrument.py` (1), `harness/secret_scan.py` (2), `poetry.lock` under
  `taketurn-demo` (1), `spikes/_common.py` (2), `spikes/secret_scan.py` (1),
  `tests/harness/test_linux_route_probe.py` (1), `tests/harness/test_secret_scan_p4.py` (2),
  `tests/harness/test_secret_scan_p5.py` (1), `tests/spikes/test_secret_scan.py` (10), root
  `poetry.lock` (6), `probes/README.md` (1), `probes/spikes/spike_c_mcp.py` (1),
  `taketurn-design.md` (1), `tests/integration/test_sequence_evidence.py` (2),
  `tests/regression/test_failures.py` (1), `tests/unit/test_logging_seam.py` (2),
  `tests/unit/test_sequence_redaction.py` (1), `tests/unit/test_spike_c_harness.py` (2).

Disposition: the hits are structural false positives, not real secrets. They are synthetic test
fixtures for the scanner's own tests, scanner and redaction docstrings, package-hash wheel
filenames in lockfiles, a Win32 constant name, and design prose. I confirmed this by reading the
hit lines directly in `harness/secret_scan.py`, `harness/instrument.py`,
`tests/spikes/test_secret_scan.py`, `spikes/_common.py` and root `poetry.lock`; the remaining
hits rest on the delegated scan run's per-hit review and were not each re-read line by line.
No exclusion or allowlist was added; reaching exit 0 would need either a reviewed per-hit
justification (ADR-503) or a scanner precision change, which is outside this task.
