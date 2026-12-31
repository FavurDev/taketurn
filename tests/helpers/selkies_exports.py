"""A model of what GitHub says about an export of the Selkies qualification.

It answers with the fields that GitHub really has. A test changes ``runs``, ``jobs`` or ``artifacts``
to see that a wrong answer is refused. That GitHub gives these answers can only a real run show.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import re
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FOLDER = "ci/selkies/qualification"
SOURCE = "a" * 40
STARTED = "2027-01-02T10:00:00Z"


def read(path: str) -> bytes:
    """Return a file as git has it, also on Windows."""
    return (ROOT / path).read_bytes().replace(b"\r\n", b"\n")


def pack(files: dict[str, bytes]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return data.getvalue()


def make_wheel(
    code: bytes = b"x = 1\n", *, name: str = "taketurn", version: str = "1.0.0", **more: bytes
) -> bytes:
    home = f"{'taketurn'}-{version}.dist-info/"
    files = {
        "taketurn/__init__.py": code,
        home + "METADATA": f"Metadata-Version: 2.3\nName: {name}\nVersion: {version}\n".encode(),
        home + "WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    rows = []
    for one, content in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
        rows.append(f"{one},sha256={digest},{len(content)}\n")
    files[home + "RECORD"] = "".join([*rows, f"{home}RECORD,,\n"]).encode()
    files.update({f"taketurn/{key}.py": content for key, content in more.items()})
    return pack(files)


class ModelGitHub:
    """One repository with finished runs. Each run has its two jobs and its two artifacts."""

    def __init__(self, qualify: ModuleType) -> None:
        self.qualify = qualify
        self.runs: dict[str, dict[str, Any]] = {}
        self.jobs: dict[str, list[dict[str, Any]]] = {}
        self.artifacts: dict[str, dict[str, Any]] = {}
        self.archives: dict[str, bytes] = {}
        self.files = {
            path: read(path)
            for path in (
                qualify.WORKFLOW,
                f"{FOLDER}/qualify.py",
                f"{FOLDER}/base.txt",
                f"{FOLDER}/{qualify.OVERLAY}",
            )
        }
        self.tags: list[str] = []
        self.compared = "ahead"
        self.protected = True

    def add_run(self, key: str, wheel: bytes) -> tuple[str, str]:
        """Add a run that passed, and return the IDs of its artifacts."""
        q = self.qualify
        number, attempt = key.split("-")
        record = {
            "source": SOURCE,
            "run": number,
            "attempt": attempt,
            "job": q.JOB,
            "passed": True,
            "base": self.files[f"{FOLDER}/base.txt"].decode().strip().partition("@")[2],
            "version": q.VERSION,
            "wheel": q.sha(wheel),
            "overlay": q.sha(self.files[f"{FOLDER}/{q.OVERLAY}"]),
        }
        proof = q.write_record(record)
        here = {"id": int(q.REPOSITORY_ID), "full_name": q.REPOSITORY}
        done = {"status": "completed", "conclusion": "success"}
        self.runs[number] = {
            "id": int(number),
            "run_attempt": int(attempt),
            "path": q.WORKFLOW,
            "event": "push",
            "head_branch": "main",
            "head_sha": SOURCE,
            "repository": dict(here),
            "head_repository": dict(here),
            "run_started_at": STARTED,
            **done,
        }
        ids = str(int(number) * 1000 + 1), str(int(number) * 1000 + 2)
        for one, name, file, content in zip(
            ids, q.artifact_names(number, attempt), (q.WHEEL, q.RECORD), (wheel, proof), strict=True
        ):
            self.artifacts[one] = {
                "id": int(one),
                "name": name,
                "expired": False,
                "created_at": "2027-01-02T10:05:00Z",
                "workflow_run": {
                    "id": int(number),
                    "head_sha": SOURCE,
                    "repository_id": int(q.REPOSITORY_ID),
                },
            }
            self.put(one, pack({file: content}))
        job = {
            "run_id": int(number),
            "run_attempt": int(attempt),
            "head_sha": SOURCE,
            "started_at": "2027-01-02T10:00:09Z",
            **done,
        }
        steps = [{"name": name, **done} for name in ("Set up job", *q.STEPS)]
        checked = [{"name": f"{q.SEAL_STEP} {ids[0]} {ids[1]}", **done}]
        self.jobs[number] = [
            {**job, "name": q.JOB, "steps": steps},
            {**job, "name": f"{q.SEAL} {q.sha(proof)} {q.sha(wheel)}", "steps": checked},
        ]
        return ids

    def put(self, artifact: str, data: bytes) -> None:
        """Replace an archive as GitHub would: its own digest fits again."""
        self.archives[artifact] = data
        self.artifacts[artifact]["digest"] = "sha256:" + self.qualify.sha(data)

    def json(self, path: str) -> Any:
        return copy.deepcopy(self._json(path))

    def _json(self, path: str) -> Any:
        if found := re.fullmatch(r"actions/runs/(\d+)", path):
            return self.runs[found[1]]
        if found := re.fullmatch(r"actions/runs/(\d+)/attempts/(\d+)/jobs\?per_page=100", path):
            assert int(found[2]) == self.runs[found[1]]["run_attempt"]
            jobs = self.jobs[found[1]]
            return {"total_count": len(jobs), "jobs": jobs}
        if found := re.fullmatch(r"actions/artifacts/(\d+)", path):
            return self.artifacts[found[1]]
        if path == "git/matching-refs/tags/main":
            return [{"ref": one} for one in self.tags]
        if path == f"compare/{SOURCE}...refs/heads/main?per_page=1":
            return {"status": self.compared}
        if path == "branches/favur-qualified":
            return {"protected": self.protected}
        raise AssertionError(path)

    def file(self, path: str, commit: str) -> bytes:
        assert commit == SOURCE
        return self.files[path]

    def archive(self, artifact: str) -> bytes:
        return self.archives[artifact]
