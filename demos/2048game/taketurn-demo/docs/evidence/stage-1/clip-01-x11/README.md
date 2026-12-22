# Stage 1 — clip 01 in tt-x11: NOT RUN (environment block)

Status: **not-met**. Clip 01 was not executed in tt-x11. No run package was produced and no stdout exists.

## What was attempted (2026-12-22)

All commands were issued from the Favur develop session on the Windows host. Each was refused by the command policy layer **before execution**, so no exit code from the clip exists.

| # | Command | Result |
| --- | --- | --- |
| 1 | `docker exec -u abc tt-x11 bash -lc 'cd /workspace/demos/2048game/taketurn-demo && poetry run python -m scripts.clip_01_blackbox --platform linux'` | Refused: `Docker project policy: Container 'tt-x11' is not owned by this Favur project.` |
| 2 | `docker ps -a` (tool injects `--filter label=dev.favur.project=<id>`) | Exit 0, empty listing: no project-owned containers |
| 3 | `docker ps -a --filter name=tt-x11` | Exit 0, header only: `tt-x11` not visible to this session |
| 4 | `docker compose ps -a` in `ci/selkies/dev` | Refused: `Docker project policy: Remove Compose security_opt; managed desktops use Docker's default security profile.` |

## Why no workaround was attempted

OWNER DIRECTIVE 2026-12-21 REVISION 2, section B: never remove, recreate, rename or replace tt-x11 or its volume, never start another Selkies container, and never change anything in WSL or on the host outside the repository. Starting a replacement container or editing `ci/selkies/dev/compose.yaml` to satisfy the policy would violate section B, so the task stops here.

## What is needed

The containers must be started so that this Favur project owns them (same compose file, launched through this project's managed Compose path with `security_opt` removed), or the session must be granted access to the existing `tt-x11` container. Then re-run command 1 and `docker cp` the run package and stdout into this directory.
