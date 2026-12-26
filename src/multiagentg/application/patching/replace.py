"""SEARCH/REPLACE blocks: read them out of a model's message and apply them.

Pure text in, pure text out, standard library only. Applying never guesses by
similarity: a block either fits under one of a few stated tolerances or it does
not fit at all. Similarity is only used to build the hint shown after a miss.
"""

import difflib
import re
from collections.abc import Iterator
from pathlib import Path

DEFAULT_FENCE: tuple[str, str] = ("```", "```")

_SEARCH_MARK = re.compile(r"<{5,9} SEARCH>?")
_DIVIDER_MARK = re.compile(r"={5,9}")
_REPLACE_MARK = re.compile(r">{5,9} REPLACE")
_MARKS = (_SEARCH_MARK, _DIVIDER_MARK, _REPLACE_MARK)

_SHELL_LANGUAGES = frozenset(
    {
        "bash",
        "sh",
        "shell",
        "cmd",
        "batch",
        "powershell",
        "ps1",
        "zsh",
        "fish",
        "ksh",
        "csh",
        "tcsh",
    }
)

_NAME_REACH = 3
_CLOSE_NAME_CUTOFF = 0.8
_HINT_MARGIN = 5


# ------------------------------------------------------------------- applying
def replace_most_similar_chunk(whole: str, part: str, replace: str) -> str | None:
    """`whole` with the first occurrence of the lines of `part` replaced.

    Returns None when the lines are not there. An empty result (everything was
    deleted) is a success, so callers must compare with None.
    """
    text, wanted, new = _lines(whole), _lines(part), _lines(replace)
    if not wanted:
        return None

    attempts = [wanted]
    if len(wanted) > 2 and not wanted[0].strip():
        attempts.append(wanted[1:])
    for attempt in attempts:
        result = _replace_exact(text, attempt, new)
        if result is None:
            result = _replace_reindented(text, attempt, new)
        if result is not None:
            return "".join(result)

    result = _replace_elided(text, wanted, new)
    return None if result is None else "".join(result)


def _lines(text: str) -> list[str]:
    """`text` as whole lines, supplying the final newline if it is missing."""
    if text and not text.endswith("\n"):
        text += "\n"
    return text.splitlines(keepends=True)


def _positions(text: list[str], wanted: list[str]) -> Iterator[int]:
    """Every index at which the lines `wanted` appear in `text`."""
    size = len(wanted)
    for start in range(len(text) - size + 1):
        if text[start : start + size] == wanted:
            yield start


def _replace_exact(
    text: list[str], wanted: list[str], new: list[str]
) -> list[str] | None:
    start = next(_positions(text, wanted), None)
    if start is None:
        return None
    return text[:start] + new + text[start + len(wanted) :]


def _indent_width(line: str) -> int:
    return len(line) - len(line.lstrip())


def _replace_reindented(
    text: list[str], wanted: list[str], new: list[str]
) -> list[str] | None:
    """Match when the block was written with another indentation than the file.

    First the margin that both blocks carry in excess is removed; then the file
    may have one same prefix in front of every non-blank line of the block.
    """
    widths = [_indent_width(line) for line in wanted + new if line.strip()]
    margin = min(widths, default=0)
    wanted = [line[margin:] if line.strip() else line for line in wanted]
    new = [line[margin:] if line.strip() else line for line in new]

    size = len(wanted)
    for start in range(len(text) - size + 1):
        prefix = _common_prefix_added(text[start : start + size], wanted)
        if prefix is None:
            continue
        indented = [prefix + line if line.strip() else line for line in new]
        return text[:start] + indented + text[start + size :]
    return None


def _common_prefix_added(window: list[str], wanted: list[str]) -> str | None:
    """The one blank prefix that turns `wanted` into `window`, if there is one."""
    prefixes: set[str] = set()
    for actual, expected in zip(window, wanted, strict=True):
        if not expected.strip():
            if actual.strip():
                return None
            continue
        if not actual.endswith(expected):
            return None
        prefix = actual.removesuffix(expected)
        if prefix.strip():
            return None
        prefixes.add(prefix)
    return prefixes.pop() if len(prefixes) == 1 else None


def _split_at_dots(lines: list[str]) -> tuple[list[list[str]], list[str]]:
    """The pieces between the `...` lines, and those lines as written."""
    pieces: list[list[str]] = [[]]
    dots: list[str] = []
    for line in lines:
        if line.strip() == "...":
            dots.append(line)
            pieces.append([])
        else:
            pieces[-1].append(line)
    return pieces, dots


def _replace_elided(
    text: list[str], wanted: list[str], new: list[str]
) -> list[str] | None:
    """Apply a block in which `...` stands for text that does not change."""
    old_pieces, old_dots = _split_at_dots(wanted)
    new_pieces, new_dots = _split_at_dots(new)
    if not old_dots or old_dots != new_dots:
        return None

    for old_piece, new_piece in zip(old_pieces, new_pieces, strict=True):
        if not old_piece:
            text = text + new_piece
            continue
        found = list(_positions(text, old_piece))
        if len(found) != 1:
            return None
        start = found[0]
        text = text[:start] + new_piece + text[start + len(old_piece) :]
    return text


# ----------------------------------------------------------------- unwrapping
def strip_quoted_wrapping(
    res: str, fname: str | None = None, fence: tuple[str, str] = DEFAULT_FENCE
) -> str:
    """Remove the file name line and the fences a model puts around a block."""
    lines = res.splitlines()
    if lines and fname and lines[0].rstrip().endswith(Path(fname).name):
        del lines[0]
    if (
        len(lines) > 1
        and lines[0].startswith(fence[0])
        and lines[-1].startswith(fence[1])
    ):
        lines = lines[1:-1]
    return "".join(f"{line}\n" for line in lines)


