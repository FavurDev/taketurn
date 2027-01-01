# Releasing TakeTurn

This is the owner's runbook for publishing a TakeTurn release to PyPI. It uses the trusted-publishing workflow in `.github/workflows/release.yml`. `1.0.0` stands here for the version that goes out.

One tag publishes two packages from the same commit: the library `taketurn`, and `taketurn-host` from `packages/host`. The host depends on exactly the library's version, so it always goes out second.

**Only the owner publishes.** The owner runs every step below.

The workflow has eight jobs. Each waits for the one before it, except that the last two wait together, for one approval:

| Job | Runs on | Environment | What it does |
|---|---|---|---|
| `gate` | tag push and manual dispatch | none | Everything in `gate.yml`, in the table below. It builds both packages and all four windows, tests them on Windows, Linux and macOS, and saves the files that go out. |
| `verify-tag` | tag push only | none | Fails unless the tag equals `v` + the version of both packages, the host depends on exactly that library version, and the tag commit is the checked-out HEAD. |
| `publish-window-files` | tag push only | none | Makes the GitHub release of the tag from `docs/release-notes/`, if there is none, and puts the windows for Linux and macOS into it. It never replaces a file that is there. |
| `publish-testpypi` | tag push only | `testpypi` | Uploads `taketurn` to TestPyPI with OIDC trusted publishing. |
| `publish-testpypi-host` | tag push only | `testpypi` | Uploads `taketurn-host` to TestPyPI. |
| `smoke-testpypi` | tag push only | none | Fresh venv on Windows: installs `taketurn-host==<version>` from TestPyPI (with PyPI as extra index), which brings the library, and runs `taketurn-host --version` and `taketurn --version`. |
| `publish-pypi` | tag push only | `pypi` | Uploads `taketurn` to PyPI. |
| `publish-pypi-host` | tag push only | `pypi` | Waits up to ten minutes until PyPI serves that very `taketurn`, then uploads `taketurn-host`. |

Every job after `gate` carries the condition `if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')`. A manual dispatch therefore runs only `gate`.

The gate is five parts:

| Part | Runners | What it does |
|---|---|---|
| `checks` | Windows, Linux | `ci.yml`: all that a pull request has to pass, with the host's tests |
| `library-mac` | macOS on Intel | The library's own tests |
| `host-mac` | macOS on Intel | The tests of the host and of the endpoint files: `suites.yml` |
| `host-newest-python` | Linux | The same, on the newest Python that the host takes. All the others run on 3.13 |
| `window` | all | `window.yml`, in the table below |

`window.yml` makes the files that go out:

| Job | Runners | What it does |
|---|---|---|
| `window` | Windows | Builds TakeTurn's own window for Windows, from pinned packages, and runs its tests |
| `windows` | Linux, macOS on Intel, macOS on Apple silicon | The same for these three. `packages/host/native/cef/cef.lock` pins the browser in it |
| `build` | Linux | Runs the two shared actions, `build-check` for the library and `build-check-host` for the host: build, `twine check --strict`, a check of what the archives hold, and an install in a clean venv. Saves `taketurn-dist`, `taketurn-host-dist` and `SHA256SUMS` |
| `accept` | all four, and two versions of Ubuntu | Installs those packages as a player does, gets the window, and plays a small game in it by commands: `packages/host/tools/accept.py` |

Every job runs on one of GitHub's standard runners, which are free for a public repository. Never name a larger one: it costs money there too, and the organization's runner groups let no public repository in, so the job would wait for ever. `tests/unit/test_ci_workflow.py` holds the workflows to that.

