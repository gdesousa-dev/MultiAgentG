"""What the two edit engines promise beyond `test_edit_patch.py` and `test_edit_replace.py`."""

from pathlib import Path

import pytest

from multiagentg.application.patching import (
    DEFAULT_FENCE,
    Commit,
    DiffError,
    apply_patch,
    apply_search_replace,
    find_original_update_blocks,
    find_similar_lines,
    process_patch,
    replace_most_similar_chunk,
    strip_quoted_wrapping,
)

BLOCK = "<<<<<<< SEARCH\nold\n=======\nnew\n>>>>>>> REPLACE\n"
ABCD = {"a": "one\ntwo\nthree\nfour\n"}


# ==================================================================== patches
class Files:
    """An in-memory tree that logs what the engine does to it."""

    def __init__(self, files: dict[str, str]) -> None:
        self.tree = dict(files)
        self.log: list[tuple[str, str]] = []

    def open(self, path: str) -> str:
        if path not in self.tree:
            raise FileNotFoundError(path)
        return self.tree[path]

    def write(self, path: str, content: str) -> None:
        self.tree[path] = content
        self.log.append(("write", path))

    def remove(self, path: str) -> None:
        del self.tree[path]
        self.log.append(("remove", path))


def _apply(files: dict[str, str], *lines: str) -> tuple[Files, int, Commit]:
    disk = Files(files)
    text = "\n".join(["*** Begin Patch", *lines, "*** End Patch"])
    message, fuzz, commit = process_patch(text, disk.open, disk.write, disk.remove)
    assert message == "Done!"
    return disk, fuzz, commit


def _refused(files: dict[str, str], text: str) -> str:
    disk = Files(files)
    with pytest.raises(DiffError) as error:
        process_patch(text, disk.open, disk.write, disk.remove)
    assert disk.log == []
    return str(error.value)


@pytest.mark.parametrize(
    ("hunk", "result", "fuzz"),
    [
        (["@@", "-two", "+2"], "one\n2\nthree\nfour\n", 0),
        ([" one", "-two", "+2"], "one\n2\nthree\nfour\n", 0),
        (["@@", "-two  ", "+2"], "one\n2\nthree\nfour\n", 1),
        (["@@", "-  two", "+2"], "one\n2\nthree\nfour\n", 100),
        (["@@", "-two", "+2", "*** End of File"], "one\n2\nthree\nfour\n", 10000),
        (["@@ two", "-three", "+3"], "one\ntwo\n3\nfour\n", 0),
        (["@@   two", "-three", "+3"], "one\ntwo\n3\nfour\n", 1),
        (["@@ not there", "-three", "+3"], "one\ntwo\n3\nfour\n", 0),
        (["@@", "+zero"], "zero\none\ntwo\nthree\nfour\n", 0),
        (
            ["@@", "-one", "-two", "+1", "+2", " three", "-four", "+4"],
            "1\n2\nthree\n4\n",
            0,
        ),
        (["@@", "-one", "+1", "@@", "-three", "+3"], "1\ntwo\n3\nfour\n", 0),
    ],
)
def test_an_update_places_its_hunks(hunk: list[str], result: str, fuzz: int):
    disk, measured, commit = _apply(ABCD, "*** Update File: a", *hunk)
    assert (disk.tree["a"], measured) == (result, fuzz)
    change = commit.changes["a"]
    assert (change.type, change.old_content, change.new_content) == (
        "update",
        ABCD["a"],
        result,
    )
    assert not change.move_path


@pytest.mark.parametrize(
    ("before", "after"), [("a\n", "a\nb\n"), ("a", "a\nb"), ("", "b\n")]
)
def test_lines_added_at_the_end_go_before_the_final_newline(before: str, after: str):
    disk, fuzz, _ = _apply(
        {"n": before}, "*** Update File: n", "@@", "+b", "*** End of File"
    )
    assert (disk.tree["n"], fuzz) == (after, 0)


