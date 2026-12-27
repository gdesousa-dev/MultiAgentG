"""A declared agent: invocation, execution, permission, tools, rules and brain.

Two axes are declared apart. `mode` is WHERE the agent may be invoked —as the
primary agent of a conversation, as a subagent, or both (`all`)— and
`execution` is the plan/build axis the execution gate decides with. A legacy
`mode = "plan"` or `mode = "build"` is read as a primary agent with that
execution, and the file that declares it is not rewritten.

Pure domain: no I/O, no imports of other layers. This is the data type of the
agent manifest that `agents.toml` declares. Reading and writing that file (and
checking the brain against `brains.toml`) is infrastructure and lives in
`mag_api`, next to `prefs.toml`, `permisos.toml` and `hooks.toml`.

This reuses what already exists and invents neither a second permission
mechanism nor a second source of model:

- the execution (`plan`/`build`) and the permission mode
  (`preguntar`/`automatico`/`bypass`) are `domain.risk.modes`, the two axes the
  execution gate has always decided with;
- the permission rules are `domain.risk.reglas.Regla` —the very rule
  `permisos.toml` writes— held per agent and decided by the same
  `application.command_gate` the gate has always used. An agent that runs
  decides with ITS rules, not the global ones, so it never gets more than it
  declares;
- the model is NOT stored here. An agent names a brain profile of `brains.toml`
  (`BrainProfile`, the registry's single source of truth) and, optionally, one
  of that profile's active models —with the `#variant` syntax
  `domain.brain.partir_variante` already splits—. Nothing infers a model id from
  a name.

The authoring detail an agent can declare beside that (`steps`, `hidden`,
`color`, `disabled` and the `request` overlay) is validation only: what each one
does lives where it is consumed —the cap in the execution gate, the flags in the
manifest listing, the overlay in the LLM the agent is seeded with— so a flag
nobody reads is not shipped as one.

A malformed declaration, or one with an unknown field, is an error carrying its
reason: it is not accepted "to see what happens" (`AgentDefinitionError`).
"""

import re
from dataclasses import dataclass, replace
from enum import StrEnum

from multiagentg.domain.brain import PROFILE_NAME
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import VEREDICTOS, Regla


class AgentInvocation(StrEnum):
    """Where a declared agent may be invoked; `all` is both, never a call."""

    PRIMARY = "primary"
    SUBAGENT = "subagent"
    ALL = "all"


#: What a call may be. `all` is something a declaration says, never a call.
CALL_KINDS = (AgentInvocation.PRIMARY, AgentInvocation.SUBAGENT)


def can_be_invoked(mode: AgentInvocation, invocation: str) -> bool:
    """Whether a declaration of this `mode` accepts this kind of call."""
    return invocation in CALL_KINDS and mode in (invocation, AgentInvocation.ALL)


#: Claves que una declaración de agente acepta. Cualquier otra es desconocida.
CAMPOS = frozenset(
    {
        "name",
        "brain",
        "model",
        "mode",
        "execution",
        "permission",
        "tools",
        "reglas",
        "steps",
        "hidden",
        "color",
        "disabled",
        "request",
    }
)

#: The keys a `request` overlay accepts. Nothing else is an overlay: a field
#: that is not a header or a body field has no place to travel to.
CAMPOS_DE_REQUEST = frozenset({"headers", "body"})

#: A header name is a token, and nothing else: with a space, a colon or a
#: control character inside it is not a header the product can send.
NOMBRE_DE_CABECERA = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")

#: The colour the interface paints the agent with: a six-digit hex value, the
#: form the reference product documents for it. A name or a three-digit form is
#: not one, and inventing a palette here would be inventing a vocabulary.
COLOR = re.compile(r"#[0-9a-fA-F]{6}")

#: The values a body field of the overlay can carry: the plain ones. A table or
#: a list is not refused because it is exotic but because nothing in this
#: product reads it back, and a value nobody reads is a value nobody can prove.
VALORES_DE_CUERPO = (str, int, float, bool)


class AgentDefinitionError(ValueError):
    """Una declaración de agente inválida; el motivo va en el mensaje."""


