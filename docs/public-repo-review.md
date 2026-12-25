# Public Repository Review (Phase 9 Sprint 3 — D8)

This review summarizes the findings from D8 scans **(b)** (tracked working tree at `HEAD`, 19,848 files) and **(c)** (full git history, 11,234 blobs) for public-repository readiness.

**Status**: Advisory review only. **No recommendations in this document have been applied** — no files have been moved, edited, or removed, and git history has not been rewritten.

**Secret Triage Summary**:
- **Scan (a) (1.0.0 wheel + sdist, 211 files: 106 wheel + 105 sdist)**: 0 real secrets, 0 unallowlisted hits; 109 verified false positives (105 PEP 427 wheel `RECORD` SHA-256 base64url digests and 4 regex/string escape literals in `selkies_wayland.py`), all allowlisted by exact SHA-256 fingerprint in `demos/2048game/taketurn-demo/harness/d8_allowlist.json`.
- **Scan (b) (tracked `HEAD`, 19,848 files)**: 0 real secrets, 0 unallowlisted hits; 690 verified false-positive findings across 451 distinct fingerprints (604 `privacy_abs_path`, 57 `privacy_host_user`, 19 `auth_header`, 10 `ttic_token`), all individually inspected and allowlisted by exact SHA-256 fingerprint.
- **Scan (c) (full git history, 11,234 blobs)**: 0 real secrets, 0 unallowlisted hits; 1,765 verified false-positive findings across 620 distinct fingerprints (1,465 `privacy_abs_path`, 108 `privacy_host_user`, 110 `auth_header`, 82 `ttic_token`), all individually inspected and allowlisted by exact SHA-256 fingerprint.
- **Findings listed for the owner (real secrets / personal data)**: **none** (0).
- **History commit and path coverage**: Every history finding carries both its commit SHA and repo-relative path (**1,765 / 1,765** findings in retained `demos/2048game/taketurn-demo/tmp/d8_scan_c.json`).

---

## Group 1: Internal-Record Files

Phase-gate records, sprint evidence logs, discovery transcripts, probe reports, and internal design/baseline artifacts committed during development. None contain real secrets, but several are internal process records rather than public library documentation.

