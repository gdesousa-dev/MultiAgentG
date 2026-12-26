"""The engine of the `*** Begin Patch` format.

It does no I/O of its own: reading, writing and removing come in as functions.
A patch is read and placed in full before the first write, so a patch that is
refused changes nothing.
"""

import posixpath
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import PureWindowsPath

from pydantic import BaseModel, Field


class DiffError(ValueError):
    """A patch that is refused."""


class ActionType(StrEnum):
    """What a patch does to one file."""

    ADD = "add"
    DELETE = "delete"
    UPDATE = "update"


class FileChange(BaseModel):
    """The computed change of one file."""

    type: ActionType
    old_content: str | None = None
    new_content: str | None = None
    move_path: str | None = None


class Commit(BaseModel):
    """Every change of a patch, keyed by path and in patch order."""

    changes: dict[str, FileChange] = Field(default_factory=dict)


@dataclass
class _Hunk:
    """One group of context, removed and added lines."""

    anchor: str | None = None
    lines: list[tuple[str, str]] = field(default_factory=list)
    at_end: bool = False


@dataclass
class _Section:
    """One file of a patch; the contents are filled in as they become known."""

    kind: ActionType
    hunks: list[_Hunk] = field(default_factory=list)
    move_to: str | None = None
    old: str | None = None
    new: str | None = None


@dataclass
class Patch:
    """A parsed patch: what to do with each path, in patch order."""

    actions: dict[str, _Section] = field(default_factory=dict)


_BEGIN = "*** Begin Patch"
_END = "*** End Patch"
_MOVE = "*** Move to: "
_END_OF_FILE = "*** End of File"
_HEADERS = {
    "*** Add File: ": ActionType.ADD,
    "*** Delete File: ": ActionType.DELETE,
    "*** Update File: ": ActionType.UPDATE,
}
#: Unicode categories without a visible sign: controls, line and paragraph ends.
_UNSEEN = frozenset({"Cc", "Zl", "Zp"})


# -------------------------------------------------------------------- reading
def _path_after(prefix: str, line: str) -> str:
    """The path of a header line: only spaces and tabs at its end are dropped.

    The execution gate judges what this function returns (`patch_paths`), so the
    parser takes its paths from here and never trims them again.
    """
    return line.removeprefix(prefix).rstrip(" \t")


def _check_path(path: str) -> None:
    """Refuse a path that does not read as what it is."""
    if any(unicodedata.category(char) in _UNSEEN for char in path):
        raise DiffError(f"A path holds a control character: {path!r}")
    if path != path.strip():
        raise DiffError(f"A path starts or ends with white space: {path!r}")


def _header(line: str) -> tuple[ActionType, str] | None:
    for prefix, kind in _HEADERS.items():
        if line.startswith(prefix):
            return kind, _path_after(prefix, line)
    return None


def _sections(lines: list[str]) -> Iterator[tuple[ActionType, str, list[str]]]:
    """Cut the inside of the envelope at its file headers."""
    current: tuple[ActionType, str] | None = None
    body: list[str] = []
    for line in lines:
        header = _header(line)
        if header is None:
            if current is None:
                raise DiffError(f"Expected a file header, got: {line}")
            body.append(line)
            continue
        if current is not None:
            yield *current, body
        current, body = header, []
    if current is not None:
        yield *current, body


def _parse(text: str) -> Patch:
    lines = text.rstrip().split("\n")
    if lines[0].rstrip() != _BEGIN:
        raise DiffError(f"Invalid patch: it must start with '{_BEGIN}'")
    if len(lines) < 2 or lines[-1] != _END:
        raise DiffError(f"Invalid patch: its last line must be '{_END}'")

    patch = Patch()
    claimed: set[str] = set()

    def claim(path: str) -> None:
        plain = posixpath.normpath(path)
        if plain in claimed:
            raise DiffError(f"The patch names a file twice: {path}")
        claimed.add(plain)

    for kind, path, body in _sections(lines[1:-1]):
        if not path:
            raise DiffError(f"A file header without a path: {kind} file")
        _check_path(path)
        claim(path)
        if kind is ActionType.ADD:
            patch.actions[path] = _read_add(path, body)
        elif kind is ActionType.DELETE:
            if body:
                raise DiffError(f"Unexpected line after deleting {path}: {body[0]}")
            patch.actions[path] = _Section(kind)
        else:
            patch.actions[path] = section = _read_update(path, body)
            if section.move_to:
                claim(section.move_to)
    return patch


