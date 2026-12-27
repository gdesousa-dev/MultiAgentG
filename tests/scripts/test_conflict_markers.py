"""No text file of the tree carries a merge conflict marker.

A conflict resolved by hand can leave its markers behind, and in a document nothing
else notices: no linter reads it and no test parses it.
"""

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

#: A marker is exactly seven signs, then a space or the end of the line. A longer
#: run is the underline of a title, not a marker.
MARKER = re.compile(rb"^(?:<{7}|={7}|>{7})(?: |\r?$)", re.MULTILINE)


def _marked_lines(data: bytes) -> list[int]:
    return [data.count(b"\n", 0, found.start()) + 1 for found in MARKER.finditer(data)]


def _tracked() -> list[str]:
    listed = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True
    ).stdout
    return [name.decode("utf-8") for name in listed.split(b"\0") if name]


def test_a_marker_is_found_and_an_underline_is_not() -> None:
    conflict = b"\n".join(
        [b"<" * 7 + b" HEAD", b"ours", b"=" * 7, b"theirs", b">" * 7 + b" branch", b""]
    )

    assert _marked_lines(conflict) == [1, 3, 5]
    assert _marked_lines(conflict.replace(b"\n", b"\r\n")) == [1, 3, 5]
    assert _marked_lines(b"Title\n" + b"=" * 22 + b"\n") == []


def test_no_tracked_text_file_carries_a_conflict_marker() -> None:
    marked = []
    for name in _tracked():
        path = REPO / name
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" not in data:
            marked += [f"{name}:{line}" for line in _marked_lines(data)]

    assert marked == []
