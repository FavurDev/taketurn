# Phase 4 Findings Register — TakeTurn

- Phase: 4 (Architecture-Validation Spikes Keystone)
- Status: APPROVED / COMPLETE
- Verdict Count: 16
- Spike Summary: Spike A (2), Spike B (3), Spike C (5), Spike D (6)

## Findings Register

| finding_id | source_question_id | verdict | evidence_summary | contract_change | absorbing_phase | phase5_input |
| --- | --- | --- | --- | --- | --- | --- |
| F-A1 | A1-accelerated-capture | ENVIRONMENT_LIMITED | Direct3D surface capture unavailable under headless CI session (WinSta0 detached). Evidence: probes/spikes/reports/spike_a/report.md, probes/spikes/reports/spike_a/diagnostic.txt | no change required | none | false |
| F-A2 | A2-video-feasibility | ENVIRONMENT_LIMITED | Cadence measurement under headless WinSta0 unavailable; GDI ~19.61ms baseline stands. Evidence: probes/spikes/reports/spike_a/report.md, probes/spikes/reports/spike_a/diagnostic.txt | Phase 6 per-interaction video fallback must accommodate headless capture limitations | Phase 6 | false |
| F-B1 | B1-http | ENVIRONMENT_LIMITED | Outbound TTIC WebSocket loopback over plain HTTP verified environment limited on headless Windows host. Evidence: probes/spikes/reports/spike_b/B1-http_report.md, probes/spikes/reports/spike_b/B1-http_diagnostic.txt | TTIC loopback listener requires browser automation test harness in Phase 5 | Phase 5 | true |
| F-B2 | B2-https | ENVIRONMENT_LIMITED | Outbound TTIC WebSocket loopback over HTTPS with local cert verified environment limited on headless Windows host. Evidence: probes/spikes/reports/spike_b/B2-https_report.md, probes/spikes/reports/spike_b/B2-https_diagnostic.txt | Phase 5 fixture server must support TLS certificate trust provisioning | Phase 5 | true |
| F-B3 | B3-restrictive-csp | ENVIRONMENT_LIMITED | Outbound TTIC WebSocket under restrictive CSP verified environment limited on headless Windows host. Evidence: probes/spikes/reports/spike_b/B3-restrictive-csp_report.md, probes/spikes/reports/spike_b/B3-restrictive-csp_diagnostic.txt | Phase 5 browser fixtures must explicitly configure connect-src CSP directive | Phase 5 | true |
| F-C1 | C1-tool-discovery | BLOCKED | MCP tool discovery blocked by protocol revision mismatch: installed mcp 2.2.0 SDK ceiling is 2025-11-25 vs expected 2026-07-28 (provenance: representative_fixture). Evidence: probes/spikes/reports/spike_c/revision_mismatch.md, probes/spikes/reports/spike_c/revision_mismatch.json | Phase 5 must resolve SDK pin bump vs protocol-era negotiation | Phase 5 | true |
| F-C2 | C2-tool-call | BLOCKED | MCP tool call blocked by protocol revision mismatch (ceiling 2025-11-25 vs expected 2026-07-28; provenance: representative_fixture). Evidence: probes/spikes/reports/spike_c/revision_mismatch.md, probes/spikes/reports/spike_c/revision_mismatch.json | Phase 5 must resolve SDK pin bump vs protocol-era negotiation | Phase 5 | true |
| F-C3 | C3-resource-list | BLOCKED | MCP resource list blocked by protocol revision mismatch (ceiling 2025-11-25 vs expected 2026-07-28; provenance: representative_fixture). Evidence: probes/spikes/reports/spike_c/revision_mismatch.md, probes/spikes/reports/spike_c/revision_mismatch.json | Phase 5 must resolve SDK pin bump vs protocol-era negotiation | Phase 5 | true |
| F-C4 | C4-resource-read | BLOCKED | MCP resource read blocked by protocol revision mismatch (ceiling 2025-11-25 vs expected 2026-07-28; provenance: representative_fixture). Evidence: probes/spikes/reports/spike_c/revision_mismatch.md, probes/spikes/reports/spike_c/revision_mismatch.json | Phase 5 must resolve SDK pin bump vs protocol-era negotiation | Phase 5 | true |
| F-C5 | C5-unadvertised-capability | BLOCKED | MCP unadvertised capability check blocked by protocol revision mismatch (ceiling 2025-11-25 vs expected 2026-07-28; provenance: representative_fixture). Evidence: probes/spikes/reports/spike_c/revision_mismatch.md, probes/spikes/reports/spike_c/revision_mismatch.json | Phase 5 must resolve SDK pin bump vs protocol-era negotiation | Phase 5 | true |
| F-D1 | D1-target-key-isolation | CONFIRMED | Two sessions targeting distinct targets execute with interleaved intervals without mutual interference. Evidence: probes/spikes/reports/spike_d/report.md, probes/spikes/reports/spike_d/intervals.json | no change required | none | false |
| F-D2 | D2-surviving-session-operable | CONFIRMED | Surviving session remains fully operable following mid-run failure of concurrent session. Evidence: probes/spikes/reports/spike_d/report.md, probes/spikes/reports/spike_d/intervals.json | no change required | none | false |
| F-D3 | D3-held-input-empty-at-teardown | CONFIRMED | Held-input set of failed session verified empty (0) at teardown via CloseReport. Evidence: probes/spikes/reports/spike_d/report.md, probes/spikes/reports/spike_d/teardown.json | no change required | none | false |
| F-D4 | D4-ledger-empty-at-teardown | CONFIRMED | ResourceLedger of failed session verified empty (0) at teardown via CloseReport. Evidence: probes/spikes/reports/spike_d/report.md, probes/spikes/reports/spike_d/teardown.json | no change required | none | false |
| F-D5 | D5-target-process-liveness | CONFIRMED | Target process remains alive before and after session close; no termination path executed. Evidence: probes/spikes/reports/spike_d/report.md, probes/spikes/reports/spike_d/teardown.json | no change required | none | false |
| F-D6 | D6-fifo-queue-wait | CONFIRMED | Contention queue wait measured queue_wait_ms 0.1359996795654297 (~0.136-0.180ms) without imposing premature timeout bounds. Evidence: probes/spikes/reports/spike_d/report.md, probes/spikes/reports/spike_d/queue_wait.json | Phase 6 timeout_ms specification must account for FIFO queue wait duration | Phase 6 | false |

