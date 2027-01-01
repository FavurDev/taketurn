# The docs site

This is <https://favurdev.github.io/taketurn/>, built with MkDocs.

- `docs/` here has the pages about playing a game with an agent.
- The pages about the Python library come from the repo's own `docs/` folder. The list is `LIBRARY` in `hooks.py`.
- `example/` is Rink, the tiny game that the pages use.

```bash
cd docs-site
python -m venv .venv
.venv/Scripts/activate        # on Mac and Linux: source .venv/bin/activate
pip install -r requirements.txt
mkdocs serve
```

Before a pull request, run `mkdocs build --strict`, then `python check_links.py`. `.github/workflows/docs.yml` runs both,
and publishes the site when a change lands on `main`.
