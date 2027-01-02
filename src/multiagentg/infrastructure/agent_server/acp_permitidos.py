"""La lista cerrada de proveedores ACP: qué comando se admite y qué pasa (P-040).

`acp_command` de una conversación llegaba hasta `asyncio.create_subprocess_exec`
del vendor sin que nadie lo mirara: bastaba con que un cliente escribiera el
comando que quisiera en la petición de la conversación. Con la decisión del dueño
hay una **lista cerrada**: la aplicación aprueba automáticamente, y solo ella, el
comando que está definido en su manifiesto para un proveedor conocido y aprobado.
Todo lo demás —un proveedor personalizado, un proveedor que el vendor conoce pero
la aplicación no aprueba, un argumento cambiado, una variable de entorno no
admitida, un directorio de trabajo no admitido, un agente sin artefacto fijado—
pasa por la puerta de ejecución (`gate_ejecucion`), que es quien contesta 403
(regla deny) o 409 (hay que confirmar), y deniega en firme cuando no hay nadie
que pueda confirmar.

Cada entrada del manifiesto dice, por proveedor y por agente:

- `agente`: el agente del catálogo (`domain/agents.py`) que el puente ACP ejecuta
  de verdad. La versión y el **hash del artefacto** se leen de ahí (P-063): este
  módulo no los repite ni los recalcula. Sin hash en el catálogo la entrada no
  admite nada.
- `ejecutable` y `comandos`: el binario del puente y los argv exactos que se le
  admiten, la forma `npx` con el paquete fijado en su versión y la forma de
  binario ya instalado (la sustitución que hace el vendor cuando ese binario está
  en el PATH). Se compara la lista entera, argumento por argumento: un argumento
  de más o de menos no es el manifiesto.
- `version`: la versión admitida del paquete del puente. En la forma `npx` va
  dentro del propio argv, así que la comparación exacta la fija; en la forma de
  binario la versión es la del artefacto que `mag install-agent` instaló.
- `variables`: las variables de entorno que la conversación puede pedir para ese
  proveedor (su credencial, su base URL y sus secretos de fichero).
- `directorios`: las raíces donde se admite el directorio de trabajo.

Y cuatro cosas que la comparación no negocia, porque son las que hacen que un
argv sea un argv y no un guion:

1. **Sin shell.** Lo que se admite es la lista de argumentos; lo que se ejecuta
   es el `create_subprocess_exec` del vendor, que no pasa por ningún shell. Aquí
   no se construye ningún texto para decidir: `shlex.join` solo se usa para
   enseñar el comando y para que las reglas de `permisos.toml` lo vean.
2. **Sin rutas relativas.** El programa se admite por ruta absoluta o por nombre
   resuelto (`shutil.which`), nunca como `./algo` ni `../algo`.
3. **Sin sustituciones.** Ningún argumento puede contener `$(`, `` ` `` ni `${`:
   una sustitución es un comando que no está en la lista.
4. **Sin confiar en el nombre.** No se mira si el programa se llama `python`,
   `node` o `npx`: se mira que el nombre resuelva al ejecutable que el manifiesto
   declara para esa entrada, con su ruta absoluta.
"""

import os
import shlex
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from multiagentg.domain import agents
from multiagentg.infrastructure import doctor
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    EjecucionNoAutorizada,
    autorizar_comando,
)
from multiagentg.infrastructure.automatizaciones import politica as politica_de_corridas

#: El agente del catálogo que cada proveedor ACP conocido ejecuta de verdad. El
#: puente ACP es un adaptador: quien hace el trabajo es el CLI que
#: `mag install-agent` instala y verifica. Un proveedor sin entrada aquí
#: (`gemini-cli`, `kimi-code`, `pi`) no está aprobado por la aplicación, así que
#: siempre pasa por la puerta.
AGENTE_POR_PROVEEDOR: dict[str, str] = {
    "claude-code": "claude",
    "codex": "codex",
    "opencode": "opencode",
}

#: Variable con las raíces admitidas para el directorio de trabajo, separadas por
#: el separador de rutas del sistema. Vacía: las raíces por defecto.
RAICES_POR_ENTORNO = "MAG_ACP_ESPACIOS"

#: Los trozos que hacen de un argumento una sustitución de comandos.
_SUSTITUCIONES = ("$(", "`", "${")

