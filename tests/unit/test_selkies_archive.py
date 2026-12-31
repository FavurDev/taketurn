"""Tests of the publisher that keeps exports for Favur: with real git branches, and a model of GitHub."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tests.helpers.selkies_exports import FOLDER, ModelGitHub, make_wheel, pack, read

ROOT = Path(__file__).resolve().parents[2]
PUBLISHER = "ci/selkies/archive/publish.py"
WORKFLOW = ROOT / ".github" / "workflows" / "favur-archive.yml"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("selkies_publish", ROOT / PUBLISHER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


publish = _load()
qualify = publish.qualify
ENV = {
    "GITHUB_REPOSITORY": "FavurDev/taketurn",
    "GITHUB_REPOSITORY_ID": "1374642496",
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_REF_PROTECTED": "true",
    "GITHUB_EVENT_NAME": "workflow_dispatch",
    "GITHUB_WORKFLOW_REF": "FavurDev/taketurn/.github/workflows/favur-archive.yml@refs/heads/main",
    "GITHUB_RUN_ID": "999",
    "GITHUB_ACTOR": "somebody",
    "WORKFLOW_SHA256": qualify.sha(read(qualify.WORKFLOW)),
    "QUALIFIER_SHA256": qualify.sha(read(f"{FOLDER}/qualify.py")),
}
OLD, NEW = make_wheel(b"x = 1\n"), make_wheel(b"x = 2\n")


def _github() -> ModelGitHub:
    github = ModelGitHub(qualify)
    github.add_run("100-1", OLD)
    github.add_run("200-2", NEW)
    return github


class Archive:
    """The branch in a bare repository, which stands for GitHub's."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        publish.begin(folder)
        self.github = _github()

    def git(self, *args: str, data: bytes | None = None) -> bytes:
        done = subprocess.run(
            ["git", "--git-dir", str(self.folder), *args],
            input=data,
            capture_output=True,
            check=True,
        )
        return done.stdout

    def run(self, command: str = "write", **change: str) -> None:
        env = {**ENV, **{key.upper(): value for key, value in change.items()}}
        publish.main(command, env, self.github, self.folder.as_uri())

    @property
    def tip(self) -> str:
        return self.git("rev-parse", publish.HEAD).decode().strip()

    @property
    def catalog(self) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.git("show", f"{publish.HEAD}:catalog.json"))
        return found

    @property
    def paths(self) -> list[str]:
        return self.git("ls-tree", "-r", "--name-only", publish.HEAD).decode().split()

    def spoil(self, path: str, content: bytes, mode: str = "100644") -> None:
        """Change a file of the branch past the publisher."""
        blob = self.git("hash-object", "-w", "--stdin", data=content).decode().strip()
        self.git("read-tree", publish.HEAD)
        self.git("update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}")
        tree = self.git("write-tree").decode().strip()
        made = self.git("commit-tree", tree, "-p", self.tip, "-m", "spoiled").decode().strip()
        self.git("update-ref", publish.HEAD, made)


@pytest.fixture
def archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Archive:
    for one in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{one}_NAME", "test")
        monkeypatch.setenv(f"GIT_{one}_EMAIL", "test@example.test")
    yield Archive(tmp_path / "remote")
    for one in tmp_path.rglob(
        "*"
    ):  # git writes its objects read-only, and Windows keeps such files
        one.chmod(0o700)


def test_the_first_catalog_selects_nothing(archive: Archive) -> None:
    assert archive.catalog == {"active": [], "preferred": ""}
    assert archive.paths == ["catalog.json"]


def test_an_entry_is_added_with_its_exact_files_in_one_commit(archive: Archive) -> None:
    before = archive.tip
    archive.run("check", add="100-1", prefer="100-1")
    assert archive.tip == before
    archive.run(add="100-1", prefer="100-1")
    assert archive.catalog == {"active": ["100-1"], "preferred": "100-1"}
    assert archive.paths == [
        "100-1/qualification.json",
        "100-1/taketurn-1.0.0-py3-none-any.whl",
        "catalog.json",
    ]
    assert archive.git("show", f"{publish.HEAD}:100-1/{qualify.WHEEL}") == OLD
    assert archive.git("rev-parse", f"{publish.HEAD}^").decode().strip() == before