@dataclass(frozen=True, slots=True)
class RequestOverlay:
    """The headers and body fields an agent's calls carry, and no other's.

    It is the overlay the reference product calls `request`: a map of headers
    and a map of body fields that travel with the calls of THIS agent, so a
    credential or a routing field of one agent never rides on another's. It is
    stored here as pairs, which is the only shape a TOML manifest can declare
    and the one a frozen value can hold; `cabeceras()` and `cuerpo()` are what
    a consumer hands to the call.
    """

    headers: tuple[tuple[str, str], ...] = ()
    body: tuple[tuple[str, str | int | float | bool], ...] = ()

    def cabeceras(self) -> dict[str, str]:
        """The headers as a map, in declaration order."""
        return dict(self.headers)

    def cuerpo(self) -> dict[str, str | int | float | bool]:
        """The body fields as a map, in declaration order."""
        return dict(self.body)

    def vacio(self) -> bool:
        """True when it declares nothing: nothing then travels at all."""
        return not self.headers and not self.body

    def texts(self) -> tuple[str, ...]:
        """Its text values, which are what may be a credential."""
        fields = tuple(value for _, value in self.body if isinstance(value, str))
        return (*(value for _, value in self.headers), *fields)


#: The body field of a stored model where the reference to an overlay is. It never
#: leaves with a call.
OVERLAY_FIELD = "mag_request_overlay"


@dataclass(frozen=True, slots=True)
class OverlayReference:
    """Whose overlay the calls of a model carry: what is stored instead of it.

    `brain` is the brain the agent was declared for when the model was made: the
    values it declares for another one are not for this model. `cwd` is where the
    declaration is read, with the project's layer, or empty for the state's alone.
    """

    agent: str
    brain: str
    invocation: str
    cwd: str = ""

    def stored(self) -> dict[str, str]:
        return {
            "agent": self.agent,
            "brain": self.brain,
            "invocation": self.invocation,
            "cwd": self.cwd,
        }

    @classmethod
    def read(cls, stored: object) -> "OverlayReference | None":
        """The reference as it was stored, or None when it is not one."""
        if not isinstance(stored, dict) or set(stored) != set(cls.__slots__):
            return None
        if not all(isinstance(value, str) for value in stored.values()):
            return None
        return cls(**stored) if stored["agent"] and stored["brain"] else None


@dataclass(frozen=True, slots=True)
class AgentDefinition:
    """Un agente declarado. Su nombre lo identifica en el manifiesto.

    `brain` es el nombre de un perfil de `brains.toml` y `model`, si está
    presente, uno de los modelos activos de ese perfil —que puede llevar una
    variante (`modelo#variante`)—: juntos resuelven el modelo con el que el
    agente corre, sin guardar aquí ningún identificador de modelo. `execution`,
    `permission`, `tools` y `reglas` son lo que el agente puede hacer, y la
    puerta decide exactamente con eso; `mode` es dónde puede invocarse.

    Lo demás es detalle de autor: `steps` es el tope de pasos de modelo de una
    corrida (la puerta retira las herramientas al alcanzarlo), `hidden` lo
    esconde de los listados sin quitarlo, `color` es el color con el que la
    interfaz lo pinta, `disabled` lo retira de su nivel de configuración y
    `request` es lo que sus llamadas llevan y las de los demás no.
    """

    name: str
    brain: str
    model: str | None
    mode: AgentInvocation
    permission: PermissionMode
    execution: AgentMode = AgentMode.BUILD
    tools: tuple[str, ...] = ()
    reglas: tuple[Regla, ...] = ()
    steps: int | None = None
    hidden: bool = False
    color: str | None = None
    disabled: bool = False
    request: RequestOverlay = RequestOverlay()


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


def _steps(crudas: object) -> int | None:
    """The maximum number of model steps of one run, or None without a cap.

    A cap is a positive whole number of steps: a zero would refuse the first
    one, and a fraction or a text would be a cap nobody can count. It is stored
    as declared; what it does is the execution gate's, and with no value the
    behaviour is the one of always.
    """
    if crudas is None:
        return None
    if isinstance(crudas, bool) or not isinstance(crudas, int):
        raise AgentDefinitionError("steps debe ser un entero positivo o no estar")
    if crudas < 1:
        raise AgentDefinitionError(f"steps debe ser al menos 1 (se declaró {crudas})")
    return crudas


def _bandera(crudas: object, clave: str) -> bool:
    """A flag as declared, which is a boolean and nothing else."""
    if crudas is None:
        return False
    if not isinstance(crudas, bool):
        raise AgentDefinitionError(f"{clave} debe ser true o false")
    return crudas