#: Las raíces donde este despliegue guarda espacios de trabajo: la carpeta de
#: estado (donde `mag server` crea `workspace/`), la del usuario y la temporal
#: del sistema. Una conversación cuyo directorio caiga fuera no se aprueba
#: automáticamente: pasa por la puerta, no se pierde.
_RAICES_POR_DEFECTO = ("workspace",)


@dataclass(frozen=True, slots=True)
class EntradaACP:
    """Un proveedor ACP conocido y el comando exacto que se le admite."""

    #: Clave del proveedor en el registry del vendor (`acp_server`).
    proveedor: str
    #: Agente del catálogo cuya versión y hash aprueban el artefacto.
    agente: str
    #: Binario del puente ACP que se ejecuta.
    ejecutable: str
    #: Los argv admitidos, completos y en orden.
    comandos: tuple[tuple[str, ...], ...]
    #: Versión admitida del paquete del puente.
    version: str
    #: Nombres de variables de entorno que la conversación puede pedir.
    variables: tuple[str, ...]
    #: Raíces admitidas para el directorio de trabajo.
    directorios: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class VeredictoACP:
    """La decisión sobre el comando ACP de una conversación."""

    #: True si la petición es de una conversación ACP (si no, no hay nada que
    #: decidir aquí).
    es_acp: bool
    #: El argv completo que el vendor lanzaría, con `acp_args` incluidos.
    comando: tuple[str, ...]
    #: La entrada del manifiesto, o None si no está aprobado automáticamente.
    entrada: EntradaACP | None
    #: Por qué se admite, o por qué no.
    motivo: str


def raices_de_espacio() -> tuple[str, ...]:
    """Las carpetas donde este despliegue admite un espacio de trabajo."""
    raices: list[str] = []
    for declarada in os.environ.get(RAICES_POR_ENTORNO, "").split(os.pathsep):
        limpia = declarada.strip()
        if limpia:
            raices.append(str(Path(limpia).expanduser()))
    try:
        estado = Path(doctor.default_state_dir())
    except Exception:
        estado = None
    if estado is not None:
        raices += [
            str(estado),
            *(str(estado / nombre) for nombre in _RAICES_POR_DEFECTO),
        ]
    try:
        hogar = Path.home()
    except RuntimeError:
        hogar = None
    if hogar is not None:
        raices.append(str(hogar))
    raices.append(os.path.realpath(tempfile.gettempdir()))
    unicas: list[str] = []
    for raiz in raices:
        if raiz and raiz not in unicas:
            unicas.append(raiz)
    return tuple(unicas)


def entradas_del_registro() -> tuple[EntradaACP, ...]:
    """Las entradas de la lista cerrada, leídas del registry del vendor.

    Sin vendor no hay lista, y entonces toda conversación ACP pasa por la puerta:
    el vendor solo está importado cuando el servidor de agentes va montado, que
    es justo cuando esto podría lanzar algo. Se leen `ACP_PROVIDERS` (el comando
    por defecto, las variables de entorno y los secretos de fichero) y
    Se leen `ACP_PROVIDERS` (el comando por defecto, las variables de entorno y
    los secretos de fichero) del vendor y `ACP_INSTALL_CATALOG` del catálogo
    propio del producto (``infrastructure.acp_catalogo``): el paquete, su binario
    y su versión fijada ya no vienen del vendor.
    """
    try:
        from openhands.sdk.settings.acp_providers import ACP_PROVIDERS

        from multiagentg.infrastructure.acp_catalogo import ACP_INSTALL_CATALOG
    except Exception:
        return ()
    entradas: list[EntradaACP] = []
    for proveedor, agente in AGENTE_POR_PROVEEDOR.items():
        info = ACP_PROVIDERS.get(proveedor)
        especificacion = ACP_INSTALL_CATALOG.get(proveedor)
        if info is None or especificacion is None:
            continue
        variables = (
            info.api_key_env_var,
            info.base_url_env_var,
            *(secreto.secret_name for secreto in info.file_secrets),
        )
        entradas.append(
            EntradaACP(
                proveedor=proveedor,
                agente=agente,
                ejecutable=especificacion.binary_name,
                comandos=(
                    tuple(info.default_command),
                    (especificacion.binary_name, *especificacion.trailing_args),
                ),
                version=especificacion.packages[0].version,
                variables=tuple(nombre for nombre in variables if nombre),
                directorios=raices_de_espacio(),
            )
        )
    return tuple(entradas)


