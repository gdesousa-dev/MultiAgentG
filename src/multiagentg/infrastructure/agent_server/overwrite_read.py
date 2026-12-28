"""`file_editor create` over an existing file, after it was read (spec 043).

Layer: infrastructure. The vendored editor refuses `create` on a file that
exists. This wrapper remembers what one conversation has seen whole and replaces
such a file while it stays as it was seen. The record lives with the tool of the
conversation: a restart forgets it, and the file is read again.
"""

import functools
import hashlib
import importlib
from pathlib import Path
from typing import Any

from multiagentg.infrastructure.agent_server.runtime_settings import (
    cwd_de_estado,
    leer_topes_de_salida,
)

_MARK = "_mag_overwrite_after_read"
_EDITS = frozenset({"str_replace", "insert", "undo_edit"})
_VENDOR = "openhands.tools.file_editor"


def _digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _is_whole(action: Any, observation: Any, conversation: Any) -> bool:
    """Whether the model got all of the file.

    No range, no cut of the editor and none of the `tool_output` caps, which
    apply over this wrapper.
    """
    constants = importlib.import_module(f"{_VENDOR}.utils.constants")
    text = observation.text
    if action.view_range or constants.TEXT_FILE_CONTENT_TRUNCATED_NOTICE in text:
        return False
    caps = leer_topes_de_salida(cwd_de_estado(getattr(conversation, "state", None)))
    if caps.max_lines and len(text.splitlines()) > caps.max_lines:
        return False
    return not (caps.max_bytes and len(text.encode("utf-8")) > caps.max_bytes)


class OverwriteAfterRead:
    """The executor of `file_editor`, which may replace what it has read."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self._seen: dict[Path, str] = {}

    def __getattr__(self, attribute: str) -> Any:
        return getattr(self._inner, attribute)

    def __call__(self, action: Any, conversation: Any = None) -> Any:
        path = Path(action.path)
        if not path.is_absolute():
            return self._inner(action, conversation)
        key = path.resolve()
        before = _digest(key) if key.is_file() else None
        known = before is not None and self._seen.get(key) == before
        if action.command == "create" and before is not None:
            return self._replace(action, key, known, conversation)
        observation = self._inner(action, conversation)
        if observation.is_error:
            return observation
        if (
            action.command == "create"
            or (action.command in _EDITS and known)
            or (
                action.command == "view"
                and _is_whole(action, observation, conversation)
            )
        ):
            after = _digest(key)
            if after is not None:
                self._seen[key] = after
        return observation

    def _replace(self, action: Any, path: Path, known: bool, conversation: Any) -> Any:
        allowed = getattr(self._inner, "allowed_edits_files", None)
        text = action.file_text
        if not known or text is None or (allowed is not None and path not in allowed):
            refused = self._inner(action, conversation)
            if not refused.is_error:
                return refused
            return type(refused).from_text(
                text=(
                    f"{path} already exists. `create` replaces it only after "
                    "you view the whole file in this conversation and while it "
                    "has not changed since."
                ),
                command="create",
                is_error=True,
            )
        editor = self._inner.editor
        previous = editor.read_file(path)
        editor.write_file(path, text)
        editor._history_manager.add_history(path, previous)
        self._seen[path] = _digest(path) or ""
        definition = importlib.import_module(f"{_VENDOR}.definition")
        return definition.FileEditorObservation.from_text(
            text=f"File {path} replaced.",
            command="create",
            path=str(path),
            prev_exist=True,
            old_content=previous,
            new_content=text,
        )


def install_overwrite_after_read() -> None:
    """Wrap `resolve_tool` so the `file_editor` of an agent remembers its reads."""
    from openhands.sdk.agent import base

    original = base.resolve_tool
    if getattr(original, _MARK, False):
        return

    def wrapped(tool: Any) -> Any:
        if tool.name != "file_editor" or tool.executor is None:
            return tool
        return tool.set_executor(OverwriteAfterRead(tool.executor))

    @functools.wraps(original)
    def resolve_tool(tool_spec, conv_state):
        return [wrapped(tool) for tool in original(tool_spec, conv_state)]

    setattr(resolve_tool, _MARK, True)
    base.resolve_tool = resolve_tool
