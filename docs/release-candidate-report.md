# TakeTurn 1.0.0 Release-Candidate Report (D9)

- Phase: 9, Sprint 3, Task 4 (P9.12)
- Date: 2026-12-25
- Authority: OWNER DIRECTIVE 2026-12-23 Revision 3, section D9; honesty rules A1/A2; CI evidence rule A4
- Release head reviewed: `e4aafa2b8a767a6d3b7eba79124c0c05e5a1f47f` (`e4aafa2`, on origin/main)

## 1. Verdict for the owner

**Main is not yet confirmed ready to publish.** One item blocks the confirmation:

- **CI on the release head is not finished.** Run `51834249677` at `e4aafa2` was read in this task and was still `in_progress`: `lint-type`, `build`, `test-linux-gui`, `ttic-contract` and `game-suite` are `success`; `ci`, `test-windows-headless (3.13)` and `test-linux-headless (3.13)` had not concluded. Until a completed read shows every job `success`, the release gate (D2) is unverified for this head.

Everything else reviewed is in place: the independent review has no open HIGH or MEDIUM finding, the archives rebuild and hash, and the artifact scan has 0 unallowlisted findings.

The owner must also complete the pre-checks in `docs/releasing.md` (PyPI name, author metadata, trusted publishers, environments) before tagging `v1.0.0`. Do not tag a commit whose CI run is not all `success`.

## 2. Independent release-state review

- Record: `registry://code-reviews/phase-9-sprint-3-task-4-release-review.md` (revision `my3d4p74nd4p`).
- Scope: main at head, the rebuilt archives, `README.md`, the `docs/` set, `ci.yml`, `release.yml` and the build-check action.
- Verdict: **PASS**. CRITICAL 0, HIGH 1, MEDIUM 3, LOW 9.
- The 1 HIGH and 3 MEDIUM findings are **resolved** at `e4aafa2`. No HIGH or MEDIUM finding is open.

| Severity | Finding | Disposition |
| --- | --- | --- |
| HIGH | RF-4b145964c2a4e687bf93: release head `28374aa` CI run `51826699257` failed `ruff format --check .` in `lint-type` and `ci` | Resolved at `e4aafa2`: `release_scan.py` and `test_release_scan.py` reformatted, no logic change |
| MEDIUM | RF-4030f818db6bb53ac5c2: `docs/platform.md:20` documented a nonexistent `export_animation(format="mp4")` parameter | Resolved at `e4aafa2`: now names `tt.runs.export_mp4` |
| MEDIUM | RF-4f3a5737b0d4fa02c27d: `README.md:15` implied MP4 export through `tt.runs.export_animation` | Resolved at `e4aafa2`: names `export_animation` (WebP), `export_mp4` (MP4) and the CLI |
| MEDIUM | RF-6cfedc7f23f5a57dff10: `docs/releasing.md:150` stale "Pending cross-check" note contradicted the landed `release.yml` | Resolved at `e4aafa2`: cross-check recorded as matching |

No fix changes code behaviour (one formatting change and three documentation corrections), so no regression test applies.

**Process disclosure.** Two review passes ran on this record. The first was the single independent release-state review (REJECT WITH FIXES). The workflow then required a per-task independent review of the fix commit, so a fix-confirmation pass over `e4aafa2` produced the PASS. That second pass goes beyond the one review that directive section C allows, and it is disclosed here for the owner and the sprint review.

### LOW findings (one list, no rework)

