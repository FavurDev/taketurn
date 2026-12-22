# Selkies S0 Discovery — `tt-wayland` Container (Stage 1)

- **Task**: Phase 8 Sprint 1 Task 11 (`registry://sprints/phase-8-sprint-1.md`)
- **Date**: 2026-12-22
- **Target Container**: `tt-wayland` (`selkies-wayland`, `labwc`, Computer Use API on `127.0.0.1:5000` inside container)
- **Overall Status**: **BLOCKED / NOT PROBED** (pre-execution Favur Docker policy refusal)

## Binding Constraints

Per **OWNER DIRECTIVE 2026-12-21 REVISION 2**:

- **Section A (Honesty)**: Record only what really ran. A refused or unexecuted probe is recorded as `NOT PROBED`, never as a result.
- **Section B (Linux and Host Safety)**:
  - Run everything in `tt-wayland` ONLY as `docker exec -u abc tt-wayland bash -lc COMMAND` (login shell required).
  - Never remove, recreate, rename, or replace the containers or their volumes.
  - Never start another Selkies container.
  - Never change anything in WSL or on the Windows host outside the repository and its virtualenvs.
  - Never edit `ci/selkies/dev/compose.yaml` to bypass a policy refusal.

## Attempted Probe & Policy Refusal

### This Agent (Step 1)

- **Command**:
  ```
  execute_structured_command(
      executable="docker",
      options=[["-u", "abc"]],
      positional=["exec", "tt-wayland", "bash", "-lc", "echo PROBE_OK"],
      timeout=30,
  )
  ```
  (Equivalent CLI: `docker exec -u abc tt-wayland bash -lc "echo PROBE_OK"`)
- **Result**: Refused before execution (`success=false`, `exit_code=-1`, no process launched).
- **Exact Error Message**:
  ```
  Docker project policy: Container 'tt-wayland' is not owned by this Favur project.
  ```

### Parent Agent Observations (Coordinator Context)

- `docker exec -u abc tt-wayland bash -lc ...` -> refused before execution: `"Container 'tt-wayland' is not owned by this Favur project."`
- `docker compose ps` in `ci/selkies/dev` -> refused before execution: `"Remove Compose security_opt"` (and `ci/selkies/dev/compose.yaml` must not be edited per Section B).

## Probed Capabilities

| Capability | Planned Probe (`docker exec -u abc tt-wayland bash -lc ...`) | Status | Observed Result |
| --- | --- | --- | --- |
| Display (`DISPLAY` / `WAYLAND_DISPLAY`) | Inspect `DISPLAY`, `WAYLAND_DISPLAY`, and runtime sockets | **NOT PROBED** | Refused pre-execution by Favur Docker project policy (`Container 'tt-wayland' is not owned by this Favur project.`). |
| Compositor (`labwc`) | Inspect running `labwc` process and Wayland compositor state | **NOT PROBED** | Refused pre-execution by Favur Docker project policy (`Container 'tt-wayland' is not owned by this Favur project.`). |
| Computer Use API (`127.0.0.1:5000`) | `curl` against `http://127.0.0.1:5000` endpoints inside `tt-wayland` | **NOT PROBED** | Refused pre-execution by Favur Docker project policy (`Container 'tt-wayland' is not owned by this Favur project.`). |
| Window Enumeration | Enumerate active windows exposed by the `selkies-wayland` / `labwc` stack | **NOT PROBED** | Refused pre-execution by Favur Docker project policy (`Container 'tt-wayland' is not owned by this Favur project.`). |
| Screen / Window Capture | Capture a frame via the exposed `selkies-wayland` capture mechanism | **NOT PROBED** | Refused pre-execution by Favur Docker project policy (`Container 'tt-wayland' is not owned by this Favur project.`). |
| Input Injection | Enumerate / test keyboard and pointer input mechanisms exposed by the stack | **NOT PROBED** | Refused pre-execution by Favur Docker project policy (`Container 'tt-wayland' is not owned by this Favur project.`). |

## Remediation Needed to Unblock

`tt-wayland` is an externally started container (`ci/selkies/dev/compose.yaml`) that Favur's Docker project policy does not recognize as owned by this Favur project. Because Section B prohibits recreating the container or editing `ci/selkies/dev/compose.yaml`, unblocking live S0 discovery requires either:

1. Permitting `docker exec` against the existing `tt-wayland` container in Favur's Docker project policy, or
2. Running the S0 discovery probes directly from a host session with Docker access to `tt-wayland` and updating this file with the real outputs.
