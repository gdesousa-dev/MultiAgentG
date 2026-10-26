"""El LLM del agente sale del cerebro que se elige en mag (P-053).

Capa: infrastructure. Une dos cosas que viven en sitios distintos: los perfiles
de cerebro de mag (`brains.toml`, la clave solo en el entorno) y los ajustes del
servidor vendido, donde el agente toma su LLM (`agent_settings.llm`) y donde el
canvas busca un perfil de LLM activo con clave. Sin esto,
el paso «Set up your LLM» de la interfaz dejaba al agente con un modelo de
fábrica y sin clave, aunque el usuario hubiera elegido otro cerebro en el
instalador o en «Cerebros».

Cuándo se escribe en los ajustes del vendor:

- al arrancar el servidor, solo si el vendor no tiene ninguna clave de LLM ni
  perfil activo (un LLM ya configurado a mano no se pisa);
- al conectar un cerebro que pasa a ser el predeterminado y al elegir otro con
  `/api/brains/use` (son acciones explícitas del usuario sobre mag).

La traducción perfil → LLM es la misma que usa el transporte de mag
(`LiteLLMTransport.complete`): el modelo lleva el prefijo `openai/` si no trae
proveedor, la dirección es la del perfil y, sin clave, vale la convención inerte
`NO_KEY_SENTINEL` (Ollama y los compatibles sin clave la ignoran).

El vendor se importa de forma perezosa: el módulo se carga y se prueba sin él.
"""

import logging
from pathlib import Path

from multiagentg.domain.brain import BrainProfile
from multiagentg.infrastructure.brain_profiles.litellm_transport import (
    NO_KEY_SENTINEL,
)
from multiagentg.infrastructure.brain_profiles.profiles import (
    BrainProfilesError,
    load_brain_profiles,
    resolve_api_key,
)

log = logging.getLogger(__name__)

SEMBRADO = "sembrado"
SINCRONIZADO = "sincronizado"
YA_CONFIGURADO = "ya configurado"
SIN_CEREBROS = "sin cerebros"


def llm_del_perfil(
    perfil: BrainProfile, modelo: str | None = None
) -> dict[str, str | int]:
    """Los campos de `agent_settings.llm` que corresponden a un cerebro.

    Además del modelo, la dirección y la clave lleva los topes del perfil: lo
    que el perfil limita en `/v1` (`max_tokens`, `timeout_s`) limita también al
    agente.
    """
    nombre = modelo or perfil.model
    llm: dict[str, str | int] = {
        "model": nombre if "/" in nombre else f"openai/{nombre}",
        "api_key": resolve_api_key(perfil) or NO_KEY_SENTINEL,
        "max_output_tokens": perfil.max_tokens,
        "timeout": max(1, round(perfil.timeout_s)),
    }
    if perfil.base_url:
        llm["base_url"] = perfil.base_url
    return llm


def _aplicar(
    config, nombre: str, llm: dict[str, str | int], *, solo_sin_llm: bool
) -> bool:
    """Guarda el LLM como perfil del vendor y lo activa. `False` si no hizo falta.

    El canvas, en modo local, da por configurado el LLM solo si hay un perfil
    activo con clave: no le basta `agent_settings.llm`. Por eso se escriben las
    dos cosas, como hace la activación de perfiles del propio vendor.
    """
    from openhands.agent_server.persistence import (
        get_llm_profile_store,
        get_settings_store,
    )
    from pydantic import SecretStr

    escrito = False
    cifrado = getattr(config, "cipher", None)

    def actualizar(ajustes):
        nonlocal escrito
        if solo_sin_llm and (
            ajustes.llm_api_key_is_set or ajustes.active_profile is not None
        ):
            return ajustes
        campos = {**llm, "api_key": SecretStr(str(llm["api_key"]))}
        nuevo = ajustes.agent_settings.llm.model_copy(update=campos)
        get_llm_profile_store().save(
            nombre, nuevo, include_secrets=True, cipher=cifrado
        )
        ajustes.agent_settings = ajustes.agent_settings.model_copy(
            update={"llm": nuevo}
        )
        ajustes.active_profile = nombre
        escrito = True
        return ajustes

    get_settings_store(config).update(actualizar)
    return escrito


def sembrar_si_vacio(config, state_dir: Path | None = None) -> str:
    """Al arrancar: el cerebro predeterminado pasa a ser el LLM del agente si el
    vendor aún no tiene ninguna clave. No lanza: un fallo aquí no debe impedir
    arrancar el servidor."""
    try:
        almacen = load_brain_profiles(state_dir)
    except BrainProfilesError:
        return SIN_CEREBROS
    perfil = almacen.profiles[almacen.default_profile]
    try:
        return (
            SEMBRADO
            if _aplicar(config, perfil.name, llm_del_perfil(perfil), solo_sin_llm=True)
            else YA_CONFIGURADO
        )
    except Exception as exc:
        log.warning("el LLM del agente no se pudo sembrar: %s", type(exc).__name__)
        return f"sin sembrar: {type(exc).__name__}"


def sincronizar(
    config, perfil: str, modelo: str | None = None, state_dir: Path | None = None
) -> str:
    """Tras elegir un cerebro: su LLM pasa a ser el del agente. No lanza."""
    try:
        almacen = load_brain_profiles(state_dir)
        elegido = almacen.profiles.get(perfil)
        if elegido is None:
            return SIN_CEREBROS
        _aplicar(
            config, elegido.name, llm_del_perfil(elegido, modelo), solo_sin_llm=False
        )
    except Exception as exc:
        log.warning("el LLM del agente no se pudo sincronizar: %s", type(exc).__name__)
        return f"sin sincronizar: {type(exc).__name__}"
    return SINCRONIZADO