| File | Recommendation | One-Line Reason |
|---|---|---|
| `docs/baseline-profile.md` | **move** | Internal development host baseline profile containing local Windows executable paths; relocate to an internal archive or strip host paths if kept. |
| `docs/discovery/phase-2-sprint-1-clean-venv-transcript.md` | **remove** | Internal Phase 2 sprint discovery transcript mentioning the build-host `Administrator` account; not needed in a public release repo. |
| `docs/discovery/windows-platform.md` | **move** | Internal Windows platform discovery notes referencing the `Administrator` account; move to internal engineering docs or sanitize before public release. |
| `docs/phase-4-gate-record.md` | **remove** | Internal Phase 4 sprint gate sign-off record referencing the build-host `Administrator` account; superseded by release changelog and CI gates. |
| `reports/phase-4-sprint-3/phase-close.md` | **remove** | Internal Phase 4 Sprint 3 closeout report referencing the build-host `Administrator` account; internal process artifact not needed publicly. |
| `visual-proof/phase-5/contract-transcript.md` | **move** | Phase 5 contract verification transcript containing local `C:\Projects\...` paths and `Administrator`; move to release-verification artifacts or sanitize paths. |
| `probes/spikes/reports/mcp_provider_live_stdio.json` | **remove** | One-off Phase 4/5 spike report containing local `C:\...` executable paths; superseded by automated MCP contract tests. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-3-sprint-3/subsuite4_mcp_pytest.txt` | **remove** | Internal sprint pytest console capture containing local `C:\Projects\...` path; superseded by live CI runs. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-3-sprint-3/ttic-gui-runlog.json` | **remove** | Internal sprint GUI run log containing local `C:\...` path; internal verification artifact. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-4-sprint-2/` (console/package-listing/pytest `.txt` files) | **remove** | Internal Phase 4 Sprint 2 clip console logs and pytest captures containing local `C:\Projects\...` paths; superseded by the final clip catalogue. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-4-sprint-3/` (clip/pytest `.txt` files and `linux-x11-runs.md`) | **remove** | Internal Phase 4 Sprint 3 evidence logs containing local `C:\Projects\...` paths and `Administrator`; internal sprint verification records. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-5-linux/linux-route-record.json` | **remove** | Internal Phase 5 Linux container route record containing local Windows host path; internal verification artifact. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-5-sprint-1/secret-scan-report.json` | **remove** | Historical Phase 5 secret-scan JSON report listing local `C:\...` paths; superseded by D8 scan artifacts. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-5-sprint-2/` (`generated-shipped-junit.xml`, `regression-sources.json`, `subsuite6/*`) | **remove** | Internal Phase 5 Sprint 2 JUnit XML and subsuite6 reports containing local `C:\Projects\...` and `C:\Users\Administrator\...` paths. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-5-sprint-3/` (`clip08/*`, `clip09/transcript.txt`, `secret-scan-report.json`) | **remove** | Internal Phase 5 Sprint 3 clip transcripts and secret-scan report containing local `C:\Projects\...` paths. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-6-sprint-1/subsuite6/*` | **remove** | Internal Phase 6 Sprint 1 subsuite6 XML/JSON/Markdown reports containing local `C:\Projects\...` paths. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-6-sprint-2/pillow-webp-probe.json` | **remove** | Internal Phase 6 Pillow/WebP environment probe containing local `C:\...` interpreter paths. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-6-sprint-3/` (`clips-01-12-windows.json`, `subsuite9-windows.json`) | **remove** | Internal Phase 6 Sprint 3 Windows verification JSON logs containing local `C:\Projects\...` paths. |
| `demos/2048game/taketurn-demo/docs/evidence/phase-7-sprint-3/invariants.json` | **remove** | Internal Phase 7 Sprint 3 invariants verification JSON containing local host paths. |
| `demos/2048game/taketurn-demo/docs/img/clip02-windows-console.txt` | **remove** | Raw console capture alongside clip images containing local `C:\Projects\...` path. |
| `taketurn-design.md` | **move** | Internal architecture/design working document; move to `docs/` or an internal design archive if not intended as top-level public docs. |

---

## Group 2: User-Name and Absolute-Path-Leaking Files

Tracked source, demo-data, probe, and script files outside the sprint-evidence folders that contain host user names (`Administrator`) or absolute host paths (`C:\Projects\...`, `C:\Users\Administrator\...`, `/root/...`, `/home/...`).

| File | Recommendation | One-Line Reason |
|---|---|---|
| `demos/2048game/taketurn-demo/autoplayer/games/seed-3-expectimax-20261220T142155Z/game.json` | **move** | Committed demo game record containing absolute `C:\...` replay paths; sanitize to repo-relative paths or move out of tracked tree. |
| `demos/2048game/taketurn-demo/autoplayer/games/seed-3-expectimax-20261220T143049Z/game.json` | **move** | Committed demo game record containing absolute `C:\...` replay paths; sanitize to repo-relative paths or move out of tracked tree. |
| `demos/2048game/taketurn-demo/autoplayer/games/seed-3-expectimax-20261220T152523Z/game.json` | **move** | Committed demo game record containing absolute `C:\...` paths and `Administrator`; sanitize to repo-relative paths or move out of tracked tree. |
| `demos/2048game/taketurn-demo/autoplayer/games/seed-3-expectimax-20261220T152642Z/game.json` | **move** | Committed demo game record containing absolute `C:\...` paths and `Administrator`; sanitize to repo-relative paths or move out of tracked tree. |
| `demos/2048game/taketurn-demo/autoplayer/games/seed-3-expectimax-20261220T152740Z/game.json` | **move** | Committed demo game record containing absolute `C:\...` paths and `Administrator`; sanitize to repo-relative paths or move out of tracked tree. |
| `demos/2048game/taketurn-demo/autoplayer/results/2026-12-20-unseeded-pre-fix.json` | **remove** | Pre-fix benchmark snapshot containing 40 absolute `C:\...` paths; superseded by post-fix results. |
| `demos/2048game/taketurn-demo/autoplayer/results/2026-12-20.json` | **keep** | Committed benchmark summary referenced by demo docs; keep and normalize embedded `C:\...` paths to repo-relative in a future cleanup. |
| `probes/README.md` | **keep** | Documents Windows UIPI/elevation probe behavior using the generic Windows `Administrator` role name, not a personal username. |
| `probes/windows/elevated_target.py` | **keep** | Standalone Windows UIPI probe referencing the generic Windows `Administrator` elevation concept; safe for public repo. |
| `probes/windows/enumerate_windows.py` | **keep** | Standalone Windows enumeration probe referencing the generic Windows `Administrator` elevation concept; safe for public repo. |
| `probes/windows/focus_and_input.py` | **keep** | Standalone Windows input probe referencing the generic Windows `Administrator` elevation concept; safe for public repo. |
| `scripts/s2_x11_probe.py` | **remove** | Throwaway container-debugging helper referencing `/root/...` container Python path; not a product utility. |
| `tests/contract/test_no_taketurn_import.py` | **keep** | Headless unit test using a synthetic `/home/...` path string in a test fixture; no real host data. |
| `tests/contract/test_ttic_matrix_rust.py` | **keep** | Contract test referencing a Windows path pattern in a test helper; review and replace with `tmp_path` if hardcoded. |
| `tests/test_focus_and_input_probe.py` | **keep** | Unit test for `probes/windows/focus_and_input.py` asserting generic Windows `Administrator` elevation handling. |

---

## Scan (b) and Scan (c) Per-Rule Triage Record

Every finding in scans (b) and (c) was resolved to its exact matched text, grouped by `(rule_id, matched_text)` fingerprint group, and individually inspected. All 771 unique fingerprints across scans (a), (b), and (c) are verified false positives and are recorded in `demos/2048game/taketurn-demo/harness/d8_allowlist.json` with a specific one-line reason and zero wildcards or globs.

**Findings listed for the owner**: **none** (0 real secrets, 0 personal user names).
**History commit SHA and path coverage**: Every history finding carries both `commit` and `path` (**1,765 / 1,765** findings).

### Scan (b) — Tracked Tree at `HEAD` (19,848 files, 690 findings, 451 distinct fingerprints, 0 unallowlisted)

| `rule_id` | Findings | Distinct Fingerprints | Distinct Matched-Text Groups | False-Positive Reasons by Group |
|---|---|---|---|---|
| `auth_header` | 19 | 15 | 11 | English prose words (`credentials`: 6, `credential`: 2, `patterns`: 1, `authorization`: 1) matching header regex; synthetic bearer/API-key test fixtures (6); synthetic unsigned JWT test fixtures (2); Python f-string placeholder `{cred}` in scanner unit test (1). |
| `privacy_abs_path` | 604 | 409 | 300 | Build-host Windows paths in committed evidence/report/game records with generic `Administrator`/`Projects` paths and no personal username (363); Python format-string/regex escape literals such as `\n`/`\s` matching drive-letter backslash regex (205); placeholder path patterns documented in `docs/public-repo-review.md` (27); compressed binary image bytes in WebP media files (2); synthetic POSIX path fixtures in unit/contract tests (2); string/regex escape literals in `selkies_wayland.py` (2); POSIX path detector regex literal in `harness/release_scan.py` (1); container-internal `/root/` path in throwaway Linux probe script (1); Windows path pattern in contract test helper (1). |
| `privacy_host_user` | 57 | 17 | 1 | Generic built-in Windows `Administrator` account name (not a personal username): committed build-host evidence/doc/game records (32), documented in `docs/public-repo-review.md` (16), and Windows UIPI elevation probes/tests (9). |
| `ttic_token` | 10 | 10 | 9 | Poetry lockfile PyPy/manylinux wheel platform tag substrings (8); compressed binary pixel bytes in WebP replay file (1); synthetic JWT signature component in logging-seam redaction unit test (1). |

### Scan (c) — Full Git History (11,234 blobs, 1,765 findings, 620 distinct fingerprints, 0 unallowlisted)

| `rule_id` | Findings | Distinct Fingerprints | Distinct Matched-Text Groups | False-Positive Reasons by Group |
|---|---|---|---|---|
| `auth_header` | 110 | 22 | 18 | Synthetic bearer/API-key test fixture tokens in unit/integration tests (60); English prose words (`credentials`: 19, `credential`: 8, `patterns`: 7, `authorization`: 6) matching header regex; Python f-string placeholder `{cred}` in scanner unit test (5); synthetic unsigned JWT test fixture literals in redaction unit tests (4); regex pattern literal in historical spike scanner source (1). |
| `privacy_abs_path` | 1,465 | 565 | 440 | Python format-string/regex escape literals matching drive-letter backslash regex (869); build-host Windows paths in committed evidence/report/game records with generic `Administrator`/`Projects` paths and no personal username (422); compressed binary image bytes in PNG/WebP media files (128); placeholder path patterns documented in `docs/public-repo-review.md` (27); string/regex escape literals in `selkies_wayland.py` (8); synthetic POSIX path fixtures in unit/contract tests (6); container-internal `/root/` path in throwaway Linux probe script (2); Windows path pattern in contract test helper (2); POSIX path detector regex literal in `harness/release_scan.py` (1). |
| `privacy_host_user` | 108 | 20 | 1 | Generic built-in Windows `Administrator` account name (not a personal username): committed build-host evidence/doc/game records (48), Windows UIPI elevation probes/tests (44), and documented in `docs/public-repo-review.md` (16). |
| `ttic_token` | 82 | 13 | 12 | Poetry lockfile PyPy/manylinux wheel platform tag substrings (69); Markdown heading anchor slug in historical integration guide (4); Win32 API constant identifier `JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS` in historical spike source (4); synthetic scanner positive-control token constant in historical scanner source (3); synthetic JWT signature component in logging-seam redaction unit test (1); compressed binary pixel bytes in WebP replay file (1). |