1. `docs/known-limitations.md:22` names the stale runner label `ubuntu-22.04`; `ci.yml` uses `ubuntu-4core`.
2. `docs/known-limitations.md:16` overstates the `ci` job's mypy command (`ci` runs `mypy src/taketurn`, not `--strict`).
3. `docs/index.md:17` omits the `x` preset and MP4 export.
4. `README.md:48` says the release workflow "currently targets TestPyPI"; `release.yml` also has `publish-pypi`.
5. `docs/public-repo-review.md:12` cites a non-tracked `tmp/` path for the retained scan (c) JSON.
6. `dist/` was empty in the review workspace, so the reviewer could not inspect the archives (the hashes in section 4 cover this).
7. `docs/known-limitations.md:53,67` cites commit `580bbcc` and docker receipts that the review did not re-verify.
8. No drift test pins the MP4 API name in `docs/platform.md` and `README.md` against `runs_facade.py`.
9. Pre-existing modularity and analyzer lint in `src/taketurn/__init__.py`, `window_facade.py` and `runs_facade.py`.

## 3. CI on the release head (A4 read)

- Command: `gh run view 51834249677 --json headSha,conclusion,jobs`
- Run id: `51834249677`
- Head sha: `e4aafa2b8a767a6d3b7eba79124c0c05e5a1f47f`
- Status when read: `in_progress`; run conclusion empty (not concluded)

| Job | Conclusion when read |
| --- | --- |
| `lint-type` | `success` |
| `build` | `success` |
| `test-linux-gui` | `success` |
| `ttic-contract` | `success` |
| `game-suite` | `success` |
| `ci` | in progress (not concluded) |
| `test-windows-headless (3.13)` | in progress (not concluded) |
| `test-linux-headless (3.13)` | in progress (not concluded) |

The previous run `51826699257` at `28374aa` concluded `failure` (`lint-type` and `ci` failed at `ruff format --check`). That failure is the HIGH finding above, fixed by `e4aafa2`.

This report's own commit changes only `docs/release-candidate-report.md`, so it does not change the package contents or the archive hashes in section 4. The CI run for the report commit is recorded in section 8.

## 4. Archives at the release head

`poetry build` at `e4aafa2` exited 0.

| File | SHA-256 |
| --- | --- |
| `taketurn-1.0.0-py3-none-any.whl` | `0b05ad16046be6e268cd791e164004fffba2ab8191f8cf2899d2e348d560dc9d` |
| `taketurn-1.0.0.tar.gz` | `d14b9011f248e1a59cc1fd6958f79ec5b434b9c307aa19c1a5ba2cf0075f5d3a` |

The archives are not committed. `twine check --strict`, `check-wheel-contents` and the archive-member assertion pass in the CI `build` job of run `51834249677` (`success`).

## 5. D3 clean-install results

Evidence is the accepted Milestone 3 record (Phase 9 Sprint 2 review, `registry://sprints/phase-9-sprint-2-review.md` at `my32j2wrpvza`). It is reused here and not repeated.

| Platform | Extras | Result | Evidence |
| --- | --- | --- | --- |
| Windows | none | `taketurn --version` prints `taketurn 1.0.0`; `doctor --json` exits 0 or 2; missing-extra typed errors raised | Sprint 2 Task 1 (Windows host) |
| Windows | `[all]` | Install and import succeed | Sprint 2 Task 1 (Windows host) |
| tt-x11 | none | `--version` and `doctor --json` (`backend: "x11"`) verified | `docker-dd5165`, `docker-fb7a9d` |
| tt-x11 | `[all]` | **Unverified.** No `tt-x11` container was visible (`docker-3342f1`), so this leg had no container run |
| Linux CI `build` | none | Clean-venv smoke passes | `160115281895` in run `51792001572` (`gh-709c85`) |
| Linux CI `build` | `[all]` | Clean-venv smoke passes | `160115281895` in run `51792001572` (`gh-709c85`) |

Unverified tt-x11 legs (reported as unverified, not met):

- `QAC-2.1000001`: `import taketurn` and `__version__` in the `tt-x11` container.
- `QAC-2.1000005`: the missing-extra typed error in the `tt-x11` container.
- `QAC-2.1000006`: the `[all]` install and imports in the `tt-x11` container.

The README quickstart ran against a real window on Windows (`python-287105`) and in `tt-x11` (`docker-32a87d`).

## 6. Sprint 3 deliverables status

