# Troubleshooting

Common failures and recovery hints. Every `TT-nnn` code below is a real class
in `src/taketurn/errors.py`.

- Missing `mcp` extra (`TT-130`). Calling an MCP instrument without the extra
  installed raises `TT-130` (`InstrumentUnavailableError`). Install it with
  `pip install "taketurn[mcp]"` (or `pip install "taketurn[all]"`), then retry.
- Missing `ttic` extra (`TT-130`). Starting the TTIC loopback listener or
  client without `websockets`/`jsonschema` raises `TT-130`. Install it with
  `pip install "taketurn[ttic]"`, then retry.
- No display / no native adapter (`TT-090`). On a headless host without a
  native window adapter, session attach refuses with `TT-090`
  (`CapabilityUnavailableError`). Run with a scripted adapter (as in the
  [Quickstart](../README.md#quickstart)) or on a host with a display.
- UIPI elevation (`TT-013`). Input to an elevated (higher-integrity) window
  from a non-elevated controller is rejected by Windows UIPI and surfaces as
  `TT-013` (`InputRejectedError`). Re-run the controller at the same or higher
  integrity level as the target.
- TTIC token rejected (`TT-134`). A wrong registration token raises `TT-134`
  (`TticAuthRejectedError`, which never carries the token). Re-check the
  expected token and re-register.
- TTIC non-loopback endpoint (`TT-131`). Endpoints outside loopback are
  rejected before any socket opens with `TT-131` (`EndpointPolicyError`).
  Use a loopback address or pass the documented remote opt-in explicitly.
- Step or runtime budget exceeded (`TT-121`, `TT-123`). Too many operations
  raises `TT-121` (`StepLimitExceededError`); an elapsed deadline raises
  `TT-123` (`RuntimeLimitExceededError`). Raise `max_steps`/`max_runtime_ms`
  on `tt.interact()` or split the interaction.
- Invalid storage root (`TT-070`). An unusable `storage_root` raises `TT-070`
  (`StorageRootError`). Point `TakeTurn(storage_root=...)` at a writable
  directory.
