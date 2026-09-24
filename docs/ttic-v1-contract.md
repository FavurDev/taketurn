# TTIC v1 Contract — Phase 5 Sprint 3 Task 1

**Version**: 1.0
**Date**: 2026-09-24
**Status**: Active
**Source**: protocol/ttic-v1.md (authoritative wire text)

## Decisions

### Version identifier
**Value**: ttic/1.0
**Type**: string
**Usage**: TTIC version identifier carried as protocolVersion 1 on taketurn/register

### Supported versions
**Value**: [1]
**Type**: enum
**Usage**: Listener accepts major version 1; other majors get -32600 naming supported version 1 with data.supported 1

### Transport
**Value**: websocket JSON-RPC 2.0 text frames
**Type**: string
**Usage**: Loopback listener on 127.0.0.1, ephemeral free port, application-to-TakeTurn outbound

### Methods
**Value**: taketurn/register, tools/list, tools/call, resources/list, resources/read
**Type**: enum
**Usage**: Full TTIC frame set on the wire

### ADR-506 structuredContent ruling
**Value**: structuredContent optional, content required minimum 1 entry, text-only tools/call conformant
**Type**: string
**Usage**: tools/call result validation; text-only result without structuredContent is conformant

### Token semantics
**Value**: per-session opaque non-empty string minted by TakeTurn, required before capability access, invalid maps to -32000
**Type**: string
**Usage**: taketurn/register authentication gate

### Session semantics
**Value**: sessionId non-empty string bound at register; foreign credentials map to -32001 session conflict
**Type**: string
**Usage**: Connection-to-session binding and competing-instance check

### Synchronous semantics
**Value**: one correlated response per id, no notifications, unknown id maps to -32600, duplicate response maps to -32600
**Type**: string
**Usage**: Request/response correlation discipline

### Call timeout
**Value**: 5000
**Type**: number
**Usage**: Response-wait-only budget per ADR-509, excludes queue and transmit time

### Connect timeout
**Value**: 10000
**Type**: number
**Usage**: Wait budget for outbound application connection

### Max message bytes
**Value**: 1048576
**Type**: number
**Usage**: 1 MiB cap; larger messages rejected with -32002

### Max connections
**Value**: 4
**Type**: number
**Usage**: Connection limit per listener

### Error codes
**Value**: -32700, -32600, -32601, -32000, -32001, -32002
**Type**: enum
**Usage**: Closed wire error set with hybrid model (envelopes for protocol failures, isError result for tool failures)

### Wire shape
**Value**: MCP-shaped but NOT a conforming MCP server; unknown fields preserved
**Type**: string
**Usage**: Interop boundary and forward-compatibility rule
