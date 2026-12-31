"""The tests in parts: tests/parts.py"""

from pathlib import Path

from tests.parts import SECONDS, deal

FILES = {file.name for file in Path(__file__).parent.glob("test_*.py")}


def test_each_file_is_in_one_part():
    for parts in (1, 2, 3, 5):
        dealt = deal(FILES, parts)
        assert len(dealt) == parts and set().union(*dealt) == FILES and sum(map(len, dealt)) == len(FILES)


def test_it_names_no_file_that_is_gone():
    assert SECONDS.keys() <= FILES


def test_the_long_files_are_apart():
    first, second, third = deal(FILES - {"test_engine.py"}, 3)
    assert sum(len({"test_field.py", "test_programs.py", "test_webview.py"} & part) == 1 for part in (first, second, third)) >= 2
