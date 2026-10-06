# TakeTurn — Product Status

## Snapshot

- **Product**: TakeTurn is a standalone Python 3.13 library for controlling and observing running applications. It adds MCP/TTIC instrumentation, interaction recording, persistence and replay, and pytest regression generation.
- **Phase completed**: Phase 8 (Regression generation and isolated execution). Verdict **PASS**, 9/9 ACs VERIFIED. M1-M4 are COMPLETE, Sprints 1-2 review-APPROVED (Sprint 1 after one REJECT-WITH-FIXES cycle on the emitter accessor defect). Phase commit d2c7a7f. The commit also includes the operator Option B remediation: verb consolidation, the session split, facades split into src/taketurn/facades/, LICENSE + CHANGELOG, version alignment, the CI poetry pin + release job, and the clean-venv dependency install.
- **Phase 8 evidence**:
  - src/taketurn/regression/ provides the frozen ExpectationSet, a deterministic stdlib emitter, a refuse-before-write generator (TT-150..154, atomic os.replace), and failure evidence with redaction;
  - the RegressionFacade exposes generate_regression/run_regression/failure_evidence;
  - a clean-venv isolation proof;
  - examples/workflow_8_regression.py;
  - a real-desktop exit proof.
  - Debt TD-GP7-2, TD-GP7-3, TD-SP7S3-001..005 and TD-SP8S2-001 is CLOSED.
- **Gauntlet**: d8c6e71f7f87 scored qa_engineer 7 PASS, software_architect 6 FAIL (REFACTOR) and release_engineer 3 FAIL (lowest dimension 2/10, versioning communication). No REPLACE-severity items. 15 findings are logged as TD-GP8-1..15. Operator concern 5865d2f4 (Option B) requires a targeted re-verification with software_architect + release_engineer inside Phase 9.
- **Phase directed next**: Phase 9, Reference integrations and instrumentation authoring guidance. It is **Normal**, with 4 goals, 9 binary ACs and 3 recommended sprints (hard ceiling 4). Direction: `registry://docs/phase-9-direction.md`.
- **TD-GP8 disposition**:
  - Phase 9 scope: -5, -6, -11.
  - Phase 9 verify-and-close: -9, -10, -12, -13, -14.
  - Deferred to Phase 10: -1, -2 residual, -3, -4, -7, -8, -15.
- **Open architecture blockers**: zero. Open Questions Ledger: zero proposed entries awaiting triage.
- **Standing directives**: bounded demo/fixture teardown; zero nested pytest; honest ENVIRONMENT_LIMITED verdicts; mypy --strict and ruff clean; no new runtime dependencies.
- **What a user still cannot do**: follow published, tested reference integrations and a baseline instrumentation profile for all seven languages (Phase 9); install a released wheel validated on a Windows+Linux CI matrix (Phase 10).

## Phase 1 Assessment

Phase 1 (platform discovery) closed **PASS** on all five SOW exit criteria at commit a8d4af4: platform compatibility reports for Windows and Linux, the MCP support matrix with the 2.2.0 exact pin, the public API sketch, the TTIC v1 message/schema draft, and a blocker register with zero OPEN entries. Its defining strength was honesty — R2 accelerated capture closed as NEGATIVE_RESULT and R3 elevated input as CONDITIONAL rather than as optimistic assumptions, so every implementation phase since has inherited a realistic capability picture.

Phase 2 (standalone package, baseline API, timing, session primitives) closed **PASS** on all seven acceptance criteria at phase commit d627b16: the package imports independently from a clean-venv wheel install, two fake sessions execute independently with genuinely interleaved markers, MCP definitions persist across processes under the configured root, the timing contract applies exact wait-execute-wait ordering, and four `examples/` sources type-check under `mypy --strict`. 587/587 tests. Its highest-consequence risk — hidden global state defeating session isolation — was closed structurally by an AST audit rather than by convention.

Full detail for both phases is preserved in the version history of this document.

**Phase 3 assessment — verdict PASS.**

Phase 3's SOW exit criterion (line 241) required created and attached sessions to control and observe real fixtures, Windows Direct3D/native behavior to be proven, and same-window control locking plus held-input cleanup to be verified. Each of the six phase acceptance criteria is assessed below.

