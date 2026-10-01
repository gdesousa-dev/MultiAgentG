"""Sonda de cerebros y veredicto de salud (application).

`mag health` no inventa estados: sondea cada cerebro configurado y saca el
veredicto de lo que contestó. Este módulo pone las dos mitades que no tocan la
red: el puerto `SondaCerebro` (junto a quien lo consume; su adaptador HTTP vive
en `infrastructure/brain_health`) y la tabla que convierte lo sondeado en un
veredicto con su pista.

Sondear es pedirle al servidor su lista de modelos (`GET {base_url}/models`):
no gasta tokens y dice a la vez si el endpoint responde, cuánto tarda, si acepta
la credencial y qué modelos sirve en vivo.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Protocol

from multiagentg.domain.brain import BrainProfile

_STATUS_SIN_CREDENCIAL = (401, 403)


@dataclass(frozen=True, slots=True)
class ResultadoSonda:
    """Lo que contestó (o no) un endpoint al pedirle su lista de modelos."""

    alcanzable: bool
    latencia_ms: int | None = None
    http_status: int | None = None
    modelos: tuple[str, ...] = ()
    lista_valida: bool = False
    error: str = ""
    #: La sonda no salió a ese destino (enlace local: metadatos de la nube) y
    #: `error` dice por qué; no es un servidor caído.
    destino_bloqueado: bool = False
    #: La sonda preguntó sin clave porque iría por http sin cifrar a un host que
    #: no es de la red propia: lo contestado es lo que ve un anónimo.
    clave_retenida: bool = False


class SondaCerebro(Protocol):
    def probar(
        self, base_url: str, api_key: str | None, timeout_s: float
    ) -> ResultadoSonda: ...


class Nivel(StrEnum):
    OK = "ok"
    AVISO = "aviso"
    FALLO = "fallo"


@dataclass(frozen=True, slots=True)
class EstadoCerebro:
    perfil: str
    modelo: str
    nivel: Nivel
    detalle: str
    pista: str = ""
    es_defecto: bool = False


_CLAVE_RETENIDA = "va por http sin cifrar a un host que no es de tu red"
_PISTA_HTTPS = (
    "Usa https en el base_url del perfil: con http la clave (y cada petición) "
    "viajaría sin cifrar por internet."
)


def evaluar(
    perfil: BrainProfile,
    sonda: ResultadoSonda,
    *,
    clave_definida: bool,
    es_defecto: bool = False,
) -> EstadoCerebro:
    """El veredicto de un cerebro a partir de lo que contestó su endpoint.

    Si la sonda retuvo la clave (`clave_retenida`), lo que contestó el servidor es
    lo que contesta a quien no se identifica: no puede salir «ok» ni «credencial
    rechazada», y el veredicto dice que la clave no se envió y por qué.
    """
    estado = _veredicto(
        perfil, sonda, clave_definida=clave_definida, es_defecto=es_defecto
    )
    if not sonda.clave_retenida:
        return estado
    if sonda.http_status in _STATUS_SIN_CREDENCIAL:
        detalle = (
            f"HTTP {sonda.http_status}: pide clave y no se envió ({_CLAVE_RETENIDA})"
        )
        return replace(estado, detalle=detalle, pista=_PISTA_HTTPS)
    return replace(
        estado,
        nivel=Nivel.AVISO if estado.nivel is Nivel.OK else estado.nivel,
        detalle=f"{estado.detalle}; la clave no se envió ({_CLAVE_RETENIDA})",
        pista=_PISTA_HTTPS,
    )


def _veredicto(
    perfil: BrainProfile,
    sonda: ResultadoSonda,
    *,
    clave_definida: bool,
    es_defecto: bool,
) -> EstadoCerebro:
    variable = perfil.api_key_env
    falta_clave = bool(variable) and not clave_definida

    def estado(nivel: Nivel, detalle: str, pista: str = "") -> EstadoCerebro:
        return EstadoCerebro(
            perfil.name, perfil.model, nivel, detalle, pista, es_defecto
        )

    if sonda.destino_bloqueado:
        return estado(
            Nivel.FALLO,
            sonda.error,
            "Corrige el base_url de este perfil en brains.toml.",
        )
    if not sonda.alcanzable:
        return estado(
            Nivel.FALLO,
            f"inalcanzable: {sonda.error}",
            "¿Está en marcha? Revisa el base_url del perfil.",
        )
    codigo = sonda.http_status
    if codigo in _STATUS_SIN_CREDENCIAL:
        if falta_clave:
            return estado(
                Nivel.FALLO,
                f"HTTP {codigo}: pide clave y {variable} no está definida",
                f"Define {variable} en el entorno.",
            )
        return estado(
            Nivel.FALLO,
            f"HTTP {codigo}: credencial rechazada ({sonda.latencia_ms} ms)",
            f"Revisa la clave de {variable}."
            if variable
            else "El perfil no declara api_key_env pero el endpoint pide clave.",
        )
    if codigo is not None and 300 <= codigo < 400:
        return estado(
            Nivel.FALLO,
            f"HTTP {codigo}: /models redirige (no se sigue, para no enviar la clave)",
            "Pon en base_url la dirección final.",
        )
    if codigo != 200:
        return estado(
            Nivel.FALLO,
            f"HTTP {codigo} en /models ({sonda.latencia_ms} ms)",
            "Revisa el base_url (¿termina en /v1?).",
        )
    if not sonda.lista_valida:
        motivo = sonda.error or "no es una lista de modelos de formato OpenAI"
        return estado(
            Nivel.AVISO,
            f"responde HTTP 200 ({sonda.latencia_ms} ms) pero {motivo}",
            "Puede servir chat igualmente; revisa el base_url.",
        )
    total = len(sonda.modelos)
    base = (
        f"alcanzable, {sonda.latencia_ms} ms, "
        f"{total} {'modelo' if total == 1 else 'modelos'} en vivo"
    )
    if not sonda.modelos:
        return estado(
            Nivel.AVISO, base, "El servidor no sirve ningún modelo (¿hay alguno?)."
        )
    if perfil.model not in sonda.modelos:
        return estado(
            Nivel.AVISO,
            f"{base}; el modelo {perfil.model!r} no aparece en vivo",
            f"Cámbialo con: mag brain use {perfil.name} <modelo>",
        )
    if falta_clave:
        return estado(
            Nivel.AVISO,
            f"{base}, pero {variable} no está definida",
            f"Define {variable} en el entorno antes de usar el perfil.",
        )
    return estado(Nivel.OK, base)


def comprobar_cerebros(
    perfiles: Mapping[str, BrainProfile],
    defecto: str,
    sonda: SondaCerebro,
    resolver_clave: Callable[[BrainProfile], str | None],
    timeout_s: float = 5.0,
) -> list[EstadoCerebro]:
    """Sondea cada perfil configurado, uno tras otro, y da su veredicto."""
    estados = []
    for nombre, perfil in perfiles.items():
        if not perfil.base_url:
            estados.append(
                EstadoCerebro(
                    nombre,
                    perfil.model,
                    Nivel.AVISO,
                    "sin base_url: usa el endpoint por defecto del proveedor y "
                    "no hay dónde sondear",
                    "Si quieres comprobarlo, declara base_url en brains.toml.",
                    nombre == defecto,
                )
            )
            continue
        clave = resolver_clave(perfil)
        resultado = sonda.probar(perfil.base_url, clave, timeout_s)
        estados.append(
            evaluar(
                perfil,
                resultado,
                clave_definida=bool(clave),
                es_defecto=nombre == defecto,
            )
        )
    return estados
