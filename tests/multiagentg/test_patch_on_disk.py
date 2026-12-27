"""A patch on a real folder: all of it or nothing, and nobody's work lost (spec 041).

`patch.py` computes a change and `disk.py` carries it out. These are the promises of
the second one: a patch that cannot be finished leaves the folder as it was (C-02),
two sections never share a file (C-03), and links and line ends survive (C-07).
"""

import os
from pathlib import Path

import pytest

from multiagentg.application.patching import DiffError, apply_patch, process_patch

ON_WINDOWS = os.name == "nt"


def _patch(*lines: str) -> str:
    return "\n".join(["*** Begin Patch", *lines, "*** End Patch"])


def _tree(folder: Path) -> dict[str, bytes | None]:
    """Every entry below the folder, with the content of the files."""
    return {
        entry.relative_to(folder).as_posix(): entry.read_bytes()
        if entry.is_file()
        else None
        for entry in sorted(folder.rglob("*"))
    }


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    for name in ("a", "b", "k"):
        (tmp_path / name).write_bytes(f"{name}1\n{name}2\n".encode())
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "inside").write_bytes(b"in\n")
    return tmp_path


def _refused(folder: Path, *lines: str) -> str:
    before = _tree(folder)
    with pytest.raises(DiffError) as error:
        apply_patch(_patch(*lines), folder)
    assert _tree(folder) == before
    return str(error.value)


# --- C-02: a patch that cannot be finished leaves nothing behind -------------


@pytest.mark.parametrize(
    ("lines", "named"),
    [
        (["*** Add File: x", "+1", "*** Add File: x/y", "+2"], "x"),
        (["*** Add File: x/y", "+2", "*** Add File: x", "+1"], "x"),
        (["*** Add File: x", "+1", "*** Add File: d", "+2"], "d"),
        (["*** Add File: x", "+1", "*** Add File: a/y", "+2"], "a/y"),
        (["*** Delete File: k", "*** Add File: n", "+\ud800"], "n"),
        (["*** Delete File: k", "*** Update File: a", "*** Move to: d"], "d"),
        (["*** Add File: x", "+1", "*** Delete File: d"], "d"),
    ],
)
def test_what_cannot_be_written_is_refused_before_the_first_write(
    folder: Path, lines: list[str], named: str
):
    assert named in _refused(folder, *lines)


def test_a_read_only_file_stops_the_whole_patch(folder: Path):
    (folder / "a").chmod(0o444)
    if os.access(folder / "a", os.W_OK):
        # The superuser may write it: then the patch is simply applied.
        apply_patch(_patch("*** Update File: a", "@@", "-a1", "+A1"), folder)
        assert (folder / "a").read_bytes() == b"A1\na2\n"
        return
    message = _refused(
        folder, "*** Delete File: k", "*** Update File: a", "@@", "-a1", "+A1"
    )
    assert "read-only" in message


def test_a_file_that_is_not_text_is_refused(folder: Path):
    (folder / "raw").write_bytes(b"\xff\xfe\x00")
    message = _refused(folder, "*** Add File: x", "+1", "*** Delete File: raw")
    assert "raw" in message


EVERY_KIND = (
    "*** Update File: a",
    "@@",
    "-a1",
    "+A1",
    "*** Delete File: k",
    "*** Add File: new/deep/n",
    "+n",
    "*** Update File: d/inside",
    "*** Move to: moved",
    "*** Add File: last",
    "+z",
)


def _fail_on(monkeypatch: pytest.MonkeyPatch, method: str, name: str) -> None:
    """The disk fails once for that name; a write leaves the file half written."""
    genuine = getattr(Path, method)
    failed: list[Path] = []

    def failing(self: Path, *args: bytes, **options: bool) -> object:
        if self.name != name or failed:
            return genuine(self, *args, **options)
        failed.append(self)
        if method == "write_bytes":
            genuine(self, args[0][:1])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, method, failing)


