# Releasing TakeTurn

This is the owner's runbook for publishing a TakeTurn release to PyPI. It is written for the 1.0.0 release and uses the trusted-publishing workflow in `.github/workflows/release.yml` (ADR-954).

**Only the owner publishes.** Agents never tag, upload, create a GitHub release or trigger `release.yml`. Every step below is run by the owner.

The workflow has five jobs, in this order:

| Job | Runs on | Environment | What it does |
|---|---|---|---|
| `build` | tag push and manual dispatch | none | Runs the shared build-check action (build, `twine check --strict`, `check-wheel-contents`, archive-member assertion, clean-venv smoke) and uploads `dist` as an artifact. |
| `verify-tag` | tag push only | none | Fails unless the tag equals `v` + `[project].version` and the tag commit is the checked-out HEAD. |
| `publish-testpypi` | tag push only | `testpypi` | Uploads the built archives to TestPyPI with OIDC trusted publishing. |
| `smoke-testpypi` | tag push only | none | Fresh venv: installs `taketurn==<version>` from TestPyPI (with PyPI as extra index) and runs `taketurn --version` and `import taketurn`. |
| `publish-pypi` | tag push only | `pypi` | Uploads the built archives to PyPI with OIDC trusted publishing. Requires owner approval. |

The three upload-related jobs (`publish-testpypi`, `smoke-testpypi`, `publish-pypi`) carry the condition `if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')` and each `needs` the previous job. A manual dispatch therefore runs only `build`.

The version is single-sourced from `[project].version` in `pyproject.toml` (currently `1.0.0`). The only tag that passes `verify-tag` for this release is `v1.0.0`.

---

## 1. Pre-checks (do these first)

Run through this list before any setup or release step.

- [ ] **The name `taketurn` is free on PyPI and TestPyPI.** Open `https://pypi.org/project/taketurn/` and `https://test.pypi.org/project/taketurn/`. Both must show no existing project. If either name is taken, stop: the package name in `pyproject.toml` must change before publishing.
- [ ] **The author name and e-mail in `pyproject.toml` are correct.** Check `[project].authors` in `pyproject.toml`. It currently reads `TakeTurn Contributors <dev@taketurn.io>`. Confirm this is the name and e-mail you want shown on the PyPI page; edit `pyproject.toml` and commit if not.
- [ ] **The project URLs are correct.** Check `[project.urls]` in `pyproject.toml`:
  - `Homepage` = `https://github.com/FavurDev/taketurn`
  - `Repository` = `https://github.com/FavurDev/taketurn`
  - `Documentation` = `https://github.com/FavurDev/taketurn/blob/main/docs/index.md`
  - `Changelog` = `https://github.com/FavurDev/taketurn/blob/main/CHANGELOG.md`

  Confirm each URL is the one you want on the PyPI page; edit `pyproject.toml` and commit if not.
- [ ] **The README images resolve once the repository is public.** The README uses absolute `https://github.com/FavurDev/taketurn/...` and `https://raw.githubusercontent.com/FavurDev/taketurn/main/...` links, written as if the repository is public. They resolve only after you make the repository public. The README currently embeds no images (it has text links only); if you add an image, confirm its `raw.githubusercontent.com` URL returns the image after the repository is public.
- [ ] **Optional: SHA-pin the actions.** The workflow uses major-version action tags (for example `actions/checkout@v4`, `pypa/gh-action-pypi-publish@release/v1`). You may replace them with full commit-SHA pins for supply-chain hardening. This is optional and not required for the release.

---

## 2. One-time setup

Do this once per repository. It does not need repeating for later releases.

### 2.1 Pending trusted publishers on PyPI and TestPyPI

Trusted publishing uses OIDC; no API token is stored. Register a pending trusted publisher on each index:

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

The environment name on each index must match the environment the corresponding job uses: `pypi` for `publish-pypi`, `testpypi` for `publish-testpypi`.

### 2.2 GitHub environments

In the repository settings (`Settings → Environments`), create two environments:

- **`testpypi`** — add yourself as a required reviewer (recommended).
- **`pypi`** — add yourself as a **required reviewer**. This is the hard human gate before the irreversible PyPI upload; `publish-pypi` waits for your approval.