def _color(crudas: object) -> str | None:
    """The colour the interface paints the agent with, or None.

    A six-digit hex value, the form the reference product documents for it. A
    name is not one, and no palette is invented here: a value that is not a hex
    colour is what the manifest declared, and this says so instead of guessing
    at a colour.
    """
    if crudas is None:
        return None
    if not isinstance(crudas, str) or COLOR.fullmatch(crudas) is None:
        raise AgentDefinitionError(
            f"color {crudas!r} no válido: se espera un hexadecimal de seis "
            "dígitos, por ejemplo '#ff6b6b'"
        )
    return crudas


def _cabeceras(crudas: object) -> tuple[tuple[str, str], ...]:
    """The header map of the overlay, as pairs.

    The name is a token and the value is text with no control character in it:
    a value with a newline inside would not be a header but an injection into
    the request, and the overlay exists so that what an agent's calls carry is
    exactly what its declaration says.
    """
    if crudas is None:
        return ()
    if not isinstance(crudas, dict):
        raise AgentDefinitionError("request.headers debe ser una tabla de cabeceras")
    pares: list[tuple[str, str]] = []
    for nombre, valor in crudas.items():
        if not isinstance(nombre, str) or NOMBRE_DE_CABECERA.fullmatch(nombre) is None:
            raise AgentDefinitionError(
                f"nombre de cabecera no válido en request.headers: {nombre!r}"
            )
        if not isinstance(valor, str) or not valor:
            raise AgentDefinitionError(
                f"el valor de la cabecera {nombre!r} debe ser texto no vacío"
            )
        if any(caracter < " " and caracter != "\t" for caracter in valor):
            raise AgentDefinitionError(
                f"el valor de la cabecera {nombre!r} lleva un carácter de "
                "control: no es una cabecera que se pueda mandar"
            )
        pares.append((nombre, valor))
    return tuple(pares)


def _cuerpo(crudas: object) -> tuple[tuple[str, str | int | float | bool], ...]:
    """The body map of the overlay, as pairs.

    The values are the plain ones —text, whole numbers, decimals and booleans—
    because those are what a call carries as a field and what a manifest can
    declare without a second shape to read back.
    """
    if crudas is None:
        return ()
    if not isinstance(crudas, dict):
        raise AgentDefinitionError("request.body debe ser una tabla de campos")
    pares: list[tuple[str, str | int | float | bool]] = []
    for nombre, valor in crudas.items():
        if not isinstance(nombre, str) or not nombre.strip():
            raise AgentDefinitionError(
                f"nombre de campo no válido en request.body: {nombre!r}"
            )
        if not isinstance(valor, VALORES_DE_CUERPO):
            raise AgentDefinitionError(
                f"el valor del campo {nombre!r} debe ser texto, número o booleano"
            )
        pares.append((nombre, valor))
    return tuple(pares)


def _request(crudas: object) -> RequestOverlay:
    """The overlay of an agent: its headers and body fields, or nothing."""
    if crudas is None:
        return RequestOverlay()
    if not isinstance(crudas, dict):
        raise AgentDefinitionError("request debe ser una tabla con headers y body")
    desconocidas = sorted(set(crudas) - CAMPOS_DE_REQUEST)
    if desconocidas:
        raise AgentDefinitionError(
            "campo desconocido en request: " + ", ".join(repr(c) for c in desconocidas)
        )
    return RequestOverlay(
        _cabeceras(crudas.get("headers")), _cuerpo(crudas.get("body"))
    )


#: The tags a subagent's conversation carries: that it is one, which declared
#: agent it is, and which conversation asked for it. They are persisted with the
#: conversation, whose tag keys take lowercase letters and digits only.
TAG_INVOCATION = "maginvocation"
TAG_AGENT = "magagentid"
TAG_PARENT = "magparentid"


@dataclass(frozen=True, slots=True)
class ChildIdentity:
    """Who a subagent's conversation is, as its tags say it."""

    agent_id: str
    parent_id: str


def child_identity(tags: object) -> ChildIdentity | None:
    """The identity a conversation's tags declare, or None for a primary one.

    A conversation with none of the three tags is an ordinary primary. One with
    any of them is a child and must carry all three, or it is refused with an
    `AgentDefinitionError`: a half-written child never becomes a primary.
    """
    if not isinstance(tags, dict):
        return None
    if not any(key in tags for key in (TAG_INVOCATION, TAG_AGENT, TAG_PARENT)):
        return None
    for key in (TAG_INVOCATION, TAG_AGENT, TAG_PARENT):
        value = tags.get(key)
        if not isinstance(value, str) or not value.strip():
            raise AgentDefinitionError(f"a subagent conversation without its {key} tag")
    if tags[TAG_INVOCATION] != AgentInvocation.SUBAGENT:
        raise AgentDefinitionError(
            f"unknown {TAG_INVOCATION} tag {tags[TAG_INVOCATION]!r}"
        )
    return ChildIdentity(tags[TAG_AGENT], tags[TAG_PARENT])