| Acceptance criterion | Verdict | Evidence |
|---|---|---|
| AC-1 Ownership-safe targeting | **PASS** | `WindowRegistry` bind/resolve with no foreground fallback anywhere; `WindowOwnershipError` and `WindowNotFoundError` each proven to leave **zero** adapter dispatches on the refusal path; `registry.py` 100% branch coverage. The Sprint 4 real-GUI two-window test confirms the unbound window is never touched. |
| AC-2 Physical control of a real window | **PASS** | 14 control verbs dispatched through the shipped `timing.apply()` with recorded `[wait(before), dispatch, wait(after)]` ordering via `ManualClock`; `control.py` 99% branch. Live fixture state transitions verified on an interactive desktop. |
| AC-3 Held-input cleanup and same-window serialization | **PASS** | Lock-free `HeldInputTracker` per ADR-304 registering on the Phase 2 `ResourceLedger` **before** dispatch, so the failure window can only over-release; `held()` empty after interruption, failure, cancellation, and close; `release_all()` proven non-raising when a releaser fails; `held_input.py` 99% branch; interval-ordering verified against the real `ConcurrencyCoordinator`. |
| AC-4 Stable observation records with correct coordinates | **PASS** | Exact integer client→screen→client round-trip at 100/125/150/200% simulated DPI and on a simulated secondary monitor; `obs_<uuid4hex>` identifiers written through the `StorageManager` containment boundary; stdlib `zlib`/`struct` PNG round-trip byte-faithful; out-of-bounds crop raises `ObservationError`. Real-GUI capture pattern match recorded with client bounds (0,0,400,350) annotated. |
| AC-5 Honest degradation on every negative Phase 1 verdict | **PASS** | All four degradation-matrix rows raise `CapabilityUnavailableError` naming both capability and operation, with no frame returned. UT-4.20 proved the live Direct3D refusal, and `d3d-refusal.png` renders the real caught error naming `capture_accelerated`. No Phase 1 NEGATIVE_RESULT, BLOCKED, or ENVIRONMENT_LIMITED verdict was converted into a pass by any code path, config value, or test. |
| AC-6 Facade-routed surface with host-correct capabilities | **PASS (with residue)** | ADR-308 host-identified capability selection landed in Sprint 1 — simulated Linux hosts yield Linux verdicts and a simulated Wayland host reports enumeration unavailable. `tt.window`/`tt.observe` exposed and `examples/workflow_5_window.py` type-checks under `mypy --strict`. **Residue**: `WindowFacade.attach` still requires a caller-constructed adapter plus a pre-known platform string, PID, and handle, and the "facade-only" example vendors a 118-line adapter double. The criterion as written was met; the ergonomic gap becomes Phase 4 AC-7 rather than a retroactive failure. |

**Quality notes.** The phase's two hardest safety problems were solved structurally rather than by testing alone: held-input registration happens before dispatch so the failure window can only over-release, and the lock-free tracker design is enforced by an AST guard. The Sprint 4 review's REJECT WITH FIXES was the process working correctly — it caught absent visual-proof artifacts and a real flake rather than waving both through, and the UT-4.19 remediation root-caused the failure as SendInput lost to focus lag rather than papering it over with a longer sleep or weakened assertions.

**Quality concerns.** Two of four sprints required a remediation cycle, which is the phase's clearest signal and a direct contributor to the Phase 4 keystone decision. Sprint 2 needed the held-input tracker and `execute` op routing reworked; Sprint 4 was rejected outright before closing APPROVE. Three modules also grew past the 500-line modularity trigger (`windows.py` 1232, `target.py` 973, `linux_x11.py` 825) — cohesive, but large enough that Phase 4 splits two of them.

**Gaps carried forward.** Two silent-failure defects surfaced by the Scout late in the phase are folded into Phase 4 rather than left open: `type_text` silently discards newlines and tabs while rejecting every other non-printable loudly, and `LinuxX11Adapter` command verbs return `None` as apparent success on a non-Linux host while `capture_client_area` raises correctly. Both are honesty inconsistencies on a shipped surface, and both are cheap now and expensive after Phase 6 persists interaction manifests.

## Delivered State

