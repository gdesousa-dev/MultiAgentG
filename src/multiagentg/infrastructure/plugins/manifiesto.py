"""The declared plugin: what `plugins.toml` says about one plugin (P-122).

Pure: no I/O and no imports of other layers. This is the data type of the
manifest entry that authorizes a plugin —the same job
`domain.agent_def.AgentDefinition` does for `agents.toml`— and its validation
is the first half of the gate: a declaration that is not well formed is refused
with its reason, never accepted "to see what happens".

The hooks a declaration admits are the four points of the turn that already
exist (`application.hooks.HOOKS`) with the three modes that already exist
(`application.hooks.MODOS`). There is no second vocabulary: a plugin declares
`pre_tool = "ask"` and that means exactly what `hooks.toml` means by it, which
is what `sentido_de_hook` decides.
"""

import re
from dataclasses import dataclass

from multiagentg.application.hooks import HOOKS, MODOS

#: Keys a `[[plugins]]` entry accepts. Anything else is unknown and is refused.
CAMPOS = frozenset({"name", "source", "hooks"})

#: The name of a plugin: the same shape as a profile or an agent name, so the
#: manifest, the tray and the logs all read it the same way.
_NOMBRE = re.compile(r"[a-z0-9_-]{1,32}")


class PluginNoDeclarado(ValueError):
    """A plugin that is not declared, or a declaration that is not well formed.

    The reason travels in the message: the gate answers with it, because a
    refusal nobody can read is a refusal nobody can fix.
    """


@dataclass(frozen=True, slots=True)
class PluginDeclarado:
    """What the manifest authorizes: one plugin by name and by local source.

    `hooks` is the closed list of points of the turn this plugin exposes, each
    with its mode. A point that is not in it does not run —that is the whole
    permission the plugin has— and the decision for the ones that are comes
    from `sentido_de_hook`, not from here.
    """

    name: str
    source: str
    hooks: tuple[tuple[str, str], ...] = ()

    def modo(self, punto: str) -> str | None:
        """The declared mode of `punto`, or None if the point is not declared."""
        for hook, modo in self.hooks:
            if hook == punto:
                return modo
        return None


def _texto_no_vacio(datos: dict, clave: str) -> str:
    valor = datos.get(clave, "")
    if not isinstance(valor, str) or not valor.strip():
        raise PluginNoDeclarado(f"el plugin necesita {clave!r} como texto no vacío")
    return valor.strip()


def _hooks(crudas: object) -> tuple[tuple[str, str], ...]:
    """The declared points with their modes, in the order `HOOKS` reads them.

    An unknown point, an unknown mode or a duplicated point is an error with its
    reason. A declaration with no hooks is valid: a plugin that exposes nothing
    has nothing to run, and saying so out loud is better than inventing an
    empty hook for it.
    """
    if crudas is None:
        return ()
    if not isinstance(crudas, dict):
        raise PluginNoDeclarado("hooks debe ser una tabla [plugins.hooks]")
    desconocidos = sorted(set(crudas) - set(HOOKS))
    if desconocidos:
        raise PluginNoDeclarado(
            "punto del turno desconocido en hooks: "
            + ", ".join(repr(c) for c in desconocidos)
            + f" (uno de {', '.join(HOOKS)})"
        )
    filas: list[tuple[str, str]] = []
    for hook in HOOKS:
        if hook not in crudas:
            continue
        modo = crudas[hook]
        if modo not in MODOS:
            raise PluginNoDeclarado(
                f"modo no válido para el hook {hook}: {modo!r} "
                f"(uno de {', '.join(MODOS)})"
            )
        filas.append((hook, str(modo)))
    return tuple(filas)


def declarado(datos: object) -> PluginDeclarado:
    """Validate a raw `[[plugins]]` table and return its `PluginDeclarado`."""
    if not isinstance(datos, dict):
        raise PluginNoDeclarado("cada [[plugins]] debe ser una tabla TOML")
    desconocidas = sorted(set(datos) - CAMPOS)
    if desconocidas:
        raise PluginNoDeclarado(
            "campo desconocido en el plugin: "
            + ", ".join(repr(c) for c in desconocidas)
        )
    name = _texto_no_vacio(datos, "name")
    if _NOMBRE.fullmatch(name) is None:
        raise PluginNoDeclarado(f"name {name!r} no válido (a-z, 0-9, _ o -, máx 32)")
    source = _texto_no_vacio(datos, "source")
    return PluginDeclarado(name=name, source=source, hooks=_hooks(datos.get("hooks")))


def es_fuente_local(source: str) -> bool:
    """True only for a source that is a path on this machine.

    The vendored SDK would fetch a plugin from a repository or a marketplace
    with `github:owner/repo`, a git URL or an installed-plugin registry. None of
    that is admitted here: this product loads plugins from the folder the owner
    put them in, and a remote source is refused with its reason before anything
    is downloaded.
    """
    texto = source.strip()
    if not texto:
        return False
    return not texto.startswith(
        ("github:", "git@", "git://", "https://", "http://", "file://")
    )
