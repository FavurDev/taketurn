# Contributing to TakeTurn

Thank you for your interest in contributing to TakeTurn.

## Development Setup

TakeTurn targets **Python >=3.13** and uses **Poetry** for dependency management.

```bash
git clone https://github.com/FavurDev/taketurn.git
cd taketurn
poetry install
```

To install optional extras locally:

```bash
poetry install --extras "mcp ttic media"
```

## Running Tests

Run the default headless test suite:

```bash
poetry run pytest
```

The default pytest configuration skips tests marked `gui`, `linux`, `interactive`, `contract_live`, and `selkies`.

## Code Quality Checks

Before opening a pull request, run the configured linter, formatter, and type checker:

```bash
poetry run ruff check .
poetry run ruff format --check .
poetry run mypy --strict src
```

## Pull Request Guidelines

- Keep changes focused and scoped to a single issue or feature.
- Add or update tests for any behavioral change. Do not delete or weaken existing tests without documenting why.
- Update relevant documentation under `docs/` when changing public APIs or platform behavior.
- Follow the [Code of Conduct](CODE_OF_CONDUCT.md).