@pytest.mark.parametrize(
    ("method", "name"),
    [
        ("write_bytes", "a"),
        ("write_bytes", "n"),
        ("write_bytes", "moved"),
        ("write_bytes", "last"),
        ("unlink", "k"),
        ("unlink", "inside"),
        ("mkdir", "deep"),
    ],
)
def test_a_disk_that_fails_in_the_middle_leaves_the_folder_as_it_was(
    folder: Path, monkeypatch: pytest.MonkeyPatch, method: str, name: str
):
    before = _tree(folder)
    _fail_on(monkeypatch, method, name)
    with pytest.raises(DiffError, match="No space left") as error:
        apply_patch(_patch(*EVERY_KIND), folder)
    assert "as it was" in str(error.value)
    assert _tree(folder) == before


def test_what_cannot_be_put_back_is_named(
    folder: Path, monkeypatch: pytest.MonkeyPatch
):
    # The disk accepts nothing more after the second write: `a` stays changed.
    genuine, writes = Path.write_bytes, []

    def failing(self: Path, data: bytes) -> int:
        writes.append(self.name)
        if len(writes) > 1:
            raise OSError(5, "Input/output error")
        return genuine(self, data)

    monkeypatch.setattr(Path, "write_bytes", failing)
    with pytest.raises(DiffError, match=r"could not be put back.*a") as error:
        apply_patch(
            _patch("*** Update File: a", "@@", "-a1", "+A1", "*** Add File: n", "+n"),
            folder,
        )
    assert "as it was" not in str(error.value)
    assert not (folder / "n").exists()


def test_every_kind_of_change_together(folder: Path):
    apply_patch(_patch(*EVERY_KIND), folder)
    assert _tree(folder) == {
        "a": b"A1\na2\n",
        "b": b"b1\nb2\n",
        "d": None,
        "last": b"z",
        "moved": b"in\n",
        "new": None,
        "new/deep": None,
        "new/deep/n": b"n",
    }


# --- C-03: two sections never share a file -----------------------------------

SWAP = "*** Update File: a|*** Move to: b|*** Update File: b|*** Move to: "
EDIT_A = "*** Update File: a|@@|-a1|+A1|"
SHARED = {
    "swap": f"{SWAP}a",
    "chain": f"{SWAP}c",
    "same destination": "*** Update File: a|*** Move to: c|"
    "*** Update File: b|*** Move to: c",
    "destination added": "*** Add File: c|+1|*** Update File: a|*** Move to: c",
    "source deleted": "*** Update File: a|*** Move to: c|*** Delete File: ./a",
    "two spellings": f"{EDIT_A}*** Update File: ./a|@@|-a2|+A2",
    "through a folder": f"{EDIT_A}*** Update File: d/../a|@@|-a2|+A2",
}


@pytest.mark.parametrize("lines", SHARED.values(), ids=SHARED)
def test_two_sections_on_one_file_are_refused(folder: Path, lines: str):
    _refused(folder, *lines.split("|"))


@pytest.mark.parametrize("lines", SHARED.values(), ids=SHARED)
def test_the_engine_alone_refuses_them_too(lines: str):
    files = {name: f"{name}1\n{name}2\n" for name in ("a", "b", "./a", "d/../a")}
    done: list[str] = []
    with pytest.raises(DiffError, match="twice"):
        process_patch(
            _patch(*lines.split("|")),
            files.__getitem__,
            lambda path, _: done.append(path),
            done.append,
        )
    assert done == []


def test_one_file_with_two_names_is_one_file(folder: Path):
    os.link(folder / "a", folder / "twin")
    message = _refused(
        folder,
        "*** Update File: a",
        *("@@", "-a1", "+A1"),
        "*** Update File: twin",
        *("@@", "-a2", "+A2"),
    )
    assert "one file" in message


def test_names_that_differ_in_case_are_one_file_where_the_disk_says_so(folder: Path):
    lines = ("*** Update File: a", "@@", "-a1", "+A1", "*** Add File: A", "+other")
    if (folder / "A").exists():
        _refused(folder, *lines)
        return
    apply_patch(_patch(*lines), folder)
    assert (folder / "a").read_bytes() == b"A1\na2\n"
    assert (folder / "A").read_bytes() == b"other"


