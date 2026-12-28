"""Where the machine-wide configuration lives, and how one of its files is read.

Layer: infrastructure. The layers a setting is read from are, lowest first, the
state folder, the project's `.mag` folder and the system directory of the
machine. This module knows paths and files only: what a document MEANS is its
reader's (`agent_server.mag_api`), which hands in its own parser, so nothing
here imports from `agent_server`.

A file is one of three things: `missing` (it was not there when it was looked
for), `present` (read and parsed) or `error` (it is there and cannot be read or
parsed). Only the first one is a layer that says nothing.
"""

import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any

from tomlkit.exceptions import TOMLKitError

#: The folder of the product inside each machine-wide location.
APP = "multiagentg"

STATE = "state"
PROJECT = "project"
SYSTEM = "system"

PRESENT = "present"
MISSING = "missing"
ERROR = "error"


class ManagedConfigError(Exception):
    """A setting of the machine's administrator that cannot be honoured.

    It is deliberately neither a `ValueError` nor the error of the readers: a
    configuration file of the user that cannot be read degrades to defaults,
    and those fallbacks must not catch this one. A lower layer or a default in
    its place would widen what the administrator restricted.
    """


@dataclass(frozen=True, slots=True)
class Source:
    """One configuration file of one layer, as it was found."""

    kind: str
    path: Path
    status: str
    data: Any = None
    error: str = ""

    @property
    def folder(self) -> Path:
        """What a relative `{file:}` reference of this document is relative to."""
        return self.path.parent

    def require(self) -> None:
        """Raise when the file is there and cannot be honoured."""
        if self.status == ERROR:
            raise ManagedConfigError(f"{self.path}: {self.error}")


def system_directory(platform: str, environ: Mapping[str, str]) -> PurePath:
    """The system directory of a platform, as `sys.platform` names it.

    Pure: it reads only what it is given and creates nothing.
    """
    if platform == "win32":
        base = environ.get("PROGRAMDATA", "")
        if not base:
            raise ManagedConfigError(
                "%ProgramData% is not set: the system configuration cannot be located"
            )
        return PureWindowsPath(base) / APP
    if platform == "darwin":
        return PurePosixPath("/Library/Application Support") / APP
    return PurePosixPath("/etc") / APP


def current_system_directory() -> Path:
    """The system directory of the machine this process runs on."""
    return Path(system_directory(sys.platform, os.environ))


def read_source(
    kind: str,
    path: Path,
    parse: Callable[[Path, str], Any],
    *,
    jsonc: bool = False,
) -> Source:
    """The file at `path`, or its `.jsonc` twin when `jsonc` and it is not there.

    `parse` receives the path and the text and raises `ValueError` for a
    document it cannot read. The error kept never carries the file's content
    beyond what the parser's own reason says.
    """
    candidates = [path]
    if jsonc and path.suffix == ".toml":
        candidates.append(path.with_suffix(".jsonc"))
    for candidate in candidates:
        try:
            text = candidate.read_text(encoding="utf-8-sig")
        except FileNotFoundError, NotADirectoryError:
            if candidate.is_symlink():
                return Source(
                    kind, candidate, ERROR, error="a link that points to nothing"
                )
            continue
        except OSError as exc:
            reason = exc.strerror or type(exc).__name__
            return Source(kind, candidate, ERROR, error=f"cannot be read: {reason}")
        except UnicodeDecodeError:
            return Source(kind, candidate, ERROR, error="is not UTF-8 text")
        try:
            data = parse(candidate, text)
        # Some redefinitions leave the TOML library with no `ValueError` of its own.
        except (ValueError, TOMLKitError) as exc:
            return Source(kind, candidate, ERROR, error=f"corrupt: {exc}")
        return Source(kind, candidate, PRESENT, data=data)
    return Source(kind, path, MISSING)
