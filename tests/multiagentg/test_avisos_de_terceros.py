"""Third-party notices: the product's own tree carries none, `vendor/` keeps its own.

No file under `src/multiagentg` is third-party code, so none opens with a holder's
header. What is redistributed lives in `vendor/`, and `THIRD_PARTY_NOTICES.md`
keeps the notices its licenses require.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NOTICES = REPO / "THIRD_PARTY_NOTICES.md"
SRC = REPO / "src" / "multiagentg"

#: The first lines of a file with third-party code: a copyright line or an SPDX tag,
#: after whatever opens a comment in Python, a tree-sitter query or a web asset.
HEADER = re.compile(r"^\s*(#|;+|//|/\*)\s*(Copyright\b|SPDX-)", re.IGNORECASE)


def _with_a_third_party_header(root: Path) -> list[str]:
    found = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        head = path.read_text(encoding="utf-8", errors="replace").splitlines()[:2]
        if any(HEADER.match(line) for line in head):
            found.append(path.relative_to(root).as_posix())
    return found


def test_the_header_is_recognised_where_there_is_one(tmp_path: Path) -> None:
    """Without this, the check below could pass on a pattern that matches nothing."""
    (tmp_path / "a.py").write_text("# Copyright (c) X. MIT.\n", encoding="utf-8")
    (tmp_path / "b.scm").write_text(
        "; SPDX-License-Identifier: MIT\n", encoding="utf-8"
    )
    (tmp_path / "c.py").write_text('"""Own code."""\n', encoding="utf-8")

    assert _with_a_third_party_header(tmp_path) == ["a.py", "b.scm"]


def test_no_file_of_the_product_has_a_third_party_header() -> None:
    assert _with_a_third_party_header(SRC) == []


def test_the_notices_keep_the_mit_license_of_vendor() -> None:
    text = NOTICES.read_text(encoding="utf-8")
    section = re.search(
        r"^## MIT License$(.*?)(?=^## )", text, re.MULTILINE | re.DOTALL
    )

    assert section is not None, "THIRD_PARTY_NOTICES.md lost its MIT section"
    assert "vendor/" in section[1]
    assert "Permission is hereby granted" in section[1]


def test_every_license_text_the_notices_point_at_is_in_the_tree() -> None:
    linked = re.findall(r"\]\((LICENSES/[^)]+)\)", NOTICES.read_text(encoding="utf-8"))

    assert linked
    assert [name for name in linked if not (REPO / name).is_file()] == []
