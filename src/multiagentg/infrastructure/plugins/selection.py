"""Which plugins the layered controls leave on (spec 033).

The layers are, lowest first, the state folder, the project's `.mag` folder and
the system directory. Only the state document declares plugins; the other two
carry a `control` array and nothing else. The grammar and the matcher are the
domain's (`domain.plugin_selection`); what a layer may do is decided here.

A project may only disable (ADR-0089), and only the plugins it brings itself: its
entries never touch a plugin of the user, nor turn on what the state layer turned
off.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import tomlkit

from multiagentg.domain.plugin_selection import (
    Control,
    SelectionDecision,
    matches,
    parse_control,
    select,
)
from multiagentg.infrastructure import config_jsonc, managed_config
from multiagentg.infrastructure.plugins.descubrimiento import legible

FICHERO = "plugins.toml"
#: The folder of a project that holds its configuration.
CARPETA_DEL_PROYECTO = ".mag"

#: Characters of the reason of a supervisor failure.
_TOPE_DE_MOTIVO = 200
_AJENO = "no es un plugin del proyecto: un proyecto solo apaga los suyos"
#: A project document comes with the repository, so it is bounded: each entry that
#: names nothing is answered with a warning that carries the whole inventory.
_TOPE_DE_BYTES_DE_PROYECTO = 64 * 1024
_TOPE_DE_CONTROLES_DE_PROYECTO = 256
_REGISTRO = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Capas:
    """The controls of each layer, and what was said about reading them."""

    estado: tuple[Control, ...] = ()
    proyecto: tuple[Control, ...] = ()
    sistema: tuple[Control, ...] = ()
    avisos: tuple[tuple[str, str], ...] = ()


def _controles(textos: Iterable[object], origen: str) -> tuple[Control, ...]:
    return tuple(parse_control(str(texto), origin=origen) for texto in textos)


def _documento(ruta: Path, texto: str) -> Any:
    try:
        if config_jsonc.es_jsonc(ruta, texto):
            return config_jsonc.documento_de(texto)
        return tomlkit.parse(texto)
    except RecursionError as exc:
        raise ValueError("anidado en exceso") from exc


def _solo_control(documento: Any, origen: str) -> tuple[Control, ...]:
    """The controls of a project or system document; `ValueError` if it has more."""
    if any(clave != "control" for clave in documento):
        raise ValueError("solo admite la clave 'control'")
    crudos = documento.get("control", [])
    if not isinstance(crudos, list):
        raise ValueError("'control' debe ser una lista de textos")
    # A TOML string item is a `str`; anything else is refused by the grammar.
    return tuple(
        parse_control(str(c) if isinstance(c, str) else c, origin=origen)
        for c in crudos
    )


def _del_sistema() -> tuple[Control, ...]:
    """The system layer. What cannot be honoured raises: nothing stands in."""
    fuente = managed_config.read_source(
        managed_config.SYSTEM,
        managed_config.current_system_directory() / FICHERO,
        _documento,
        jsonc=True,
    )
    fuente.require()
    if fuente.status == managed_config.MISSING:
        return ()
    try:
        return _solo_control(fuente.data, managed_config.SYSTEM)
    except ValueError as exc:
        raise managed_config.ManagedConfigError(f"{fuente.path}: {exc}") from exc


def _desmedido(ruta: Path) -> bool:
    """True for what is there and is not a file of a bounded size."""
    if not ruta.exists():
        return False
    return not ruta.is_file() or ruta.stat().st_size > _TOPE_DE_BYTES_DE_PROYECTO


def _del_proyecto(
    cwd: Path | str | None, del_estado: Path
) -> tuple[tuple[Control, ...], tuple[tuple[str, str], ...]]:
    """The project layer. An invalid one is dropped with a warning, alone.

    A path that is not absolute names no project, and the state document is not
    read a second time when the project folder is the one that holds it.
    """
    if cwd is None or not Path(cwd).is_absolute():
        return (), ()
    ruta = Path(cwd) / CARPETA_DEL_PROYECTO / FICHERO
    if ruta.resolve() == del_estado.resolve():
        return (), ()
    # Sized before it is read: a link can point to what never ends.
    gemelos = (ruta, ruta.with_suffix(".jsonc"))
    leido = next((g for g in gemelos if _desmedido(g)), None)
    if leido is None:
        fuente = managed_config.read_source(
            managed_config.PROJECT, ruta, _documento, jsonc=True
        )
        if fuente.status == managed_config.MISSING:
            return (), ()
        leido = fuente.path
        if fuente.status == managed_config.PRESENT:
            try:
                controles = _solo_control(fuente.data, managed_config.PROJECT)
            except ValueError:
                pass
            else:
                if len(controles) <= _TOPE_DE_CONTROLES_DE_PROYECTO:
                    return controles, ()
    nombre = f"{CARPETA_DEL_PROYECTO}/{leido.name}"
    return (), ((nombre, "documento de proyecto no válido: se ignora su capa"),)


def leer_capas(
    del_estado: Iterable[str], cwd: Path | str | None, ruta_del_estado: Path
) -> Capas:
    """Every layer: the state one already read, the project's and the system's."""
    proyecto, avisos = _del_proyecto(cwd, ruta_del_estado)
    return Capas(_controles(del_estado, "state"), proyecto, _del_sistema(), avisos)


def decidir(nombre: str, capas: Capas, *, del_proyecto: bool) -> SelectionDecision:
    """Whether `nombre` is on, and the control that decides it.

    `del_proyecto` says the project brings the plugin. Only then is its layer
    read: switching off a plugin of the user would lift what protects them.
    """
    decision = select(nombre, capas.estado, default_enabled=True)
    proyecto = select(nombre, capas.proyecto, default_enabled=True)
    if del_proyecto and not proyecto.enabled:
        decision = proyecto
    sistema = select(nombre, capas.sistema, default_enabled=decision.enabled)
    return decision if sistema.deciding is None else sistema


def sin_coincidencia(
    capas: Capas, ids: tuple[str, ...], del_proyecto: tuple[str, ...]
) -> tuple[tuple[str, str], ...]:
    """One warning per entry that reaches no plugin, in layer order.

    An entry of the project reaches only the ids of `del_proyecto`.
    """
    conocido = f" (inventario: {', '.join(ids)})" if ids else ""
    motivo = f"ningún plugin del inventario se nombra así{conocido}"
    avisos: list[tuple[str, str]] = []
    for control in (*capas.estado, *capas.proyecto, *capas.sistema):
        ajeno = control.origin == managed_config.PROJECT
        alcance = del_proyecto if ajeno else ids
        if any(matches(control.pattern, i) for i in alcance):
            continue
        nombra_otro = ajeno and any(matches(control.pattern, i) for i in ids)
        avisos.append((control.text, _AJENO if nombra_otro else motivo))
    return tuple(avisos)


def motivo_de(decision: SelectionDecision) -> str:
    if decision.deciding is None:
        return "activado por defecto"
    verbo = "activado" if decision.enabled else "apagado"
    return f"{verbo} por '{decision.deciding.text}'"


def redacted_options(value: Any) -> Any:
    """`value` as it may be shown: its keys and the type of each value.

    No value but a boolean is shown. A credential can have any name and any
    shape, so nothing tries to tell it apart from the rest.
    """
    desenvolver = getattr(value, "unwrap", None)
    if desenvolver is not None:
        value = desenvolver()
    if isinstance(value, dict):
        return {legible(str(k)): redacted_options(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redacted_options(v) for v in value]
    if isinstance(value, bool):
        return value
    tipo = type(value).__name__
    return f"<{ {'str': 'string', 'int': 'integer'}.get(tipo, tipo) }>"


def campos(
    decision: SelectionDecision, options: Mapping[str, Any], runtime: str | None
) -> dict[str, Any]:
    """What a status says of the selection of one plugin, ready to be shown."""
    control = decision.deciding
    return {
        "enabled": decision.enabled,
        "deciding_control": None if control is None else control.text,
        "control_origin": None if control is None else control.origin,
        "motivo": motivo_de(decision),
        "options": redacted_options(dict(options)),
        "runtime_grant": runtime,
    }


def etiquetas(valores: Mapping[str, Any]) -> tuple[str, ...]:
    """`key=value` for a text output: no nulls, booleans in lowercase, compact JSON."""
    salida: list[str] = []
    for clave, valor in valores.items():
        if valor is None:
            continue
        if not isinstance(valor, str):
            valor = json.dumps(
                valor, ensure_ascii=False, separators=(",", ":"), default=str
            )
        salida.append(f"{clave}={valor}")
    return tuple(salida)


@dataclass(frozen=True, slots=True)
class RuntimePlan:
    """What a trusted runtime is started with: one declaration that was admitted."""

    name: str
    source: Path
    options: Mapping[str, Any] = field(repr=False)
    runtime: Literal["javascript"]


class PluginSupervisor(Protocol):
    """Who runs a trusted runtime. The reader of the plugins only asks."""

    async def start(self, plan: RuntimePlan) -> None: ...

    async def cleanup(self, name: str) -> None: ...

    async def restart(self, plan: RuntimePlan) -> None: ...


def _huella(plan: RuntimePlan) -> tuple[Path, str]:
    # The text tells `true` from `1`, which compare equal.
    return plan.source, json.dumps(dict(plan.options), sort_keys=True)


class Reconciliador:
    """Turns what each read admits into calls of the supervisor.

    It keeps the last plan asked for each name, for the life of the process: a
    call that failed is told once and not repeated until the plan changes. The
    reader holds `turno` from its read to the end of `reconciliar`, so two reads
    never cross. With no supervisor nothing is called.
    """

    def __init__(self, supervisor: PluginSupervisor | None = None) -> None:
        self.turno = asyncio.Lock()
        self._supervisor = supervisor
        self._pedidos: dict[str, RuntimePlan] = {}
        self._dichos: set[tuple[str, str]] = set()
        self._cerrado = False

    async def reconciliar(
        self, planes: Iterable[RuntimePlan]
    ) -> tuple[tuple[str, str], ...]:
        """Ask for what changed; answer the failures not told yet."""
        supervisor = self._supervisor
        if supervisor is None or self._cerrado:
            return ()
        vigentes = {plan.name: plan for plan in planes}
        avisos: list[tuple[str, str]] = []
        for nombre in [n for n in self._pedidos if n not in vigentes]:
            del self._pedidos[nombre]
            await self._llamar(nombre, "cleanup", supervisor.cleanup(nombre), avisos)
        for nombre, plan in vigentes.items():
            previo = self._pedidos.get(nombre)
            if previo is not None and _huella(previo) == _huella(plan):
                continue
            self._pedidos[nombre] = plan
            if previo is None:
                await self._llamar(nombre, "start", supervisor.start(plan), avisos)
            else:
                await self._llamar(nombre, "restart", supervisor.restart(plan), avisos)
        return tuple(avisos)

    async def cerrar(self) -> None:
        """Clean up every name still asked for, once, in the order of activation."""
        async with self.turno:
            for nombre, motivo in await self.reconciliar(()):
                _REGISTRO.warning("plugin %s: %s", legible(nombre), motivo)
            self._cerrado = True

    async def _llamar(
        self,
        nombre: str,
        operacion: str,
        llamada: Awaitable[None],
        avisos: list[tuple[str, str]],
    ) -> None:
        try:
            await llamada
        except Exception as exc:
            # The kind of the failure only: its text could carry an option.
            motivo = f"el supervisor falló en {operacion}: {type(exc).__name__}"
            aviso = (nombre, motivo[:_TOPE_DE_MOTIVO])
            if aviso not in self._dichos:
                self._dichos.add(aviso)
                avisos.append(aviso)
