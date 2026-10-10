# TakeTurn Release Conventions

## 1. Tag Placement Policy

Git tags MUST be created strictly AFTER the final commit of the release scope
has landed on main. Creating a tag before the final commits land causes the tag
to point at a pre-commit HEAD, drifting from the actual release content.

The release pipeline enforces this at release time: the tag job compares
`git rev-parse <tag>^{commit}` against `git rev-parse HEAD` and fails when
they differ. Tags are never moved or re-cut to satisfy the gate; the gate
maps the tag to HEAD only when a release is cut.

## 2. Historical Tag Adjudication (v0.0.1)

Git tag v0.0.1 was placed at a pre-commit HEAD. Per the Phase 10 Sprint 3 review
adjudication, tag v0.0.1 is NOT retroactively re-cut; historical immutability is
preserved and the tag is kept as-is.

## 3. Release Notes Scoping

Each release tag MUST have a companion release notes file at
`docs/release-notes/v<version>.md` containing only the changes scoped to that
specific version (extracted from the matching Keep-a-Changelog section).

## 4. Release Creation Workflow

Create a GitHub release from the scoped notes file:

```sh
gh release create v<version> --title "TakeTurn <version>" --notes-file docs/release-notes/v<version>.md
```

## 5. Reproducible Builds (SOURCE_DATE_EPOCH)

The release workflow pins `SOURCE_DATE_EPOCH: "1728000000"` so sdist and
wheel builds are reproducible. Do not change the epoch without recording
the reason in the release notes.

## 6. Yank Dry-Run

A yank is rehearsed as a dry run before any real yank:

```sh
poetry run python tools/run_release_dry_run.py --yank-dry-run
```

The dry run reports the yank verdict without contacting PyPI. A real yank
follows PEP 592 and is operator-approved; yanked versions remain
downloadable for pinned dependencies but are excluded from installer
resolution. To roll back or pin to a known-working prior version:

```sh
pip install taketurn==<prior_version>
```
