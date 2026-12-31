# Contributing to TakeTurn

A good first change starts with one reproducible behavior. The commands below take you from a checkout to a passing replay test without opening a window or connecting to an external service.

## Development setup

Use **Python 3.13+**, Git and Poetry. [CI](.github/workflows/ci.yml) runs Python 3.13 and Poetry 2.1.2. If you already have a checkout, start at `poetry install` in the repository root.

```sh
git clone https://github.com/FavurDev/taketurn.git
cd taketurn
poetry install --with dev
poetry run python --version
poetry run taketurn --version
```

The second version should match `project.version` in [pyproject.toml](pyproject.toml). If Poetry selected an older Python interpreter, run `poetry env use 3.13` and repeat the install.

## Run your first test

```sh
poetry run pytest -q tests/integration/test_record_persist_replay_identity.py
```

Expect **one passing test**. It records a click and a tool call on a fake target, reloads the saved run, replays it in a second session and compares the results.

To see a similar workflow step by step, run `poetry run python examples/workflow_7_replay.py`. Look for `equivalent=True` and `differences count=0`. The final `TT-081` is an intentional attempt to replay into a closed session.

## Find the code and tests

| Change | Start here | Focused check |
|---|---|---|
| Step order, limits or cleanup | [Sequence executor](src/taketurn/sequence/executor.py) | `poetry run pytest tests/unit/test_sequence_executor.py` |
| Saving and replaying runs | [Run packages](src/taketurn/sequence/package.py) and [replay](src/taketurn/sequence/replay.py) | [First test above](#run-your-first-test) |
| Generating regression tests | [Generator](src/taketurn/regression/generator.py) | `poetry run pytest tests/unit/test_regression_generator.py` |
| Public API and guides | [Package exports](src/taketurn/__init__.py) and [user guide](docs/index.md) | `poetry run pytest tests/unit/test_api_reference.py tests/unit/test_docs_verification.py` |

For a bug fix, reproduce the failure before changing the implementation and keep a test that catches it. If you change a guide, run the example in a fresh directory with the stated dependencies. Name any required files, tools or window state before the example and show readers how to recognize success.

## Running tests

```sh
poetry run pytest
```

The [default selection](pyproject.toml) excludes `gui`, `linux`, `interactive`, `contract_live` and `selkies`. Use the checks relevant to your change as well.

- **Desktop input and capture** — Run `poetry run taketurn doctor --json` and check [platform support](docs/platform.md). Use a test desktop because these tests can take focus, send input and capture windows. For Linux, see the [X11 and Selkies setup](ci/selkies/dev/compose.yaml) and the `test-linux-gui` job in [CI](.github/workflows/ci.yml).
- **TTIC** — Check the [language prerequisites](docs/ttic/authoring-guide.md) for the adapter you changed. Run `poetry run pytest tests/contract -q -rs` to see which contract cases ran and which skipped.
- **Media** — Run `poetry run pytest tests/unit/media -q -rs`. MP4 checks need `ffmpeg` and `ffprobe` on `PATH`. See [media export](docs/media.md) for WebP and MP4 prerequisites.

## Code quality checks

Run the same lint, formatting and type checks as the CI `lint-type` job.

```sh
poetry run ruff check .
poetry run ruff format --check .
poetry run mypy --strict src
```

For a change in `packages/`, run its own tests as well: `uv run --frozen pytest` in `packages/host`, and `npm ci && npm test` in `packages`.

## What runs on your pull request

[CI](.github/workflows/ci.yml) takes about ten minutes. It checks lint and types, the library's tests and the host's on Windows and Linux, the endpoint files, the contract tests in each language, the build of both packages, and the 2048 demo. A new push ends the run before it. When it is your first pull request, a maintainer has to let it run.

Two parts depend on the files you changed ([tools/touched.py](tools/touched.py)):

- The host's tests are left out for a change to the library's docs, demos or tests alone.
- TakeTurn's own window is built and tried on Windows, Linux and macOS only when one of its files changed. That takes about half an hour more.

The rest waits for the full run, every two weeks and before each release: the library's and the host's tests on a Mac, and an install of the packages on every system. So a change can pass here and still fail on a Mac. If yours is about macOS, about how the packages install, or about timing, say so, and a maintainer gives the pull request the label `full run`.

For a job that failed, read the last lines of its log first. A test that is marked `exact` measures time, and is skipped by itself when the runner lost time. If the failure has nothing to do with your change, say so in the pull request.

## Report a problem or open a pull request

- For a [bug report](.github/ISSUE_TEMPLATE/bug_report.md), include a minimal example, Python and TakeTurn versions, OS, backend, expected result, actual result and any `TT-nnn` error code.
- Review diagnostics, screenshots, typed text and recorded tool responses before sharing them. Use synthetic data where possible. Report vulnerabilities through the [private reporting process](SECURITY.md).
- Keep each [pull request](.github/pull_request_template.md) focused. Describe the behavior change, link the issue if there is one, list the checks you ran and note any untested platforms. Update the relevant guides and tests with the change.

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
