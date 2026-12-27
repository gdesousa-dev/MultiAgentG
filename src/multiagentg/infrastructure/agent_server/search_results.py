"""What `grep` and `glob` answer: lines, and only of files read unasked.

Layer: infrastructure. The vendored search decides which files match; this
wrapper drops the ones the gate would not let the agent read without asking and,
for `grep`, reads the matching lines of the rest. It hangs on `resolve_tool`,
the hook every tool of an agent goes through.
"""

import functools
import re
from pathlib import Path
from typing import Any

from multiagentg.application.command_gate import ContextoDePuerta, readable_unasked
from multiagentg.infrastructure.agent_server import callers
from multiagentg.infrastructure.agent_server.gate_ejecucion import leer_contexto_de
from multiagentg.infrastructure.agent_server.runtime_settings import cwd_de_estado

#: How much of the matching text one call gives back.
MAX_LINES = 200
MAX_LINE_CHARS = 500
#: A larger file is named without its lines.
_MAX_FILE_BYTES = 2_000_000
#: How much of one line the expression is tried against.
_MAX_SCANNED_CHARS = 10_000
_MARK = "_mag_filtered_search"
_SEARCHES = ("grep", "glob")


def _context_of(conversation: Any, cwd: str) -> ContextoDePuerta:
    state = getattr(conversation, "state", None)
    tags = callers.believed_tags(state) if state is not None else None
    return leer_contexto_de(tags, cwd)


def _matching_lines(path: str, expression: re.Pattern[str]) -> list[str] | None:
    """`path:line: text` of each matching line, or None if the file is not read."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(_MAX_FILE_BYTES + 1)
    except OSError:
        return None
    if len(data) > _MAX_FILE_BYTES or b"\0" in data[:8192]:
        return None
    lines = []
    for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
        if expression.search(line[:_MAX_SCANNED_CHARS]):
            cut = "…" if len(line) > MAX_LINE_CHARS else ""
            lines.append(f"{path}:{number}: {line[:MAX_LINE_CHARS]}{cut}")
            if len(lines) > MAX_LINES:
                break
    return lines


class FilteredSearch:
    """The executor of `grep` or `glob`, answering only what may be read."""

    def __init__(self, inner: Any, name: str, working_dir: str) -> None:
        self._inner = inner
        self._name = name
        self._working_dir = working_dir

    def __getattr__(self, attribute: str) -> Any:
        return getattr(self._inner, attribute)

    def __call__(self, action: Any, conversation: Any = None) -> Any:
        found = self._inner(action, conversation)
        if found.is_error:
            return found
        state = getattr(conversation, "state", None)
        cwd = cwd_de_estado(state) or self._working_dir
        searched = Path(action.path or cwd).resolve()
        context = _context_of(conversation, cwd)
        field = "matches" if self._name == "grep" else "files"
        files = getattr(found, field)
        allowed = [
            name
            for name in files
            if Path(name).resolve().is_relative_to(searched)
            and readable_unasked(str(Path(name).resolve()), context, cwd, str(searched))
        ]
        left_out = len(files) - len(allowed)
        if self._name == "glob":
            if not left_out:
                return found
            text = self._listing(action, searched, allowed)
        else:
            text = self._lines(action, searched, allowed)
        if left_out:
            text += (
                f"\n\n[{left_out} file(s) left out: the permission rules do not "
                "let them be read without asking.]"
            )
        if found.truncated:
            text += "\n\n[Only the first 100 files were searched or listed.]"
        content = found.from_text(
            text=text, **{field: allowed}, **self._fields(found, field)
        )
        return content

    @staticmethod
    def _fields(found: Any, field: str) -> dict[str, Any]:
        own = set(type(found).model_fields) - {"content", "is_error", field}
        return {name: getattr(found, name) for name in own if name != "kind"}

    @staticmethod
    def _listing(action: Any, searched: Path, files: list[str]) -> str:
        if not files:
            return f"No files found matching pattern '{action.pattern}' in '{searched}'"
        return (
            f"Found {len(files)} file(s) matching pattern '{action.pattern}' "
            f"in '{searched}':\n" + "\n".join(files)
        )

    @staticmethod
    def _lines(action: Any, searched: Path, files: list[str]) -> str:
        if not files:
            return (
                f"No files found containing pattern '{action.pattern}' "
                f"in directory '{searched}'"
            )
        expression = re.compile(action.pattern, re.IGNORECASE)
        shown: list[str] = []
        for name in files:
            if len(shown) > MAX_LINES:
                break
            # A file the search program matched and this reading does not (a
            # binary, a large file, another dialect) is still named.
            shown += _matching_lines(name, expression) or [name]
        text = f"Matches of '{action.pattern}' in '{searched}':\n" + "\n".join(
            shown[:MAX_LINES]
        )
        if len(shown) > MAX_LINES:
            text += (
                f"\n\n[Output cut at {MAX_LINES} lines. Narrow the pattern or "
                "the path.]"
            )
        return text


def _filtered(tool: Any, cwd: str) -> Any:
    if tool.name not in _SEARCHES or tool.executor is None:
        return tool
    wrapped = tool.set_executor(FilteredSearch(tool.executor, tool.name, cwd))
    if tool.name != "grep":
        return wrapped
    return wrapped.model_copy(
        update={
            "description": wrapped.description.replace(
                "Returns matching file paths sorted by modification time.",
                "Returns the matching lines as path:line: text, the most "
                "recently modified files first.",
            )
        }
    )


def install_search_filter() -> None:
    """Wrap `resolve_tool` so every `grep` and `glob` of an agent is filtered."""
    from openhands.sdk.agent import base

    original = base.resolve_tool
    if getattr(original, _MARK, False):
        return

    @functools.wraps(original)
    def resolve_tool(tool_spec, conv_state):
        cwd = cwd_de_estado(conv_state)
        return [_filtered(tool, cwd) for tool in original(tool_spec, conv_state)]

    setattr(resolve_tool, _MARK, True)
    base.resolve_tool = resolve_tool