def legacy_mode_alias(table: object) -> str | None:
    """The `plan`/`build` a table still declares as its `mode`, or None.

    It is the alias of a primary agent with that execution. Recognizing it is
    pure; saying that a file uses it belongs to whoever reads the file.
    """
    if not isinstance(table, dict):
        return None
    mode = table.get("mode", None)
    if isinstance(mode, str) and mode in (AgentMode.PLAN, AgentMode.BUILD):
        return str(mode)
    return None


def _axis(table: dict, key: str, values: type[StrEnum], default: str) -> str:
    """The value of one axis: the declared one, checked, or its default."""
    if key not in table:
        return default
    declared = _texto_no_vacio(table, key)
    if declared not in tuple(values):
        raise AgentDefinitionError(
            f"{key} {declared!r} no válido ({', '.join(values)})"
        )
    return declared


def _axes(table: dict) -> tuple[AgentInvocation, AgentMode]:
    """Invocation and execution of a merged table, aliases and defaults applied.

    It runs once, on the table that is validated: a layer that replaces a legacy
    `mode` leaves nothing of the execution that alias implied, and a legacy
    `mode` next to a declared `execution` is refused instead of picking one.
    """
    legacy = legacy_mode_alias(table)
    if legacy is not None:
        if "execution" in table:
            raise AgentDefinitionError(
                f"mode {legacy!r} is a legacy execution alias and cannot be "
                "combined with execution: write mode = 'primary' (or "
                "'subagent', 'all') and execution = 'plan' or 'build'"
            )
        return AgentInvocation.PRIMARY, AgentMode(legacy)
    mode = _axis(table, "mode", AgentInvocation, AgentInvocation.PRIMARY)
    execution = _axis(table, "execution", AgentMode, AgentMode.BUILD)
    return AgentInvocation(mode), AgentMode(execution)