@pytest.mark.parametrize("name", ["NUL", "x/con.txt", "c.", "copy:stream", "COM1"])
def test_a_name_that_windows_does_not_keep(folder: Path, name: str):
    lines = ("*** Update File: a", f"*** Move to: {name}")
    if ON_WINDOWS:
        assert name in _refused(folder, *lines)
        return
    # Elsewhere it is a file like any other.
    apply_patch(_patch(*lines), folder)
    assert (folder / name).read_bytes() == b"a1\na2\n"
    assert not (folder / "a").exists()


# --- C-07: links and line ends -----------------------------------------------


@pytest.mark.parametrize("move", [(), ("*** Move to: moved",)])
def test_removing_a_link_leaves_the_file_it_points_to(folder: Path, move: tuple):
    (folder / "link").symlink_to("a")
    kind = "Update" if move else "Delete"
    apply_patch(_patch(f"*** {kind} File: link", *move), folder)
    assert not (folder / "link").is_symlink()
    assert (folder / "a").read_bytes() == b"a1\na2\n"
    if move:
        assert (folder / "moved").read_bytes() == b"a1\na2\n"
        assert not (folder / "moved").is_symlink()


def test_an_update_through_a_link_keeps_the_link(folder: Path):
    (folder / "link").symlink_to("a")
    apply_patch(_patch("*** Update File: link", "@@", "-a1", "+A1"), folder)
    assert (folder / "link").is_symlink()
    assert (folder / "a").read_bytes() == b"A1\na2\n"


def test_a_link_is_put_back_when_the_patch_fails(
    folder: Path, monkeypatch: pytest.MonkeyPatch
):
    (folder / "link").symlink_to("a")
    _fail_on(monkeypatch, "mkdir", "new")
    with pytest.raises(DiffError, match="as it was"):
        apply_patch(
            _patch("*** Delete File: link", "*** Add File: new/n", "+n"), folder
        )
    assert (folder / "link").is_symlink()
    assert (folder / "link").read_bytes() == b"a1\na2\n"


CHANGE = ("@@", "-a1", "+A1")


def test_a_move_onto_another_name_of_the_file_leaves_one_name(folder: Path):
    os.link(folder / "a", folder / "twin")
    lines = ("*** Update File: a", "*** Move to: twin", *CHANGE)
    apply_patch(_patch(*lines), folder)
    assert not (folder / "a").exists()
    assert (folder / "twin").read_bytes() == b"A1\na2\n"


@pytest.mark.parametrize("link_first", [True, False])
def test_a_move_between_a_link_and_its_file_keeps_the_text(
    folder: Path, link_first: bool
):
    (folder / "link").symlink_to("a")
    source, target = ("link", "a") if link_first else ("a", "link")
    lines = (f"*** Update File: {source}", f"*** Move to: {target}", *CHANGE)
    apply_patch(_patch(*lines), folder)
    assert not os.path.lexists(folder / source)
    assert not (folder / target).is_symlink()
    assert (folder / target).read_bytes() == b"A1\na2\n"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b"a1\na2\n", b"A1\na2\n"),
        (b"a1\r\na2\r\n", b"A1\r\na2\r\n"),
        (b"a1\r\na2", b"A1\r\na2"),
        (b"\xef\xbb\xbftop\r\na1\r\n", b"\xef\xbb\xbftop\r\nA1\r\n"),
        # With both kinds, only the line that is written changes.
        (b"a1\nx\r\na2\n", b"A1\nx\r\na2\n"),
    ],
)
def test_an_update_keeps_the_line_ends_of_the_file(
    folder: Path, before: bytes, after: bytes
):
    (folder / "a").write_bytes(before)
    _, fuzz, _ = apply_patch(_patch("*** Update File: a", *CHANGE), folder)
    assert (folder / "a").read_bytes() == after
    assert fuzz == 0


def test_a_move_keeps_the_line_ends_and_a_new_file_has_lf(folder: Path):
    (folder / "a").write_bytes(b"a1\r\na2\r\n")
    apply_patch(
        _patch(
            "*** Update File: a",
            "*** Move to: c",
            "*** Add File: n",
            "+1",
            "+2",
        ),
        folder,
    )
    assert (folder / "c").read_bytes() == b"a1\r\na2\r\n"
    assert (folder / "n").read_bytes() == b"1\n2"
