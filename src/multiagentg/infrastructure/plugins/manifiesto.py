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

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from multiagentg.application.hooks import HOOKS, MODOS
from multiagentg.domain.json_types import JsonValue
from multiagentg.domain.plugin_selection import is_plugin_id

#: Keys a `[[plugins]]` entry accepts. Anything else is unknown and is refused.
CAMPOS = frozenset({"name", "source", "hooks", "options", "runtime"})

#: The closed, case-sensitive prefixes that name a remote source. Matching is
#: exact on the prefix: `GitHub:` is not one of them and is read as a path.
#: A bare package name is not one either: it is only a filesystem path, and
#: existence and containment decide it.
PREFIJOS_REMOTOS = (
    "github:",
    "git@",
    "git://",
    "ssh://",
    "git+ssh://",
    "git+http://",
    "git+https://",
    "http://",
    "https://",
    "file://",
    "npm:",
)

#: The range of a TOML integer.
_ENTERO = range(-(2**63), 2**63)

#: The name a discovered folder or file can have: the same shape as a profile or
#: an agent name. A declaration may also use a plugin id, dots included.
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
    # Out of the repr: an option can be a credential, and a repr ends in logs.
    options: Mapping[str, JsonValue] = field(default_factory=dict, repr=False)
    runtime: Literal["javascript"] | None = None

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


def validar_nombre(valor: str) -> str:
    """The name of a declaration: a plugin id as written, or a discovery name.

    A discovery name (`_x`, or one with blanks around) is still accepted, so no
    declaration that was read before stops being read.
    """
    if is_plugin_id(valor):
        return valor
    try:
        return validar_nombre_descubierto(valor)
    except PluginNoDeclarado as exc:
        if not valor.strip():
            raise
        raise PluginNoDeclarado(
            f"name {valor.strip()!r} no válido (a-z, 0-9, _, - o ., máx 64)"
        ) from exc


def validar_nombre_descubierto(valor: str) -> str:
    """The name of a discovered plugin, validated and stripped.

    It is the same rule `declarado` applies to a `[[plugins]]` entry, exposed
    on its own because the lifecycle writer validates a NAME before there is
    any entry to validate.
    """
    nombre = valor.strip()
    if not nombre:
        raise PluginNoDeclarado("el plugin necesita 'name' como texto no vacío")
    if _NOMBRE.fullmatch(nombre) is None:
        raise PluginNoDeclarado(f"name {nombre!r} no válido (a-z, 0-9, _ o -, máx 32)")
    return nombre


def _valor(valor: object, clave: str) -> JsonValue:
    """`valor` as plain data, or a refusal that names the key and never the value."""
    if isinstance(valor, str | bool):
        return valor
    if isinstance(valor, int) and valor in _ENTERO:
        return valor
    if isinstance(valor, float) and math.isfinite(valor):
        return valor
    if isinstance(valor, list):
        return [_valor(v, f"{clave}.{i}") for i, v in enumerate(valor)]
    if isinstance(valor, dict) and all(isinstance(k, str) for k in valor):
        return {k: _valor(v, f"{clave}.{k}") for k, v in valor.items()}
    tipo = type(valor).__name__
    if isinstance(valor, float):
        tipo = "número no finito"
    elif isinstance(valor, int):
        tipo = "entero fuera de 64 bits"
    raise PluginNoDeclarado(f"valor no admitido en {clave}: {tipo}")


def _opciones(crudas: object) -> dict[str, JsonValue]:
    # A parsed TOML item unwraps into the plain data it stands for.
    desenvolver = getattr(crudas, "unwrap", None)
    if desenvolver is not None:
        crudas = desenvolver()
    if not isinstance(crudas, dict) or not all(isinstance(k, str) for k in crudas):
        raise PluginNoDeclarado(
            f"options debe ser una tabla, no {type(crudas).__name__}"
        )
    return {k: _valor(v, f"options.{k}") for k, v in crudas.items()}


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
    _texto_no_vacio(datos, "name")
    name = validar_nombre(datos["name"])
    source = _texto_no_vacio(datos, "source")
    runtime = None
    if "runtime" in datos:
        if datos["runtime"] != "javascript":
            raise PluginNoDeclarado('runtime solo admite "javascript"')
        runtime = "javascript"
    return PluginDeclarado(
        name=name,
        source=source,
        hooks=_hooks(datos.get("hooks")),
        options=_opciones(datos.get("options", {})),
        runtime=runtime,
    )


def es_fuente_local(source: str) -> bool:
    """True only for a source that is a path on this machine.

    The vendored SDK would fetch a plugin from a repository or a marketplace
    with `github:owner/repo`, a git URL or an installed-plugin registry. None of
    that is admitted here: this product loads plugins from the folder the owner
    put them in, and a remote source is refused with its reason before anything
    is downloaded. The matrix of prefixes is closed and case-sensitive
    (`PREFIJOS_REMOTOS`); everything else is a path, and a path still has to
    exist inside the plugins folder before it is used.
    """
    texto = source.strip()
    if not texto:
        return False
    return not texto.startswith(PREFIJOS_REMOTOS)