def test_a_header_moves_the_search_past_its_line():
    files = {"a": "def f\n x\ndef g\n x\n"}
    disk, _, _ = _apply(files, "*** Update File: a", "@@ def g", "- x", "+ y")
    assert disk.tree["a"] == "def f\n x\ndef g\n y\n"


def test_without_a_header_the_first_match_wins():
    disk, _, _ = _apply({"a": "r\nq\nr\nq\n"}, "*** Update File: a", "@@", "-q", "+Q")
    assert disk.tree["a"] == "r\nQ\nr\nq\n"


def test_an_empty_line_of_a_hunk_is_empty_context():
    disk, fuzz, _ = _apply(
        {"a": "x\n\ny\n"}, "*** Update File: a", "@@", " x", "", "-y", "+z"
    )
    assert (disk.tree["a"], fuzz) == ("x\n\nz\n", 0)


def test_an_added_file_ends_where_its_last_line_ends():
    disk, _, commit = _apply({}, "*** Add File: n", "+a", "+", "+b")
    assert disk.tree == {"n": "a\n\nb"}
    change = commit.changes["n"]
    assert (change.type, change.old_content, change.new_content) == (
        "add",
        None,
        "a\n\nb",
    )


def test_adding_over_an_existing_file_replaces_it():
    disk, _, _ = _apply(ABCD, "*** Add File: a", "+z")
    assert disk.tree == {"a": "z"}


def test_a_move_without_hunks_renames():
    disk, _, commit = _apply(ABCD, "*** Update File: a", "*** Move to: d/b")
    assert disk.tree == {"d/b": ABCD["a"]}
    assert disk.log == [("write", "d/b"), ("remove", "a")]
    assert commit.changes["a"].move_path == "d/b"


def test_a_deletion_keeps_the_old_content_in_the_commit():
    disk, _, commit = _apply(ABCD, "*** Delete File: a")
    assert disk.tree == {}
    change = commit.changes["a"]
    assert (change.type, change.old_content, change.new_content) == (
        "delete",
        ABCD["a"],
        None,
    )


def test_the_changes_happen_in_the_order_of_the_patch():
    disk, _, commit = _apply(
        {"z": "z\n", "a": "a\n"},
        "*** Update File: z",
        "@@",
        "-z",
        "+Z",
        "*** Add File: m",
        "+m",
        "*** Delete File: a",
    )
    assert disk.log == [("write", "z"), ("write", "m"), ("remove", "a")]
    assert list(commit.changes) == ["z", "m", "a"]


def test_an_empty_patch_changes_nothing():
    disk, fuzz, commit = _apply(ABCD)
    assert (disk.log, fuzz, commit.changes) == ([], 0, {})


def test_space_after_the_end_marker_is_ignored():
    disk = Files(ABCD)
    text = "*** Begin Patch\n*** Delete File: a\n*** End Patch\n\n"
    process_patch(text, disk.open, disk.write, disk.remove)
    assert disk.tree == {}


@pytest.mark.parametrize(
    ("lines", "named"),
    [
        (["*** Add File: n", "no plus"], "no plus"),
        (["*** Update File: a", "@@", "?bad"], "?bad"),
        (["*** Update File: a", "@@", "*** Bogus"], "*** Bogus"),
        (["*** Rename File: a"], "*** Rename File: a"),
        (["*** Update File: a", "@@", " absent", "+x"], "absent"),
        (["*** Update File: a", "@@", "-three", "+3", "@@", "-one", "+1"], "one"),
        (["*** Update File: a", "@@"], ""),
        (["*** Update File: a", "@@", "-one", "*** Update File: a"], "a"),
        (["*** Delete File: a", "*** Add File: a", "+z"], "a"),
        (["*** Delete File: a", "*** Delete File: a"], "a"),
        (["*** Update File: a", "*** Move to: /abs", "@@", "-one"], "/abs"),
        (["*** Update File: a", "*** Move to: d/../../b", "@@", "-one"], "d/../../b"),
        (["*** Update File: gone", "@@", "-one"], "gone"),
        (["*** Add File: n", "+n", "*** Delete File: gone"], "gone"),
    ],
)
def test_a_wrong_patch_names_the_culprit_and_writes_nothing(
    lines: list[str], named: str
):
    message = _refused(ABCD, "\n".join(["*** Begin Patch", *lines, "*** End Patch"]))
    assert message and named in message


