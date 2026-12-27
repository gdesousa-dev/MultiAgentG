"""Where a capture may be written and how it appears there."""

import os
import sys
import threading

import pytest

from multiagentg.infrastructure.diagnostics import publish


@pytest.fixture
def roots(tmp_path):
    home, state = tmp_path / "home", tmp_path / "state"
    home.mkdir()
    return home, state


def broaden(path) -> None:
    """Let everybody into `path`."""
    if sys.platform == "win32":
        publish._set_dacl(
            path, f"D:P(A;OICI;FA;;;{publish.current_user_sid()})(A;;FR;;;WD)"
        )
    else:
        os.chmod(path, 0o755)


def link_folder(link, target) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("below", ["home", "home/a/b", "state", "state/diagnostics"])
def test_a_folder_under_a_root_is_made_for_its_user_alone(tmp_path, roots, below):
    wanted = tmp_path / below
    if below == "home":
        publish.restrict(wanted)

    directory = publish.prepare(str(wanted), roots)

    assert os.path.samefile(directory, wanted)
    assert publish.owner_only(directory)


@pytest.mark.parametrize("requested", ["relative/dir", "~/x", ""])
def test_a_path_that_is_not_absolute_is_refused(roots, requested):
    with pytest.raises(publish.DirectoryRefused):
        publish.prepare(requested, roots)


def test_outside_the_roots_or_climbing_is_refused(tmp_path, roots):
    for requested in (tmp_path / "elsewhere", tmp_path / "home" / ".." / "x"):
        with pytest.raises(publish.DirectoryRefused):
            publish.prepare(str(requested), roots)
    assert not (tmp_path / "elsewhere").exists()


@pytest.mark.parametrize("target", ["home/real", "elsewhere"])
def test_a_link_is_refused_wherever_it_leads(tmp_path, roots, target):
    (tmp_path / target).mkdir()
    publish.restrict(tmp_path / target)
    link_folder(tmp_path / "home" / "link", tmp_path / target)

    for requested in (tmp_path / "home" / "link", tmp_path / "home" / "link" / "a"):
        with pytest.raises(publish.DirectoryRefused):
            publish.prepare(str(requested), roots)


def test_a_file_in_the_way_or_a_shared_folder_is_refused(tmp_path, roots):
    (tmp_path / "home" / "file").write_text("x", encoding="utf-8")
    shared = tmp_path / "home" / "shared"
    shared.mkdir()
    broaden(shared)

    for requested in ("home/file", "home/file/a", "home/shared"):
        with pytest.raises(publish.DirectoryRefused):
            publish.prepare(str(tmp_path / requested), roots)


def test_a_published_file_is_whole_and_private(tmp_path, roots):
    directory = publish.prepare(str(tmp_path / "home" / "d"), roots)

    path = publish.publish(directory, "a.json", b"{}")

    assert path.read_bytes() == b"{}"
    assert publish.owner_only(path)
    assert os.listdir(directory) == ["a.json"]


def test_an_existing_file_keeps_its_bytes(tmp_path, roots):
    directory = publish.prepare(str(tmp_path / "home" / "d"), roots)
    (directory / "a.json").write_bytes(b"earlier")

    with pytest.raises(publish.Collision):
        publish.publish(directory, "a.json", b"later")

    assert (directory / "a.json").read_bytes() == b"earlier"
    assert os.listdir(directory) == ["a.json"]


def test_two_producers_of_one_name_leave_one_winner(tmp_path, roots, monkeypatch):
    directory = publish.prepare(str(tmp_path / "home" / "d"), roots)
    both = threading.Barrier(2, timeout=30)
    real = os.link
    results: list[str] = []

    def link(source, destination):
        both.wait()
        real(source, destination)

    def produce(data):
        try:
            publish.publish(directory, "a.json", data)
            results.append(data.decode())
        except publish.Collision:
            results.append("lost")

    monkeypatch.setattr(os, "link", link)
    threads = [threading.Thread(target=produce, args=(d,)) for d in (b"one", b"two")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results.count("lost") == 1
    winner = next(r for r in results if r != "lost")
    assert (directory / "a.json").read_text(encoding="ascii") == winner
    assert os.listdir(directory) == ["a.json"]


def test_a_filesystem_without_links_publishes_nothing(tmp_path, roots, monkeypatch):
    directory = publish.prepare(str(tmp_path / "home" / "d"), roots)

    def link(source, destination):
        raise OSError("no hard links here")

    monkeypatch.setattr(os, "link", link)
    with pytest.raises(OSError):
        publish.publish(directory, "a.json", b"x")

    assert os.listdir(directory) == []


def test_a_well_known_user_is_recognised_by_its_alias(tmp_path, monkeypatch):
    """The built-in administrator, which hosted runners run as, is written `LA`
    in an access list; the local system account stands for it here."""
    if sys.platform != "win32":
        assert publish.owner_only(tmp_path) is (not os.stat(tmp_path).st_mode & 0o077)
        return
    assert publish._as_written("S-1-5-18") == "SY"
    folder = tmp_path / "aliased"
    folder.mkdir()
    mine = publish.current_user_sid()
    # Its own user keeps the right to remove what the test made.
    publish._set_dacl(folder, f"D:P(A;OICI;FA;;;SY)(D;;FX;;;{mine})")
    monkeypatch.setattr(publish, "current_user_sid", lambda: "S-1-5-18")
    try:
        assert publish.owner_only(folder)
    finally:
        publish._set_dacl(folder, f"D:P(A;OICI;FA;;;{mine})")


def test_a_conditional_entry_is_not_owner_only(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    if sys.platform == "win32":
        publish._set_dacl(
            folder,
            f"D:P(A;OICI;FA;;;{publish.current_user_sid()})"
            "(XA;OICI;FA;;;WD;(Member_of {SID(BA)}))",
        )
    else:
        os.chmod(folder, 0o750)
    try:
        assert not publish.owner_only(folder)
    finally:
        publish.restrict(folder)


def test_a_folder_opened_to_others_after_it_was_checked_gets_nothing(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    broaden(folder)

    with pytest.raises(publish.DirectoryRefused):
        publish.publish(folder, "a.bin", b"x")

    assert os.listdir(folder) == []