The windows are not signed yet: [how to sign them](../packages/host/native/README.md#sign-it).

`taketurn-host` has two wheels. `py3-none-any` is for every system. `py3-none-win_amd64` holds the same files and the program of TakeTurn's own window, and pip takes it by itself on Windows with an x64 processor. Both go to PyPI in the same upload. The windows for Linux and macOS have a whole browser in them and are too large for PyPI. The host downloads them from the GitHub release of its own version, and knows their checksums.

Both packages carry the same version. The only tag that passes `verify-tag` is `v` and that version. `python -m tools.next_release` writes it into every place that names it, and says so when one was reworded.

---

## 0. The rhythm

| When | What runs | What you do |
|---|---|---|
| Every pull request | `ci.yml`, about ten minutes: [what it checks](../CONTRIBUTING.md#what-runs-on-your-pull-request) | Read it, and merge |
| Every second Monday, 05:23 UTC, from January 18, 2027 | `updates.yml` takes the newest packages and the newest browser, writes the version and the changelog, opens a draft pull request, and starts the full run on it. When that is green, the pull request is ready | Read the changelog, merge, tag: from [step 3](#step-3--tag-v100-and-push-the-tag) |
| The Monday between | The same workflow looks for a newer build of CEF, the browser in the window for Linux and macOS, and opens an issue when there is one | Nothing, or [take it now](#a-release-between-two-mondays) |
| Every day | It looks whether attackers use a hole in Chromium. When they do and CEF has a newer build, it opens the pull request with the new browser at once | [Release it today](#a-release-between-two-mondays) |
| Every Monday | Dependabot opens one pull request with the newest actions, when there are any. A workflow's own token may not change a workflow, so the update cannot bring them | Merge it when it is green |

The **full run** is `gate.yml`: all that a pull request has to pass, and the Macs, the window for every system, and an install of the packages on each. Every release runs it on the tag before anything goes out. To start it by hand:

```
gh workflow run gate.yml --ref <branch>
```

On a pull request, also one from a fork, give it the label `full run`. It runs again on each push for as long as the label is there.

### What the update takes, and what it leaves

`python -m tools.newest` raises the exact pins of `aiohttp`, `watchfiles`, `pytest`, `ruff`, `vite` and `vitest`, and the lowest version of `mcp` that TakeTurn takes, in their own line: from 3.13 to 3.14, not to 4. The pull request names a newer line, for a person to look at. It makes `poetry.lock`, `packages/host/uv.lock` and `packages/package-lock.json` anew. Nobody updates these but you: Poetry and uv in the workflows, `poetry-core` and `hatchling`, the WebView2 package, and `docs-site/requirements.txt`.

`python -m tools.next_release` chooses the version from what stands under Unreleased: [versioning](versioning.md). For another one, on the branch of the update: put the changelog back as it was, run it with the version you want, and push. With nothing that goes out and nothing under Unreleased, the update has no version. Then there is no release.

A workflow may open a pull request only when the repository allows it: [2.3](#23-settings-for-the-rhythm). Without that, an issue has a link, and one click there opens it. GitHub also holds back the checks of a pull request that a workflow opened, until you click **Approve workflows to run**. The full run starts by itself.

### A release between two Mondays

For a hole that attackers use already, count on about an hour and a half:

1. `gh workflow run updates.yml -f what=browser`, unless the pull request is there by itself. It takes the newest browser and nothing else, and raises the version.
2. Read the changelog, and merge. You need not wait for the full run here: the tag runs it again before anything goes out.
3. Tag, and approve: steps 3 to 5.

When `main` holds something that is not ready, start step 1 from the last release, as `--ref v1.0.0`, tag the commit on the branch that it makes, and merge that branch into `main` after.

There is nothing to take before CEF has a build. It comes about five days after Chrome's own fix. Until then players on Linux can use Chrome: `taketurn-host browser chrome`.

---

## 1. Pre-checks (do these first)

Run through this list before any setup or release step.

- [ ] **The names are ours or free.** `https://pypi.org/project/taketurn/` is our own project and holds 0.0.1. Until the first release, `https://pypi.org/project/taketurn-host/`, `https://test.pypi.org/project/taketurn/` and `https://test.pypi.org/project/taketurn-host/` show no project. If somebody else holds one of these names, stop.
- [ ] **The author name and e-mail in `pyproject.toml` are correct.** Check `[project].authors` in `pyproject.toml` and `packages/host/pyproject.toml`. Both read `Favur <hello@favur.dev>`. Confirm this is the name and e-mail you want shown on the PyPI page; edit `pyproject.toml` and commit if not.
- [ ] **The project URLs are correct.** Check `[project.urls]` in `pyproject.toml`:
  - `Homepage` = `https://taketurn.favur.dev`
  - `Repository` = `https://github.com/FavurDev/taketurn`
  - `Documentation` = `https://github.com/FavurDev/taketurn/blob/main/docs/index.md`
  - `Changelog` = `https://github.com/FavurDev/taketurn/blob/main/CHANGELOG.md`

  Confirm each URL is the one you want on the PyPI page; edit `pyproject.toml` and commit if not.
- [ ] **The README images resolve once the repository is public.** The README uses absolute `https://github.com/FavurDev/taketurn/...` and `https://raw.githubusercontent.com/FavurDev/taketurn/main/...` links, written as if the repository is public. They resolve only after you make the repository public. The README and `packages/host/README.md` show pictures from `docs/assets/readme` this way. Confirm that each picture's URL opens in a private browser window. A PyPI page shows the README of the release for good, so do this before you tag.
- [ ] **Optional: SHA-pin the actions.** The workflow uses major-version action tags (for example `actions/checkout@v4`, `pypa/gh-action-pypi-publish@release/v1`). You may replace them with full commit-SHA pins for supply-chain hardening. This is optional and not required for the release.

---

## 2. One-time setup

Do this once per repository. It does not need repeating for later releases.

### 2.1 Pending trusted publishers on PyPI and TestPyPI

Trusted publishing uses OIDC; no API token is stored. Each index needs a trusted publisher for **both** projects, `taketurn` and `taketurn-host`. For a project that exists, add it on the project's own publishing page. For one that does not, register a pending trusted publisher:

- **PyPI** (`https://pypi.org/manage/account/publishing/`):
  - Owner: `FavurDev`
  - Repository name: `taketurn`
  - Workflow name: `release.yml`
  - Environment name: `pypi`
- **TestPyPI** (`https://test.pypi.org/manage/account/publishing/`):
  - Owner: `FavurDev`
  - Repository name: `taketurn`
  - Workflow name: `release.yml`
  - Environment name: `testpypi`

The environment name on each index must match the environment the corresponding job uses: `pypi` for the two PyPI jobs, `testpypi` for the two TestPyPI jobs.

**An index holds only one pending publisher for the same repository, workflow and environment**, whatever the project name. On PyPI that is enough: `taketurn` exists, so only `taketurn-host` is pending. On TestPyPI neither project exists before the first release, so register them one after the other:

1. Register the pending publisher for `taketurn`. The first upload uses it up and makes the project.
2. The first release then stops at `publish-testpypi-host`. Register the pending publisher for `taketurn-host`.
3. In the run, choose **Re-run failed jobs**. It goes on from there with the same files.

### 2.2 GitHub environments

In the repository settings (`Settings → Environments`), create two environments:

- **`testpypi`** — add yourself as a required reviewer (recommended).
- **`pypi`** — add yourself as a **required reviewer**. This is the hard human gate before the irreversible PyPI upload; `publish-pypi` and `publish-pypi-host` wait for it together, so you approve once.

GitHub offers required reviewers on a private repository only with GitHub Enterprise. On another plan, make the repository public first, or a tag publishes to PyPI with no question asked.

### 2.3 Settings for the rhythm

- **Issues → Labels**: a label `full run`.
- **Settings → Actions → General → Workflow permissions**: tick **Allow GitHub Actions to create and approve pull requests**. When it is grey, the same box of the organization is off. Leave the choice above it on **Read repository contents**.
- **Settings → Actions → General → Approval for running fork pull request workflows from contributors**, on the day the repository is public: **Require approval for all external contributors**. A pull request can change the workflow that checks it, so this click, and not the workflow, decides what a stranger may run.
- **Settings → Rules → Rulesets**, for `main`: require the check `green`. It is one check for all of `ci.yml`, and stays right when a job is added or not needed.

In a public repository GitHub stops workflows on a schedule after 60 days without activity. **Actions → Updates → Enable workflow** starts it again.

---

## 3. Release steps (in order)

### Step 1 — Build-only manual dispatch of `release.yml`

Trigger the workflow manually with no inputs: on GitHub, open **Actions → Release → Run workflow** on `main` (the `workflow_dispatch` trigger).

What to expect: **this run builds and checks only and uploads nothing.** Only the jobs of the `gate` run. All the others are skipped, because each carries `if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')` and a manual dispatch is not a tag push. Confirm that every job of the gate is green and that no upload step ran.

### Step 2 — Confirm main's head CI run is all green

On the commit you are about to tag (the head of `main`), confirm the CI workflow run is all green: every job `success`. Read it with:

```
gh run list --limit 10 --json databaseId,headSha,status,conclusion
gh run view RUN_ID --json headSha,conclusion,jobs
```

Do not tag a commit whose CI run is not all `success`.

### Step 3 — Tag `v1.0.0` and push the tag

On that exact commit:

```
git tag v1.0.0
git push origin v1.0.0
```

The tag must be `v1.0.0` — `v` + `[project].version` — and must point at the commit that is the head of `main`. `verify-tag` fails otherwise.

### Step 4 — Watch the jobs up to `smoke-testpypi`

The tag push starts the full chain: `gate` → `verify-tag` → `publish-window-files` → `publish-testpypi` → `publish-testpypi-host` → `smoke-testpypi` → `publish-pypi` and `publish-pypi-host`.

- `verify-tag` confirms the tag equals `v` + the version of both packages, the host's dependency on that version, and that the tag commit is HEAD.
- `publish-window-files` makes the GitHub release `v1.0.0` with the windows for Linux and macOS. **The repository has to be public by now**, or nobody can download them.
- `publish-testpypi` and `publish-testpypi-host` upload to TestPyPI (environment `testpypi`).
- `smoke-testpypi` installs `taketurn-host==1.0.0` from TestPyPI in a fresh venv and runs `taketurn-host --version` and `taketurn --version`.

Wait for these to conclude `success`. If any fails, nothing goes to PyPI; see the Failure section.

### Step 5 — Approve the `pypi` environment

`publish-pypi` and `publish-pypi-host` pause at the `pypi` environment together, waiting for the required reviewer. Open the run and approve the `pypi` environment once: that lets both go. `publish-pypi` uploads `taketurn`. `publish-pypi-host` waits until PyPI serves it, and then uploads `taketurn-host`.

### Step 6 — Verify the PyPI install

In a fresh virtual environment:

```
pip install taketurn-host==1.0.0
taketurn --version
taketurn-host --version
```

They must print `taketurn 1.0.0` and `taketurn-host 1.0.0`.

### Step 7 — Check the download

On a Linux computer or a Mac, outside a checkout:

```
taketurn-host browser webview
```

It must get the window and say that it is chosen.

---

## 4. If something fails

**Repeating a run is safe.** Use **Re-run failed jobs**: the jobs that passed do not run again, and the rest use the same files. If an upload stopped halfway, both indexes accept the very same file a second time and change nothing. Do not use **Re-run all jobs** after `publish-window-files`: the windows for Linux and macOS are built anew, may differ in a few bytes, and then that job stops. `skip-existing` stays `false` on both indexes, so that a different file under a used name fails and is never skipped in silence.

- **`verify-tag` fails.** The tag does not equal `v` + the version of both packages, the host does not depend on that version, or the tag commit is not the checked-out HEAD. Delete the tag (`git tag -d v1.0.0`, `git push origin :refs/tags/v1.0.0`) and re-tag the correct commit. No upload has happened yet.
- **`publish-window-files` says that a file is out already, and is another file.** The tag was released before from other files. Never delete a file that players may have: release a new version.
- **An upload fails with `Non-user identities cannot create new projects` or `invalid-publisher`.** That index has no publisher for this project yet. See 2.1, then re-run the failed jobs.
- **`smoke-testpypi` fails.** Nothing goes to PyPI. Diagnose from the job log. Note that a version already uploaded to TestPyPI cannot be re-uploaded — a fix needs a new version number.
- **`publish-pypi-host` fails.** `taketurn-host` is not out. Nobody gets a broken install, because the library works alone. If `publish-pypi` failed, this job fails too: it found no such `taketurn` on PyPI. Correct the cause, re-run the failed jobs and approve once more.
- **PyPI rejects the upload.** Read the log of the job for the reason (for example a name conflict or a trusted-publisher mismatch). Correct the cause; a version already uploaded to PyPI cannot be re-uploaded, so a fix needs a new version number.

**Versions cannot be re-uploaded.** Once a version is uploaded to PyPI or TestPyPI it is permanent; you cannot overwrite or re-upload the same version. Any fix after an upload requires a new version number.