@pytest.mark.parametrize(
    "text",
    [
        "",
        " *** Begin Patch\n*** Delete File: a\n*** End Patch",
        "*** Begin Patch\n*** Delete File: a\n",
        "*** Begin Patch\n*** Delete File: a\n*** End Patch\ntrailing",
    ],
)
def test_a_patch_without_its_markers_is_refused(text: str):
    assert _refused(ABCD, text)


def test_a_patch_error_is_a_value_error():
    assert issubclass(DiffError, ValueError)


@pytest.mark.parametrize("own_path", ["a", "./a"])
def test_a_file_moved_onto_itself_is_only_updated(own_path: str):
    disk, _, commit = _apply(
        ABCD, "*** Update File: a", f"*** Move to: {own_path}", "@@", "-two", "+2"
    )
    assert disk.tree == {"a": "one\n2\nthree\nfour\n"}
    assert disk.log == [("write", "a")]
    assert not commit.changes["a"].move_path


def test_a_move_that_only_changes_the_case_keeps_the_file(tmp_path: Path):
    # On a case-insensitive disk both names are one file: nothing to remove.
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    patch = "*** Begin Patch\n*** Update File: a.txt\n*** Move to: A.txt\n*** End Patch"
    apply_patch(patch, tmp_path)
    assert [entry.name for entry in tmp_path.iterdir()] == ["A.txt"]
    assert (tmp_path / "A.txt").read_text(encoding="utf-8") == "one\n"


def test_a_path_outside_the_workspace_stops_the_whole_patch(tmp_path: Path):
    workspace = tmp_path / "w"
    workspace.mkdir()
    patch = (
        "*** Begin Patch\n*** Add File: first\n+x\n"
        "*** Add File: ../outside\n+y\n*** End Patch"
    )
    with pytest.raises(DiffError, match="escaping"):
        apply_patch(patch, workspace)
    assert list(workspace.iterdir()) == []


# ================================================================ search/replace
@pytest.mark.parametrize(
    ("whole", "search", "replace", "expected"),
    [
        # the last line gets its newline, whatever the three texts brought
        ("a\nb", "b", "B", "a\nB\n"),
        # only the first match changes
        ("a\na\n", "a\n", "b\n", "b\na\n"),
        # deleting lines
        ("a\nb\n", "a\n", "", "b\n"),
        # missing indentation: all of it, or a part common to every line
        ("  x\n  y\n", "x\ny\n", "X\n  Y\n", "  X\n    Y\n"),
        ("    x\n      y\n", "  x\n    y\n", "  X\n    Y\n", "    X\n      Y\n"),
        # excess indentation common to both blocks
        ("a\n", "  a\n", "  b\n", "b\n"),
        # blank lines do not count for the indentation and are not indented
        ("x\n  a\n\n  b\n", "a\n\nb\n", "c\n\nd\n", "x\n  c\n\n  d\n"),
        # one spurious blank line at the start of the search block
        ("a\nb\n", "\na\nb\n", "x\n", "x\n"),
        # elision: pieces between the dots change, the elided part stays
        ("a\nb\nc\nd\n", "a\n...\nd\n", "A\n...\nD\n", "A\nb\nc\nD\n"),
        ("a\nb\n", "a\n...\n", "A\n...\nz\n", "A\nb\nz\n"),
        ("a\nb\n", "a\n  ...\n", "A\n  ...\n", "A\nb\n"),
    ],
)
def test_a_block_that_fits(whole: str, search: str, replace: str, expected: str):
    assert replace_most_similar_chunk(whole, search, replace) == expected