# -------------------------------------------------------------------- reading
def find_original_update_blocks(
    content: str,
    fence: tuple[str, str] = DEFAULT_FENCE,
    valid_fnames: list[str] | None = None,
) -> Iterator[tuple]:
    """Yield the edit blocks and shell blocks of a message, in order.

    An edit block is `(filename, search, replace)`; a shell block is
    `(None, body)`. A malformed block raises ValueError when it is reached.
    """
    lines = content.splitlines(keepends=True)
    known = valid_fnames or []
    previous: str | None = None
    index = 0
    while index < len(lines):
        if _is_mark(lines[index], _SEARCH_MARK):
            after = index + 1
            is_new = after < len(lines) and _is_mark(lines[after], _DIVIDER_MARK)
            before = lines[max(0, index - _NAME_REACH) : index]
            name = _choose_name(
                _name_candidates(before, fence), [] if is_new else known
            )
            name = name or previous
            if name is None:
                raise _malformed(lines, after, "Bad/missing filename")
            search, divider = _collect(lines, after, (_DIVIDER_MARK,))
            if divider is None:
                raise _malformed(lines, after + len(search), "Expected `=======`")
            replace, end = _collect(lines, divider + 1, (_REPLACE_MARK, _DIVIDER_MARK))
            if end is None:
                stop = divider + 1 + len(replace)
                raise _malformed(lines, stop, "Expected `>>>>>>> REPLACE`")
            previous = name
            yield name, "".join(search), "".join(replace)
            index = end + 1
        elif _opens_shell(lines, index, fence):
            body, close = _shell_body(lines, index + 1, fence)
            yield None, body
            index = close + 1
        else:
            index += 1


def _is_mark(line: str, mark: re.Pattern[str]) -> bool:
    return mark.fullmatch(line.strip()) is not None


def _collect(
    lines: list[str], start: int, closers: tuple[re.Pattern[str], ...]
) -> tuple[list[str], int | None]:
    """The lines from `start` up to a closing marker, and where that marker is.

    The position is None when the text ends, or a marker that does not close
    this part shows up first.
    """
    taken: list[str] = []
    for index in range(start, len(lines)):
        line = lines[index]
        if any(_is_mark(line, mark) for mark in closers):
            return taken, index
        if any(_is_mark(line, mark) for mark in _MARKS):
            break
        taken.append(line)
    return taken, None


def _malformed(lines: list[str], read: int, reason: str) -> ValueError:
    """The error: what was read so far, then why reading stopped."""
    return ValueError(f"{''.join(lines[:read]).rstrip()}\n{reason}")


def _opens_shell(lines: list[str], index: int, fence: tuple[str, str]) -> bool:
    line = lines[index].strip()
    if not line.startswith(fence[0]):
        return False
    words = line.removeprefix(fence[0]).split()
    if not words or words[0].lower() not in _SHELL_LANGUAGES:
        return False
    ahead = lines[index + 1 : index + 3]
    return not any(_is_mark(following, _SEARCH_MARK) for following in ahead)


def _shell_body(
    lines: list[str], start: int, fence: tuple[str, str]
) -> tuple[str, int]:
    """The text of a shell block and the index of its closing fence."""
    close = start
    while close < len(lines) and not lines[close].strip().startswith(fence[1]):
        close += 1
    return "".join(lines[start:close]), close


def _name_candidates(before: list[str], fence: tuple[str, str]) -> list[str]:
    """Possible file names above a marker, the nearest first."""
    found: list[str] = []
    for line in reversed(before):
        name = _bare_name(line, fence)
        if name:
            found.append(name)
        if not line.strip().startswith(fence[0]):
            break
    return found


def _bare_name(line: str, fence: tuple[str, str]) -> str | None:
    """The file name a line may carry, without its decoration."""
    text = line.strip()
    if any(_is_mark(text, mark) for mark in _MARKS):
        return None
    if text.startswith(fence[0]):
        text = text.removeprefix(fence[0]).strip()
        if "." not in text and "/" not in text:
            return None
    text = text.lstrip("#").strip().rstrip(":").strip("`*").rstrip(":").strip()
    return None if text in ("", "...") else text


def _choose_name(candidates: list[str], known: list[str]) -> str | None:
    """Prefer a file of the conversation, then anything that looks like a file."""
    for name in candidates:
        if name in known:
            return name
    by_base = {Path(path).name: path for path in reversed(known)}
    for name in candidates:
        if name in by_base:
            return by_base[name]
    for name in candidates:
        close = difflib.get_close_matches(name, known, n=1, cutoff=_CLOSE_NAME_CUTOFF)
        if close:
            return close[0]
    dotted = [name for name in candidates if "." in name]
    return next(iter(dotted or candidates), None)


# ----------------------------------------------------------------------- hint
def find_similar_lines(
    search_lines: str, content_lines: str, threshold: float = 0.6
) -> str:
    """The passage of the content that looks most like what was searched.

    Returns "" when nothing reaches `threshold` or shares a single line.
    """
    wanted = search_lines.splitlines()
    content = content_lines.splitlines()
    size = len(wanted)
    if not size:
        return ""

    score, start = 0.0, None
    for index in range(len(content) - size + 1):
        window = content[index : index + size]
        ratio = difflib.SequenceMatcher(None, wanted, window, autojunk=False).ratio()
        if ratio > score:
            score, start = ratio, index
    if start is None or score < threshold:
        return ""

    first, last = start, start + size
    if content[first] != wanted[0] or content[last - 1] != wanted[-1]:
        first, last = max(0, first - _HINT_MARGIN), last + _HINT_MARGIN
    return "\n".join(content[first:last])
