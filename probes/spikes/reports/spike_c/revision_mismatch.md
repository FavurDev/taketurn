# Spike C revision mismatch

expected_revision: 2026-07-28
observed_revision: 2025-11-25
provenance: representative_fixture
sdk_version: 2.2.0
sdk_handshake_versions: 2024-11-05, 2025-03-26, 2025-06-18, 2025-11-25
expected_in_sdk_handshake_list: False

## Provenance

Observed from the live initialize result via _extract_revision (protocol_version / protocolVersion attribute, then model_dump).

## Serialized initialize result

```json
{
  "capabilities": {
    "completions": null,
    "experimental": {},
    "extensions": null,
    "logging": null,
    "prompts": null,
    "resources": {
      "list_changed": false,
      "subscribe": false
    },
    "tasks": null,
    "tools": {
      "list_changed": false
    }
  },
  "instructions": null,
  "meta": null,
  "protocol_version": "2025-11-25",
  "server_info": {
    "description": null,
    "icons": null,
    "name": "taketurn-mcp-fixture-server",
    "title": null,
    "version": "",
    "website_url": null
  }
}
```

## Phase 5 finding

The fixture banner claims the requested revision, but the fixture_server revision_override_middleware only activates when the target revision is in the installed SDK's HANDSHAKE_PROTOCOL_VERSIONS. Installed mcp 2.2.0 negotiates up to 2025-11-25; 2026-07-28 is not in that list, so the server presents the SDK default revision and BLOCKED is the honest verdict — a genuine Phase 5 input (pin vs protocol-era skew), not a harness bug.

## Rerun

Run `python probes/spikes/spike_c_mcp.py` with the loopback fixture at --revision 2026-07-28 once the pinned SDK negotiates it.
