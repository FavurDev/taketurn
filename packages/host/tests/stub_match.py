"""A small match in turns, with no picture: three gardens want the same twelve plots. It moves on when a test says so."""

import base64
import hashlib
import io
import json
import zipfile

from taketurn_host.packages import ABOUT, ARCHIVE, MANIFEST
from tests.stub_page import StubPage

KIT = {
    "format": 1, "id": "plots", "name": "Plots", "version": "1.0", "mode": "live",
    "turn": {"number": "turn", "decide": {"path": "phase", "is": "plan"}, "left": "left", "scale": 0.1, "over": {"path": "phase", "is": "over"}},
    "guide": {"start": "guide/start.md", "rules": "guide/rules.md"},
    "playbook": {"voice": "A calm gardener", "words": [{"word": "Sap", "say": "sap, like map", "means": "what a turn costs"}],
                 "calls": ["Fern takes the last corner next turn"], "when": {"a quiet turn": "Say who is close."}},
}
FILES = {"guide/start.md": "Plant beside what you own.", "guide/rules.md": "Whoever has the most plots after four turns wins."}


def zipped(about: dict, files: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in {ABOUT: json.dumps(about), **files}.items():
            archive.writestr(name, data)
    return out.getvalue()


def offer(data: bytes, **manifest) -> dict:
    said = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest(), **manifest}
    return {MANIFEST: json.dumps(said), ARCHIVE: base64.b64encode(data).decode()}


class Plots(StubPage):
    actions = {"plant": {"about": "Take one plot", "args": {"plot": {"type": "integer"}}, "example": {"plot": 3}}}

    def __init__(self, port, kit=KIT, files=FILES, **more):
        self.phase, self.turn, self.owns = "plan", 1, {"you": 2, "Fern": 3, "Moss": 1}
        super().__init__(port, offers=offer(zipped(kit, files)) if kit else None, **more)

    def grow(self, **gains):
        """The turn ends: the gardens grow, and the next turn comes, or the end after four."""
        for who, much in gains.items():
            self.owns[who] += much
        self.turn, self.phase = self.turn + 1, "plan" if self.turn < 4 else "over"

    def _state(self):
        return {"phase": self.phase, "turn": self.turn, "left": 80, "owns": dict(self.owns), "me": "you", "sap": 5}
