"""Opens every link of the built docs. Run it in docs-site after `mkdocs build --strict`:

    python check_links.py

Links inside the site must open, with their anchors. Outside links are fetched, and the ones that open only
after the launch are listed by name.
"""

import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlsplit

SITE = Path(__file__).parent / "site"
BASE = "/taketurn/"
OURS = (
    "https://taketurn.favur.dev/",
    "https://favurdev.github.io/taketurn/",
    "https://github.com/FavurDev/taketurn",
)


def opens(address: str) -> str:
    asking = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(asking, timeout=15) as answer:
            return str(answer.status)
    except urllib.error.HTTPError as error:
        return str(error.code)
    except OSError as error:
        return str(error)


def main() -> int:
    wrong, outside = [], {}
    pages = sorted(SITE.rglob("*.html"))
    for page in pages:
        for link in re.findall(r'(?:href|src)="([^"]+)"', page.read_text(encoding="utf-8")):
            link = link.replace("&amp;", "&")
            to = urlsplit(link)
            if to.scheme in ("http", "https"):
                outside.setdefault(link.split("#")[0], page.relative_to(SITE))
                continue
            if to.scheme:
                continue
            path = unquote(to.path)
            file = (
                SITE / path.removeprefix(BASE)
                if path.startswith("/")
                else (page.parent / path if path else page)
            )
            if file.is_dir():
                file /= "index.html"
            if not file.is_file():
                wrong.append(f"{page.relative_to(SITE)}: {link}")
            elif (
                to.fragment
                and file.suffix == ".html"
                and f'id="{unquote(to.fragment)}"' not in file.read_text(encoding="utf-8")
            ):
                wrong.append(f"{page.relative_to(SITE)}: {link} has no such anchor")
    later = []
    for link, page in sorted(outside.items()):
        if link.startswith(OURS):
            later.append(link)
        elif (said := opens(link)) != "200":
            wrong.append(f"{page}: {link} says {said}")
    print(f"{len(pages)} pages, {len(outside)} outside links.")
    print("These are ours, and open after the launch:", *later, sep="\n  ")
    if wrong:
        print("These do not open:", *wrong, sep="\n  ")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
