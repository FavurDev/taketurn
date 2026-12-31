"""Runs the live tests against one wheel on a fresh Selkies desktop, writes the record of it, and checks both.

    python ci/selkies/qualification/qualify.py run --wheel dist/x.whl --python <CPython 3.13> --out out
    python ci/selkies/qualification/qualify.py record --out out --wheel dist/x.whl
    python ci/selkies/qualification/qualify.py witness

``run`` builds the desktop from ``base.txt`` and the overlay, installs the wheel in it by its checksum,
runs the live tests there and leaves ``facts.json`` in ``--out``: only what it has measured itself.
``record`` turns the facts and the variables of the GitHub job into ``qualification.json``. It refuses
when anything is missing, does not fit together, or did not pass. No option sets a value of the record.
``witness`` runs in a job of its own after the uploads. It downloads the two artifacts by their IDs and
checks them against GitHub and against the checksums in the name of its job. It never runs the wheel.

It guards against mistakes, not against someone who edits the files or this workflow: that a record is
real can be seen only at the run itself, on GitHub (.github/workflows/selkies.yml says what to compare).
Favur reviews this file and pins its checksum, so all that decides about a record is in here.
ci/selkies/archive/publish.py uses the same checks.

Pictures, films and logs of the desktop stay in the container, which is removed at the end. One film is
decoded in a temporary folder on this machine and deleted.

Stdlib only.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Mapping
from email.parser import BytesHeaderParser
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OVERLAY = "selkies-security.txt"
INSIDE = "/opt/qualify"
PYTHON = f"{INSIDE}/venv/bin/python"
PACKAGES = f"{INSIDE}/venv/lib/python3.13/site-packages"
LIVE_TESTS = ROOT / "tests" / "linux" / "test_selkies_live.py"
INSIDE_TESTS = ("TAKETURN_KEEP_FILM=/config/film.mp4", f"TAKETURN_TESTED_FROM={INSIDE}/venv/")
SETTINGS = {
    "PIXELFLUX_WAYLAND": "true",
    "PIXELFLUX_CU": "5000",
    # Selkies needs these two from version 2.3 on. An older one does not know them.
    "SELKIES_PELORUS": "true",
    "PIXELFLUX_RECORD_DIR": "/config/films",
    "SELKIES_MANUAL_WIDTH": "1920",
    "SELKIES_MANUAL_HEIGHT": "1080",
    "SELKIES_ENABLE_RESIZE": "false",
    "SELKIES_ENCODER": "x264enc",
    "NO_DECOR": "true",
}
# The tests without which a run proves nothing. All others have to pass too.
NEEDED = (
    "test_an_application_shows_and_records_exactly_what_it_was_sent",
    "test_two_sessions_work_side_by_side_without_a_single_stray_key",
    "test_a_window_that_was_replaced_gets_nothing",
    "test_focus_stolen_at_the_last_moment_is_reported_as_misdelivered",
    "test_a_click_right_after_the_start_never_reaches_the_window_below",
    "test_a_dialog_of_the_same_program_is_another_window",
    "test_a_window_that_comes_back_to_the_front_gets_its_clicks",
    "test_a_picture_is_whole_also_when_the_pointer_or_another_picture_is_in_it",
    "test_an_open_menu_is_in_the_picture_and_takes_a_click",
    "test_two_windows_that_look_the_same_are_told_apart",
    "test_a_broken_off_drag_leaves_nothing_down_and_nobody_waiting",
    "test_a_release_goes_to_where_the_press_went",
    "test_a_focus_that_the_desktop_gave_only_halfway_is_finished",
    "test_closing_ends_the_program_and_every_helper_it_started",
    "test_the_run_goes_on_after_an_unsupported_request",
    "test_the_doctor_reads_the_real_framebuffer",
    "test_a_sequence_is_recorded_as_h264_with_no_viewer_and_only_under_the_lease",
    "test_a_recording_stops_when_its_lease_ends",
    "test_the_tests_use_the_library_they_were_told_to_use",
)

# What Favur has agreed to. The ID stays with this repository when it gets another name.
REPOSITORY = "FavurDev/taketurn"
REPOSITORY_ID = "1374642496"
WORKFLOW = ".github/workflows/selkies.yml"
JOB = "Favur Selkies"
STEPS = ("Test installed wheel on Selkies", "Upload tested wheel", "Upload qualification")
SEAL = "Favur bytes"
SEAL_STEP = "Check artifacts"
VERSION = "1.0.0"
WHEEL = f"taketurn-{VERSION}-py3-none-any.whl"
RECORD = "qualification.json"
# Files that never qualify again, whatever a run says. Favur has examined the first one and refused it.
DENIED = frozenset({"0b05ad16046be6e268cd791e164004fffba2ab8191f8cf2899d2e348d560dc9d"})
MOST_BYTES = 4096
MOST_WHEEL = 32 << 20
MOST_JOBS = 100
NUMBER = r"[1-9][0-9]{0,18}"
COMMIT = r"[0-9a-f]{40}"
HASH = r"[0-9a-f]{64}"
FIELDS = {
    "source": COMMIT,
    "run": NUMBER,
    "attempt": NUMBER,
    "job": re.escape(JOB),
    "base": f"sha256:{HASH}",
    "version": re.escape(VERSION),
    "wheel": HASH,
    "overlay": HASH,
}


class Refused(SystemExit):
    """The run does not qualify, and this is why."""


def need(condition: object, reason: str) -> None:
    if not condition:
        raise Refused(f"not qualified: {reason}")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(path: Path) -> str:
    return sha(path.read_bytes())


def fits(pattern: str, value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Make a JSON object, and refuse one that names a field twice."""
    found = dict(pairs)
    need(len(found) == len(pairs), "a field is there twice")
    return found


