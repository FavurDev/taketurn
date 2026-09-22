# Spike B3 Restrictive CSP Report
Question: Can a real browser dial the loopback listener under a restrictive CSP?
Verdict: ENVIRONMENT_LIMITED
Diagnostic: Spike B3 Restrictive CSP Environment Diagnostic:
Interactive desktop present: True
Detected browser candidates:
  - chrome: NOT FOUND
  - msedge: NOT FOUND
  - firefox: NOT FOUND
  - brave: NOT FOUND
  - chromium: NOT FOUND
Listener bind: 127.0.0.1; CSP: default-src 'self'; connect-src 'none'; script-src 'unsafe-inline'
rerun instructions: To run with a live browser: log on to interactive Windows 11 console session with desktop browser installed and re-run python probes/spikes/spike_b3_runner.py
To run with a live browser, use an interactive console session.
Specific limitation / failure reason: No browser executable found on PATH
Contract change: Phase 5 fallback: local gateway or non-browser client when connect-src is blocked
