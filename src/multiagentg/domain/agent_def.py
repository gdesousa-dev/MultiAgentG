"""A declared agent: its mode, permission mode, tools, rules and brain.

Pure domain: no I/O, no imports of other layers. This is the data type of the
agent manifest that `agents.toml` declares. Reading and writing that file (and
checking the brain against `brains.toml`) is infrastructure and lives in
`mag_api`, next to `prefs.toml`, `permisos.toml` and `hooks.toml`.

This reuses what already exists and invents neither a second permission
mechanism nor a second source of model:

- the mode (`plan`/`build`) and the permission mode
  (`preguntar`/`automatico`/`bypass`) are `domain.risk.modes`, the two axes the
  execution gate has always decided with;
- the permission rules are `domain.risk.reglas.Regla` —the very rule
  `permisos.toml` writes— held per agent and decided by the same
  `application.command_gate` the gate has always used. An agent that runs
  decides with ITS rules, not the global ones, so it never gets more than it
  declares;
- the model is NOT stored here. An agent names a brain profile of `brains.toml`
  (`BrainProfile`, the registry's single source of truth) and, optionally, one
  of that profile's active models. Nothing infers a model id from a name.

A malformed declaration, or one with an unknown field, is an error carrying its
reason: it is not accepted "to see what happens" (`AgentDefinitionError`).
"""

from dataclasses import dataclass

from multiagentg.domain.brain import PROFILE_NAME
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import VEREDICTOS, Regla

#: Claves que una declaración de agente acepta. Cualquier otra es desconocida.
CAMPOS = frozenset({"name", "brain", "model", "mode", "permission", "tools", "reglas"})


class AgentDefinitionError(ValueError):
    """Una declaración de agente inválida; el motivo va en el mensaje."""


@dataclass(frozen=True, slots=True)
class AgentDefinition:
    """Un agente declarado. Su nombre lo identifica en el manifiesto.

    `brain` es el nombre de un perfil de `brains.toml` y `model`, si está
    presente, uno de los modelos activos de ese perfil: juntos resuelven el
    modelo con el que el agente corre, sin guardar aquí ningún identificador de
    modelo. `mode`, `permission`, `tools` y `reglas` son lo que el agente puede
    hacer, y la puerta decide exactamente con eso.
    """

    name: str
    brain: str
    model: str | None
    mode: AgentMode
    permission: PermissionMode
    tools: tuple[str, ...] = ()
    reglas: tuple[Regla, ...] = ()


def _texto_no_vacio(datos: dict, clave: str) -> str:
    valor = datos.get(clave, "")
    if not isinstance(valor, str) or not valor.strip():
        raise AgentDefinitionError(f"el agente necesita {clave!r} como texto no vacío")
    return valor


def _reglas(crudas: object) -> tuple[Regla, ...]:
    if not isinstance(crudas, list):
        raise AgentDefinitionError(
            "reglas debe ser una lista de tablas [[agentes.reglas]]"
        )
    reglas: list[Regla] = []
    for item in crudas:
        if not isinstance(item, dict):
            raise AgentDefinitionError("cada regla debe ser una tabla")
        herramienta = str(item.get("herramienta", ""))
        patron = str(item.get("patron", ""))
        veredicto = str(item.get("veredicto", ""))
        if not herramienta or not patron:
            raise AgentDefinitionError("regla sin herramienta o patrón")
        if veredicto not in VEREDICTOS:
            raise AgentDefinitionError(
                f"veredicto no válido en una regla: {veredicto!r} "
                f"(uno de {', '.join(VEREDICTOS)})"
            )
        reglas.append(Regla(herramienta, patron, veredicto))
    return tuple(reglas)


def _tools(crudas: object) -> tuple[str, ...]:
    if crudas is None:
        return ()
    if not isinstance(crudas, list):
        raise AgentDefinitionError("tools debe ser una lista de nombres")
    vistas: list[str] = []
    for item in crudas:
        if not isinstance(item, str) or not item.strip():
            raise AgentDefinitionError(
                "cada herramienta de tools debe ser texto no vacío"
            )
        if item not in vistas:
            vistas.append(item)
    return tuple(vistas)


def definicion(datos: object) -> AgentDefinition:
    """Validate a raw agent table and return its `AgentDefinition`.

    Every field is checked against the axes that already exist: the name against
    `PROFILE_NAME`, the mode against `AgentMode`, the permission against
    `PermissionMode` and each rule against `Regla`/`VEREDICTOS`. An unknown
    field, a malformed table or a missing required field is an
    `AgentDefinitionError` with its reason. The brain and the model are validated
    for shape only here; whether the brain exists and the model is one of its
    active ones is a registry question the loader answers.
    """
    if not isinstance(datos, dict):
        raise AgentDefinitionError("cada [[agents]] debe ser una tabla TOML")
    desconocidas = sorted(set(datos) - CAMPOS)
    if desconocidas:
        raise AgentDefinitionError(
            "campo desconocido en el agente: "
            + ", ".join(repr(c) for c in desconocidas)
        )
    name = _texto_no_vacio(datos, "name")
    if PROFILE_NAME.fullmatch(name) is None:
        raise AgentDefinitionError(f"name {name!r} no válido (a-z, 0-9, _ o -, máx 32)")
    brain = _texto_no_vacio(datos, "brain")
    modo_crudo = _texto_no_vacio(datos, "mode")
    permiso_crudo = _texto_no_vacio(datos, "permission")
    try:
        modo = AgentMode(modo_crudo)
    except ValueError as exc:
        raise AgentDefinitionError(
            f"mode {modo_crudo!r} no válido (plan o build)"
        ) from exc
    try:
        permiso = PermissionMode(permiso_crudo)
    except ValueError as exc:
        raise AgentDefinitionError(
            f"permission {permiso_crudo!r} no válido (preguntar, automatico o bypass)"
        ) from exc
    model_crudo = datos.get("model", None)
    if model_crudo is not None and (
        not isinstance(model_crudo, str) or not model_crudo.strip()
    ):
        raise AgentDefinitionError("model debe ser texto no vacío o no estar")
    return AgentDefinition(
        name=name,
        brain=brain,
        model=model_crudo,
        mode=modo,
        permission=permiso,
        tools=_tools(datos.get("tools", None)),
        reglas=_reglas(datos.get("reglas", [])),
    )
