# TakeTurn Release Conventions

## 1. Tag Placement Policy

Git tags MUST be created strictly AFTER the final commit of the release scope
has landed on main. Creating a tag before the final commits land causes the tag
to point at a pre-commit HEAD, drifting from the actual release content.

The release pipeline enforces this at release time: the tag job compares
`git rev-parse <tag>^{commit}` against `git rev-parse HEAD` and fails when
they differ. Tags are never moved or re-cut to satisfy the gate; the gate
maps the tag to HEAD only when a release is cut.

## 2. Release Notes Scoping

Each release tag MUST have a companion release notes file at
`docs/release-notes/v<version>.md` containing only the changes scoped to that
specific version (extracted from the matching Keep-a-Changelog section).

## 3. Release Creation Workflow

The release workflow creates the GitHub release from the scoped notes file, in its job
`publish-window-files`. By hand it is:

```sh
gh release create v<version> --title "TakeTurn <version>" --notes-file docs/release-notes/v<version>.md
```

## 4. Reproducible Builds (SOURCE_DATE_EPOCH)

The release workflow pins `SOURCE_DATE_EPOCH: "1728000000"` so sdist and
wheel builds are reproducible. Do not change the epoch without recording
the reason in the release notes.

## 5. Yanking a Release

A yank follows PEP 592 and needs the owner's approval. A yanked version stays
downloadable for pinned dependencies, and installers skip it otherwise. To roll back or pin to a known-working prior version:

```sh
pip install taketurn==<prior_version>
```
