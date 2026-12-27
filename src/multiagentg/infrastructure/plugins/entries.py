"""The parts of a local plugin: the files that are its server, its TUI and its RPC.

A plugin folder names its parts in one of two ways: the `exports` of a named
`package.json`, or files with a fixed name in its root (`server` or `index`,
`tui`, `rpc`). This module answers which files those are, once, so that whoever
runs a part later does not repeat the rules (spec 030). The rules are the ones of
the pinned host the parts are written for, less what it does with a package that
is not on this disk.

Finding a part is not running it, and nothing here can:

- the only file that is opened is `package.json`, and at most one byte past
  `MANIFEST_CAP` of it. A part is looked at with `lstat` and never read;
- a part is a regular file inside the package folder, with every link followed by
  hand (`descubrimiento.destino_dentro`). A link that leaves is refused before
  anything on the other side is touched;
- a target in a form this module does not support refuses the package. It never
  falls back to the next key or to the root files, because that would run
  something the package did not ask for.

A refusal says which key or file is wrong and not what it contains: the text of a
manifest is a repository's, and it can be long, forged or carry a key.

GUI parts are not detected: `PluginEntries.gui` is reserved for them.

Layer: infrastructure (2).
"""

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from multiagentg.infrastructure.plugins.descubrimiento import (
    destino_dentro,
    escrita_asi,
)

#: Where a plugin came from: its declaration, or the folder it was found in.
Origin = Literal["manifest", "project-discovery", "global-discovery"]

MANIFEST = "package.json"

#: The largest `package.json` that is read, in bytes.
MANIFEST_CAP = 65_536

#: What is added to a name without a suffix that is not there, in order.
SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs", ".cts", ".cjs")

#: The keys of `exports` and the root files of each part; the first found is it.
SERVER_KEYS, SERVER_FILES = ("./server", "."), ("server", "index")
TUI_KEYS, TUI_FILES = ("./tui",), ("tui",)
RPC_KEYS, RPC_FILES = ("./rpc",), ("rpc",)

#: What a target cannot carry. It is a URL for the host, so `%`, `?` and `#`
#: do not mean themselves; `\` and `:` are a separator and a drive, or a hidden
#: stream, on Windows only.
RESERVED = frozenset("\\%?#:")


class EntriesRefused(ValueError):
    """A package whose parts cannot be resolved; the reason is in the message."""


@dataclass(frozen=True, slots=True)
class PluginEntries:
    """The resolved parts of one plugin. Every path is absolute and has no link.

    `package` is the folder of a package, and the file itself of a direct file.
    `name` is the one of `package.json` when its `exports` gave the parts. `gui`
    is reserved. `terminal_only` says there is a TUI and no server to start.
    """

    package: Path
    name: str | None = None
    server: Path | None = None
    tui: Path | None = None
    gui: Path | None = None
    rpc: Path | None = None
    origin: Origin = "manifest"
    terminal_only: bool = False

    @property
    def direct(self) -> bool:
        """True for a direct file, whose id nobody knows until it runs."""
        return self.server == self.package

    def parts(self) -> tuple[str, ...]:
        """The names of the parts there are."""
        return tuple(
            part
            for part in ("server", "tui", "gui", "rpc")
            if getattr(self, part) is not None
        )


def resolve_entries(package: Path, origin: Origin = "manifest") -> PluginEntries:
    """The parts of the plugin in `package`, a folder with its links resolved.

    An empty name is a folder for the host, exports or not, so it takes the root
    files like a package without a manifest.
    """
    manifest = _read_manifest(package)
    name = manifest.get("name")
    if isinstance(name, str) and name and "exports" in manifest:
        exports = _checked_exports(manifest["exports"])
        server = _exported(package, exports, SERVER_KEYS)
        tui = _exported(package, exports, TUI_KEYS)
        rpc = _exported(package, exports, RPC_KEYS)
    else:
        name = None
        server = _in_root(package, SERVER_FILES)
        tui = _in_root(package, TUI_FILES)
        rpc = _in_root(package, RPC_FILES)
    return PluginEntries(
        package=package,
        name=name,
        server=server,
        tui=tui,
        rpc=rpc,
        origin=origin,
        terminal_only=tui is not None and server is None,
    )


# --- package.json ----------------------------------------------------------------


def _read_manifest(package: Path) -> dict[str, Any]:
    """`package.json` as an object; empty when there is none, or it is not one."""
    try:
        path = _regular_file(package, (MANIFEST,), MANIFEST)
    except IsADirectoryError as exc:
        raise EntriesRefused(f"{MANIFEST} no es un fichero") from exc
    if path is None:
        return {}
    try:
        text = _read_bounded(path).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EntriesRefused(f"{MANIFEST} no es UTF-8") from exc
    except OSError as exc:
        raise EntriesRefused(
            f"{MANIFEST} no se pudo leer: {type(exc).__name__}"
        ) from exc
    try:
        # Python reads NaN and Infinity, and refuses a very long integer; JSON
        # does the opposite in both.
        value = json.loads(text, parse_constant=_not_json, parse_int=float)
    except RecursionError as exc:
        raise EntriesRefused(
            f"{MANIFEST} anida más niveles de los que se pueden leer"
        ) from exc
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _not_json(constant: str) -> None:
    raise ValueError(constant)