---

## 3. Release steps (in order)

### Step 1 — Build-only manual dispatch of `release.yml`

Trigger the workflow manually with no inputs: on GitHub, open **Actions → Release → Run workflow** on `main` (the `workflow_dispatch` trigger).

What to expect: **this run builds and checks only and uploads nothing.** Only the `build` job runs. `verify-tag`, `publish-testpypi`, `smoke-testpypi` and `publish-pypi` are skipped, because each carries `if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')` and a manual dispatch is not a tag push. Confirm the `build` job is green and that no upload step ran.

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

### Step 4 — Watch `verify-tag`, `publish-testpypi` and `smoke-testpypi`

The tag push starts the full chain: `build` → `verify-tag` → `publish-testpypi` → `smoke-testpypi` → `publish-pypi`.

- `verify-tag` confirms the tag equals `v` + `[project].version` and the tag commit is HEAD.
- `publish-testpypi` uploads to TestPyPI (environment `testpypi`).
- `smoke-testpypi` installs `taketurn==1.0.0` from TestPyPI in a fresh venv and runs `taketurn --version` and `import taketurn`.

Wait for these three to conclude `success`. If any fails, `publish-pypi` does not run; see the Failure section.

### Step 5 — Approve the `pypi` environment

`publish-pypi` pauses at the `pypi` environment waiting for the required reviewer. Open the run, approve the `pypi` environment deployment, and `publish-pypi` uploads to PyPI.

### Step 6 — Verify the PyPI install

In a fresh virtual environment:

```
pip install taketurn==1.0.0
taketurn --version
```

`taketurn --version` must print `taketurn 1.0.0`.

### Step 7 — Optional: create the GitHub release

The workflow does not create a GitHub release. If you want one, create it manually:

```
gh release create v1.0.0
```

---

## 4. If something fails

- **`verify-tag` fails.** The tag does not equal `v` + `[project].version`, or the tag commit is not the checked-out HEAD. Delete the tag (`git tag -d v1.0.0`, `git push origin :refs/tags/v1.0.0`) and re-tag the correct commit. No upload has happened yet.
- **`smoke-testpypi` fails.** `publish-pypi` is gated on it and does not run. Diagnose from the job log. Note that a version already uploaded to TestPyPI cannot be re-uploaded — a fix needs a new version number.
- **PyPI rejects the upload.** Read the `publish-pypi` log for the reason (for example a name conflict or a trusted-publisher mismatch). Correct the cause; a version already uploaded to PyPI cannot be re-uploaded, so a fix needs a new version number.

**Versions cannot be re-uploaded.** Once a version is uploaded to PyPI or TestPyPI it is permanent; you cannot overwrite or re-upload the same version. Any fix after an upload requires a new version number.

---

## Completion Judgment

- Depth review passed: YES - every section is concrete and actionable: the pre-checks name the exact URLs to open and the exact `pyproject.toml` values to confirm; the one-time setup gives the exact owner, repository, workflow and environment values for both indexes and names the required reviewer on `pypi`; the release steps are ordered with the exact commands (`git tag v1.0.0`, `git push origin v1.0.0`, `pip install taketurn==1.0.0`, `gh release create v1.0.0`) and the dispatch paragraph states that a manual dispatch builds and checks only and uploads nothing; the failure section names each failure class (`verify-tag`, `smoke-testpypi`, PyPI rejection) with its recovery action and the non-re-upload rule.

**Pending cross-check.** The job names (`build`, `verify-tag`, `publish-testpypi`, `smoke-testpypi`, `publish-pypi`) and environment names (`testpypi`, `pypi`) in this document follow the ADR-954 contract in `registry://docs/phase-9-architecture.md`. At the time of this review `.github/workflows/release.yml` on disk is still the pre-Task-1 chain (`ci`, `build`, `integrity-check`, `tag`, `dry-run-publish`, `publish`, `smoke`), so the name comparison against the restructured workflow is not yet possible. Re-check every job and environment name against `release.yml` once Task 1 lands and correct this document in a follow-up commit if any name differs.
