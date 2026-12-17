# Linux X11 (tt-x11) run record — Phase 4 Sprint 3 Task 8

- Date: 2026-12-17 (UTC)
- Host: Windows 11 build 22631, Administrator, pwsh; Poetry 2.1.2; project root `C:/Projects/taketurn`
- Recipe attempted: ADR-408 (`registry://docs/phase-4-architecture.md`) and `docs/discovery.md` §2 —
  the pinned `tt-x11` container (image `ghcr.io/linuxserver/baseimage-selkies:ubunturesolute`,
  digest `sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814`), `DISPLAY=:1`,
  Xvfb 1280x1024, openbox, storage `/config/.taketurn`.
- Outcome: **tt-x11 was NOT available on this host. No Linux run was executed.** Every script and
  every POSIX guide command below is recorded as **unverified** with the quoted failure. No Windows
  run and no headless double is substituted for any Linux result (SOW:P4.7 rule).
- Intended path: `demos/2048game/taketurn-demo/docs/evidence/phase-4-sprint-3/linux-x11-runs.md`.
  The evidence-packaging step only permits writes under `reports/`, so this file lives at
  `reports/phase-4-sprint-3/linux-x11-runs.md`; the reviewer may relocate it.

## 1. Environment probe (exact commands and errors)

| # | Command (as executed) | Exit | Quoted output |
| --- | --- | --- | --- |
| P1 | `docker ps -a` | 1 | `failed to connect to the docker API at npipe:////./pipe/docker_engine; check if the path is correct and if the daemon is running: open //./pipe/docker_engine: The system cannot find the file specified.` (process `docker-267875`) |
| P2 | `wsl --list --verbose` | 0 | `* Ubuntu … Stopped 2` and `docker-desktop … Stopped 2` (UTF-16 output; process `wsl-b33242`) |
| P3 | `docker images` | 1 | same error as P1: `failed to connect to the docker API at npipe:////./pipe/docker_engine; … The system cannot find the file specified.` (process `docker-9821e6`) — the pinned tt-x11 image cannot be listed or started |
| P4 | `where docker` | 0 | no output (the CLI resolves only through the Favur profile, not from a Docker Desktop install) |
| P5 | `where "Docker Desktop.exe"` | 0 | no output — no Docker Desktop binary is installed on this host |
| P6 | launch `C:/Program Files/Docker/Docker/Docker Desktop.exe` | not executed | validator: `The executable … looks like a file path but does not exist on disk.` |

Conclusion: the Docker CLI shim is present, but no Docker engine is running and no Docker Desktop
installation exists to start one; the `docker-desktop` WSL distro is stopped and has no engine
behind it. The pinned tt-x11 image therefore cannot be pulled, listed or run. This is an
environment limitation, not a TakeTurn or harness defect, so no findings.md entry is raised.

## 2. Clip-01 smoke (first step of the recipe)

Not executed. The smoke requires a running `tt-x11` container; the probe in §1 shows none can be
started. Quoted failure: `docker ps -a` → exit 1, `failed to connect to the docker API at
npipe:////./pipe/docker_engine; … The system cannot find the file specified.`

## 3. The eight script commands under X11 — all unverified

Each command below is the documented form (`docs/integration-guide.md`, with `--platform linux`
per the task recipe), to be run from `demos/2048game/taketurn-demo` inside tt-x11. None was run.
For each, the quoted failure is the environment failure from §1 (no engine: `docker ps -a` exit 1,
`failed to connect to the docker API at npipe:////./pipe/docker_engine; check if the path is
correct and if the daemon is running: open //./pipe/docker_engine: The system cannot find the file
specified.`). No exit code, RunLines or package listing exists for any of them.

| Clip | Command (not executed) | Exit code | RunLines | Package listing | Status |
| --- | --- | --- | --- | --- | --- |
| 01 | `poetry run python -m scripts.clip_01_blackbox --platform linux` | — | — | — | unverified (tt-x11 unavailable) |
| 02 | `poetry run python -m scripts.clip_02_ttic_setup --platform linux` | — | — | — | unverified (tt-x11 unavailable) |
| 03 | `poetry run python -m scripts.clip_03_mcp_setup --platform linux` | — | — | — | unverified (tt-x11 unavailable) |
| 04 | `poetry run python -m scripts.clip_04_achievement --platform linux` | — | — | — | unverified (tt-x11 unavailable) |
| 05 | `poetry run python -m scripts.clip_05_twist --platform linux` | — | — | — | unverified (tt-x11 unavailable) |
| 06 | `poetry run python -m scripts.clip_06_undo_gameover --platform linux` | — | — | — | unverified (tt-x11 unavailable) |
| 07 | `poetry run python -m scripts.clip_07_package_tour --platform linux` | — | — | — | unverified (tt-x11 unavailable) |
| 10 | `poetry run python -m scripts.clip_10_concurrency --platform linux` | — | — | — | unverified (tt-x11 unavailable) |

Clip-02 Linux still (`docs/img/clip02-linux.png`, the VVG second capture): **not captured** — no
X11 display was available. No substitute image is provided.

