"""Adds the endpoint files to the wheel and to the source archive. They stand beside this folder, in packages/endpoint.

An unpacked source archive has nothing beside it, so it carries its own copy in endpoint/, and a wheel built there takes that one.

With TAKETURN_WINDOW=<folder> the wheel also gets the program of TakeTurn's own window from there, and is one for Windows on x64 alone.
pip takes that one on such a computer, and the plain one everywhere else. native/README.md says how to build the program.

With TAKETURN_DOWNLOADS=<file> both wheels get the list of the windows for Linux and macOS, which tools/pack_window.py makes.
"""

import os
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class Endpoints(BuildHookInterface):
    def initialize(self, version: str, build_data: dict) -> None:
        root = Path(self.root)
        home = next(one for one in (root / "endpoint", root.parent / "endpoint") if one.is_dir())
        to = "endpoint" if self.target_name == "sdist" else "taketurn_host/endpoints"
        build_data["force_include"].update({str(home / name): f"{to}/{name}" for name in self.config["endpoints"]})
        downloads = os.environ.get("TAKETURN_DOWNLOADS")
        if downloads and self.target_name == "wheel" and version == "standard":
            build_data["force_include"][str(Path(downloads).resolve(strict=True))] = "taketurn_host/native/downloads.json"
        window = os.environ.get("TAKETURN_WINDOW")
        if window and self.target_name == "wheel" and version == "standard":
            if missing := [name for name in self.config["window"] if not (Path(window) / name).is_file()]:
                raise FileNotFoundError(f"TAKETURN_WINDOW has no {', '.join(missing)}: {window}")
            build_data["force_include"].update({str(Path(window) / name): f"taketurn_host/native/{name}" for name in self.config["window"]})
            build_data["tag"] = "py3-none-win_amd64"
            build_data["pure_python"] = False
