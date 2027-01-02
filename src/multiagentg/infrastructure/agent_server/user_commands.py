"""Which commands the user declared, so that the rest can ask first.

Layer: infrastructure. A hook, a skill command or an MCP server is the user's
when a file or a store of the user's own declares it. Anything else —the
project, a request— asks in `automatico` (spec 043), and an "always" is kept
for that command in that project, in the user's state.
"""

import hashlib
import json
import shlex
from collections.abc import Iterator
from pathlib import Path

from multiagentg.domain.secret_files import PROJECT, Grant
from multiagentg.infrastructure.agent_server.headless import _vendor_on_path
from multiagentg.infrastructure.engram.config import warm_up_sdk
from multiagentg.infrastructure.mcp import configuracion

#: Folders of the user's home that hold hooks, skills and plugins.
_HOME_FOLDERS = (".openhands", ".agents")


def _load_vendor() -> None:
    _vendor_on_path()
    warm_up_sdk()


def _user_folders() -> Iterator[Path]:
    from multiagentg.infrastructure.persistence_dir import (
        directorio_de_persistencia,
    )

    yield directorio_de_persistencia()
    try:
        home = Path.home()
    except RuntimeError:
        return
    for name in _HOME_FOLDERS:
        yield home / name


def _commands_in(document: object) -> Iterator[str]:
    if isinstance(document, dict):
        for key, value in document.items():
            if key == "command" and isinstance(value, str):
                yield value
            else:
                yield from _commands_in(value)
    elif isinstance(document, list):
        for value in document:
            yield from _commands_in(value)


def hook_is_the_users(command: str) -> bool:
    """Whether a `hooks.json` of the user, or of a plugin of theirs, has it."""
    for folder in _user_folders():
        files = [folder / "hooks.json", *folder.glob("plugins/**/hooks.json")]
        for file in files:
            try:
                document = json.loads(file.read_text(encoding="utf-8"))
            except OSError, ValueError:
                continue
            if command in _commands_in(document):
                return True
    return False


def skill_is_the_users(command: str) -> bool:
    """Whether a skill file of the user has this inline command."""
    written = f"!`{command}`"
    for folder in _user_folders():
        for part in ("skills", "microagents", "plugins", "cache/skills"):
            for file in folder.glob(f"{part}/**/*.md"):
                try:
                    if written in file.read_text(encoding="utf-8"):
                        return True
                except OSError, ValueError:
                    continue
    return False


def _line(server: object) -> str:
    command = getattr(server, "command", None)
    if not command:
        return str(getattr(server, "url", None) or "")
    return shlex.join([command, *(getattr(server, "args", None) or [])])


def _environment(server: object) -> dict[str, str]:
    env = getattr(server, "env", None) or {}
    return {
        str(name): str(getattr(value, "get_secret_value", lambda v=value: v)())
        for name, value in env.items()
    }


def _user_servers() -> list:
    _load_vendor()
    try:
        return list(configuracion.configurados().values())
    except configuracion.McpInvalida, OSError, ValueError:
        return []


def _definition(server: object) -> list:
    """Everything that decides what a server runs, or where it connects."""
    cwd = getattr(server, "cwd", None)
    return [
        _line(server),
        str(cwd) if cwd else "",
        sorted(_environment(server).items()),
    ]


def server_is_the_users(server: object) -> bool:
    """Whether the user's store has this whole definition, exactly.

    The same line with another variable, one less, or in another folder can run
    something else.
    """
    definition = _definition(server)
    return any(_definition(own) == definition for own in _user_servers())


def project_grant(command: str, directory: object) -> Grant:
    """The permission an "always" gives: this command in this project."""
    if not directory:
        return Grant(PROJECT, command)
    return Grant(PROJECT, f"{command} (in {Path(str(directory)).as_posix()})")


def server_grant(server: object, directory: object) -> Grant:
    """The same for a server: its launch and its tools share it.

    It is bound to the whole definition through a digest, so that no value of a
    variable is stored.
    """
    names = " ".join(sorted(_environment(server)))
    line = _line(server) + (f" with {names}" if names else "")
    definition = json.dumps(_definition(server)).encode("utf-8")
    digest = hashlib.sha256(definition).hexdigest()
    return project_grant(f"{line} [sha256:{digest}]", directory)