## 4. POSIX guide commands — unverified

The guide's POSIX blocks (`docs/integration-guide.md`) were not executed inside tt-x11, for the
same reason. Quoted failure for each: `docker ps -a` → exit 1, `failed to connect to the docker API
at npipe:////./pipe/docker_engine; … The system cannot find the file specified.`

| Guide block | Command (not executed) | Exit code | Status |
| --- | --- | --- | --- |
| Installing adapter dependencies | `cd demos/2048game` + `pip install -r requirements-instrumentation.txt` | — | unverified |
| MCP Adapter enable | `cd demos/2048game` + `FAVUR2048_MCP=1 python -m src.game.main` | — | unverified |
| MCP Adapter disable | `cd demos/2048game` + `unset FAVUR2048_MCP` + `python -m src.game.main` | — | unverified |
| TTIC Adapter enable | `cd demos/2048game` + `TAKETURN_ENABLED=1 TAKETURN_TTIC_URL='ws://127.0.0.1:8765/ttic' TAKETURN_TTIC_TOKEN='dev-token' TAKETURN_TTIC_SESSION='sess-guide' python -m src.game.main` | — | unverified |
| TTIC Adapter disable | `cd demos/2048game` + `unset TAKETURN_ENABLED` + `python -m src.game.main` | — | unverified |
| Sub-suite 2 | `cd demos/2048game` + `python -m pytest tests/instrumentation/test_adapter_parity.py -q` | — | unverified |
| Sub-suite 3 | `cd demos/2048game` + `python -m pytest tests/instrumentation/test_enablement_config.py tests/instrumentation/test_enablement_default.py -q` | — | unverified |
| Sub-suite 4 | `cd demos/2048game/taketurn-demo` + `poetry run pytest tests/conformance/test_subsuite4_mcp.py tests/conformance/test_subsuite4_ttic.py -m contract_live -v` | — | unverified |
| Sub-suite 5 | `cd demos/2048game/taketurn-demo` + `poetry run pytest tests/harness` | — | unverified |
| Sub-suite 5 live (`-m gui`) | `cd demos/2048game/taketurn-demo` + `poetry run pytest tests/harness -m gui` | — | unverified |
| Clip 01 POSIX | `cd demos/2048game/taketurn-demo` + `poetry run python -m scripts.clip_01_blackbox --platform windows` | — | unverified |
| Clip 02 POSIX | `cd demos/2048game/taketurn-demo` + `poetry run python -m scripts.clip_02_ttic_setup --platform windows` | — | unverified |
| Clip 03 POSIX | `cd demos/2048game/taketurn-demo` + `poetry run python -m scripts.clip_03_mcp_setup --platform windows` | — | unverified |
| Clip 07 POSIX | `cd demos/2048game/taketurn-demo` + `poetry run python -m scripts.clip_07_package_tour --platform windows` | — | unverified |
| Clip 04 POSIX | `cd demos/2048game/taketurn-demo` + `poetry run python -m scripts.clip_04_achievement --platform windows` | — | unverified |
| Clip 05 POSIX | `cd demos/2048game/taketurn-demo` + `poetry run python -m scripts.clip_05_twist --platform windows` | — | unverified |
| Clip 06 POSIX | `cd demos/2048game/taketurn-demo` + `poetry run python -m scripts.clip_06_undo_gameover --platform windows` | — | unverified |
| Clip 10 POSIX | `cd demos/2048game/taketurn-demo` + `poetry run python -m scripts.clip_10_concurrency --platform windows` | — | unverified |

Note: the guide's clip blocks carry `--platform windows` verbatim; the task recipe's Linux form is
`--platform linux` (§3). Both forms are listed so the record is complete; neither was run under X11.

## 5. Windows doc-command re-run (T7 follow-up; not a Linux substitute)

The clip 05 and clip 06 verbatim PowerShell doc-command blocks that failed inside sibling scripts
before commit (T7, `pytest-af0454`) were re-run against the committed scripts
(`clip_05_twist.py` @ b638002, `clip_06_undo_gameover.py` @ d958003 with the `windows_input.py`
scancode fix) through the existing suite:

- Command: `poetry run pytest tests/docs/test_integration_guide_commands.py -q --tb=short` from
  `demos/2048game/taketurn-demo` (normalised to `pytest tests/docs/test_integration_guide_commands.py --tb short -q`)
- Result: `pytest-f00157` — **11 passed, 14 deselected in 14.92s, exit 0**.
- Transcript: `reports/phase-4-sprint-3/task8-doc-commands-windows.txt`.
- This is a Windows verification of the guide's PowerShell blocks only. It is recorded as supporting
  evidence for SOW:P4.9 on Windows and is **not** presented as any Linux result.

## 6. Package copy-out

Nothing to copy: no `/config/.taketurn` packages or transcripts were produced because no container
run occurred.

## 7. Findings

No TakeTurn defect was met (no Linux run happened), so `docs/findings.md` gains no entry from this
task. The unavailability is an environment limitation recorded here and carried to review as
AC-7 / P4.7 and the POSIX remainder of P4.9 being unverified.