def unzip(data: bytes) -> dict[str, bytes]:
    """Return the files of an archive. It may hold regular files with plain names, and nothing else."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            names = [one.filename for one in members]
            need(
                names and len(set(names)) == len(names), "an archive is empty or names a file twice"
            )
            need(sum(one.file_size for one in members) <= 4 * MOST_WHEEL, "an archive is too large")
            for one in members:
                parts = one.filename.split("/")
                plain = fits(r"[A-Za-z0-9_.+/-]+", one.orig_filename)
                need(plain and not {"", ".", ".."} & set(parts), "an archive has an unsafe name")
                kind = stat.S_IFMT(one.external_attr >> 16)
                need(kind in (0, stat.S_IFREG), "an archive has something that is no regular file")
                need(not one.flag_bits & 1, "an archive is encrypted")
            return {one.filename: archive.read(one) for one in members}
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError) as wrong:
        raise Refused(f"not qualified: an archive cannot be read: {wrong}") from None


def inspect_wheel(data: bytes, name: str) -> dict[str, bytes]:
    """Return the files of a wheel of TakeTurn that is whole and that nobody has refused."""
    need(len(data) <= MOST_WHEEL, "the wheel is too large")
    need(sha(data) not in DENIED, "this very wheel was examined and refused")
    named = re.fullmatch(r"taketurn-([0-9]+(?:\.[0-9]+)+)-py3-none-any\.whl", name)
    need(named, "the wheel has another name, or its version is not made of numbers alone")
    version = named[1]  # type: ignore[index]
    files, home = unzip(data), f"taketurn-{version}.dist-info/"
    need(all(one.startswith(("taketurn/", home)) for one in files), "the wheel has foreign files")
    need({home + one for one in ("METADATA", "WHEEL", "RECORD")} <= set(files), "no whole wheel")
    about = BytesHeaderParser().parsebytes(files[home + "METADATA"])
    need(about.get_all("Name") == ["taketurn"], "the wheel is another package")
    need(about.get_all("Version") == [version], "the wheel's name and its version differ")
    kind = BytesHeaderParser().parsebytes(files[home + "WHEEL"])
    need(kind.get_all("Tag") == ["py3-none-any"], "the wheel is for another Python")
    listed = {}
    for row in csv.reader(io.StringIO(files[home + "RECORD"].decode("utf-8"))):
        need(len(row) == 3 and row[0] not in listed, "the wheel's list of files is broken")
        listed[row[0]] = row[1]
    need(set(listed) == set(files), "the wheel's list names other files")
    for one, content in files.items():
        if one != home + "RECORD":
            sum_ = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
            need(listed[one] == f"sha256={sum_}", "a file in the wheel is not the listed one")
    return files


def check_installed(folder: Path, files: Mapping[str, bytes]) -> None:
    """Compare what pip has put into the desktop with the wheel, byte by byte."""
    found = {}
    for one in folder.rglob("*"):
        need(not one.is_symlink(), "a link was installed")
        if one.is_file():
            found[one.relative_to(folder).as_posix()] = one
    for name, content in files.items():
        if not name.endswith(".dist-info/RECORD"):  # pip writes its own
            need(
                name in found and found[name].read_bytes() == content, f"{name} is not the wheel's"
            )
    own = r"taketurn/(.+/)?__pycache__/[^/]+\.pyc|[^/]+\.dist-info/(INSTALLER|REQUESTED|direct_url\.json)"
    more = [name for name in found if name not in files and not re.fullmatch(own, name)]
    need(not more, f"files were installed that the wheel does not have: {more[:5]}")


def docker(*args: str, **options: Any) -> str:
    """Run docker and return what it says."""
    done = subprocess.run(
        ["docker", *args], capture_output=True, text=True, encoding="utf-8", **options
    )
    if done.returncode:
        raise Refused(f"docker {args[0]} failed: {(done.stderr or done.stdout)[-2000:]}")
    return done.stdout.strip()


def pull(reference: str) -> dict[str, Any]:
    """Return what docker knows about the base, after getting it when it is not there."""
    known = subprocess.run(["docker", "image", "inspect", reference], capture_output=True)
    if known.returncode:
        for left in (2, 1, 0):  # a registry says no now and then
            if subprocess.run(["docker", "pull", "--quiet", reference]).returncode == 0:
                break
            need(left, f"the base {reference} cannot be pulled")
            time.sleep(20)
    found: dict[str, Any] = json.loads(docker("image", "inspect", reference))[0]
    return found


def look_at_index(reference: str, platform: tuple[str, str]) -> dict[str, str]:
    """Ask the registry what is behind the base: the index, the image for this machine, and its config."""

    def raw(of: str) -> bytes:
        for left in (2, 1, 0):
            done = subprocess.run(
                ["docker", "buildx", "imagetools", "inspect", "--raw", of], capture_output=True
            )
            if done.returncode == 0:
                need(sha(done.stdout) == of.rpartition("@sha256:")[2], f"{of} is something else")
                break
            need(left, f"the registry does not show {of}")
            time.sleep(20)
        return done.stdout

    index = json.loads(raw(reference))
    need("index" in index["mediaType"] or "list" in index["mediaType"], "the base is no index")
    fitting = [
        one["digest"]
        for one in index["manifests"]
        if (one["platform"]["os"], one["platform"]["architecture"]) == platform
    ]
    need(len(fitting) == 1, "the base has no single image for this machine")
    repository = reference.partition("@")[0].rpartition(":")[0]
    manifest = json.loads(raw(f"{repository}@{fitting[0]}"))
    asked = reference.rpartition("@")[2]
    return {"index": asked, "manifest": fitting[0], "config": manifest["config"]["digest"]}


def build(base: str, wheel: Path, python: Path, tag: str) -> None:
    with tempfile.TemporaryDirectory(prefix="tt-qualify-") as folder:
        context = Path(folder)
        for name in ("Dockerfile", OVERLAY, "requirements.txt"):
            shutil.copyfile(HERE / name, context / name)
        (context / "wheel").mkdir()
        shutil.copyfile(wheel, context / "wheel" / wheel.name)
        (context / "wheel.txt").write_text(
            f"{INSIDE}/wheel/{wheel.name} --hash=sha256:{digest(wheel)}\n", encoding="utf-8"
        )
        shutil.copytree(python, context / "python", symlinks=True)
        subprocess.run(
            ["docker", "build", "--quiet", "--build-arg", f"BASE={base}", "-t", tag, folder],
            check=True,
        )


def as_user(name: str, *command: str) -> list[str]:
    """Return the docker command that runs something as the desktop's own user."""
    return [
        "exec",
        "-u",
        "abc",
        "-e",
        "XDG_RUNTIME_DIR=/config/.XDG",
        "-w",
        "/config",
        name,
        *command,
    ]


