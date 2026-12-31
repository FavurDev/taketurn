"""Keeps chosen exports of the Selkies qualification for Favur, on the branch favur-qualified.

    python ci/selkies/archive/publish.py begin <new folder>   the first commit of the branch, made on this machine
    python ci/selkies/archive/publish.py check                checks a change and says what it would be
    python ci/selkies/archive/publish.py write                checks it again and makes it

``check`` and ``write`` belong to .github/workflows/favur-archive.yml, which passes the change in ADD,
PREFER and WITHDRAW. README.md beside this file says how to use it.

The branch has only data: ``catalog.json``, and for each entry ``<run>-<attempt>`` its record and its
wheel. Each change is one commit on top of the last one, pushed without force, so it is there as a whole
or not at all. Files of an entry are never changed or removed. An entry that was withdrawn stays in the
branch for audit and can never come back.

This never runs a wheel, and git never writes a file of the branch or of a tested commit to a folder here.

Stdlib only.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

_spec = importlib.util.spec_from_file_location(
    "selkies_qualify", Path(__file__).resolve().parents[1] / "qualification" / "qualify.py"
)
assert _spec is not None and _spec.loader is not None
qualify = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(qualify)
Refused, need, fits, sha = qualify.Refused, qualify.need, qualify.fits, qualify.sha

BRANCH = "favur-qualified"
HEAD = f"refs/heads/{BRANCH}"
CATALOG = "catalog.json"
MOST_CATALOG = 16 << 10
KEY = f"{qualify.NUMBER}-{qualify.NUMBER}"
FOLDER = "ci/selkies/qualification"
SELF = f"{qualify.REPOSITORY}/.github/workflows/favur-archive.yml@refs/heads/main"


def write_catalog(active: list[str], preferred: str) -> bytes:
    data = (json.dumps({"active": active, "preferred": preferred}, indent=2) + "\n").encode("utf-8")
    need(len(data) <= MOST_CATALOG, "the catalog is too large")
    return data


def read_catalog(data: bytes) -> tuple[list[str], str]:
    """Return the active entries and the preferred one. Without active entries that is an empty string."""
    need(len(data) <= MOST_CATALOG, "the catalog is too large")
    try:
        found = json.loads(data.decode("utf-8"), object_pairs_hook=qualify.once)
    except ValueError:
        raise Refused("not qualified: the catalog is no JSON") from None
    need(isinstance(found, dict) and set(found) == {"active", "preferred"}, "wrong catalog fields")
    active, preferred = found["active"], found["preferred"]
    need(isinstance(active, list) and all(fits(KEY, one) for one in active), "wrong active entries")
    need(len({one.split("-")[0] for one in active}) == len(active), "a run is active twice")
    need(preferred in active if active else preferred == "", "the preferred entry is not active")
    return active, preferred


def change(
    active: list[str],
    preferred: str,
    kept: Iterable[str],
    add: str,
    prefer: str,
    withdraw: list[str],
) -> tuple[list[str], str]:
    """Return the catalog after a change. ``kept`` are the entries whose files are in the branch already."""
    need(add or prefer or withdraw, "nothing was asked for")
    for one in [*filter(None, (add, prefer)), *withdraw]:
        need(fits(KEY, one), "an entry is <run>-<attempt>, as in 52394162899-1")
    for one in withdraw:
        need(one in active, f"{one} is not active")
    after = [one for one in active if one not in withdraw]
    if add:
        need(add not in active, f"{add} is active already")
        need(add not in kept, f"{add} was withdrawn. It cannot come back. Make a new run")
        same = [one for one in after if one.split("-")[0] == add.split("-")[0]]
        need(not same, f"{same} is of the same run. Withdraw it in the same change")
        after.append(add)
    chosen = prefer or (preferred if preferred in after else "")
    need(
        chosen in after if after else not chosen, "name an active entry in prefer, or withdraw all"
    )
    return after, chosen


class Branch:
    """The branch in a bare repository of its own. Its files are read and written as git objects only."""

    def __init__(self, folder: Path, remote: str) -> None:
        self._git = ["git", "--no-replace-objects", "--git-dir", str(folder)]
        self._remote = remote
        self.git("init", "--bare", "--quiet")

    def git(self, *args: str, data: bytes | None = None) -> bytes:
        done = subprocess.run([*self._git, *args], input=data, capture_output=True)
        said = done.stderr.decode("utf-8", "replace")[-1000:]
        need(done.returncode == 0, f"git {args[0]} failed: {said}")
        return done.stdout

    def get(self) -> str:
        self.git("fetch", "--quiet", "--no-tags", "--depth=1", self._remote, f"+{HEAD}:{HEAD}")
        return self.git("rev-parse", "--verify", f"{HEAD}^{{commit}}").decode().strip()

    def files(self, commit: str) -> dict[str, str]:
        """Return path and blob of each file. All have to be regular files at the agreed places."""
        found = {}
        for line in self.git("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0")[:-1]:
            about, _, path = line.decode("utf-8").partition("\t")
            mode, kind, blob = about.split()
            need((mode, kind) == ("100644", "blob"), f"{path!r} in the branch is no regular file")
            found[path] = blob
        names = (qualify.RECORD, qualify.WHEEL)
        folders = {one.split("/")[0] for one in found if one != CATALOG}
        need(all(fits(KEY, one) for one in folders), "the branch has other folders than entries")
        wanted = {CATALOG, *(f"{one}/{name}" for one in folders for name in names)}
        need(set(found) == wanted, f"the branch has other files: {sorted(set(found) ^ wanted)[:5]}")
        return found

    def read(self, commit: str, path: str) -> bytes:
        return self.git("cat-file", "blob", f"{commit}:{path}")

    def commit(self, parent: str | None, files: Mapping[str, bytes], words: str) -> str:
        """Return a new commit that has the files of its parent, and these."""
        self.git("read-tree", *([parent] if parent else ["--empty"]))
        for path, content in files.items():
            blob = self.git("hash-object", "-w", "--stdin", data=content).decode().strip()
            self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        tree = self.git("write-tree").decode().strip()
        above = ["-p", parent] if parent else []
        made = self.git("commit-tree", tree, *above, data=words.encode("utf-8"))
        return made.decode().strip()

    def push(self, commit: str) -> None:
        """Move the branch forward. GitHub refuses it when somebody else has moved it meanwhile."""
        self.git("push", "--quiet", "--atomic", self._remote, f"{commit}:{HEAD}")
        there = self.git("ls-remote", self._remote, HEAD).decode().split()
        need(there and there[0] == commit, "the branch is somewhere else after the push")


def check_place(env: Mapping[str, str]) -> None:
    """Allow only this workflow, started by hand on the protected main."""
    need(env.get("GITHUB_REPOSITORY") == qualify.REPOSITORY, f"this is not {qualify.REPOSITORY}")
    need(env.get("GITHUB_REPOSITORY_ID") == qualify.REPOSITORY_ID, "this is another repository")
    need(env.get("GITHUB_EVENT_NAME") == "workflow_dispatch", "this is started by hand only")
    need(env.get("GITHUB_REF") == "refs/heads/main", "this is not the branch main")
    need(env.get("GITHUB_REF_PROTECTED") == "true", "main is not protected")
    need(env.get("GITHUB_WORKFLOW_REF") == SELF, "this is another workflow")


def look_at_run(github: Any, key: str) -> tuple[dict[str, Any], tuple[str, str], tuple[str, str]]:
    """Return a finished run that is still good, the IDs of its artifacts, and the checksums of its files."""
    number, attempt = key.split("-")
    run = qualify.check_run(github, number, attempt)
    need((run["status"], run["conclusion"]) == ("completed", "success"), "the run did not pass")
    seal = qualify.check_jobs(github, run, None)
    named = re.fullmatch(f"{qualify.SEAL} ({qualify.HASH}) ({qualify.HASH})", seal["name"])
    need(named, "the run has no checksums in the name of its job")
    pattern = f"{qualify.SEAL_STEP} ({qualify.NUMBER}) ({qualify.NUMBER})"
    steps = [re.fullmatch(pattern, one["name"]) for one in seal["steps"]]
    ids = [one.groups() for one in steps if one]
    need(len(ids) == 1, "the run does not say which artifacts it has checked")
    return run, ids[0], (named[2], named[1])


def new_entry(github: Any, key: str, env: Mapping[str, str]) -> dict[str, bytes]:
    """Return the files of a new entry, from the very artifacts that the run has checked."""
    run, ids, sums = look_at_run(github, key)
    source = run["head_sha"]
    # GitHub shows a tag with the name main in the same way as the branch
    tags = [one["ref"] for one in github.json("git/matching-refs/tags/main")]
    need("refs/tags/main" not in tags, "there is a tag with the name main. Remove it first")
    ahead = github.json(f"compare/{source}...refs/heads/main?per_page=1")
    need(ahead["status"] in {"ahead", "identical"}, "main does not have the tested commit")
    reviewed = {qualify.WORKFLOW: "WORKFLOW_SHA256", f"{FOLDER}/qualify.py": "QUALIFIER_SHA256"}
    for path, pin in reviewed.items():
        need(sha(github.file(path, source)) == env.get(pin), f"the run used another {path}")
    wheel, proof = qualify.check_pair(github, run, ids, sums)
    base, overlay = (
        github.file(f"{FOLDER}/{one}", source) for one in ("base.txt", qualify.OVERLAY)
    )
    qualify.check_inputs(proof, base, overlay)
    return {f"{key}/{qualify.RECORD}": proof, f"{key}/{qualify.WHEEL}": wheel}


def check_kept(github: Any, branch: Branch, commit: str, key: str) -> None:
    """Compare an entry of the branch with its run on GitHub, which nobody can edit."""
    run, _, sums = look_at_run(github, key)
    wheel, proof = (branch.read(commit, f"{key}/{one}") for one in (qualify.WHEEL, qualify.RECORD))
    qualify.check_bytes(wheel, proof, sums, run)


def main(command: str, env: Mapping[str, str], github: Any, remote: str) -> None:
    add, prefer = env.get("ADD", "").strip(), env.get("PREFER", "").strip()
    withdraw = env.get("WITHDRAW", "").split()
    check_place(env)
    with tempfile.TemporaryDirectory(prefix="tt-archive-") as folder:
        branch = Branch(Path(folder) / "git", remote)
        before = branch.get()
        about = github.json(f"branches/{BRANCH}")
        need(about["protected"] is True, f"{BRANCH} is not protected. README.md says how")
        active, preferred = read_catalog(branch.read(before, CATALOG))
        files: dict[str, bytes] = {}
        kept: set[str] = set()
        if (
            add or prefer
        ):  # a change that only withdraws has to work also when the branch is damaged
            kept = {one.split("/")[0] for one in branch.files(before)} - {CATALOG}
        after, chosen = change(active, preferred, kept, add, prefer, withdraw)
        if add:
            files = new_entry(github, add, env)
        if prefer and prefer != add:
            check_kept(github, branch, before, prefer)
        catalog = write_catalog(after, chosen)
        read_catalog(catalog)
        need(files or (after, chosen) != (active, preferred), "that is so already")
        parts = [f"{word} {what}" for word, what in (("add", add), ("prefer", prefer)) if what]
        parts += [f"withdraw {one}" for one in withdraw]
        site = f"https://github.com/{qualify.REPOSITORY}/actions/runs"
        lines = [", ".join(parts).capitalize(), ""]
        lines += [f"{one}/{name}" for one, name in (path.split("/") for path in files)]
        lines += [f"Tested by {site}/{add.split('-')[0]}"] if add else []
        lines += [
            f"Archived by {site}/{env.get('GITHUB_RUN_ID', '')}, {env.get('GITHUB_ACTOR', '')}"
        ]
        said = [f"- {sha(content)}  {path}" for path, content in files.items()]
        if command == "write":
            commit = branch.commit(before, {**files, CATALOG: catalog}, "\n".join(lines) + "\n")
            if add or prefer:
                branch.files(commit)
            branch.push(commit)
            said += [f"- The branch {BRANCH} is now at {commit}. It was at {before}."]
        else:
            said += [f"- The branch {BRANCH} is at {before}. Nothing was changed yet."]
    text = "\n".join(
        [f"**{lines[0]}**", "", *said, "", "```json", catalog.decode().strip(), "```", ""]
    )
    print(text)
    if "GITHUB_STEP_SUMMARY" in env:
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(text)


def begin(folder: Path) -> None:
    need(not folder.exists(), f"{folder} is there already")
    branch = Branch(folder, "")
    commit = branch.commit(None, {CATALOG: write_catalog([], "")}, "An empty catalog\n")
    branch.git("update-ref", HEAD, commit)
    print(f"{folder} has the first commit of {BRANCH}: {commit}")


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["begin", where]:
            begin(Path(where).resolve())
        case [("check" | "write") as asked]:
            token = os.environ["GH_TOKEN"]
            main(asked, os.environ, qualify.GitHub(token), os.environ["ARCHIVE_REMOTE"])
        case _:
            raise SystemExit(__doc__)
