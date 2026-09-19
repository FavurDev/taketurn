# Architecture Blockers Register — Phase 1 Closeout

Phase: 1 | Sprint: 5 Task 5 | Date: 2026-09-19
Status: Active — Phase 1 exit record. No entry is OPEN.
Scope: Research/docs only per ADR-013. No code changes.

## 1. Blocker Register

| ID | Title | Status | Evidence | Mitigation / Owner |
|----|-------|--------|----------|--------------------|
| R1 | MCP revision guard not client-observable | MITIGATED | probes/mcp/probe_revision_guard.py verdict FEASIBLE_WITH_CAVEATS (Sprint 1); transport parity commit f48513e (Sprint 2) | Explicit latest-only configuration; caveat handled, no downgrade detection required |
| R2 | Windows accelerated capture availability | RESOLVED (NEGATIVE_RESULT) | docs/discovery/windows-platform.md; probes/windows/capture_accelerated.py | GDI client-area capture is the Phase 2 baseline; accelerated backends not assumed |
| R3 | Windows elevated-target (UIPI) input | RESOLVED (CONDITIONAL) | docs/discovery/windows-platform.md; probes/windows/elevated_target.py | Documented restriction; Phase 2 operates non-elevated |
| R4 | Linux display-server fragmentation (X11/Wayland/headless) | RESOLVED (CONDITIONAL) | docs/discovery/linux-platform.md | X11 primary; Wayland via portal; headless via Xvfb; ENVIRONMENT_LIMITED runs re-run on Linux |
| R5 | MCP SDK/spec drift | RESOLVED | docs/discovery/mcp-2026-07-28.md; MCP pin 2.2.0 | Exact pin 2.2.0 carries to Phase 2 |
| R6 | TTIC v1 contract stability | RESOLVED | protocol/ttic-v1.md incl. closed error-shape decision (-32001 session conflict, -32002 oversized) | Contract locked for Phase 2 implementation |
| R7 | Baseline instrumentation profile coverage | RESOLVED | docs/discovery/baseline-instrumentation-profile.md (Wave 1 T2, 24f434f) | Profile carries forward |
| R8 | Public API surface agreement | RESOLVED | docs/discovery/public-api-sketch.md (Wave 1 T1, 344620e) | Sketch is Phase 2 input |
| R9 | M2 VC3-6 reconciliation completeness | RESOLVED | Sprint 5 T3 reconciliation (3e74328) | Closed; no carry-over |

Zero entries carry status OPEN. Phase 1 exit criterion on blockers is met.

### R1 Closure Detail

- Verdict: FEASIBLE_WITH_CAVEATS from probes/mcp/probe_revision_guard.py (Sprint 1).
- Caveat: negotiated revision is not reliably client-observable; downgrade detection not dependable.
- Mitigation: explicit latest-only configuration (Workaround A) adopted as the project position.
- Confirmation: Sprint 2 transport parity f48513e confirmed the caveat is handled by the latest-only configuration.
- Status MITIGATED (not RESOLVED) because the underlying protocol limitation persists; the project position neutralizes it.

## 2. taketurn-design.md Reconciliation

Design doc version reconciled: taketurn-design.md v1.4 (2026-09-17).

| # | Phase 1 finding | Design assumption | Disposition |
|---|-----------------|-------------------|-------------|
| F1 | Windows accelerated backends NEGATIVE_RESULT | Design assumed hardware-accelerated capture might be baseline | CHANGED: GDI client-area capture is the baseline; accelerated paths are future options only |
| F2 | Windows GDI/DPI/bounds baselines verified | Design assumed stable identity + DPI handling feasible | CONFIRMED: assumptions hold; Phase 2 builds on them |
| F3 | Linux X11 primary, Wayland constrained, headless via Xvfb | Design assumed portable capture abstraction | CHANGED: PlatformAdapter must encode X11/Wayland/headless axes with ENVIRONMENT_LIMITED re-run rule |
| F4 | MCP SDK pinned to 2.2.0 | Design referenced current SDK generally | CONFIRMED + PINNED: 2.2.0 is the locked reference |
| F5 | TTIC v1 contract incl. closed error-shape (-32001, -32002, 1048576-byte limit) | Design left error shape open | CHANGED: error shape is now closed and locked |
| F6 | R1 revision guard FEASIBLE_WITH_CAVEATS + latest-only | Design assumed negotiable revisions | CHANGED: latest-only is the fixed position |
| F7 | M2 VC3-6 reconciled (3e74328); debt triaged (eb8e4d1, 303/303) | Design assumed open verification | CONFIRMED: verification closed, suite green |

## 3. Phase 2/3 Assumption-Change Record

Carry forward unchanged:

- GDI client-area capture baseline; DPI/bounds handling; non-elevated operation scope.
- Linux three-axis model (X11/Wayland/Xvfb) with documented constraints.
- MCP 2.2.0 pin; latest-only revision position; TTIC v1 contract with closed error shape.
- Public API sketch (344620e) and baseline instrumentation profile (24f434f) as Phase 2 inputs.
- ADR-013 research-only boundary ends at Phase 1; Phase 2 begins implementation.

Require adjustment in Phase 2/3:

- Phase 2 session/timing primitives must not depend on accelerated capture or cross-elevation input.
- PlatformAdapter design must branch on X11 vs Wayland vs headless explicitly.
- MCP integration must hard-code latest-only negotiation; no version-fallback logic.
- TTIC error producers must emit -32001/-32002 shapes exactly; consumers must parse them.
- Linux ENVIRONMENT_LIMITED findings must be re-run on a Linux host before being treated as verified baselines.

## 4. M4 Verification Case 5 Coverage

M4 verification case 5 requires the architecture-blocker register to exist with every entry carrying exactly one of resolved, mitigated, or deferred, and no entry remaining open. This document satisfies it: R1 is MITIGATED, R2–R9 are RESOLVED, zero entries are OPEN or deferred without an owner (no deferred entries exist).