def test_a_newer_entry_replaces_one_and_a_rollback_goes_back_to_an_active_one(
    archive: Archive,
) -> None:
    archive.run(add="100-1", prefer="100-1")
    archive.run(add="200-2", prefer="200-2")
    assert archive.catalog == {"active": ["100-1", "200-2"], "preferred": "200-2"}
    archive.run(prefer="100-1")
    assert archive.catalog == {"active": ["100-1", "200-2"], "preferred": "100-1"}


def test_a_new_entry_alone_leaves_the_preferred_one(archive: Archive) -> None:
    archive.run(add="100-1", prefer="100-1")
    archive.run(add="200-2")
    assert archive.catalog["preferred"] == "100-1"


def test_a_withdrawn_entry_keeps_its_files_and_never_comes_back(archive: Archive) -> None:
    archive.run(add="100-1", prefer="100-1")
    archive.run(add="200-2", prefer="200-2", withdraw="100-1")
    assert archive.catalog == {"active": ["200-2"], "preferred": "200-2"}
    assert f"100-1/{qualify.WHEEL}" in archive.paths
    for change in ({"add": "100-1"}, {"prefer": "100-1"}, {"add": "100-1", "prefer": "100-1"}):
        with pytest.raises(publish.Refused, match="cannot come back|name an active entry"):
            archive.run(**change)


def test_the_last_entries_can_be_withdrawn_together_and_then_nothing_is_selected(
    archive: Archive,
) -> None:
    archive.run(add="100-1", prefer="100-1")
    archive.run(add="200-2")
    with pytest.raises(publish.Refused, match="name an active entry in prefer"):
        archive.run(withdraw="100-1")
    archive.run(withdraw="100-1 200-2")
    assert archive.catalog == {"active": [], "preferred": ""}


def test_withdrawing_works_when_the_run_and_the_files_are_gone(archive: Archive) -> None:
    archive.run(add="100-1", prefer="100-1")
    archive.spoil("link", b"/etc/passwd", "120000")
    archive.github.runs.clear()
    archive.run(withdraw="100-1")
    assert archive.catalog == {"active": [], "preferred": ""}


def test_a_rerun_needs_its_own_entry_and_takes_the_place_of_the_old_one(archive: Archive) -> None:
    archive.run(add="100-1", prefer="100-1")
    archive.github.add_run("100-2", OLD)
    with pytest.raises(publish.Refused, match="Withdraw it in the same change"):
        archive.run(add="100-2")
    archive.run(add="100-2", prefer="100-2", withdraw="100-1")
    assert archive.catalog == {"active": ["100-2"], "preferred": "100-2"}


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"add": "200-2", "prefer": "100-2"},
        {"add": "100"},
        {"add": "100-01", "prefer": "100-01"},
        {"add": "0100-1"},
        {"add": "300-1 400-2"},
        {"add": "300-1;id", "prefer": "100-1"},
        {"add": "$(id)-1"},
        {"add": "1" * 20 + "-1"},
        {"prefer": "300-1"},
        {"withdraw": "300-1"},
        {"withdraw": "100-1"},
        {"add": "100-1"},
        {"add": "100-2"},
        {"add": "50-1"},
    ],
)
def test_a_change_that_makes_no_sense_is_refused(change: dict[str, str]) -> None:
    active, kept = ["100-1", "200-2"], {"50-1", "100-1", "200-2"}
    asked = (change.get("add", ""), change.get("prefer", ""), change.get("withdraw", "").split())
    with pytest.raises(publish.Refused):
        publish.change(active, "100-1", kept, *asked)


@pytest.mark.parametrize(
    "change",
    [
        {"GITHUB_REPOSITORY": "someone/taketurn"},
        {"GITHUB_REPOSITORY_ID": "1"},
        {"GITHUB_REF": "refs/tags/main"},
        {"GITHUB_REF": "refs/heads/other"},
        {"GITHUB_REF_PROTECTED": "false"},
        {"GITHUB_EVENT_NAME": "push"},
        {"GITHUB_WORKFLOW_REF": "FavurDev/taketurn/.github/workflows/x.yml@refs/heads/main"},
    ],
)
def test_it_works_only_by_hand_on_the_protected_main(change: dict[str, str]) -> None:
    publish.check_place(ENV)
    with pytest.raises(publish.Refused):
        publish.main("write", {**ENV, "ADD": "100-1", "PREFER": "100-1", **change}, None, "")


