"""Which plugins the layered controls leave on (spec 033).

The layers are, lowest first, the state folder, the project's `.mag` folder and
the system directory. Only the state document declares plugins; the other two
carry a `control` array and nothing else. The grammar and the matcher are the
domain's (`domain.plugin_selection`); what a layer may do is decided here.

A project may only disable (ADR-0087): its entries never turn on what the state
layer turned off.
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomlkit

from multiagentg.domain.plugin_selection import (
    Control,
    SelectionDecision,
    matches,
    parse_control,
    select,
)
from multiagentg.domain.secretos import hallazgos
from multiagentg.infrastructure import config_jsonc, managed_config
from multiagentg.infrastructure.plugins.descubrimiento import legible

FICHERO = "plugins.toml"
#: The folder of a project that holds its configuration.
CARPETA_DEL_PROYECTO = ".mag"

#: Searched in the key once lowercased and without separators, so `accessToken`,
#: `access_token` and plurals are one name. It hides too much rather than too
#: little (`max_tokens` is hidden).
_CREDENCIAL = re.compile(
    "token|secret|password|passwd|passphrase|pwd|clave|bearer|credential|cookie"
    "|authorization|auth(header)?$"
    "|(api|private|access|signing|encryption|ssh|master|client)key"
)
_OCULTO = "<hidden value: credential option>"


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
    fuente = managed_config.read_source(
        managed_config.PROJECT, ruta, _documento, jsonc=True
    )
    if fuente.status == managed_config.MISSING:
        return (), ()
    if fuente.status == managed_config.PRESENT:
        try:
            return _solo_control(fuente.data, managed_config.PROJECT), ()
        except ValueError:
            pass
    nombre = f"{CARPETA_DEL_PROYECTO}/{fuente.path.name}"
    return (), ((nombre, "documento de proyecto no válido: se ignora su capa"),)


def leer_capas(
    del_estado: Iterable[str], cwd: Path | str | None, ruta_del_estado: Path
) -> Capas:
    """Every layer: the state one already read, the project's and the system's."""
    proyecto, avisos = _del_proyecto(cwd, ruta_del_estado)
    return Capas(_controles(del_estado, "state"), proyecto, _del_sistema(), avisos)


def decidir(nombre: str, capas: Capas) -> SelectionDecision:
    """Whether `nombre` is on, and the control that decides it."""
    decision = select(nombre, capas.estado, default_enabled=True)
    proyecto = select(nombre, capas.proyecto, default_enabled=True)
    if not proyecto.enabled:
        decision = proyecto
    sistema = select(nombre, capas.sistema, default_enabled=decision.enabled)
    return decision if sistema.deciding is None else sistema


def sin_coincidencia(capas: Capas, ids: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """One warning per entry that names nothing of the inventory, in layer order."""
    conocido = f" (inventario: {', '.join(ids)})" if ids else ""
    motivo = f"ningún plugin del inventario se nombra así{conocido}"
    return tuple(
        (control.text, motivo)
        for control in (*capas.estado, *capas.proyecto, *capas.sistema)
        if not any(matches(control.pattern, i) for i in ids)
    )


def motivo_de(decision: SelectionDecision) -> str:
    if decision.deciding is None:
        return "activado por defecto"
    verbo = "activado" if decision.enabled else "apagado"
    return f"{verbo} por '{decision.deciding.text}'"


def _es_credencial(clave: str) -> bool:
    return _CREDENCIAL.search(re.sub(r"[\W_]", "", clave.casefold())) is not None


def redacted_options(value: Any) -> Any:
    """`value` as it may be shown: credentials hidden, nothing that breaks a line."""
    desenvolver = getattr(value, "unwrap", None)
    if desenvolver is not None:
        value = desenvolver()
    if isinstance(value, dict):
        return {
            legible(str(k)): _OCULTO if _es_credencial(str(k)) else redacted_options(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redacted_options(v) for v in value]
    if isinstance(value, str):
        clases = hallazgos(value)
        return f"<hidden value: {', '.join(clases)}>" if clases else legible(value)
    return value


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