def _read_add(path: str, body: list[str]) -> _Section:
    for line in body:
        if not line.startswith("+"):
            raise DiffError(f"A line of the new file {path} lacks '+': {line}")
    return _Section(ActionType.ADD, new="\n".join(line[1:] for line in body))


def _read_update(path: str, body: list[str]) -> _Section:
    section = _Section(ActionType.UPDATE)
    if body and body[0].startswith(_MOVE):
        section.move_to = _move_target(path, _path_after(_MOVE, body[0]))
        body = body[1:]

    hunk: _Hunk | None = None
    for line in body:
        if line.rstrip() == "@@" or line.startswith("@@ "):
            anchor = line[3:]
            hunk = _Hunk(anchor=anchor if anchor.strip() else None)
            section.hunks.append(hunk)
        elif line.rstrip() == _END_OF_FILE:
            if hunk is None or hunk.at_end:
                raise DiffError(f"Misplaced '{_END_OF_FILE}' in {path}")
            hunk.at_end = True
        elif line == "" or line[0] in " +-":
            if hunk is None:
                hunk = _Hunk()
                section.hunks.append(hunk)
            elif hunk.at_end:
                raise DiffError(f"Expected '@@' in {path} before: {line}")
            hunk.lines.append((line[:1] or " ", line[1:]))
        else:
            raise DiffError(f"Unexpected line in the update of {path}: {line}")

    if not all(item.lines for item in section.hunks):
        raise DiffError(f"A hunk without lines in the update of {path}")
    return section


def _move_target(path: str, target: str) -> str | None:
    """The destination of a move, or None when the file stays where it is."""
    _check_path(target)
    pure = PureWindowsPath(target)
    if not target or pure.anchor or ".." in pure.parts:
        raise DiffError(f"Invalid move path: {target or path}")
    same = posixpath.normpath(target) == posixpath.normpath(path)
    return None if same else target


# -------------------------------------------------------------------- placing
_TOLERANCES: tuple[tuple[int, Callable[[str], str]], ...] = (
    (0, str),
    (1, str.rstrip),
    (100, str.strip),
)
_ANCHOR_TOLERANCES: tuple[tuple[int, Callable[[str], str]], ...] = (
    (0, str),
    (1, str.strip),
)
_AWAY_FROM_END = 10000


def _find(
    lines: list[str], block: list[str], starts: Sequence[int]
) -> tuple[int, int] | None:
    """Where `block` is, as (start, fuzz); the strictest tolerance wins."""
    for cost, shape in _TOLERANCES:
        wanted = [shape(line) for line in block]
        for start in starts:
            if [shape(line) for line in lines[start : start + len(block)]] == wanted:
                return start, cost
    return None


def _past_anchor(lines: list[str], position: int, anchor: str) -> tuple[int, int]:
    """Move past the next line equal to `anchor`, unless one is behind already."""
    for cost, shape in _ANCHOR_TOLERANCES:
        wanted = shape(anchor)
        if any(shape(line) == wanted for line in lines[:position]):
            break
        for index in range(position, len(lines)):
            if shape(lines[index]) == wanted:
                return index + 1, cost
    return position, 0