def definicion(datos: object) -> AgentDefinition:
    """Validate a raw agent table and return its `AgentDefinition`.

    Every field is checked against the axes that already exist: the name against
    `PROFILE_NAME`, the mode against `AgentInvocation`, the execution against
    `AgentMode`, the permission against `PermissionMode` and each rule against
    `Regla`/`VEREDICTOS`. An unknown field, a malformed table or a missing
    required field is an `AgentDefinitionError` with its reason. The brain and
    the model are validated for shape only here; whether the brain exists, the
    model is one of its active ones and the variant the model declares it is a
    registry question the loader answers.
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
    mode, execution = _axes(datos)
    permiso_crudo = _texto_no_vacio(datos, "permission")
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
        mode=mode,
        permission=permiso,
        execution=execution,
        tools=_tools(datos.get("tools", None)),
        reglas=_reglas(datos.get("reglas", [])),
        steps=_steps(datos.get("steps", None)),
        hidden=_bandera(datos.get("hidden", None), "hidden"),
        color=_color(datos.get("color", None)),
        disabled=_bandera(datos.get("disabled", None), "disabled"),
        request=_request(datos.get("request", None)),
    )


def fusionar(base: object, override: object) -> dict:
    """An override table merged over a base one, and the table to validate.

    This is the merge of the reference product: definitions merge in
    configuration order, LATER SCALARS replace the earlier ones, the `request`
    maps merge by key and the permission rules APPEND —the base's first, the
    override's after, because the last matching rule is the one that wins and an
    override refines what came before it instead of erasing it. A field the
    override does not name stays as the base declared it.

    The brain is the one field an override cannot contradict: it is which
    provider answers an agent's calls and which credential resolves for them,
    a decision of the layer that declares the agent and not of the layer that
    refines it —the same reasoning that keeps a credential out of a project
    file (`mag_api._rechazar_secretos`). Contradicting it is an
    `AgentDefinitionError` naming both values, never a silent replacement.

    Both tables are the raw ones of the manifest: the merged result is what
    `definicion` then validates, so an override inherits a base's required
    fields and a merged table is checked exactly once, as any other.
    """
    if not isinstance(base, dict):
        raise AgentDefinitionError("la declaración base debe ser una tabla TOML")
    if not isinstance(override, dict):
        raise AgentDefinitionError("la sobrescritura debe ser una tabla TOML")
    desconocidas = sorted(set(override) - CAMPOS)
    if desconocidas:
        raise AgentDefinitionError(
            "campo desconocido en la sobrescritura: "
            + ", ".join(repr(c) for c in desconocidas)
        )
    cerebro_base = base.get("brain", None)
    if "brain" in override and override["brain"] != cerebro_base:
        raise AgentDefinitionError(
            f"el cerebro {override['brain']!r} contradice el declarado "
            f"{cerebro_base!r}: el cerebro de una declaración ya hecha no se "
            "cambia al sobrescribirla"
        )
    fusion: dict = dict(base)
    for clave, valor in override.items():
        if clave == "reglas":
            # The rules append: the base's first, the override's after, because
            # the last one that matches is the one that decides.
            fusion["reglas"] = [*base.get("reglas", []), *valor]
        elif clave == "request":
            fusion["request"] = _fusionar_request(base.get("request", None), valor)
        else:
            fusion[clave] = valor
    return fusion


#: Where each `mode` lets a declaration be called from.
_LLAMADAS = {
    AgentInvocation.PRIMARY: {AgentInvocation.PRIMARY},
    AgentInvocation.SUBAGENT: {AgentInvocation.SUBAGENT},
    AgentInvocation.ALL: {AgentInvocation.PRIMARY, AgentInvocation.SUBAGENT},
}


def acotada(
    propia: AgentDefinition, fundida: AgentDefinition
) -> tuple[AgentDefinition, tuple[str, ...]]:
    """`(definition, fields held back)`: a merge that lifts no limit of `propia`.

    `fundida` is the declaration of the user with a project's merged over it and
    `propia` the user's alone (ADR-0086). Each limit is the stricter of the two;
    what is not a limit —the model, the colour, the `request` overlay— is the
    merged one. The rules are the merged ones too: a list is not comparable, so
    the gate evaluates both lists.

    Where the two leave nothing in common, no call it accepts or no tool, the
    agent is disabled: an empty `tools` would mean every one.
    """
    execution = min(propia.execution, fundida.execution, key=list(AgentMode).index)
    permission = min(
        propia.permission, fundida.permission, key=list(PermissionMode).index
    )
    topes = [n for n in (propia.steps, fundida.steps) if n is not None]
    tools = (
        tuple(t for t in propia.tools if t in fundida.tools)
        if propia.tools and fundida.tools
        else propia.tools or fundida.tools
    )
    llamadas = _LLAMADAS[propia.mode] & _LLAMADAS[fundida.mode]
    mode = next((m for m, de in _LLAMADAS.items() if de == llamadas), propia.mode)
    vacia = not llamadas or (not tools and bool(propia.tools or fundida.tools))
    resultado = replace(
        fundida,
        execution=execution,
        permission=permission,
        steps=min(topes, default=None),
        tools=tools,
        mode=mode,
        disabled=propia.disabled or fundida.disabled or vacia,
    )
    sueltas = {
        "execution": execution != fundida.execution,
        "permission": permission != fundida.permission,
        "steps": resultado.steps != fundida.steps,
        "tools": bool(propia.tools) and set(fundida.tools) != set(tools),
        "mode": mode != fundida.mode,
        "disabled": propia.disabled and not fundida.disabled,
    }
    return resultado, tuple(campo for campo, suelta in sueltas.items() if suelta)


def _fusionar_request(base: object, override: object) -> dict:
    """The two `request` overlays merged by key, as one raw table.

    Headers merge by name and body fields by key: a header the override names
    replaces the base's value and one it does not name stays, which is what
    makes an overlay able to add one field to an agent that already carries
    several.
    """
    if base is None:
        # Without a base there is nothing to merge: the overlay IS the
        # override's one, and one that is not a table has no key to merge.
        if isinstance(override, dict):
            return dict(override)
        raise AgentDefinitionError("request debe ser una tabla con headers y body")
    if not isinstance(override, dict) or not isinstance(base, dict):
        raise AgentDefinitionError("request debe ser una tabla con headers y body")
    fusion = dict(base)
    for clave, valor in override.items():
        if clave in ("headers", "body"):
            if not isinstance(valor, dict):
                raise AgentDefinitionError(f"request.{clave} debe ser una tabla")
            mapa = dict(base.get(clave, None) or {})
            mapa.update(valor)
            fusion[clave] = mapa
        else:
            raise AgentDefinitionError(f"campo desconocido en request: {clave!r}")
    return fusion
