# P1 Project Setup — Sprint 1

Version: 1.0.0 | Date: 2026-10-03 | Status: Verified

## Prerequisites

1. Python 3.13 or later installed.
2. Poetry 1.8 or later installed.
3. Git working tree on branch main.

## Setup Steps

1. Install dependencies with `poetry install`.
2. Install pre-commit hooks with `pre-commit install`.
3. Confirm `.gitignore` contains `.favur/` entry (line 5).
4. Confirm `.pre-commit-config.yaml` has `exclude: ^\.favur/` and pinned `rev: v0.6.9`.

## Build Configuration

- Build system: `poetry-core>=1.0.0`.
- Requires Python: `>=3.13`; Ruff target `py313`, line-length 100.
- Dependencies: `loguru>=0.7,<0.8`, `mcp==2.2.0` exact; optional `ttic` extras `websockets>=13.0,<14.0`, `jsonschema>=4.23,<5.0`.
- Pytest: `--strict-markers` with markers `linux`, `gui`, `windows`, `d3d`, `contract`.

## Verification Results

1. `python --version` — exit 0.
2. `poetry check` — exit 0.
3. `.gitignore` `.favur/` entry present — confirmed.
4. Pre-commit exclude plus pinned ruff rev — confirmed.
5. `pytest --collect-only -q` smoke check — exit 0.

## Rollback

1. Remove `docs/platform/p1-setup.md` if superseded.
2. Revert any `pyproject.toml` changes via `git checkout -- pyproject.toml`.
3. Reinstall with `poetry install` to restore prior environment.
