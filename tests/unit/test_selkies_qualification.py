"""Tests of what the Selkies qualification may and may not write down."""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from tests.helpers.selkies_exports import SOURCE, ModelGitHub, make_wheel, pack

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "ci" / "selkies" / "qualification"
WORKFLOW = ROOT / ".github" / "workflows" / "selkies.yml"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("selkies_qualify", FOLDER / "qualify.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


qualify = _load()
BASE = (FOLDER / "base.txt").read_text(encoding="utf-8").strip()
ENV = {
    "GITHUB_REPOSITORY": "FavurDev/taketurn",
    "GITHUB_REPOSITORY_ID": "1374642496",
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_REF_TYPE": "branch",
    "GITHUB_REF_PROTECTED": "true",
    "GITHUB_EVENT_NAME": "push",
    "GITHUB_SHA": SOURCE,
    "GITHUB_WORKFLOW_REF": "FavurDev/taketurn/.github/workflows/selkies.yml@refs/heads/main",
    "GITHUB_WORKFLOW_SHA": SOURCE,
    "CHECKED_OUT": SOURCE,
    "GITHUB_RUN_ID": "123",
    "GITHUB_RUN_ATTEMPT": "2",
}
WRITTEN = re.findall(r"(?m)^def (test_\w+)", qualify.LIVE_TESTS.read_text(encoding="utf-8"))


REFUSED = "0b05ad16046be6e268cd791e164004fffba2ab8191f8cf2899d2e348d560dc9d"


def _facts() -> dict[str, Any]:
    pins = re.findall(r"(?m)^(\S+==\S+) ", (FOLDER / "selkies-security.txt").read_text())
    return {
        "base": {
            "reference": BASE,
            "digests": [f"x@{BASE.partition('@')[2]}"],
            "layers": ["1", "2"],
            "image": "sha256:" + "c" * 64,
            "behind": {
                "index": BASE.partition("@")[2],
                "manifest": "sha256:" + "d" * 64,
                "config": "sha256:" + "c" * 64,
            },
        },
        "desktop_layers": ["1", "2", "3"],
        "overlay": qualify.digest(FOLDER / "selkies-security.txt"),
        "overlay_installed": [*pins, "selkies==2.0.0"],
        "wheel": {
            "name": "taketurn-1.0.0-py3-none-any.whl",
            "sha256": "b" * 64,
            "sha256_in_desktop": "b" * 64,
        },
        "versions": {
            "python": "3.13.9",
            "taketurn": "1.0.0",
            "pillow": "13.0.0",
            "file": "/opt/qualify/venv/lib/python3.13/site-packages/taketurn/__init__.py",
        },
        "framebuffer": {"ok": True, "width": 1920, "height": 1080},
        "backend": "selkies-wayland",
        "film": {"codec": "h264", "width": 1920, "height": 1080, "frames": 30},
        "tests": dict.fromkeys([*WRITTEN, "test_more[1]"], "passed"),
    }


def test_the_record_has_exactly_the_agreed_fields() -> None:
    record = qualify.judge(_facts(), ENV)
    assert record == {
        "source": SOURCE,
        "run": "123",
        "attempt": "2",
        "job": "Favur Selkies",
        "passed": True,
        "base": BASE.partition("@")[2],
        "version": "1.0.0",
        "wheel": "b" * 64,
        "overlay": qualify.digest(FOLDER / "selkies-security.txt"),
    }
    data = qualify.write_record(record)
    assert len(data) < 4096 and b"\r" not in data
    assert qualify.read_record(data) == record


def _set(*path: str, to: object) -> Callable[[dict[str, Any]], None]:
    def change(facts: dict[str, Any]) -> None:
        for key in path[:-1]:
            facts = facts[key]
        facts[path[-1]] = to

    return change


@pytest.mark.parametrize(
    "change",
    [
        _set("tests", "test_more[1]", to="failed"),
        _set("tests", qualify.NEEDED[1], to="skipped"),
        lambda facts: facts["tests"].pop(qualify.NEEDED[1]),
        lambda facts: facts["tests"].pop("test_a_program_without_a_window_is_ended_again"),
        _set("backend", to="x11"),
        _set("framebuffer", "width", to=1280),
        _set("film", "codec", to="vp8"),
        _set("base", "digests", to=["x@sha256:" + "0" * 64]),
        _set("base", "reference", to="base:latest"),
        _set("base", "reference", to=BASE.replace("ubunturesolute", "debiantrixie")),
        _set("base", "behind", to={}),
        _set("base", "behind", "index", to="sha256:" + "0" * 64),
        _set("base", "image", to="sha256:" + "0" * 64),
        _set("desktop_layers", to=["9", "2", "3"]),
        _set("overlay", to="0" * 64),
        _set("overlay_installed", to=["pillow==12.3.0"]),
        _set("wheel", "sha256_in_desktop", to="0" * 64),
        _set("wheel", "name", to="taketurn-1.0.1-py3-none-any.whl"),
        lambda facts: facts["wheel"].update(
            dict.fromkeys(["sha256", "sha256_in_desktop"], REFUSED)
        ),
        _set("versions", "taketurn", to="1.0.1"),
        _set("versions", "file", to="/workspace/src/taketurn/__init__.py"),
        _set("versions", "python", to="3.14.1"),
    ],
)
def test_facts_that_do_not_fit_are_refused(change: Callable[[dict[str, Any]], None]) -> None:
    facts = copy.deepcopy(_facts())
    change(facts)
    with pytest.raises(qualify.Refused, match="not qualified"):
        qualify.judge(facts, ENV)


@pytest.mark.parametrize(
    "change",
    [
        {"GITHUB_REF": "refs/heads/other"},
        {"GITHUB_REF": "main"},
        {"GITHUB_REF": "refs/tags/main"},
        {"GITHUB_REF_TYPE": "tag"},
        {"GITHUB_REF_PROTECTED": "false"},
        {"GITHUB_REPOSITORY_ID": "1374642497"},
        {"GITHUB_WORKFLOW_REF": "FavurDev/taketurn/.github/workflows/ci.yml@refs/heads/main"},
        {"GITHUB_WORKFLOW_SHA": "b" * 40},
        {"GITHUB_SHA": "a" * 7},
        {"GITHUB_EVENT_NAME": "pull_request"},
        {"GITHUB_EVENT_NAME": "pull_request_target"},
        {"GITHUB_REPOSITORY": "someone/taketurn"},
        {"CHECKED_OUT": "b" * 40},
        {"GITHUB_RUN_ID": ""},
        {"GITHUB_RUN_ATTEMPT": "0"},
        {"GITHUB_RUN_ATTEMPT": "01"},
    ],
)
def test_a_run_elsewhere_is_refused(change: dict[str, str]) -> None:
    with pytest.raises(qualify.Refused, match="not qualified"):
        qualify.judge(_facts(), {**ENV, **change})
    with pytest.raises(qualify.Refused, match="not qualified"):
        qualify.witness({**_seen(), **change}, _github())


@pytest.fixture
def built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder with a built wheel, and beside it the facts of a run that tested it."""
    wheel = tmp_path / "dist" / qualify.WHEEL
    wheel.parent.mkdir()
    wheel.write_bytes(make_wheel())
    facts = _facts()
    facts["wheel"]["sha256"] = facts["wheel"]["sha256_in_desktop"] = qualify.digest(wheel)
    (tmp_path / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setattr(qualify, "head", lambda: SOURCE)
    monkeypatch.setattr(qualify.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout=""))
    return wheel


def test_the_tested_wheel_gets_a_record(tmp_path: Path, built: Path) -> None:
    qualify.record(tmp_path, built)
    data = (tmp_path / "record" / "qualification.json").read_bytes()
    assert qualify.read_record(data)["wheel"] == qualify.digest(built)
    assert (tmp_path / "output").read_text(encoding="utf-8").splitlines() == [
        f"record={qualify.sha(data)}",
        f"wheel={qualify.digest(built)}",
        "attempt=2",
    ]


def test_a_wheel_that_changed_after_the_test_gets_no_record(tmp_path: Path, built: Path) -> None:
    built.write_bytes(make_wheel(b"x = 2\n"))
    with pytest.raises(qualify.Refused, match="not the one that was tested"):
        qualify.record(tmp_path, built)
    assert not (tmp_path / "record").exists()
    assert not (tmp_path / "output").exists()


def test_a_second_built_file_gets_no_record(tmp_path: Path, built: Path) -> None:
    (built.parent / "taketurn-1.0.0.tar.gz").write_bytes(b"")
    with pytest.raises(qualify.Refused, match="more than one file"):
        qualify.record(tmp_path, built)


def test_the_refused_wheel_is_refused_by_its_checksum(monkeypatch: pytest.MonkeyPatch) -> None:
    assert REFUSED in qualify.DENIED
    wheel = make_wheel()
    qualify.inspect_wheel(wheel, qualify.WHEEL)
    monkeypatch.setattr(qualify, "DENIED", {qualify.sha(wheel)})
    with pytest.raises(qualify.Refused, match="examined and refused"):
        qualify.inspect_wheel(wheel, qualify.WHEEL)


@pytest.mark.parametrize(
    ("data", "name"),
    [
        (make_wheel(name="other"), qualify.WHEEL),
        (make_wheel(version="1.0.1"), qualify.WHEEL),
        (make_wheel(), "taketurn-1.0.1-py3-none-any.whl"),
        (make_wheel(), "taketurn-1.0.0rc1-py3-none-any.whl"),
        (make_wheel(unlisted=b""), qualify.WHEEL),
        (make_wheel().replace(b"x = 1", b"x = 2"), qualify.WHEEL),
        (make_wheel()[:-30], qualify.WHEEL),
        (pack({"taketurn/__init__.py": b""}), qualify.WHEEL),
        (pack({"../taketurn/__init__.py": b""}), qualify.WHEEL),
        (b"wheel", qualify.WHEEL),
    ],
    ids=[
        "another package",
        "another version inside",
        "another version in the name",
        "no plain version",
        "a file that is not listed",
        "a changed file",
        "cut off",
        "no metadata",
        "a path that leads out",
        "no archive",
    ],
)
def test_a_broken_or_foreign_wheel_is_refused(data: bytes, name: str) -> None:
    with pytest.raises(qualify.Refused, match="not qualified"):
        qualify.inspect_wheel(data, name)


def test_a_link_in_an_archive_is_refused() -> None:
    import io
    import zipfile

    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        link = zipfile.ZipInfo(qualify.WHEEL)
        link.external_attr = 0o120777 << 16
        archive.writestr(link, "/etc/passwd")
    with pytest.raises(qualify.Refused, match="no regular file"):
        qualify.unzip(data.getvalue())


def _install(folder: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = qualify.inspect_wheel(make_wheel(), qualify.WHEEL)
    more = {
        "taketurn/__pycache__/a.cpython-313.pyc": b"",
        "taketurn-1.0.0.dist-info/INSTALLER": b"pip",
    }
    for name, content in {**files, **more}.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
    return files


def test_what_pip_installed_is_compared_with_the_wheel(tmp_path: Path) -> None:
    files = _install(tmp_path)
    qualify.check_installed(tmp_path, files)
    (tmp_path / "taketurn" / "more.py").write_bytes(b"")
    with pytest.raises(qualify.Refused, match="does not have"):
        qualify.check_installed(tmp_path, files)
    (tmp_path / "taketurn" / "more.py").unlink()
    (tmp_path / "taketurn" / "__init__.py").write_bytes(b"x = 2\n")
    with pytest.raises(qualify.Refused, match="is not the wheel's"):
        qualify.check_installed(tmp_path, files)


def _github() -> ModelGitHub:
    """The run 123-2 at the moment when its second job looks: that job is not finished."""
    github = ModelGitHub(qualify)
    github.add_run("123-2", make_wheel())
    github.runs["123"].update(status="in_progress", conclusion=None)
    github.jobs["123"][1].update(status="in_progress", conclusion=None)
    return github


def _seen(github: ModelGitHub | None = None) -> dict[str, str]:
    """What the second job is given by the first one."""
    github = github or _github()
    _, record, wheel = github.jobs["123"][1]["name"].rsplit(" ", 2)
    return {
        **ENV,
        "LIVE_RESULT": "success",
        "LIVE_ATTEMPT": "2",
        "WHEEL_SHA256": wheel,
        "RECORD_SHA256": record,
        "WHEEL_ID": "123001",
        "WHEEL_ARCHIVE": github.artifacts["123001"]["digest"].partition(":")[2],
        "RECORD_ID": "123002",
        "RECORD_ARCHIVE": github.artifacts["123002"]["digest"].partition(":")[2],
    }


def test_the_second_job_finds_the_tested_bytes(capsys: pytest.CaptureFixture[str]) -> None:
    github = _github()
    qualify.witness(_seen(github), github, pause=0)
    assert github.jobs["123"][1]["name"] in capsys.readouterr().out


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"LIVE_RESULT": "skipped"}, "the live job did not pass"),
        ({"LIVE_ATTEMPT": "1"}, "earlier attempt"),
        ({"LIVE_ATTEMPT": ""}, "earlier attempt"),
        ({"WHEEL_SHA256": ""}, "no checksums"),
        ({"WHEEL_SHA256": "0" * 64}, "another name"),
        ({"WHEEL_ID": ""}, "has no ID"),
        ({"RECORD_ID": "123001"}, "replaced|same ID"),
        ({"WHEEL_ARCHIVE": ""}, "has no digest"),
        ({"RECORD_ARCHIVE": "0" * 64}, "was replaced"),
    ],
)
def test_the_second_job_refuses_missing_or_other_uploads(
    change: dict[str, str], reason: str
) -> None:
    with pytest.raises(qualify.Refused, match=reason):
        qualify.witness({**_seen(), **change}, _github(), pause=0)


def _job(index: int, **new: object) -> Callable[[ModelGitHub], None]:
    return lambda github: github.jobs["123"][index].update(new)


def _step(step_name: str, **new: object) -> Callable[[ModelGitHub], None]:
    def change(github: ModelGitHub) -> None:
        (step,) = [one for one in github.jobs["123"][0]["steps"] if one["name"] == step_name]
        step.update(new)

    return change


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_job(0, started_at="2027-01-01T10:00:00Z"), "Re-run all jobs"),
        (_job(0, conclusion="failure"), "did not pass"),
        (_job(0, head_sha="b" * 40), "another commit"),
        (_job(0, name="Another job"), "other jobs"),
        (lambda github: github.jobs["123"].append(github.jobs["123"][1]), "other jobs"),
        (_step("Test installed wheel on Selkies", conclusion="skipped"), "did not pass"),
        (_step("Upload tested wheel", conclusion="skipped"), "did not pass"),
        (_step("Upload qualification", name="Upload"), "not there once"),
        (lambda github: github.runs["123"].update(run_attempt=3), "newer attempt"),
        (lambda github: github.runs["123"].update(event="pull_request"), "wrong kind of event"),
        (lambda github: github.runs["123"]["head_repository"].update(id=5), "another repository"),
        (lambda github: github.artifacts["123001"].update(expired=True), "expired"),
        (
            lambda github: github.artifacts["123001"].update(created_at="2027-01-01T10:00:00Z"),
            "earlier attempt",
        ),
    ],
)
def test_the_second_job_refuses_a_run_that_github_shows_otherwise(
    change: Callable[[ModelGitHub], None], reason: str
) -> None:
    github = _github()
    change(github)
    with pytest.raises(qualify.Refused, match=reason):
        qualify.witness(_seen(), github, pause=0)


def test_the_second_job_waits_until_github_shows_the_first_one_as_finished() -> None:
    github, asked = _github(), []
    late, github.jobs["123"][0]["conclusion"] = "success", None

    class Slow(ModelGitHub):
        def json(self, path: str) -> Any:
            asked.append(path)
            if sum("/jobs" in one for one in asked) == 3:
                github.jobs["123"][0]["conclusion"] = late
            return github.json(path)

    qualify.witness(_seen(), _with(Slow(qualify), github), pause=0)
    assert sum("/jobs" in one for one in asked) == 3


def _with(slow: ModelGitHub, github: ModelGitHub) -> ModelGitHub:
    slow.archives = github.archives
    return slow


@pytest.mark.parametrize("name", ["base.txt", "selkies-security.txt"])
def test_a_record_of_another_base_or_overlay_is_refused(name: str) -> None:
    github = _github()
    proof = qualify.unzip(github.archives["123002"])["qualification.json"]
    files = {one: (FOLDER / one).read_bytes().replace(b"\r\n", b"\n") for one in INPUTS}
    qualify.check_inputs(proof, *files.values())
    files[name] = files[name].replace(b"sha256:", b"sha256:0", 1)
    with pytest.raises(qualify.Refused, match="about another"):
        qualify.check_inputs(proof, *files.values())


INPUTS = ("base.txt", "selkies-security.txt")


@pytest.mark.parametrize(
    "change",
    [
        lambda data: data.replace(b"\n", b"\r\n"),
        lambda data: data + b"\n",
        lambda data: data + b" " * 4096,
        lambda data: data.replace(b'"passed": true', b'"passed": 1'),
        lambda data: data.replace(b'"run": "123"', b'"run": 123'),
        lambda data: data.replace(b'"run": "123"', b'"run": "0123"'),
        lambda data: data.replace(b'"run": "123"', b'"run": "9",\n  "run": "123"'),
        lambda data: data.replace(b'"run": "123"', b'"more": "1",\n  "run": "123"'),
        lambda data: data.replace(b'"attempt": "2",\n  ', b""),
        lambda _data: b"[]",
        lambda _data: b"\xff",
    ],
)
def test_a_record_in_another_form_is_refused(change: Callable[[bytes], bytes]) -> None:
    data = qualify.write_record(qualify.judge(_facts(), ENV))
    with pytest.raises(qualify.Refused, match="not qualified"):
        qualify.read_record(change(data))


def test_the_token_does_not_follow_a_download_to_another_server() -> None:
    seen: list[tuple[str, str | None]] = []

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(302 if self.path == "/zip" else 200)
            self.send_header("Location", "https://example.test/file")
            self.end_headers()
            self.wfile.write(b"12345")

        def log_message(self, *_args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        site = f"http://127.0.0.1:{server.server_port}"
        token = {"Authorization": "Bearer x"}
        assert qualify.fetch(f"{site}/zip", token, 100) == (b"", "https://example.test/file")
        assert qualify.fetch(f"{site}/file", {}, 5) == (b"12345", "")
        with pytest.raises(qualify.Refused, match="too large"):
            qualify.fetch(f"{site}/file", {}, 4)
    finally:
        server.shutdown()
        server.server_close()
    assert seen[0] == ("/zip", "Bearer x")
    assert {one[1] for one in seen[1:]} == {None}


def test_every_needed_test_exists() -> None:
    text = (ROOT / "tests" / "linux" / "test_selkies_live.py").read_text(encoding="utf-8")
    missing = [name for name in qualify.NEEDED if f"def {name}(" not in text]
    assert missing == []


def test_the_overlay_is_the_file_that_the_request_names() -> None:
    assert qualify.digest(FOLDER / "selkies-security.txt") == (
        "64c596dc914152a13ba6b714e676eb5c7dbb7b7de53e2a24f7128928890f8581"
    )


def _workflow() -> dict[str, Any]:
    import yaml  # type: ignore[import-untyped]

    found: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return found


def test_no_other_job_has_a_name_that_favur_looks_for() -> None:
    import yaml

    names = []
    for one in sorted(WORKFLOW.parent.glob("*.yml")):
        jobs = yaml.safe_load(one.read_text(encoding="utf-8"))["jobs"]
        names += [job.get("name", key) for key, job in jobs.items()]
    assert names.count("Favur Selkies") == 1
    assert sum(name.startswith("Favur bytes ") for name in names) == 1


def test_the_workflow_has_the_jobs_and_steps_that_the_checks_look_for() -> None:
    live, seal = _workflow()["jobs"].values()
    assert live["name"] == qualify.JOB
    names = [step.get("name") for step in live["steps"]]
    assert [name for name in names if name in qualify.STEPS] == list(qualify.STEPS)
    outputs = "${{ needs.favur-selkies.outputs.%s }}"
    assert seal["name"] == f"{qualify.SEAL} {outputs % 'record'} {outputs % 'wheel'}"
    ids = f"{outputs % 'wheel-id'} {outputs % 'record-id'}"
    assert [s["name"] for s in seal["steps"] if "name" in s] == [f"{qualify.SEAL_STEP} {ids}"]
    assert seal["needs"] == ["favur-selkies"]


def test_the_live_test_always_runs_and_nothing_may_fail_quietly() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "continue-on-error" not in text
    assert "always()" not in text
    flow = _workflow()
    live, seal = flow["jobs"].values()
    assert "if" not in live and "strategy" not in live
    export = flow["env"]["EXPORT"].removeprefix("${{ ").removesuffix(" }}")
    assert seal["if"] == export
    assert "github.repository_id == '1374642496'" in export
    assert "github.ref == 'refs/heads/main'" in export
    guarded = [step["name"] for step in live["steps"] if "if" in step]
    assert guarded == ["Write the record", "Upload tested wheel", "Upload qualification"]
    assert all(step["if"] == "env.EXPORT == 'true'" for step in live["steps"] if "if" in step)


def test_only_the_wheel_and_the_record_leave_the_job() -> None:
    flow = _workflow()
    live, seal = flow["jobs"].values()
    uploads = [step for step in live["steps"] if "upload-artifact" in step.get("uses", "")]
    assert [step["with"] for step in uploads] == [
        {
            "name": f"{name}-${{{{ github.run_id }}}}-${{{{ github.run_attempt }}}}",
            "path": path,
            "if-no-files-found": "error",
            "overwrite": False,
        }
        for name, path in (
            ("taketurn-wheel", f"dist/{qualify.WHEEL}"),
            ("favur-selkies", "${{ runner.temp }}/out/record/qualification.json"),
        )
    ]
    assert not [step for step in seal["steps"] if "upload" in step.get("uses", "")]
    assert flow["permissions"] == {"contents": "read"} and "permissions" not in live
    assert seal["permissions"] == {"contents": "read", "actions": "read"}


def test_no_value_from_outside_is_written_into_a_command() -> None:
    import yaml

    for name in ("selkies.yml", "favur-archive.yml"):
        flow = yaml.safe_load((WORKFLOW.parent / name).read_text(encoding="utf-8"))
        for job in flow["jobs"].values():
            for step in job["steps"]:
                used = set(re.findall(r"\$\{\{(.*?)\}\}", step.get("run", "")))
                assert used <= {" steps.setup-python.outputs.python-path "}, (name, step)