@pytest.mark.parametrize(
    ("whole", "search", "replace"),
    [
        ("a\nb\nc\n", "a\nc\n", "z\n"),
        # indentation that differs from line to line
        ("  x\n    y\n", "x\ny\n", "z\n"),
        # nearly the same text is not the same text
        ("value = 10\n", "value = 11\n", "value = 12\n"),
        # an elided piece that is absent, repeated, or without its pair
        ("q\nb\n", "a\n...\nb\n", "a\nb\n"),
        ("q\nb\n", "a\n...\nb\n", "A\n...\nb\n"),
        ("a\na\nb\n", "a\n...\nb\n", "A\n...\nb\n"),
        ("a\nb\n", "a\n...\n", "A\n  ...\n"),
    ],
)
def test_a_block_that_does_not_fit(whole: str, search: str, replace: str):
    assert replace_most_similar_chunk(whole, search, replace) is None


def test_an_excess_that_the_replacement_does_not_share_is_no_match():
    whole, search = "x\ny\n", "  x\n  y\n"
    assert replace_most_similar_chunk(whole, search, "  X\n  Y\n") == "X\nY\n"
    assert replace_most_similar_chunk(whole, search, "  X\nY\n") is None


def test_deleting_the_whole_content_leaves_it_empty():
    assert replace_most_similar_chunk("a\n", "a\n", "") == ""
    assert apply_search_replace("a\n", "a\n", "") == ""


def test_an_empty_search_appends():
    assert apply_search_replace("t", "", "") == "t"
    assert apply_search_replace("t\n", " \n", "n") == "t\nn\n"


@pytest.mark.parametrize(
    ("text", "fname", "expected"),
    [
        ("", None, ""),
        ("x", None, "x\n"),
        ("```\nx\n```\n", None, "x\n"),
        ("```py\nx\n```\n", None, "x\n"),
        ("f.py\n```\nx\n```\n", "dir/f.py", "x\n"),
        ("# f.py\nx\n", "f.py", "x\n"),
        ("other.py\nx\n", "f.py", "other.py\nx\n"),
        ("```\nx\n", None, "```\nx\n"),
    ],
)
def test_the_wrapping_is_removed(text: str, fname: str | None, expected: str):
    assert strip_quoted_wrapping(text, fname) == expected


def test_the_wrapping_can_use_another_fence():
    text = "<s>\nx\n</s>\n"
    assert strip_quoted_wrapping(text, None, ("<s>", "</s>")) == "x\n"
    assert DEFAULT_FENCE == ("```", "```")


def _blocks(text: str, names: list[str] | None = None):
    return list(find_original_update_blocks(text, DEFAULT_FENCE, names))


@pytest.mark.parametrize(
    ("before", "names", "expected"),
    [
        ("x.py\n", None, "x.py"),
        ("x.py\n```python\n", None, "x.py"),
        ("```python\nx.py\n```\n```python\n", None, "x.py"),
        ("```x.py\n", None, "x.py"),
        ("### x.py\n", None, "x.py"),
        ("`x.py`\n", None, "x.py"),
        ("**x.py**\n", None, "x.py"),
        ("x.py:\n", None, "x.py"),
        ("Makefile\n", None, "Makefile"),
        # the names of the chat win: exact, by base name, then nearly equal
        ("x.py\n", ["src/x.py", "x.py"], "x.py"),
        ("x.py\n", ["src/x.py"], "src/x.py"),
        ("srcc/xx.py\n", ["src/xx.py"], "src/xx.py"),
        ("brand_new.py\n", ["src/xx.py"], "brand_new.py"),
    ],
)
def test_the_filename_of_a_block(before: str, names: list[str] | None, expected: str):
    assert _blocks(before + BLOCK, names) == [(expected, "old\n", "new\n")]