## Binding Phase 5 Input

The pinned mcp 2.2.0 SDK has a handshake ceiling of 2025-11-25, which cannot negotiate MCP protocol revision 2026-07-28. Phase 5 architect owns the decision between a pin bump (upgrading the SDK pin) vs implementing protocol-era negotiation. Spike B rerun instructions carried: execute spike_b_ttic_browser.py under an interactive session or automated headless browser fixture to rerun the TTIC browser loopback observations.

## Open Questions

- Q-SCOUT-2026-09-19-01: TTIC structuredContent optionality. Owner: Phase 5 architect. Empirical input: Spike B browser WebSocket connection observations. Status: UNSETTLED.
- Q-SCOUT-2026-09-20-02: timeout_ms excludes FIFO queue wait. Owner: Phase 6 architect. Empirical input: Spike D D6 contention measurement queue_wait_ms 0.1359996795654297 (~0.136-0.180ms) as first measurement. Status: UNSETTLED.

## Scout Items

1. Click coordinate-space gap -> Target Phase: Phase 6.
2. Observation refusal-without-artifact quarantine frames -> Target Phase: Phase 7.
3. Ambiguous-bind candidate lists behind opt-in -> Target Phase: Phase 7.

## Debt Allocation and Deferrals

Phase 4 debt allocation: ~11-14 hours out of 38 hours total (~29-37%), exceeding the >=20% floor. Deferral: src/taketurn/window/adapters/linux_x11.py (825 lines) modularity split deferred to Phase 10. Rationale: execution and testing requires a live Linux environment; honesty corrections already completed in Phase 4 Task 3 raising TT-090 off-Linux; split deferred per ADR-410.

### Phase 5 Sprint 1 Refreshed Spike C Findings (2026-07-28)
| F-C1-tool-discovery | C1-tool-discovery | BLOCKED | Does tool discovery normalize without error against real MCP server? Evidence: probes/spikes/reports/spike_c/revision_mismatch.md | Block all Phase 5 MCP operations when server protocol revision mismatches expected 2026-07-28 | Phase 5 | True |
| F-C2-tool-call | C2-tool-call | BLOCKED | Does tool call normalize without error against real MCP server? Evidence: probes/spikes/reports/spike_c/revision_mismatch.md | Block all Phase 5 MCP operations when server protocol revision mismatches expected 2026-07-28 | Phase 5 | True |
| F-C3-resource-list | C3-resource-list | BLOCKED | Does resource listing normalize without error against real MCP server? Evidence: probes/spikes/reports/spike_c/revision_mismatch.md | Block all Phase 5 MCP operations when server protocol revision mismatches expected 2026-07-28 | Phase 5 | True |
| F-C4-resource-read | C4-resource-read | BLOCKED | Does resource reading normalize without error against real MCP server? Evidence: probes/spikes/reports/spike_c/revision_mismatch.md | Block all Phase 5 MCP operations when server protocol revision mismatches expected 2026-07-28 | Phase 5 | True |
| F-C5-unadvertised-capability | C5-unadvertised-capability | BLOCKED | Does unadvertised capability probe produce explicit refusal rather than hang? Evidence: probes/spikes/reports/spike_c/revision_mismatch.md | Block all Phase 5 MCP operations when server protocol revision mismatches expected 2026-07-28 | Phase 5 | True |
## AC-4 Path-Scope Clarification (Phase 5 Sprint 1 Task 1, fix round 2)

Per the re-review MEDIUM ruling (registry://code-reviews/phase-5-sprint-1-task-1-rereview.md): the refreshed Spike C C1..C5 BLOCKED rows above are honest initialize-path ceiling evidence — the Spike C harness exercises the 2025-era initialize() handshake path, which the pinned mcp 2.2.0 SDK cannot cross to 2026-07-28. The ACCEPT_PIN verdict rests on the stateless (handshake-free) 2026-07-28 discover() path driven live by probes/mcp/sdk_gate.py, with negotiated_results for both modes and provenance live_sdk_client recorded in probes/spikes/reports/mcp_sdk_gate.json (verdict CONFIRMED / disposition ACCEPT_PIN). AC-4's "no BLOCKED" wording is therefore scoped to the live stateless ACCEPT_PIN path; the initialize-path BLOCKED rows stand as ceiling evidence, not as a gate failure. No code rework required.
