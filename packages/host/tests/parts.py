"""The host's tests in parts, so that a runner for each has them done in minutes: pytest --part 1/3

A file stays whole. The longest ones are dealt out first, each to the part that has the least to do so far. So each file is in one part,
whatever is new or gone, and a new file needs no entry here. SECONDS only keeps the parts about as long as each other. The `--durations=8`
in suites.yml shows when it no longer does.
"""

# On the slowest of GitHub's free runners, in December 2026
SECONDS = {
    "test_field.py": 360,
    "test_programs.py": 190,
    "test_webview.py": 180,
    "test_lists.py": 80,
    "test_commands.py": 80,
    "test_watch.py": 70,
    "test_states.py": 60,
    "test_soak.py": 50,
    "test_window.py": 40,
    "test_helpful.py": 40,
    "test_connect.py": 30,
    "test_saved.py": 30,
    "test_export.py": 20,
}
UNKNOWN = 5


def deal(files: set[str], parts: int) -> list[set[str]]:
    dealt: list[set[str]] = [set() for _ in range(parts)]
    busy = [0] * parts
    for file in sorted(files, key=lambda file: (-SECONDS.get(file, UNKNOWN), file)):
        least = busy.index(min(busy))
        dealt[least].add(file)
        busy[least] += SECONDS.get(file, UNKNOWN)
    return dealt


def pytest_addoption(parser) -> None:
    parser.addoption("--part", metavar="N/M", help="only the Nth of M parts of the tests: tests/parts.py")


def pytest_collection_modifyitems(config, items: list) -> None:
    if not (part := config.getoption("--part")):
        return
    number, parts = map(int, part.split("/"))
    mine = deal({item.path.name for item in items}, parts)[number - 1]
    config.hook.pytest_deselected(items=[item for item in items if item.path.name not in mine])
    items[:] = [item for item in items if item.path.name in mine]
