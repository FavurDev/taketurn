# MCP Python SDK Version Pin

- Package Name: mcp
- Pinned Version: 2.2.0
- Version Specification: exact (not a range, per M2 DoD and ADR-006)
- Major Line: v2.x (CONFIRMED)
- Verified Import: True
- Runtime Version: 2.2.0
- Pinned In: pyproject.toml [tool.poetry.group.dev.dependencies]
- Locked In: poetry.lock
- Recorded Date: 2026-09-18
- Consuming Tasks: Task 9 (docs/discovery/mcp-2026-07-28.md), Task 6 (fixture server), Task 7 (revision-guard)

This pin satisfies ADR-006 and SOW-ADR-003 latest-only requirement. Verified via Poetry environment inspection.

- Runtime Version Note (blueprint Edge Case 2): mcp.__version__ is absent on the v2.x line
  (top-level __init__.py exposes no __version__ attribute); runtime version 2.2.0 sourced
  from installed dist metadata (importlib.metadata / pip show mcp). Lock file is authoritative.

- Recommit Note: re-committed on top of sibling Task 1 scaffold to restore HEAD commit check (TEST-ENV-5); pin content unchanged.