def _read_bounded(path: Path) -> bytes:
    """The bytes of `path`, reading at most one past the cap.

    `path` was looked at before being opened, so what was opened has to be that
    same file: another process could have put a link, or a pipe, in its place.
    """
    flags = os.O_RDONLY
    for flag in ("O_BINARY", "O_NOFOLLOW", "O_NONBLOCK", "O_CLOEXEC"):
        flags |= getattr(os, flag, 0)
    before = os.lstat(path)
    descriptor = os.open(path, flags)
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened):
            raise EntriesRefused(f"{MANIFEST} ha cambiado mientras se leía")
        data = b""
        while len(data) <= MANIFEST_CAP:
            block = os.read(descriptor, MANIFEST_CAP + 1 - len(data))
            if not block:
                return data
            data += block
    finally:
        os.close(descriptor)
    raise EntriesRefused(f"{MANIFEST} pasa de {MANIFEST_CAP} bytes")


def _checked_exports(exports: object) -> dict[str, object]:
    if not isinstance(exports, dict):
        raise EntriesRefused(f"'exports' de {MANIFEST} no es una tabla de rutas")
    if any(not key.startswith(".") for key in exports):
        raise EntriesRefused(
            f"'exports' de {MANIFEST} usa condiciones, que no se admiten: cada "
            "clave es una ruta que empieza por '.'"
        )
    return exports


# --- One part --------------------------------------------------------------------


def _exported(
    package: Path, exports: dict[str, object], keys: tuple[str, ...]
) -> Path | None:
    """The file of the first of `keys` that is there and leads to one."""
    for key in keys:
        if key not in exports:
            continue
        label = f"el destino de {key!r} en {MANIFEST}"
        segments = _segments(exports[key], label)
        if segments:
            found = _file_of(package, segments, label)
            if found is not None:
                return found
    return None


def _in_root(package: Path, names: tuple[str, ...]) -> Path | None:
    for name in names:
        found = _file_of(package, (name,), f"el fichero {name!r} de la raíz")
        if found is not None:
            return found
    return None


def _segments(target: object, label: str) -> tuple[str, ...]:
    """The components of a target, or () when it is written as a folder."""
    if not isinstance(target, str):
        raise EntriesRefused(f"{label} no es un texto")
    if (
        not target.startswith("./")
        or not target.isprintable()
        or not RESERVED.isdisjoint(target)
    ):
        raise EntriesRefused(
            f"{label} no es una ruta relativa que empiece por './' y sin "
            "ninguno de estos caracteres: \\ % ? # :"
        )
    if target.endswith("/"):
        return ()
    segments = tuple(segment for segment in target[2:].split("/") if segment)
    if any(s in (".", "..") or s.lower() == "node_modules" for s in segments):
        raise EntriesRefused(f"{label} pasa por '.', '..' o 'node_modules'")
    return segments


def _file_of(package: Path, segments: tuple[str, ...], label: str) -> Path | None:
    """The file `segments` name, with a suffix added when they carry none.

    A folder with that name ends the search, as it does in the host: it is not a
    missing file, so no suffix is tried after it.
    """
    *parents, last = segments
    suffixes = ("",) if last.rfind(".") > 0 else ("", *SUFFIXES)
    for suffix in suffixes:
        try:
            found = _regular_file(package, (*parents, last + suffix), label)
        except IsADirectoryError:
            return None
        if found is not None:
            return found
    return None


def _regular_file(package: Path, segments: tuple[str, ...], label: str) -> Path | None:
    """The real path of a file of the package, or None when it is not there.

    A folder is an `IsADirectoryError`. A link that leaves the package, a file
    that cannot be looked at and anything that is not a file are refusals.
    """
    path = package.joinpath(*segments)
    real = destino_dentro(path, package)
    if real is None:
        raise EntriesRefused(f"{label} es, o atraviesa, un enlace que sale del plugin")
    try:
        # As written, and as the links on the way spell it.
        if not escrita_asi(path, package) or not escrita_asi(real, package):
            return None
        mode = os.lstat(real).st_mode
    except FileNotFoundError, NotADirectoryError:
        return None
    except OSError as exc:
        raise EntriesRefused(
            f"{label} no se pudo comprobar: {type(exc).__name__}"
        ) from exc
    if stat.S_ISDIR(mode):
        raise IsADirectoryError(label)
    if not stat.S_ISREG(mode):
        raise EntriesRefused(f"{label} no es un fichero")
    return real