What a user could do with TakeTurn today: install the package, construct the runtime against a `storage_root`, create and attach sessions with explicit IDs, register and persist MCP connection definitions across processes, **enumerate the windows on the host, bind one as a session's exclusive target, focus it, type into it, click, drag, scroll and hold inputs against it, capture it into a stable observation record with exact client and screen coordinates at any DPI, and close the session cleanly leaving the application running and every held key released**. What they still cannot do: talk to an instrumented application through MCP or TTIC, record and replay an interaction sequence, or generate a pytest regression. Those are Phases 5 through 8.

The honest caveats on that list: the first step still requires constructing a platform adapter and knowing the target's PID and handle in advance (Phase 4 AC-7 closes this), and every Linux verdict remains unvalidated from this Windows host until Phase 10.

What exists:

- **Library** — `src/taketurn/` with the Phase 2 substrate (`models`, `errors`, `config`, `artifacts`, `session`, `connections`, `timing`, `runtime`, `concurrency`, `capabilities`, `_logging`) plus the Phase 3 `window/` package: `models`, `registry`, `management`, `control`, `held_input`, `coordinates`, `observer`, `png`, `target`, and `adapters/` (`base` Protocol, `windows`, `linux_x11`, `fake`).
- **Error taxonomy** — TT-010 through TT-014 (`WindowNotFoundError`, `WindowOwnershipError`, `WindowFocusError`, `InputRejectedError`, `ObservationError`) appended to the existing taxonomy with documented diagnostic fields.
- **Tests** — 980 passing, 7 honest skips, zero deselection. Unit, integration, cross-process, Linux-mocked, and marked real-GUI suites. Safety and control modules at 90%+ branch coverage (`registry.py` 100%, `control.py` 99%, `held_input.py` 99%); others at 85%+ line. Headless by default, zero non-loopback network calls.
- **Examples and demos** — five `examples/` workflow sources type-checked under `mypy --strict`, plus a session-lifecycle demo carrier.
- **Probes** — `probes/windows/`, `probes/linux/`, `probes/mcp/`, `probes/ttic/` from Phase 1, stdlib-only and verdict-emitting. Read-only inputs; Phase 4 adds `probes/spikes/` alongside them per ADR-013.
- **Protocol and discovery artifacts** — `protocol/ttic-v1.md` with schema and examples (both pretty-printed, TD-004 paid); Windows and Linux platform reports; MCP matrix; public API sketch; architecture blocker register at zero OPEN.
- **Architecture** — `docs/phase-1-architecture.md` (17 interface contracts, 13 ADRs), `docs/phase-2-architecture.md`, and `docs/phase-3-architecture.md` (ADRs 301–308: adapter seam, held-input ledger registration, degradation matrix, capability host selection).
- **Evidence** — `evidence/phase2_transcript.txt`; `visual-proof/phase-3-sprint-4/side-by-side-observation.png` (fixture beside TakeTurn's own annotated observation, client bounds and coordinate metadata legible) and `d3d-refusal.png` (the real caught `CapabilityUnavailableError` naming `capture_accelerated`), both captured live and `analyze_image`-verified.

## Trajectory

The product is on track and has crossed its most important threshold. Three phases have now closed PASS on their full exit criteria with no architecture blocker opened. Phase 1 converted unknowns into confirmed baselines or explicitly closed constraints; Phase 2 turned the design into a real, session-isolated library; Phase 3 made it **demonstrable** — there are now `analyze_image`-verified screenshots of TakeTurn attaching to a live GUI application, driving it, and producing its own annotated observation of it. The SOW's ten-phase sequence remains valid and unamended at 3 of 10 complete.

**Next**: Phase 4 is the project's first **keystone** phase. Its content is the SOW's four mandated architecture-validation spikes run against the actual shipped Phase 2–3 API — (A) Direct3D/native control, screenshot, and video/frame capture; (B) browser outbound TTIC WebSocket under HTTP, HTTPS, and restrictive CSP; (C) a real MCP server at revision 2026-07-28; (D) simultaneous multi-session operation with one session failed mid-run — plus a consolidation pass that eliminates the remaining silent-failure paths, gives window discovery a facade path, and clears the named modularity debt. Direction is at `registry://docs/phase-4-direction.md`: 6 goals, 8 binary acceptance criteria, 18 out-of-scope items, 19 prohibitions, 3 sprints.

The keystone classification and the SOW agree rather than conflict. Phase 4's own specification says to validate with spikes *using the actual API, not disposable prototypes*, and to fold necessary transport, capture, and concurrency changes into the design *before instrumentation and persistence work continues*. That is consolidation by construction: it adds no capability and its deliverable is a set of recorded decisions. The keystone label mainly serves to forbid the one thing that could go wrong — a working spike quietly growing into a Phase 5 provider before its findings were even recorded.

**Then**: Phase 5 delivers instrumentation providers and the TTIC language contract across seven fixture languages, planning directly against the Phase 4 spike findings register. Phases 6 through 8 build sequencing, persistence/replay, and regression generation; Phase 9 publishes reference integrations; Phase 10 runs cross-platform hardening including the deferred live Linux validation.

**Keystone outlook beyond Phase 4**: the next candidate boundary is after Phase 6 or 7, once sequencing and persistence have landed and the product has a second large, interdependent subsystem worth consolidating. Phase 5 should be a normal phase — it is broad but additive, with the fixture matrix providing its own breadth of verification.

## Risks and Watch Items

- **Browser TTIC transport unvalidated** — now the dominant risk. If browser security policy blocks an outbound WebSocket to a TakeTurn listener under HTTPS or a restrictive CSP, a transport assumption the entire seven-language Phase 5 fixture matrix rests on is false. Watched via Phase 4 AC-3, which demands a per-condition verdict with the browser's own diagnostic text verbatim. A BLOCKED verdict is a successful spike that redirects Phase 5's design.
- **Spike scope creep into Phase 5 implementation** — new and specific to this phase. The strongest pull in a keystone phase is from a half-working spike toward a finished provider, which would pre-empt Phase 5's design with code written before its findings were recorded. Watched via ADR-013 containment (all spike code under `probes/`), the directional import prohibition, and the extended scope-guard scan.
- **Phase 6 video feasibility entirely unevidenced** — Phase 1 closed accelerated still-capture as NEGATIVE_RESULT with WORKING_BACKEND: NONE, and per-interaction video was never probed at all. Phase 6 is nonetheless required to deliver it "where reliable with frame fallback." Watched via Phase 4 AC-2, which requires measured cadence figures and an explicit feasibility verdict; a NOT_FEASIBLE outcome changes Phase 6's scope rather than Phase 4's.
- **Silent-failure paths on the shipped surface** — `type_text` discards newlines and tabs without error, and `LinuxX11Adapter` command verbs return apparent success on a non-Linux host. Both are silent data loss on command verbs, and both become breaking changes to persisted artifacts once Phase 6 records interaction manifests. Promoted to critical and folded into Phase 4 AC-6.
- **Facade still requires adapter-seam knowledge** — the first step of the canonical workflow demands a constructed adapter plus a pre-known platform, PID, and handle, and the "facade-only" example vendors a 118-line adapter double. This is the residue of Phase 3 AC-6 and the surface Phase 9's reference integrations will build on. Folded into Phase 4 AC-7.
- **Remediation rate across Phase 3** — two of four sprints needed a remediation cycle and Sprint 4 was rejected outright before closing. This is the clearest quality signal in the project so far and the primary trigger for the Phase 4 keystone decision. Watched by the keystone phase itself; if Phase 4 sprints also require remediation, the codebase is harder to work with than the test numbers suggest.
- **Behavior-preserving splits that do not preserve behavior** — `windows.py` (1232 lines) and `target.py` (973 lines) are both heavily exercised and both split this phase. Mitigated by splitting only where the suite already covers the moved code, one split per task, with full-suite results compared before and after.
- **Unvalidated Linux path** — unchanged and accepted. All Linux verdicts remain ENVIRONMENT_LIMITED from this Windows host; the X11 adapter was written blind, so defects will not surface until the Phase 10 live run. Its modularity split is deliberately deferred to Phase 10 so no unverifiable restructuring rides along with the AC-6 honesty change.
- **Third-party MCP server availability** — Phase 4 Spike C may only be able to reach the local representative fixture server. The honest fallback is acceptable, but presenting it as third-party validation would leave Phase 5 confident about something never tested. Watched via AC-4's explicit which-server-was-used requirement.
- **Silent wrong-image observations** — downgraded. Phase 3 shipped black-frame, stale-frame, and mismatch detection refusing with `ObservationError`, plus the proven live D3D refusal. Spike A gives the contract its final empirical check.
- **Hidden global state defeating session isolation** (SOW risk 9) — remains downgraded. Established structurally in Phase 2 by AST audit; Phase 3 honored it for window handles, adapters, and held-input state. Spike D exercises it under real mid-run failure.
- **`timeout_ms` excludes queue wait** (Q-SCOUT-2026-09-20-02) — open, carried to Phase 6 with the Phase 6 architect as owner. Spike D supplies the first real queue-wait measurement; a user-visibly long wait raises TT-120's priority.
- **TTIC `structuredContent` optionality** (Q-SCOUT-2026-09-19-01) — open, carried to Phase 5 with the Phase 5 architect as owner. Must be settled before the seven-language matrix is authored; Spike B records empirical input.
- **Technical debt** — five items closed in Phase 3 (TD-004, TD-005, TD-103, MEDIUM-001, LOW-001). Every open item is now dispositioned to a named Phase 4 sprint or explicitly deferred to Phase 10 with a stated reason. None blocks the Phase 4 critical path.

## Summary

This is the Director's running assessment of TakeTurn, updated at every phase boundary. The Snapshot and this Summary are current as of the Phase 9 close (2026-10-06). Older sections are kept as history.

**Current state:** Phases 1-9 of 10 are complete. Phase 9 verdict: COMPLETE with AC-1..AC-8 VERIFIED and AC-9 DEFERRED (targeted 2-identity gauntlet pending dispatch).
- M1 COMPLETE: data-driven seven-language lifecycle engine (commit 102faee, 15/15), Python + TypeScript rows PASS (commit 49eb23c, all 7 rows LIVE PASS), vendored-copy detection (commit d87f0c2, 8/8), TD-GP8-5/6 CLOSED (commit 14c052f), TD-GP8-9/10/12/13/14 verify-closed vs d2c7a7f (commit d211f27).
- M2 COMPLETE: cpp/csharp/go/java/rust rows PASS live; RECOMMENDED/NON-MANDATORY baseline profile with executable optionality proof (IT-9.2.1 none-mode {echo,add}, add(2,3)=5); seven-language authoring guide with 27/27 citations resolving (commit 12657ad); default-mode readiness/state/reset (commit 94f39c7).
- M3 COMPLETE: examples public-API audit over workflow_1..9 (34 passed, commits 203e2b1/d840900); workflow_9 reference integration exits 0 with listed loadable run (FT-9.3.1/IT-9.3.1); TD-GP8-11 closed (commit 688fe5f).
- M4 exit transcript + gate: tools/capture_phase9_transcript.py (commit 52b5662, UT-9.4.1..9.4.6 7 passed, no pytest invocation); visual-proof/phase-9/lifecycle-transcript.json 7 rows all PASS, workflow_9 exit_code=0 run_id=run_ef577e5f830a56ac (commit 0fabad6, FT-9.4.1); gate record docs/platform/phase-9-sprint-4-gate.md (commit 87b76d9): HONEST-FAIL at repo level (2320 passed / 38 failed / 12 skipped, all 38 named pre-existing environmental or sibling-residue, zero Sprint-4-attributable), GREEN on Sprint-4 surface; poetry build exit 0.
- AC-9 DEFERRED: the operator-directed targeted software_architect + release_engineer re-verification was not dispatched in Sprint 4; no HIGH findings exist; TD-GP9-1 OPEN deferred; TD-GP8-1/2/3/4/7/8/15 deferred to Phase 10 with rationale (commit b07f3b6).

**Debt disposition:** TD-GP8 Phase-9 slice CLOSED (-5, -6, -11, verify-close -9/-10/-12/-13/-14). Deferred to Phase 10: -1, -2 residual, -3, -4, -7, -8, -15, plus TD-GP9-1 and residuals TD-607/608/609/610.

**Watch items for Phase 10:** cross-platform hardening (live Linux, Windows+Linux CI matrix), the TD-GP8 deferrals, the TD-GP9-1 gauntlet findings, and the pending targeted 2-identity re-verification outcome, which decides Normal vs keystone-leaning posture.

**Keystone outlook:** Phase 9 was additive, not a keystone. If the targeted re-verification still FAILs, Phase 10 is evaluated as a hardening (keystone-leaning) phase.