def evaluar(
    agente,
    *,
    entradas: tuple[EntradaACP, ...] | None = None,
    secretos: tuple[str, ...] = (),
    cwd: str | None = None,
    localizar=None,
    catalogo=None,
) -> VeredictoACP:
    """El veredicto sobre el comando ACP que quiere lanzar `agente`.

    `entradas` es el manifiesto (por defecto, el leído del registry del vendor);
    `localizar` resuelve un ejecutable (`shutil.which` en producción) y `catalogo`
    busca un agente en `domain/agents.py` (`agents.buscar`). Se leen en cada
    decisión, no al importar, para que un cambio en el catálogo valga al momento.
    """
    comando_crudo = getattr(agente, "acp_command", None)
    if not comando_crudo:
        return VeredictoACP(False, (), None, "")
    if entradas is None:
        entradas = entradas_del_registro()
    if localizar is None:
        localizar = shutil.which
    if catalogo is None:
        catalogo = agents.buscar
    comando = tuple(
        str(pieza)
        for pieza in (*comando_crudo, *(getattr(agente, "acp_args", None) or ()))
    )
    if not all(comando):
        return VeredictoACP(
            True, comando, None, "el comando ACP no es una lista de argumentos"
        )
    clave = getattr(agente, "acp_server", None) or _proveedor_del_comando(comando)
    entrada = next((una for una in entradas if una.proveedor == clave), None)
    if entrada is None:
        return VeredictoACP(
            True,
            comando,
            None,
            f"el proveedor ACP {clave!r} no está en la lista cerrada de proveedores "
            "aprobados: su comando pasa por la puerta de ejecución",
        )
    motivo = _motivo_de_rechazo(comando, entrada, secretos, cwd, localizar, catalogo)
    if motivo:
        return VeredictoACP(True, comando, None, motivo)
    return VeredictoACP(
        True,
        comando,
        entrada,
        f"comando idéntico al manifiesto aprobado para {entrada.proveedor} "
        f"(versión {entrada.version}, agente {entrada.agente})",
    )


def _proveedor_del_comando(comando: tuple[str, ...]) -> str | None:
    """La clave del proveedor que el vendor reconoce en el comando, si la ve."""
    try:
        from openhands.sdk.settings.acp_providers import detect_acp_provider_by_command

        info = detect_acp_provider_by_command(list(comando))
    except Exception:
        return None
    return info.key if info is not None else None


def _motivo_de_rechazo(
    comando: tuple[str, ...],
    entrada: EntradaACP,
    secretos: tuple[str, ...],
    cwd: str | None,
    localizar,
    catalogo,
) -> str:
    """Por qué `comando` no es el aprobado para `entrada`, o "" si lo es."""
    for pieza in comando:
        for marca in _SUSTITUCIONES:
            if marca in pieza:
                return (
                    f"«{pieza}» contiene {marca!r}: el manifiesto no admite ninguna "
                    "sustitución de comandos"
                )
    if _es_ruta_relativa(comando[0]):
        return (
            f"«{comando[0]}» es una ruta relativa: el ejecutable se admite por "
            "ruta absoluta o resuelta"
        )
    if comando not in entrada.comandos:
        return (
            f"comando o argumentos modificados: {shlex.join(comando)} no es el del "
            f"manifiesto aprobado para {entrada.proveedor!r} "
            f"(versión admitida {entrada.version})"
        )
    if _resolver(comando[0], localizar) is None:
        return (
            f"«{comando[0]}» no resuelve al ejecutable admitido "
            f"({entrada.ejecutable}): no está instalado o no es ese binario"
        )
    especificacion = catalogo(entrada.agente) if catalogo is not None else None
    huella = getattr(especificacion, "hash", "") if especificacion is not None else ""
    if not huella:
        return (
            f"el catálogo no fija el hash del artefacto de {entrada.agente!r} "
            "(P-063): sin artefacto aprobado el proveedor "
            f"{entrada.proveedor!r} no se admite"
        )
    ejecutable = getattr(especificacion, "ejecutable", "") or entrada.agente
    if not localizar(ejecutable):
        return (
            f"el agente {entrada.agente!r} no está instalado: "
            f"mag install-agent {entrada.agente}"
        )
    for nombre in secretos:
        if nombre not in entrada.variables:
            return (
                f"la variable de entorno {nombre!r} no está admitida para "
                f"{entrada.proveedor!r}"
            )
    if cwd and not _dentro_de(cwd, entrada.directorios):
        return (
            f"el directorio de trabajo {cwd!r} no es uno de los admitidos para "
            f"{entrada.proveedor!r}"
        )
    return ""