def wait_for_desktop(name: str, timeout_s: float = 180.0) -> dict[str, Any]:
    """Return the doctor's report, once it finds nothing wrong."""
    until, said = time.monotonic() + timeout_s, ""
    while time.monotonic() < until:
        done = subprocess.run(
            ["docker", *as_user(name, PYTHON, "-m", "taketurn", "doctor", "--json")],
            capture_output=True,
            text=True,
        )
        said = done.stdout or done.stderr
        if done.returncode == 0:
            report: dict[str, Any] = json.loads(done.stdout)
            return report
        time.sleep(2)
    raise Refused(f"the desktop did not come up in {timeout_s:.0f} s: {said[-2000:]}")


def read_results(path: Path) -> dict[str, str]:
    """Return each test with ``passed``, ``failed`` or ``skipped``."""
    found = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        kinds = {child.tag for child in case}
        state = "failed" if kinds & {"failure", "error"} else "passed"
        found[str(case.get("name"))] = "skipped" if "skipped" in kinds else state
    return found


def look_at_film(path: Path) -> dict[str, object]:
    """Decode the film with ffprobe and return its measures."""
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries"]
        + ["stream=codec_name,width,height,nb_read_frames", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    stream = json.loads(done.stdout)["streams"][0]
    return {
        "codec": stream["codec_name"],
        "width": stream["width"],
        "height": stream["height"],
        "frames": int(stream["nb_read_frames"]),
    }


def run(wheel: Path, python: Path, out: Path, base: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "facts.json").unlink(missing_ok=True)
    files = inspect_wheel(wheel.read_bytes(), wheel.name)
    name = f"taketurn-qualify-{uuid.uuid4().hex[:12]}"
    base_facts = pull(base)
    # A base without a digest is for trying things out. judge() refuses it.
    platform = (base_facts["Os"], base_facts["Architecture"])
    behind = look_at_index(base, platform) if "@" in base else {}
    build(base, wheel, python, name)
    settings = [part for key, value in SETTINGS.items() for part in ("-e", f"{key}={value}")]
    home = next(one for one in files if one.endswith(".dist-info/METADATA")).partition("/")[0]

    def installed() -> None:
        with tempfile.TemporaryDirectory(prefix="tt-qualify-") as folder:
            for one in ("taketurn", home):
                docker("cp", f"{name}:{PACKAGES}/{one}", folder)
            check_installed(Path(folder), files)

    try:
        # No port is opened. The password is for the page that nobody visits, and from Selkies 2.3 on
        # also for the list of windows. The token is for the pointer there.
        docker(
            *("run", "-d", "--name", name, "--shm-size", "1g"),
            *("--security-opt", "seccomp=unconfined", "-e", f"PASSWORD={uuid.uuid4().hex}"),
            *("-e", f"SELKIES_COMPUTER_USE_TOKEN={uuid.uuid4().hex}"),
            *settings,
            name,
        )
        doctor = wait_for_desktop(name)
        print(json.dumps(doctor, indent=1), flush=True)
        installed()
        docker("exec", name, "mkdir", "-p", f"{INSIDE}/tests")
        docker("cp", f"{ROOT / 'tests' / 'linux'}/.", f"{name}:{INSIDE}/tests")
        result = subprocess.run(
            [
                "docker",
                *as_user(name, "env", *INSIDE_TESTS, PYTHON, "-m", "pytest"),
                *("-q", "--noconftest", "-c", "/dev/null", "--rootdir", f"{INSIDE}/tests"),
                *(
                    "-p",
                    "no:cacheprovider",
                    "--import-mode=importlib",
                    "--tb=short",
                    "--durations=5",
                ),
                *("--basetemp=/tmp/live", "--junitxml=/tmp/result.xml"),
                f"{INSIDE}/tests/test_selkies_live.py",
            ],
            timeout=900,
        )
        installed()
        with tempfile.TemporaryDirectory(prefix="tt-qualify-") as folder:
            private = Path(folder)
            docker("cp", f"{name}:/tmp/result.xml", str(private / "result.xml"))
            tests = read_results(private / "result.xml")
            need(result.returncode == 0, f"the live tests ended with code {result.returncode}")
            docker("cp", f"{name}:/config/film.mp4", str(private / "film.mp4"))
            film = look_at_film(private / "film.mp4")
            docker("cp", f"{name}:{INSIDE}/{OVERLAY}", str(private / OVERLAY))
            docker("cp", f"{name}:{INSIDE}/wheel/{wheel.name}", str(private / wheel.name))
            overlay, inside = digest(private / OVERLAY), digest(private / wheel.name)
        versions = json.loads(
            docker(
                *as_user(name, PYTHON, "-I", "-c"),
                "import json, sys, PIL, taketurn; print(json.dumps({'python': sys.version.split()[0],"
                " 'taketurn': taketurn.__version__, 'pillow': PIL.__version__, 'file': taketurn.__file__}))",
            )
        )
        pins = docker("exec", name, "/lsiopy/bin/python3", "-I", "-m", "pip", "freeze").splitlines()
        image = json.loads(docker("image", "inspect", docker("inspect", "-f", "{{.Image}}", name)))[
            0
        ]
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        subprocess.run(["docker", "rmi", name], capture_output=True)
    facts = {
        "base": {
            "reference": base,
            "digests": base_facts["RepoDigests"],
            "image": base_facts["Id"],
            "behind": behind,
            "layers": base_facts["RootFS"]["Layers"],
        },
        "desktop_layers": image["RootFS"]["Layers"],
        "overlay": overlay,
        "overlay_installed": sorted(pins),
        "wheel": {"name": wheel.name, "sha256": digest(wheel), "sha256_in_desktop": inside},
        "versions": versions,
        "framebuffer": doctor["probes"]["framebuffer"],
        "backend": doctor["backend"],
        "film": film,
        "tests": tests,
    }
    (out / "facts.json").write_text(json.dumps(facts, indent=1), encoding="utf-8")
    print(f"{len(tests)} live tests passed with {wheel.name}, sha256 {digest(wheel)}")


def place(env: Mapping[str, str]) -> tuple[str, str, str]:
    """Return commit, run and attempt of a job that may export: on the protected main of this repository."""
    need(env.get("GITHUB_REPOSITORY") == REPOSITORY, f"this is not {REPOSITORY}")
    need(
        env.get("GITHUB_REPOSITORY_ID") == REPOSITORY_ID, "this is another repository of that name"
    )
    need(env.get("GITHUB_REF") == "refs/heads/main", "this is not the branch main")
    need(env.get("GITHUB_REF_TYPE") == "branch", "this is not a branch")
    need(
        env.get("GITHUB_REF_PROTECTED") == "true",
        "main is not protected. ci/selkies/archive/README.md says how to protect it",
    )
    need(env.get("GITHUB_EVENT_NAME") in {"push", "workflow_dispatch"}, "wrong kind of event")
    source, run, attempt = (
        env.get(f"GITHUB_{one}", "") for one in ("SHA", "RUN_ID", "RUN_ATTEMPT")
    )
    need(fits(COMMIT, source), "there is no full commit")
    need(fits(NUMBER, run), "there is no run ID")
    need(fits(NUMBER, attempt), "there is no attempt")
    workflow = f"{REPOSITORY}/{WORKFLOW}@refs/heads/main"
    need(env.get("GITHUB_WORKFLOW_REF") == workflow, "this is another workflow")
    need(env.get("GITHUB_WORKFLOW_SHA") == source, "the workflow is from another commit")
    need(env.get("CHECKED_OUT") == source, "another commit was checked out")
    return source, run, attempt


def judge(facts: dict[str, Any], env: Mapping[str, str]) -> dict[str, object]:
    """Return the record for a run that qualifies.

    Raises:
        Refused: If it does not.
    """
    source, number, attempt = place(env)

    tests = facts["tests"]
    need(all(state == "passed" for state in tests.values()), "a live test failed or was skipped")
    missing = [name for name in NEEDED if name not in tests]
    need(not missing, f"these live tests did not run: {missing}")
    ran = {name.partition("[")[0] for name in tests}
    written = set(re.findall(r"(?m)^def (test_\w+)\(", LIVE_TESTS.read_text(encoding="utf-8")))
    need(written <= ran, f"these live tests did not run: {sorted(written - ran)}")
    frame, film = facts["framebuffer"], facts["film"]
    need(facts["backend"] == "selkies-wayland", "another backend was used")
    need(frame["ok"] and (frame["width"], frame["height"]) == (1920, 1080), "wrong framebuffer")
    need(film["codec"] == "h264" and film["frames"] > 1, "the film is not H.264")
    need((film["width"], film["height"]) == (1920, 1080), "the film has the wrong size")

    base = facts["base"]
    digests = {one.rpartition("@")[2] for one in base["digests"]}
    asked = base["reference"].rpartition("@")[2]
    need(fits(FIELDS["base"], asked), "the base is not pinned by its digest")
    need(":ubunturesolute@" in base["reference"], "the base is not ubunturesolute")
    need(asked in digests, "the base in use has another digest")
    behind = base["behind"]
    need(behind.get("index") == asked, "the registry has another index")
    # Docker names an image by its config, or in its newer store by what was pulled
    need(base["image"] in behind.values(), "the image in use is not the one in the index")
    layers = base["layers"]
    need(
        layers and facts["desktop_layers"][: len(layers)] == layers, "the desktop has another base"
    )

    overlay = facts["overlay"]
    need(overlay == digest(HERE / OVERLAY), "the overlay in the desktop is another file")
    wanted = re.findall(
        r"(?m)^([a-z0-9-]+==[0-9.]+) ", (HERE / OVERLAY).read_text(encoding="utf-8")
    )
    installed = {one.lower() for one in facts["overlay_installed"]}
    need(wanted and set(wanted) <= installed, "the overlay is not installed in the desktop")

    wheel, versions = facts["wheel"], facts["versions"]
    need(wheel["name"] == WHEEL, f"the agreement with Favur is about {WHEEL}")
    need(wheel["sha256"] not in DENIED, "this very wheel was examined and refused")
    need(wheel["sha256"] == wheel["sha256_in_desktop"], "the desktop had another wheel")
    need(versions["taketurn"] == VERSION, "the wheel's name and its version differ")
    need(versions["file"].startswith(f"{INSIDE}/venv/"), "the tests did not use the wheel")
    need(versions["python"].startswith("3.13."), "this was not CPython 3.13")
    return {
        "source": source,
        "run": number,
        "attempt": attempt,
        "job": JOB,
        "passed": True,
        "base": asked,
        "version": VERSION,
        "wheel": wheel["sha256"],
        "overlay": overlay,
    }


def write_record(found: dict[str, object]) -> bytes:
    return (json.dumps(found, indent=2) + "\n").encode("utf-8")


def read_record(data: bytes) -> dict[str, Any]:
    """Return a record that is written exactly as ``write_record`` does it."""
    need(len(data) <= MOST_BYTES, "the record is too large")
    try:
        found = json.loads(data.decode("utf-8"), object_pairs_hook=once)
    except ValueError:
        raise Refused("not qualified: the record is no JSON") from None
    need(
        isinstance(found, dict) and set(found) == {*FIELDS, "passed"}, "the record has other fields"
    )
    need(found["passed"] is True, "the record does not say that it passed")
    for field, pattern in FIELDS.items():
        need(fits(pattern, found[field]), f"the record has a wrong {field}")
    need(write_record(found) == data, "the record is written in another way")
    return found  # type: ignore[no-any-return]


def head() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()


def record(out: Path, wheel: Path) -> None:
    facts = json.loads((out / "facts.json").read_text(encoding="utf-8"))
    found = judge(facts, {**os.environ, "CHECKED_OUT": head()})
    need(wheel.name == WHEEL and not wheel.is_symlink(), "the wheel to hand over has another name")
    need([one.name for one in wheel.parent.iterdir()] == [WHEEL], "more than one file was built")
    need(digest(wheel) == found["wheel"], "the wheel to hand over is not the one that was tested")
    inspect_wheel(wheel.read_bytes(), wheel.name)
    changed = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    need(not changed, f"files differ from the commit: {changed}")
    data = write_record(found)
    read_record(data)
    target = out / "record" / RECORD
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(data)
    print(data.decode())
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            file.write(f"record={sha(data)}\nwheel={found['wheel']}\nattempt={found['attempt']}\n")


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def fetch(url: str, headers: dict[str, str], most: int) -> tuple[bytes, str]:
    """Return the answer, or where it sends us. The token must not travel along, so nothing is followed."""
    for left in (2, 1, 0):
        try:
            asked = urllib.request.Request(url, headers={"User-Agent": "taketurn-ci", **headers})
            with urllib.request.build_opener(_Stay).open(asked, timeout=60) as answer:
                data = answer.read(most + 1)
            need(len(data) <= most, "an answer from GitHub is too large")
            return data, ""
        except urllib.error.HTTPError as wrong:
            if wrong.code in (301, 302, 303, 307, 308):
                return b"", str(wrong.headers.get("Location", ""))
            need(
                wrong.code >= 500 and left,
                f"GitHub answers {wrong.code} to {url.partition('?')[0]}",
            )
        except OSError as wrong:
            need(left, f"GitHub cannot be reached: {type(wrong).__name__}")
        time.sleep(5)
    raise AssertionError


class GitHub:
    """Reads this one repository."""

    def __init__(self, token: str) -> None:
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def json(self, path: str) -> Any:
        url = f"https://api.github.com/repos/{REPOSITORY}/{path}"
        return json.loads(fetch(url, self._headers, 4 << 20)[0], object_pairs_hook=once)

    def file(self, path: str, commit: str) -> bytes:
        url = f"https://api.github.com/repos/{REPOSITORY}/contents/{path}?ref={commit}"
        headers = {**self._headers, "Accept": "application/vnd.github.raw+json"}
        return fetch(url, headers, 1 << 20)[0]

    def archive(self, artifact: str) -> bytes:
        url = f"https://api.github.com/repos/{REPOSITORY}/actions/artifacts/{artifact}/zip"
        _, there = fetch(url, self._headers, 1 << 20)
        need(there.startswith("https://"), "GitHub does not say where the artifact is")
        return fetch(there, {}, MOST_WHEEL + (1 << 20))[0]


def check_run(github: GitHub, run: str, attempt: str, source: str | None = None) -> dict[str, Any]:
    """Return what GitHub says about a run, when it is the newest attempt of this workflow on main."""
    found: dict[str, Any] = github.json(f"actions/runs/{run}")
    need(found["id"] == int(run), "GitHub shows another run")
    need(found["run_attempt"] == int(attempt), "there is a newer attempt of this run")
    need(found["path"] == WORKFLOW, "this is a run of another workflow")
    need(found["event"] in {"push", "workflow_dispatch"}, "wrong kind of event")
    need(found["head_branch"] == "main", "this is not a run on main")
    for one in ("repository", "head_repository"):
        need(str(found[one]["id"]) == REPOSITORY_ID, "the run is from another repository")
        need(found[one]["full_name"] == REPOSITORY, "the run is from another repository")
    need(fits(COMMIT, found["head_sha"]), "the run has no full commit")
    need(source in (None, found["head_sha"]), "the run is from another commit")
    return found


def check_jobs(github: GitHub, run: dict[str, Any], seal: str | None) -> dict[str, Any]:
    """Return the job with the seal, when the run has only that and the live job, both of this attempt.

    ``seal`` is the name that a job has now, while it runs. Without it both jobs have to be finished.
    """
    path = f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page={MOST_JOBS}"
    found = github.json(path)
    jobs = found["jobs"]
    need(found["total_count"] == len(jobs) <= MOST_JOBS, "the list of jobs is not whole")
    live = [one for one in jobs if one["name"] == JOB]
    seals = [one for one in jobs if one["name"].startswith(f"{SEAL} ")]
    need(len(jobs) == 2 and len(live) == len(seals) == 1, "the run has other jobs than agreed")
    for one in jobs:
        need(one["run_id"] == run["id"], "a job is from another run")
        need(one["run_attempt"] == run["run_attempt"], "a job is from another attempt")
        need(one["head_sha"] == run["head_sha"], "a job is from another commit")
        # A partial rerun lists the old jobs under the new attempt. Only their start gives them away
        need(
            one["started_at"] and one["started_at"] >= run["run_started_at"],
            "a job was taken over from an earlier attempt. Choose Re-run all jobs",
        )
        if seal is None or one["name"] == JOB:
            need(
                (one["status"], one["conclusion"]) == ("completed", "success"), "a job did not pass"
            )
    need(seal in (None, seals[0]["name"]), "this job has another name")
    for name in STEPS:
        steps = [one for one in live[0]["steps"] if one["name"] == name]
        need(len(steps) == 1, f"the step {name} is not there once")
        passed = (steps[0]["status"], steps[0]["conclusion"]) == ("completed", "success")
        need(passed, f"the step {name} did not pass")
    return seals[0]  # type: ignore[no-any-return]


def get_artifact(github: GitHub, run: dict[str, Any], artifact: str, name: str, file: str) -> bytes:
    """Download an artifact by its ID and return its one file. GitHub's digest covers the whole archive."""
    need(fits(NUMBER, artifact), "there is no artifact ID")
    about = github.json(f"actions/artifacts/{artifact}")
    need(str(about["id"]) == artifact and about["name"] == name, f"{artifact} is not {name}")
    need(about["expired"] is False, f"{name} has expired")
    need(about["workflow_run"]["id"] == run["id"], f"{name} is from another run")
    need(about["workflow_run"]["head_sha"] == run["head_sha"], f"{name} is from another commit")
    need(str(about["workflow_run"]["repository_id"]) == REPOSITORY_ID, f"{name} is from elsewhere")
    need(about["created_at"] >= run["run_started_at"], f"{name} is from an earlier attempt")
    data = github.archive(artifact)
    need(about["digest"] == f"sha256:{sha(data)}", f"{name} is not what was uploaded")
    files = unzip(data)
    need(list(files) == [file], f"{name} has other files than {file}")
    return files[file]


def artifact_names(run: str, attempt: str) -> tuple[str, str]:
    return f"taketurn-wheel-{run}-{attempt}", f"favur-selkies-{run}-{attempt}"


def check_pair(
    github: GitHub, run: dict[str, Any], ids: tuple[str, str], sums: tuple[str, str]
) -> tuple[bytes, bytes]:
    """Return wheel and record from GitHub, when they are the files with these two checksums."""
    number, attempt = str(run["id"]), str(run["run_attempt"])
    names = artifact_names(number, attempt)
    need(ids[0] != ids[1], "both artifacts have the same ID")
    wheel = get_artifact(github, run, ids[0], names[0], WHEEL)
    proof = get_artifact(github, run, ids[1], names[1], RECORD)
    check_bytes(wheel, proof, sums, run)
    return wheel, proof


def check_bytes(wheel: bytes, proof: bytes, sums: tuple[str, str], run: dict[str, Any]) -> None:
    need(sha(wheel) == sums[0], "the wheel is not the one that was tested")
    need(sha(proof) == sums[1], "the record is not the one that was written")
    inspect_wheel(wheel, WHEEL)
    found = read_record(proof)
    need(found["wheel"] == sums[0], "the record is about another wheel")
    need(found["source"] == run["head_sha"], "the record is about another commit")
    need(found["run"] == str(run["id"]), "the record is about another run")
    need(found["attempt"] == str(run["run_attempt"]), "the record is about another attempt")


def check_inputs(proof: bytes, base: bytes, overlay: bytes) -> None:
    """Compare the record with the two files that its commit has in this folder."""
    found = read_record(proof)
    pinned = base.decode("utf-8").strip().rpartition("@")[2]
    need(found["base"] == pinned, "the record is about another base")
    need(found["overlay"] == sha(overlay), "the record is about another overlay")


def witness(env: Mapping[str, str], github: GitHub, pause: float = 3.0) -> None:
    """Check the two uploads of the job before, from outside. The name of this job is the seal on them."""
    source, number, attempt = place(env)
    need(env.get("LIVE_RESULT") == "success", "the live job did not pass")
    need(env.get("LIVE_ATTEMPT") == attempt, "the live job is from an earlier attempt")
    sums = env.get("WHEEL_SHA256", ""), env.get("RECORD_SHA256", "")
    need(fits(HASH, sums[0]) and fits(HASH, sums[1]), "the live job names no checksums")
    ids = env.get("WHEEL_ID", ""), env.get("RECORD_ID", "")
    need(fits(NUMBER, ids[0]) and fits(NUMBER, ids[1]), "an upload has no ID")
    run = check_run(github, number, attempt, source)
    seal = f"{SEAL} {sums[1]} {sums[0]}"
    for left in range(9, -1, -1):  # GitHub needs a moment until it shows a finished job as finished
        try:
            check_jobs(github, run, seal)
            break
        except Refused:
            if not left:
                raise
        time.sleep(pause)
    for artifact, given in zip(ids, ("WHEEL_ARCHIVE", "RECORD_ARCHIVE"), strict=True):
        told = env.get(given, "").removeprefix("sha256:")
        about = github.json(f"actions/artifacts/{artifact}")
        need(fits(HASH, told), "an upload has no digest")
        need(about["digest"] == f"sha256:{told}", "an artifact was replaced")
    _, proof = check_pair(github, run, ids, sums)
    check_inputs(proof, (HERE / "base.txt").read_bytes(), (HERE / OVERLAY).read_bytes())
    print(f"{seal}\nBoth files are the tested ones, in the artifacts {ids[0]} and {ids[1]}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=str(__doc__).splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("run")
    first.add_argument("--wheel", type=Path, required=True)
    first.add_argument(
        "--python", type=Path, required=True, help="folder of a CPython 3.13 for Linux"
    )
    first.add_argument("--out", type=Path, required=True)
    first.add_argument("--base", help="another base, to try it out; base.txt when omitted")
    second = commands.add_parser("record")
    second.add_argument("--out", type=Path, required=True)
    second.add_argument("--wheel", type=Path, required=True)
    commands.add_parser("witness")
    given = parser.parse_args()
    if given.command == "witness":
        witness({**os.environ, "CHECKED_OUT": head()}, GitHub(os.environ["GH_TOKEN"]))
        return
    if given.command == "record":
        record(given.out, given.wheel)
        return
    base = given.base or (HERE / "base.txt").read_text(encoding="utf-8").strip()
    run(given.wheel.resolve(strict=True), given.python.resolve(strict=True), given.out, base)


if __name__ == "__main__":
    sys.exit(main())