def test_a_block_without_filename_belongs_to_the_previous_file():
    assert _blocks("x.py\n" + BLOCK + "\n" + BLOCK) == [("x.py", "old\n", "new\n")] * 2


@pytest.mark.parametrize("between", ["", "```\n```python\n"])
def test_a_marker_line_is_never_the_name_of_a_block(between: str):
    assert (
        _blocks("x.py\n" + BLOCK + between + BLOCK) == [("x.py", "old\n", "new\n")] * 2
    )


def test_a_new_file_keeps_the_name_it_was_given():
    text = "new.py\n<<<<<<< SEARCH\n=======\nnew\n>>>>>>> REPLACE\n"
    assert _blocks(text, ["mew.py"]) == [("new.py", "", "new\n")]


@pytest.mark.parametrize("width", [5, 7, 9])
def test_the_markers_take_five_to_nine_signs(width: int):
    text = f"x.py\n{'<' * width} SEARCH\na\n{'=' * width}\nb\n{'>' * width} REPLACE\n"
    assert _blocks(text) == [("x.py", "a\n", "b\n")]


@pytest.mark.parametrize("width", [4, 10])
def test_other_widths_are_plain_text(width: int):
    text = f"x.py\n{'<' * width} SEARCH\na\n{'=' * width}\nb\n{'>' * width} REPLACE\n"
    assert _blocks(text) == []


def test_a_second_divider_closes_the_block():
    text = "x.py\n<<<<<<< SEARCH\na\n=======\nb\n=======\n"
    assert _blocks(text) == [("x.py", "a\n", "b\n")]


@pytest.mark.parametrize(
    "language", ["bash", "sh", "shell", "cmd", "batch", "powershell", "ps1", "zsh"]
)
def test_a_shell_fence_is_a_command(language: str):
    assert _blocks(f"text\n```{language}\nls\npwd\n```\n") == [(None, "ls\npwd\n")]


def test_a_shell_fence_around_a_block_is_the_block():
    assert _blocks("```sh\nx.py\n" + BLOCK + "```\n") == [("x.py", "old\n", "new\n")]


def test_another_fence_is_not_a_command():
    assert _blocks("```python\nprint()\n```\n") == []


@pytest.mark.parametrize(
    "text",
    [
        "a.py\n<<<<<<< SEARCH\nold\n>>>>>>> REPLACE\n=======\nnew\n>>>>>>> REPLACE\n",
        "a.py\n<<<<<<< SEARCH\nold\n=======\nnew\n<<<<<<< SEARCH\nmore\n",
    ],
)
def test_a_marker_in_the_wrong_part_is_an_error(text: str):
    with pytest.raises(ValueError, match="Expected `"):
        _blocks(text)


def test_the_good_blocks_come_out_before_the_error():
    blocks = find_original_update_blocks(
        "x.py\n" + BLOCK + "x.py\n<<<<<<< SEARCH\na\n=======\nb\n"
    )
    assert next(blocks) == ("x.py", "old\n", "new\n")
    with pytest.raises(ValueError, match="Expected `>>>>>>> REPLACE`") as error:
        next(blocks)
    # What was read so far comes first, so that the model sees where it stopped.
    assert str(error.value).startswith("x.py\n<<<<<<< SEARCH\nold\n")


def test_the_hint_adds_context_unless_both_ends_match():
    content = "".join(f"l{i}\n" for i in range(20))
    lines = content.splitlines()
    assert find_similar_lines("l8\nzz\nl10\n", content) == "l8\nl9\nl10"
    assert find_similar_lines("l7\nl8\nl9\nzz\n", content) == "\n".join(lines[1:15])
    assert find_similar_lines("l0\nl1\nl2\nzz\n", content) == "\n".join(lines[:9])


def test_the_hint_respects_its_threshold():
    content = "".join(f"l{i}\n" for i in range(20))
    assert find_similar_lines("l8\nzz\nl10\n", content, 0.9) == ""
    assert find_similar_lines("a\nb\n", "a\n") == ""