def _es_ruta_relativa(programa: str) -> bool:
    """True si el programa se escribe como ruta relativa (o de unidad sin raíz)."""
    if Path(programa).is_absolute():
        return False
    if programa in (".", "..") or "/" in programa or "\\" in programa:
        return True
    return len(programa) > 1 and programa[1] == ":"


def _resolver(programa: str, localizar) -> str | None:
    """La ruta absoluta del programa, o None si no es el ejecutable admitido.

    Un nombre resuelto tiene que resolver al binario que dice ser: el `stem` de
    lo encontrado es el del nombre admitido. Así un `python` o un `npx` de
    cualquier carpeta del PATH no se cuela como el ejecutable del manifiesto.
    """
    ruta = localizar(programa)
    if not ruta:
        return None
    ruta = str(ruta)
    if Path(programa).is_absolute():
        return ruta
    if Path(ruta).stem.casefold() == Path(programa).stem.casefold():
        return ruta
    return None


def _dentro_de(ruta: str, raices: tuple[str, ...]) -> bool:
    """True si `ruta` es una de las raíces o está dentro de una."""
    if not raices:
        return False
    candidata = politica_de_corridas.normalizar_ruta(ruta)
    return any(
        candidata == raiz or candidata.startswith(raiz + os.sep)
        for raiz in (politica_de_corridas.normalizar_ruta(una) for una in raices)
    )


def autorizar_conversacion_acp(request, confirmaciones=None) -> None:
    """Deja arrancar la conversación ACP, o lanza `EjecucionNoAutorizada`.

    Se llama antes de tocar nada del vendor. Lo aprobado por el manifiesto sigue
    (el vendor lanza su `create_subprocess_exec`, sin shell); lo demás pasa por
    la misma puerta de ejecución que la ruta bash, con las mismas respuestas
    (403 denegado, 409 hay que confirmar) y con el detalle de por qué no estaba
    en la lista cerrada. En una corrida sin nadie delante lo que pediría
    confirmación se deniega: no hay quien la dé.
    """
    agente = getattr(request, "agent", None)
    if agente is None:
        return
    clave = getattr(agente, "acp_server", None) or _proveedor_del_comando(
        tuple(
            str(pieza)
            for pieza in (
                *(getattr(agente, "acp_command", None) or ()),
                *(getattr(agente, "acp_args", None) or ()),
            )
        )
    )
    veredicto = evaluar(
        agente,
        secretos=tuple(getattr(request, "secrets", None) or ()),
        cwd=_directorio(request),
    )
    if not veredicto.es_acp or veredicto.entrada is not None:
        return
    cwd = _directorio(request)
    comando = shlex.join(veredicto.comando)
    try:
        autorizar_comando(
            comando,
            cwd,
            confirmaciones,
            sin_supervision=politica_de_corridas.es_espacio_de_corrida(cwd),
        )
    except EjecucionNoAutorizada as error:
        raise _con_acp(error, veredicto, clave) from None


def _con_acp(
    error: EjecucionNoAutorizada, veredicto: VeredictoACP, clave: str | None
) -> EjecucionNoAutorizada:
    """El mismo rechazo de la puerta, con el motivo de la lista cerrada dentro."""
    detalle = dict(error.detalle)
    detalle["acp"] = {
        "proveedor": clave,
        "comando": shlex.join(veredicto.comando),
        "motivo": veredicto.motivo,
    }
    return EjecucionNoAutorizada(error.status_code, detalle)


def _directorio(request) -> str:
    """El directorio de trabajo que pide la conversación, si lo dice."""
    espacio = getattr(request, "workspace", None)
    ruta = getattr(espacio, "working_dir", None)
    return str(ruta) if ruta else ""
