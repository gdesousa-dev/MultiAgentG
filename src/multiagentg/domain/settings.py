"""The runtime settings the product reads from its own configuration.

Five knobs of the polish set (B-42) describe how the runtime behaves: the
`shell` the agent's terminal runs, whether the `update` check runs at all, the
globs the file walkers skip, the caps a tool's output must respect and how long
an idle shell stays loaded. Each one is a section of `prefs.toml` —the state
folder and the project's `.mag` layer (P-120), read by the same reader every
other knob uses—, so a value keeps one meaning in the two layers and there is
no second configuration store for it.

This module holds the policy and nothing else: what a value means, when it
applies and what a text becomes under a cap. It opens no file and starts no
process; the reading lives with the agent-server mount
(`infrastructure/agent_server/runtime_settings.py`), the same split
`domain.media` and `media_limits` already have.

A value that is not the one its section declares raises `SettingsError` with
the key that broke, and the reader answers with the defaults instead of
refusing to work: a hand-edited file with an unreadable value does not stop the
terminal from running commands, it leaves the documented default in force.
"""

from dataclasses import dataclass
from fnmatch import fnmatch
from typing import Any


class SettingsError(ValueError):
    """A section whose value is not the one the product declares."""


def _tabla(data: Any, seccion: str) -> dict:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise SettingsError(f"{seccion} debe ser una tabla")
    return data


def _texto(data: dict, clave: str, defecto: str, seccion: str) -> str:
    valor = data.get(clave, defecto)
    if not isinstance(valor, str):
        raise SettingsError(f"{seccion}.{clave} debe ser texto")
    return valor.strip()


def _conteo(data: dict, clave: str, defecto: int, seccion: str, minimo: int) -> int:
    valor = data.get(clave, defecto)
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise SettingsError(f"{seccion}.{clave} debe ser un número entero")
    if valor < minimo:
        raise SettingsError(f"{seccion}.{clave} debe ser >= {minimo}")
    return valor


# --- [terminal] -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TerminalSetting:
    """The shell the agent's terminal runs its commands in.

    An empty `shell` is not a value of its own: it means "the mount decides",
    which is what the product has always done —on Windows the shell is fixed so
    that no probe runs (P-104), elsewhere the vendored terminal picks one. A
    non-empty value is the executable (a name resolved in `PATH` or a path) and
    the mount hands it to the terminal instead of deciding for itself.

    It is the shell of the product's own terminal, not a credential and not a
    command: a value that looks like one is refused by the rule every project
    layer already applies.
    """

    shell: str = ""

    @classmethod
    def from_dict(cls, data: Any) -> "TerminalSetting":
        return cls(shell=_texto(_tabla(data, "terminal"), "shell", "", "terminal"))


# --- [updates] --------------------------------------------------------------

#: What the product does with an update it finds. `notify` is the check the
#: product already ran when the interface asked for it; `disable` never runs it.
#: No mode installs anything: the product has no self-updater, so the policy
#: decides whether it LOOKS, and installing a version is the installer's job.
POLITICAS_UPDATE = ("notify", "disable")


@dataclass(frozen=True, slots=True)
class UpdatePolicy:
    """Whether the update check is allowed to run at all."""

    mode: str = "notify"

    @property
    def consulta(self) -> bool:
        """True when the check may go to the network."""
        return self.mode != "disable"

    @classmethod
    def from_dict(cls, data: Any) -> "UpdatePolicy":
        modo = _texto(_tabla(data, "updates"), "mode", "notify", "updates")
        if modo not in POLITICAS_UPDATE:
            raise SettingsError(
                f"updates.mode debe ser uno de {', '.join(POLITICAS_UPDATE)}"
            )
        return cls(mode=modo)


