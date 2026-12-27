"""The files of one workspace, as a patch changes them: all of it, or nothing.

The engine (`patch.py`) computes the change and this module carries it out. Every
path is found and checked before the first write; if the disk fails in the middle
even so, what was done is undone and the error says so.
"""

import ntpath
import os
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from multiagentg.application.patching.patch import Commit, DiffError

_ON_WINDOWS = os.name == "nt"


@dataclass(frozen=True)
class _Place:
    """Where a path of a patch leads."""

    #: As the patch writes it.
    path: str
    #: The directory entry itself, which may be a link.
    entry: Path
    #: The file that is read and written, with the links followed.
    file: Path

    def identity(self) -> object:
        """Equal for two places exactly when they are one file."""
        with suppress(OSError):
            status = self.file.stat()
            if status.st_ino:
                return status.st_dev, status.st_ino
        return os.path.normcase(self.file)


@dataclass(frozen=True)
class _Step:
    """What one section of the patch does on the disk."""

    #: The file that goes away, if any, and the one that is written, if any.
    removed: _Place | None
    written: _Place | None
    data: bytes


def place(root: Path, path: str) -> _Place:
    """Find `path` in the workspace; outside of it there is no path."""
    if _ON_WINDOWS and ntpath.isreserved(path):
        # `name.`, `name:stream` and `NUL` open something else than their text.
        raise DiffError(f"Windows has no file with this name: {path}")
    asked = root / path
    found = _Place(path, asked.parent.resolve() / asked.name, asked.resolve())
    if not (found.file.is_relative_to(root) and found.entry.is_relative_to(root)):
        raise DiffError("Absolute or escaping paths are not allowed")
    return found


class Workspace:
    """Reads the files of a patch and then applies its commit."""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root).resolve()
        #: The files whose lines all end in CRLF. The engine sees them with LF.
        self._with_crlf: set[str] = set()

    def read(self, path: str) -> str:
        file = place(self._root, path).file
        if file.is_dir():
            raise DiffError(f"It is a folder, not a file: {path}")
        try:
            text = file.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DiffError(f"It is not UTF-8 text: {path}") from exc
        endings = text.count("\r\n")
        if endings and endings == text.count("\n"):
            self._with_crlf.add(path)
            text = text.replace("\r\n", "\n")
        return text

    def apply(self, commit: Commit) -> None:
        """Do every change of the commit, or none of them."""
        steps = [
            self._step(path, change.new_content, change.move_path)
            for path, change in commit.changes.items()
        ]
        _refuse_shared_files(steps)
        for step in steps:
            if step.written is not None:
                _check_destination(step.written)

        undo: list[tuple[Path, Callable[[], object]]] = []
        for step in steps:
            try:
                _carry_out(step, undo)
            except OSError as exc:
                left = _roll_back(undo)
                culprit = (step.written or step.removed or _NOWHERE).path
                raise DiffError(_failure(culprit, exc, left)) from exc

    def _step(self, path: str, content: str | None, move_path: str | None) -> _Step:
        source = place(self._root, path)
        if content is None:
            return _Step(removed=source, written=None, data=b"")
        if path in self._with_crlf:
            content = content.replace("\r\n", "\n").replace("\n", "\r\n")
        try:
            data = content.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise DiffError(f"The text for {path} cannot be written: {exc}") from exc
        if not move_path:
            return _Step(removed=None, written=source, data=data)
        return _Step(source, place(self._root, move_path), data)


_NOWHERE = _Place("?", Path(), Path())


def _refuse_shared_files(steps: list[_Step]) -> None:
    """Two sections on one file would lose the work of the first one."""
    owners: dict[object, tuple[int, str]] = {}
    for index, step in enumerate(steps):
        for spot in filter(None, (step.removed, step.written)):
            owner, name = owners.setdefault(spot.identity(), (index, spot.path))
            if owner != index:
                raise DiffError(
                    f"Two sections of the patch touch one file: {name} and {spot.path}"
                )
    files = {step.written.file: step.written.path for step in steps if step.written}
    for step in steps:
        for folder in step.written.file.parents if step.written else ():
            if folder in files:
                raise DiffError(
                    f"The patch makes {files[folder]} both a file and a folder"
                )


def _check_destination(spot: _Place) -> None:
    if spot.file.is_dir():
        raise DiffError(f"It is a folder, not a file: {spot.path}")
    nearest = spot.file
    while not nearest.exists():
        nearest = nearest.parent
    if nearest != spot.file and not nearest.is_dir():
        raise DiffError(f"The folder of {spot.path} is a file: {nearest.name}")
    if not os.access(nearest, os.W_OK):
        raise DiffError(f"It cannot be written, it is read-only: {spot.path}")


def _carry_out(step: _Step, undo: list[tuple[Path, Callable[[], object]]]) -> None:
    """Do one step, noting before each action how to undo it."""
    if step.written is not None:
        _write(step.written.file, step.data, undo)
    if step.removed is None:
        return
    source = step.removed.entry
    if step.written is not None and step.removed.identity() == step.written.identity():
        # One file with two names: what was just written must not be removed.
        target = step.written.entry
        apart = _listed_apart(source, target)
        if not apart or (target.is_symlink() and not source.is_symlink()):
            _rename(source, target, undo)
            return
    _remove(source, undo)


def _write(
    file: Path, data: bytes, undo: list[tuple[Path, Callable[[], object]]]
) -> None:
    missing = [folder for folder in file.parents if not folder.exists()]
    for folder in reversed(missing):
        folder.mkdir()
        undo.append((folder, folder.rmdir))
    if file.exists():
        before = file.read_bytes()
        undo.append((file, lambda: file.write_bytes(before)))
    else:
        undo.append((file, lambda: file.unlink(missing_ok=True)))
    file.write_bytes(data)


def _remove(entry: Path, undo: list[tuple[Path, Callable[[], object]]]) -> None:
    if entry.is_symlink():
        target = os.readlink(entry)
        entry.unlink()
        undo.append((entry, lambda: entry.symlink_to(target)))
        return
    before, mode = entry.read_bytes(), entry.stat().st_mode

    def put_back() -> None:
        entry.write_bytes(before)
        entry.chmod(mode)

    entry.unlink()
    undo.append((entry, put_back))


def _rename(
    source: Path, target: Path, undo: list[tuple[Path, Callable[[], object]]]
) -> None:
    link = os.readlink(target) if target.is_symlink() else None
    source.replace(target)

    def put_back() -> None:
        target.replace(source)
        if link is not None:
            target.symlink_to(link)

    undo.append((source, put_back))


def _listed_apart(one: Path, other: Path) -> bool:
    """Whether two names of one file are two entries, and not one in another case."""
    if not one.parent.samefile(other.parent):
        return True
    names = set(os.listdir(other.parent))
    return one.name != other.name and {one.name, other.name} <= names


def _roll_back(undo: list[tuple[Path, Callable[[], object]]]) -> list[str]:
    """Undo what was done, the last thing first; the names that stay changed."""
    left = []
    for path, action in reversed(undo):
        try:
            action()
        except OSError:
            left.append(path.name)
    return left


def _failure(path: str, error: OSError, left: list[str]) -> str:
    outcome = (
        f"these could not be put back as they were: {', '.join(left)}"
        if left
        else "every file is as it was before the patch"
    )
    return f"The disk failed at {path} ({error}); {outcome}"