def _locate(path: str, lines: list[str], hunk: _Hunk, position: int) -> tuple[int, int]:
    """The line at which a hunk applies, searching from `position`."""
    block = [text for sign, text in hunk.lines if sign != "+"]
    if not block:
        if not hunk.at_end:
            return position, 0
        # An addition at the end goes after the last line, before its newline.
        end = len(lines) - (lines[-1] == "")
        return max(position, end), 0

    penalty = 0
    if hunk.at_end:
        tail = len(lines) - len(block)
        if tail >= position and (found := _find(lines, block, [tail])):
            return found
        penalty = _AWAY_FROM_END

    found = _find(lines, block, range(position, len(lines) - len(block) + 1))
    if found is None:
        label = "Invalid EOF Context" if hunk.at_end else "Invalid Context"
        wanted = "\n".join(block)
        raise DiffError(f"{label} in {path}, from line {position + 1}:\n{wanted}")
    start, cost = found
    return start, cost + penalty


def _rewrite(path: str, old: str, hunks: list[_Hunk]) -> tuple[str, int]:
    """The new content of a file and the fuzz needed to get there."""
    lines = old.split("\n")
    result: list[str] = []
    done = position = fuzz = 0
    for hunk in hunks:
        if hunk.anchor is not None:
            position, cost = _past_anchor(lines, position, hunk.anchor)
            fuzz += cost
        start, cost = _locate(path, lines, hunk, position)
        fuzz += cost
        result += lines[done:start]
        done = start
        for sign, text in hunk.lines:
            if sign == "+":
                result.append(text)
                continue
            if sign == " ":
                result.append(lines[done])
            done += 1
        position = done
    result += lines[done:]
    return "\n".join(result), fuzz


def _place(patch: Patch, orig: dict[str, str]) -> int:
    fuzz = 0
    for path, section in patch.actions.items():
        if section.kind is ActionType.ADD:
            continue
        if path not in orig:
            raise DiffError(f"Missing File: {path}")
        section.old = orig[path]
        if section.kind is ActionType.UPDATE:
            section.new, cost = _rewrite(path, orig[path], section.hunks)
            fuzz += cost
    return fuzz


# ------------------------------------------------------------------ the doors
def patch_paths(text: str) -> tuple[str, ...]:
    """Every path that a patch names, in order: files and destinations of moves.

    It is the reading of the engine itself, for whoever has to judge a patch
    before it runs. A text that is not a valid patch gives what it names all the
    same, so nothing is left out of the judgement.
    """
    paths = []
    for line in text.split("\n"):
        if header := _header(line):
            paths.append(header[1])
        elif line.startswith(_MOVE):
            paths.append(_path_after(_MOVE, line))
    return tuple(paths)


def identify_files_needed(text: str) -> list[str]:
    """The paths whose content is needed: those updated or deleted."""
    headers = filter(None, map(_header, text.split("\n")))
    return list(
        dict.fromkeys(path for kind, path in headers if kind is not ActionType.ADD)
    )


def text_to_patch(text: str, orig: dict[str, str]) -> tuple[Patch, int]:
    """Parse a patch and place its hunks on the given contents."""
    patch = _parse(text)
    return patch, _place(patch, orig)


def _load(open_fn: Callable[[str], str], path: str) -> str:
    try:
        return open_fn(path)
    except FileNotFoundError as exc:
        raise DiffError(f"Missing File: {path}") from exc


def process_patch(
    text: str,
    open_fn: Callable[[str], str],
    write_fn: Callable[[str, str], None],
    remove_fn: Callable[[str], None],
) -> tuple[str, int, Commit]:
    """Apply a patch through the given functions: (message, fuzz, commit)."""
    patch = _parse(text)
    orig = {
        path: _load(open_fn, path)
        for path, section in patch.actions.items()
        if section.kind is not ActionType.ADD
    }
    fuzz = _place(patch, orig)
    commit = Commit(
        changes={
            path: FileChange(
                type=section.kind,
                old_content=section.old,
                new_content=section.new,
                move_path=section.move_to,
            )
            for path, section in patch.actions.items()
        }
    )

    for path, change in commit.changes.items():
        if change.new_content is not None:
            write_fn(change.move_path or path, change.new_content)
        if change.type is ActionType.DELETE or change.move_path:
            remove_fn(path)
    return "Done!", fuzz, commit