- **Task 1** (`ef5898e`): build-check action, `ci.yml` `build` job and `release.yml` are on origin/main. The `build` job is `success` in run `51834249677`.
- **Task 2** (`908bd63`): `docs/releasing.md` is on origin/main. The job and environment name cross-check against `release.yml` is resolved: the review confirmed that every name matches, and the stale note was replaced at `e4aafa2`.
- **Task 3** (`28374aa`): scan (a) of the 1.0.0 wheel and sdist reports 0 unallowlisted findings, with every positive control detected. Scan (b) and scan (c) both completed with 0 unallowlisted findings and no real secret, and every finding is allowlisted by exact fingerprint with a reason. `docs/public-repo-review.md` is on origin/main; its recommendations have not been applied (owner decision).

## 7. SOW.1–SOW.32 classification

Labels: **met**, **met-with-reduction** (clause cited), **deferred to post-release (owner directive Revision 3, section E)**, **not met**.

| SOW | Label | Evidence reference |
| --- | --- | --- |
| SOW.1 | met | Milestone 1; `pytest-0337d1`; CI run `51680587102` (`gh-0e855d`) |
| SOW.2 | met | Milestone 1; `pytest-0337d1` |
| SOW.3 | met | Milestone 1; `mypy-c26685`, `mypy-985ac2` |
| SOW.4 | met | Milestone 2; CI run `51734266424` (`gh-cecb73`) |
| SOW.5 | met | Milestone 2; CI run `51734266424` (`gh-cecb73`) |
| SOW.6 | met | Milestone 2; CI run `51734266424` (`gh-cecb73`) |
| SOW.7 | met | Milestone 2; CI run `51734266424` (`gh-cecb73`) |
| SOW.8 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.9 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals"; Milestone 9 carryover block |
| SOW.10 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.11 | met | Task 3 artifact scan (a): 0 unallowlisted findings, positive controls detected; `docs/public-repo-review.md` |
| SOW.12 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.13 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.14 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.15 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.16 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.17 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.18 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.19 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.20 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.21 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.22 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.23 | met | Milestone 3; CI `build` job `160115281895` (run `51792001572`, `gh-709c85`) |
| SOW.24 | met | Milestone 4; `pytest-089f8a`; `my2qorketd7s` PASS |
| SOW.25 | met | Milestone 5; `my2tqcloah2j` PASS; `pytest-8bf870` |
| SOW.26 | met | Milestone 2; CI run `51734266424` (`gh-cecb73`) |
| SOW.27 | met-with-reduction | Animation export ships (WebP and MP4); the "upload and play on X" clause cannot be exercised before release (B3 reduction) |
| SOW.28 | met | Milestone 4; `pytest-089f8a`; `my2of8r3qp70` PASS |
| SOW.29 | met | IR-S and Selkies-test evidence: `tests/unit/test_selkies_adapter.py` and `tests/linux/test_selkies_live.py` pass; `pytest-089f8a` |
| SOW.30 | met | Milestone 4; `docker-fb7a9d`; `pytest-089f8a` |
| SOW.31 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |
| SOW.32 | deferred to post-release (owner directive Revision 3, section E) | `docs/known-limitations.md` section "Post-Release Deferrals" |

## 8. CI after the report commit

To be read after this report is pushed. The report commit changes only `docs/release-candidate-report.md`; the archive hashes in section 4 are unaffected.

## 9. Unverified items

- The three unfinished CI jobs in section 3.
- The `tt-x11` legs of `QAC-2.1000001`, `QAC-2.1000005` and `QAC-2.1000006` (section 5).
- Task 3's two disclosed MEDIUM documentation-accuracy findings, which the owner has not reviewed.

## 10. What still blocks publishing

1. A completed CI read showing every job `success` on the release head.
2. The owner pre-checks in `docs/releasing.md`.

No tag, upload, GitHub release or `release.yml` trigger was performed by any task. Only the owner publishes.