# --- [watcher] --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class WatcherSetting:
    """The globs a file walker of the product skips.

    The product has no watcher of its own: what reads the tree is the file
    listing tools and the repository map, both of which walk a working
    directory. This list is what those walkers skip, so a directory that only
    holds build output or dependencies stops being read over and over.

    A pattern names a file (`*.lock`), a directory (`build/`, `node_modules/`)
    or a path fragment (`dist/**`), and it is matched against the path relative
    to the working directory. An empty list is the product's behavior today:
    nothing is skipped.
    """

    ignore: tuple[str, ...] = ()

    def cubre(self, ruta: str) -> bool:
        """Whether a relative path falls inside one of the ignored globs."""
        relativa = str(ruta).replace("\\", "/")
        while relativa.startswith("./"):
            relativa = relativa[2:]
        return any(_cubre(patron, relativa) for patron in self.ignore)

    @classmethod
    def from_dict(cls, data: Any) -> "WatcherSetting":
        crudos = _tabla(data, "watcher").get("ignore", [])
        if isinstance(crudos, str) or not isinstance(crudos, list | tuple):
            raise SettingsError("watcher.ignore debe ser una lista de globs")
        globs = []
        for item in crudos:
            if not isinstance(item, str) or not item.strip():
                raise SettingsError("cada glob de watcher.ignore debe ser texto")
            globs.append(item.strip().replace("\\", "/"))
        return cls(ignore=tuple(globs))


def _cubre(patron: str, ruta: str) -> bool:
    """One glob against one relative path, with directories covering what is in them.

    `build/` covers `build` and everything under it, at any depth, because a
    walker meets the directory and not only its contents; a pattern without a
    trailing slash covers the file with that name and the directory with it.
    """
    limpio = patron.rstrip("/")
    if not limpio:
        return False
    return ruta == limpio or any(
        fnmatch(ruta, candidato)
        for candidato in (limpio, f"{limpio}/*", f"*/{limpio}", f"*/{limpio}/*")
    )


# --- [tool_output] ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OutputCaps:
    """The caps a tool's output must respect before the model reads it.

    `max_lines` and `max_bytes` bound the text an observation carries, which is
    where every observation's text comes from (`Observation.text` concatenates
    it). What a tool appends after that text —an exit code, a working
    directory— is metadata, not output, and is not counted.

    Zero means no cap, which is the product's behavior today: the knob exists so
    that a machine or a project can bound it, and it does not bound anything
    until it is set.
    """

    max_lines: int = 0
    max_bytes: int = 0

    @property
    def capped(self) -> bool:
        """True when at least one of the two caps is set."""
        return self.max_lines > 0 or self.max_bytes > 0

    def truncate(self, text: str) -> str:
        """The text within the caps, with a note where it was cut.

        The cut is by whole lines first and by bytes second, and a byte cut
        never lands inside a character. The note names the cap and where it is
        configured, so the model knows the answer was shortened and can ask for
        less.
        """
        if not text or not self.capped:
            return text
        antes = (len(text.splitlines()), len(text.encode("utf-8", errors="replace")))
        lineas = text.splitlines()
        cortado = False
        if self.max_lines and len(lineas) > self.max_lines:
            lineas = lineas[: self.max_lines]
            cortado = True
        salida = "\n".join(lineas)
        if self.max_bytes:
            crudo = salida.encode("utf-8", errors="replace")
            if len(crudo) > self.max_bytes:
                salida = crudo[: self.max_bytes].decode("utf-8", errors="ignore")
                cortado = True
        if not cortado:
            return text
        return f"{salida}\n{_nota(antes[0], antes[1])}"

    @classmethod
    def from_dict(cls, data: Any) -> "OutputCaps":
        tabla = _tabla(data, "tool_output")
        return cls(
            max_lines=_conteo(tabla, "max_lines", 0, "tool_output", 0),
            max_bytes=_conteo(tabla, "max_bytes", 0, "tool_output", 0),
        )


def _nota(lineas: int, bytes_: int) -> str:
    return (
        f"[output cut at {lineas} lines / {bytes_} bytes: the cap is "
        "tool_output.max_lines and tool_output.max_bytes in prefs.toml]"
    )


# --- [idle] -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IdleUnload:
    """How long an idle shell stays loaded, in seconds.

    A conversation's terminal holds a shell process for as long as the
    conversation lives. `unload_after` is how long that shell may sit unused
    before it is closed and the next command starts a fresh one: the state the
    shell carried (its working directory, its variables) goes with it, which is
    what unloading means.

    Zero never unloads, which is the product's behavior today.
    """

    unload_after: int = 0

    @property
    def enabled(self) -> bool:
        """True when something may be unloaded."""
        return self.unload_after > 0

    def due(self, ultimo_uso: float, ahora: float) -> bool:
        """True when `ultimo_uso` is further back than the knob allows."""
        return self.enabled and (ahora - ultimo_uso) >= self.unload_after

    @classmethod
    def from_dict(cls, data: Any) -> "IdleUnload":
        return cls(
            unload_after=_conteo(_tabla(data, "idle"), "unload_after", 0, "idle", 0)
        )
