"""Around the MkDocs build: the library's guide comes in from docs/, and each page's own text goes beside it as .md."""

import re
from pathlib import Path

from mkdocs.exceptions import PluginError
from mkdocs.structure.files import File

REPO = Path(__file__).resolve().parent.parent
GITHUB = "https://github.com/FavurDev/taketurn/blob/main/"
FOLDER = "library"

# The pages of docs/ that this site shows, each with its line for search engines. They have one home, docs/.
LIBRARY = {
    "window": "Find a window with TakeTurn, attach to it, and send it real keys and clicks from Python.",
    "observe": "Take pictures of a game's window with TakeTurn, crop them, and find a cell of a grid.",
    "instrument": "Attach your game to a TakeTurn session, list its actions, call them, and read its values.",
    "instrumentation": "Connect a game to TakeTurn over MCP or TTIC, step by step, with every error code.",
    "sequence": "Record a list of clicks, keys and waits with TakeTurn, and play it in order.",
    "sessions": "Open, read and close TakeTurn sessions.",
    "runs": "List the runs TakeTurn saved, play one again, and compare two.",
    "regression": "Turn a saved TakeTurn run into a pytest test.",
    "media": "Turn a saved TakeTurn run into an animated picture for a README or a post.",
    "api": "Every public name in the TakeTurn library, and its commands.",
    "platform": "Where TakeTurn runs, and what it needs on each system.",
    "troubleshooting": "TakeTurn's common error codes, and how to fix each one.",
}


def on_files(files, config):
    for name, about in LIBRARY.items():
        text = (REPO / "docs" / f"{name}.md").read_text(encoding="utf-8")
        page = f"---\ndescription: {about}\n---\n\n{_links(text, name)}"
        files.append(File.generated(config, f"{FOLDER}/{name}.md", content=page))
    return files


def _links(text: str, name: str) -> str:
    """A link to a page that is not on this site goes to the file on GitHub."""

    def to(found: re.Match) -> str:
        path, hash_, anchor = found[1].partition("#")
        if not path or "://" in path or path.removesuffix(".md") in LIBRARY:
            return found[0]
        file = (REPO / "docs" / path).resolve()
        if not file.exists():
            raise PluginError(f"docs/{name}.md links to {path}, and there is no such file")
        return f"]({GITHUB}{file.relative_to(REPO).as_posix()}{hash_}{anchor})"

    return re.sub(r"\]\(([^)\s]+)\)", to, text)


def on_page_content(html, **_):
    # A moving picture stands still for a reader who asked their system for less motion.
    # assets/stills has one frame of each.
    return re.sub(
        r'<img [^>]*src="([^"]*assets/)pictures/([^"]+)"[^>]*>',
        r'<picture><source media="(prefers-reduced-motion: reduce)" srcset="\1stills/\2">\g<0></picture>',
        html,
    )


def on_page_markdown(markdown, page, config, **_):
    # MkDocs does not serve .md files, and llms.txt links to them. The description stays in the page's head.
    TEXTS[page.file.src_uri] = markdown.lstrip()


TEXTS: dict[str, str] = {}


def on_post_build(config):
    site = Path(config.site_dir)
    for name, text in TEXTS.items():
        (site / name).parent.mkdir(exist_ok=True)
        (site / name).write_text(text, encoding="utf-8", newline="\n")