def _run(**new: object) -> Callable[[ModelGitHub], None]:
    return lambda github: github.runs["100"].update(new)


def _job(index: int, **new: object) -> Callable[[ModelGitHub], None]:
    return lambda github: github.jobs["100"][index].update(new)


def _step(**new: object) -> Callable[[ModelGitHub], None]:
    return lambda github: github.jobs["100"][0]["steps"][2].update(new)


def _swap(github: ModelGitHub) -> None:
    """Another wheel in the artifact. GitHub's digest fits it, and the name of the job does not."""
    github.put("100001", pack({qualify.WHEEL: NEW}))


BAD_RUNS: list[tuple[Callable[[ModelGitHub], None], str]] = [
    (_swap, "not the one that was tested"),
    (lambda g: g.archives.update({"100001": g.archives["100002"]}), "not what was uploaded"),
    (lambda g: g.put("100001", pack({qualify.WHEEL: OLD, "log.txt": b""})), "other files"),
    (lambda g: g.artifacts["100002"].update(name="favur-selkies-100-9"), "is not favur-selkies"),
    (lambda g: g.artifacts["100001"].update(expired=True), "expired"),
    (_run(status="in_progress", conclusion=None), "did not pass"),
    (_run(conclusion="failure"), "did not pass"),
    (_run(run_attempt=2), "newer attempt"),
    (_run(event="pull_request"), "wrong kind of event"),
    (_run(head_branch="other"), "not a run on main"),
    (_run(path=".github/workflows/ci.yml"), "another workflow"),
    (_job(0, started_at="2026-12-31T10:00:00Z"), "Re-run all jobs"),
    (_job(1, started_at="2026-12-31T10:00:00Z"), "Re-run all jobs"),
    (_job(1, conclusion="skipped"), "did not pass"),
    (_job(1, name="Favur bytes  "), "no checksums"),
    (_job(1, steps=[]), "which artifacts"),
    (_step(conclusion="skipped"), "did not pass"),
    (lambda g: g.jobs["100"].pop(), "other jobs"),
    (lambda g: g.tags.append("refs/tags/main"), "a tag with the name main"),
    (lambda g: setattr(g, "compared", "diverged"), "does not have the tested commit"),
    (lambda g: g.files.update({qualify.WORKFLOW: b"other"}), "the run used another"),
    (lambda g: g.files.update({f"{FOLDER}/qualify.py": b"other"}), "the run used another"),
    (lambda g: g.files.update({f"{FOLDER}/base.txt": b"x@sha256:1"}), "about another base"),
    (lambda g: g.files.update({f"{FOLDER}/{qualify.OVERLAY}": b"x"}), "about another overlay"),
]


@pytest.mark.parametrize(("change", "reason"), BAD_RUNS)
def test_a_run_that_does_not_qualify_makes_no_entry(
    change: Callable[[ModelGitHub], None], reason: str
) -> None:
    github = _github()
    publish.new_entry(github, "100-1", ENV)
    change(github)
    with pytest.raises(publish.Refused, match=reason):
        publish.new_entry(github, "100-1", ENV)


def test_a_refused_run_leaves_the_branch_alone(archive: Archive) -> None:
    before = archive.tip
    _swap(archive.github)
    with pytest.raises(publish.Refused, match="not the one that was tested"):
        archive.run(add="100-1", prefer="100-1")
    assert archive.tip == before


def test_nothing_is_written_to_a_branch_without_protection(archive: Archive) -> None:
    archive.github.protected = False
    with pytest.raises(publish.Refused, match="is not protected"):
        archive.run(add="100-1", prefer="100-1")


def test_the_refused_wheel_is_never_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(qualify, "DENIED", {qualify.sha(OLD)})
    with pytest.raises(publish.Refused, match="examined and refused"):
        publish.new_entry(_github(), "100-1", ENV)


@pytest.mark.parametrize(
    ("path", "content", "mode", "reason"),
    [
        (f"100-1/{qualify.WHEEL}", NEW, "100644", "not the one that was tested"),
        ("100-1/qualification.json", b"{}\n", "100644", "not the one that was written"),
        ("100-1/qualification.json", b"../200-2/x", "120000", "no regular file"),
        ("100-1/more.txt", b"", "100644", "other files"),
        ("notes.txt", b"", "100644", "other folders"),
    ],
    ids=["wheel", "record", "link", "more in an entry", "more beside the entries"],
)
def test_a_branch_that_somebody_changed_is_noticed(
    archive: Archive, path: str, content: bytes, mode: str, reason: str
) -> None:
    before, files = archive.tip, publish.new_entry(archive.github, "100-1", ENV)
    branch = publish.Branch(archive.folder.parent / "mine", archive.folder.as_uri())
    kept = branch.commit(before, files, "an entry\n") if branch.get() else ""
    spoiled = branch.commit(kept, {path: content}, "spoiled\n")
    if mode != "100644":
        blob = branch.git("hash-object", "-w", "--stdin", data=content).decode().strip()
        branch.git("update-index", "--cacheinfo", f"{mode},{blob},{path}")
        tree = branch.git("write-tree").decode().strip()
        spoiled = branch.git("commit-tree", tree, "-p", kept, data=b"spoiled").decode().strip()
    assert len(branch.files(kept)) == 3
    publish.check_kept(archive.github, branch, kept, "100-1")
    with pytest.raises(publish.Refused, match=reason):
        branch.files(spoiled)
        publish.check_kept(archive.github, branch, spoiled, "100-1")


def test_a_rollback_to_an_entry_whose_run_is_gone_is_refused(archive: Archive) -> None:
    archive.run(add="100-1", prefer="100-1")
    archive.run(add="200-2", prefer="200-2")
    del archive.github.runs["100"]
    with pytest.raises(KeyError):  # GitHub answers 404 there, which fetch() refuses
        archive.run(prefer="100-1")
    archive.github.add_run("100-1", OLD)
    archive.run(prefer="100-1")


def test_two_changes_at_once_do_not_overwrite_each_other(archive: Archive, tmp_path: Path) -> None:
    mine = publish.Branch(tmp_path / "mine", archive.folder.as_uri())
    before = mine.get()
    archive.run(add="100-1", prefer="100-1")
    after = archive.tip
    late = mine.commit(before, {"catalog.json": publish.write_catalog([], "")}, "late\n")
    with pytest.raises(publish.Refused, match="git push failed"):
        mine.push(late)
    assert archive.tip == after


@pytest.mark.parametrize(
    "data",
    [
        b"[]",
        b"{",
        b'{"active": []}',
        b'{"active": [], "preferred": "1-1"}',
        b'{"active": ["1-1"], "preferred": ""}',
        b'{"active": ["1-1", "1-2"], "preferred": "1-1"}',
        b'{"active": ["1-1", "1-1"], "preferred": "1-1"}',
        b'{"active": ["01-1"], "preferred": "01-1"}',
        b'{"active": ["1-1"], "preferred": "1-1", "more": 1}',
        b'{"active": ["1-1"], "active": ["2-1"], "preferred": "2-1"}',
        b'{"active": [], "preferred": ""}' + b" " * 16384,
    ],
)
def test_a_catalog_in_another_form_is_refused(data: bytes) -> None:
    with pytest.raises(publish.Refused):
        publish.read_catalog(data)


def test_the_archive_workflow_names_the_reviewed_files() -> None:
    """After a change to one of these three files: review it, then put its new checksum there."""
    import yaml  # type: ignore[import-untyped]

    pins = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["env"]
    assert {key: value for key, value in pins.items() if key.endswith("_SHA256")} == {
        "PUBLISHER_SHA256": qualify.sha(read(PUBLISHER)),
        "QUALIFIER_SHA256": qualify.sha(read(f"{FOLDER}/qualify.py")),
        "WORKFLOW_SHA256": qualify.sha(read(qualify.WORKFLOW)),
    }


def test_the_archive_workflow_writes_in_one_job_after_a_yes_and_has_no_checkout() -> None:
    import yaml

    flow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert list(flow[True]) == ["workflow_dispatch"]  # YAML reads `on` as true
    assert flow["permissions"] == {"contents": "read"}
    check, write = flow["jobs"].values()
    assert "environment" not in check and write["environment"] == "favur-archive"
    assert write["needs"] == ["check"]
    assert check["permissions"] == {"contents": "read", "actions": "read"}
    assert write["permissions"] == {"contents": "write", "actions": "read"}
    for job in (check, write):
        assert not [step for step in job["steps"] if "uses" in step]
    assert check["steps"][0] == write["steps"][0]
    commands = [job["steps"][-1]["run"].split()[-1] for job in (check, write)]
    assert commands == ["check", "write"]
