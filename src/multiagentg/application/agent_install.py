"""Instalar y quitar un agente de código: decide, pregunta y verifica.

No toca el sistema. El caso de uso es la secuencia: ¿lo conozco?, ¿ya está (o ya
no)?, ¿hay gestor?, ¿qué comando exacto lanzaría?, ¿lo confirma quien lo pidió?,
lanzarlo y comprobar que el ejecutable quedó y responde (o que ya no está). Buscar un ejecutable y lanzar un proceso es del
borde (`EntornoAgentes`, cuyo adaptador vive en `infrastructure/installer`) y la
pregunta es de quien presenta (`Confirmar`): aquí no se importa ni `subprocess`
ni se lee el teclado.

Integridad: cada agente lleva en el catálogo su versión y su hash exactos, y antes
de instalar se comparan con lo que el registro publica hoy (ADR-0073): si no
coinciden, o si el registro no se puede leer, la instalación se rechaza y no se
ejecuta el gestor. Además de eso, lo que verifica el gestor es lo suyo (npm
comprueba el `integrity` que el registro publica para cada tarball) y lo que
verifica este caso de uso es que, tras instalar, el ejecutable existe en el PATH y
responde a su comando de comprobación.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from multiagentg.domain.agents import (
    KNOWN_AGENTS,
    NO_OFRECIDOS,
    AgentSpec,
    buscar,
    comando_desinstalar,
    comando_instalar,
    comando_integridad,
    especificacion,
    hash_publicado,
    mostrar_comando,
)

#: Instalar descarga paquetes de cientos de MB: margen de sobra.
TIMEOUT_GESTOR_SEG = 900
TIMEOUT_VERIFICAR_SEG = 30
#: La consulta del hash solo pide un dato al registro: 60 s de margen.
TIMEOUT_CONSULTA_SEG = 60

#: De la salida de un gestor que falló se enseñan las últimas líneas.
_LINEAS_DE_SALIDA = 8
_MAX_CARACTERES_DE_SALIDA = 800


@dataclass(frozen=True, slots=True)
class InstallResult:
    success: bool
    message: str
    hint: str = ""


@dataclass(frozen=True, slots=True)
class Salida:
    """Cómo terminó un proceso: código de salida y su texto (stdout y stderr)."""

    codigo: int
    texto: str


@dataclass(frozen=True, slots=True)
class Plan:
    """Lo que se va a ejecutar, tal cual, y que hay que confirmar antes."""

    agente: AgentSpec
    accion: str
    comando: tuple[str, ...]


class EntornoAgentes(Protocol):
    """El borde: dónde está un ejecutable y cómo se lanza un proceso."""

    def localizar(self, ejecutable: str) -> str | None: ...

    def ejecutar(self, comando: Sequence[str], timeout_seg: int) -> Salida: ...

    def integridad_publicada(self, paquete: str, version: str) -> Salida:
        """Lo que el registro publica del hash de esa versión (ADR-0073).

        npm lo contesta con su propia consulta, así que su implementación real no
        se usa; para uv, que no tiene consulta equivalente, es el JSON de PyPI.
        """
        ...


#: Quien presenta decide si se sigue; recibe el plan con el comando exacto.
Confirmar = Callable[[Plan], bool]

ACCION_INSTALAR = "instalar"
ACCION_DESINSTALAR = "desinstalar"


def cola_de_salida(texto: str) -> str:
    """Las últimas líneas de la salida de un proceso, acotadas."""
    lineas = [linea for linea in texto.strip().splitlines() if linea.strip()]
    cola = "\n".join(lineas[-_LINEAS_DE_SALIDA:])
    return cola[-_MAX_CARACTERES_DE_SALIDA:]


def desconocido(nombre: str) -> InstallResult:
    motivo = NO_OFRECIDOS.get(nombre)
    if motivo is not None:
        return InstallResult(
            success=False,
            message=f"{nombre} no se ofrece: sin paquete verificable que instalar.",
            hint=f"{motivo}. Agentes conocidos: {', '.join(KNOWN_AGENTS)}",
        )
    return InstallResult(
        success=False,
        message=f"Agente desconocido: {nombre}",
        hint=f"Agentes conocidos: {', '.join(KNOWN_AGENTS)}",
    )


def localizar_gestor(
    agente: AgentSpec, entorno: EntornoAgentes, para: str
) -> str | InstallResult:
    """La ruta del gestor del agente, o el error que lo explica."""
    ruta = entorno.localizar(agente.gestor)
    if ruta is not None:
        return ruta
    return InstallResult(
        success=False,
        message=f"Falta {agente.gestor} en el PATH: hace falta para {para} {agente.nombre}.",
        hint=f"Instala {agente.gestor} y vuelve a intentarlo.",
    )


def _integridad_publicada(
    agente: AgentSpec, entorno: EntornoAgentes, gestor: str
) -> str | InstallResult:
    """El hash que el registro publica hoy de la versión fijada (ADR-0073).

    npm se lo puede preguntar al gestor (`npm view … dist.integridad`); uv no
    tiene consulta equivalente, así que su digest se lee del registro de PyPI.
    Si el registro no responde o no publica hash, se devuelve el rechazo: nada
    se instala sin poder comprobar el artefacto.
    """
    espec = especificacion(agente)
    consulta = comando_integridad(agente, gestor)
    if consulta is None:
        salida = entorno.integridad_publicada(agente.paquete, agente.version)
    else:
        salida = entorno.ejecutar(consulta, TIMEOUT_CONSULTA_SEG)
    if salida.codigo != 0:
        return InstallResult(
            success=False,
            message=f"No se pudo comprobar la integridad de {espec} en el registro.",
            hint=cola_de_salida(salida.texto) or "El registro no respondió.",
        )
    publicado = hash_publicado(agente, salida.texto)
    if not publicado:
        return InstallResult(
            success=False,
            message=f"El registro no publica el hash de {espec}.",
            hint="Sin hash publicado no se instala: el catálogo lo fija y no se puede comprobar.",
        )
    return publicado


def instalar_agente(
    nombre: str,
    entorno: EntornoAgentes,
    confirmar: Confirmar | None,
    *,
    dry_run: bool = False,
) -> InstallResult:
    """Instala un agente conocido. Sin confirmación no se ejecuta nada."""
    agente = buscar(nombre)
    if agente is None:
        return desconocido(nombre)

    ya = entorno.localizar(agente.ejecutable)
    if ya is not None:
        return InstallResult(
            success=True,
            message=f"{agente.nombre} ya está instalado en {ya}",
            hint=f"Para quitarlo: mag uninstall {agente.nombre}",
        )

    gestor = localizar_gestor(agente, entorno, "instalar")
    if isinstance(gestor, InstallResult):
        return gestor
    plan = Plan(agente, ACCION_INSTALAR, comando_instalar(agente, gestor))
    texto_comando = mostrar_comando(plan.comando)

    if dry_run:
        return InstallResult(
            success=True,
            message=f"[dry-run] Ejecutaría: {texto_comando}",
            hint="Ejecuta sin --dry-run para instalar.",
        )

    publicado = _integridad_publicada(agente, entorno, gestor)
    if isinstance(publicado, InstallResult):
        return publicado
    if publicado != agente.hash:
        return InstallResult(
            success=False,
            message=f"La integridad de {especificacion(agente)} no coincide con la fijada.",
            hint=f"Fijada: {agente.hash[:16]}… · Registro: {publicado[:16]}…",
        )

    if confirmar is None or not confirmar(plan):
        return InstallResult(
            success=False,
            message=f"Instalación de {agente.nombre} no confirmada: no se ha ejecutado nada.",
            hint=f"Comando: {texto_comando}. Repite y confirma, o usa --yes.",
        )

    salida = entorno.ejecutar(plan.comando, TIMEOUT_GESTOR_SEG)
    if salida.codigo != 0:
        return InstallResult(
            success=False,
            message=f"La instalación de {agente.nombre} falló (código {salida.codigo}).",
            hint=cola_de_salida(salida.texto) or f"Comando: {texto_comando}",
        )
    return verificar_instalado(agente, entorno)


def verificar_instalado(agente: AgentSpec, entorno: EntornoAgentes) -> InstallResult:
    """Tras instalar: el ejecutable está en el PATH y responde."""
    ruta = entorno.localizar(agente.ejecutable)
    if ruta is None:
        return InstallResult(
            success=False,
            message=(
                f"{agente.gestor} terminó bien, pero {agente.ejecutable} no está "
                "en el PATH."
            ),
            hint=f"Añade al PATH la carpeta de binarios de {agente.gestor}.",
        )
    comando = (ruta, *agente.verificar)
    salida = entorno.ejecutar(comando, TIMEOUT_VERIFICAR_SEG)
    if salida.codigo != 0:
        return InstallResult(
            success=False,
            message=(
                f"{agente.nombre} quedó en {ruta}, pero `{mostrar_comando(comando)}` "
                f"falló (código {salida.codigo})."
            ),
            hint=cola_de_salida(salida.texto),
        )
    version = cola_de_salida(salida.texto).splitlines()
    return InstallResult(
        success=True,
        message=f"{agente.nombre} instalado en {ruta}"
        + (f" ({version[0]})" if version else ""),
    )


def desinstalar_agente(
    nombre: str,
    entorno: EntornoAgentes,
    confirmar: Confirmar | None,
    *,
    dry_run: bool = False,
) -> InstallResult:
    """Quita un agente conocido. Sin confirmación no se ejecuta nada."""
    agente = buscar(nombre)
    if agente is None:
        return desconocido(nombre)

    if entorno.localizar(agente.ejecutable) is None:
        return InstallResult(
            success=True,
            message=f"{agente.nombre} no está instalado: no hay nada que quitar.",
            hint=(
                f"Si lo instalaste fuera del PATH, quítalo con {agente.gestor} o con "
                "el método con el que lo instalaste."
            ),
        )

    gestor = localizar_gestor(agente, entorno, "quitar")
    if isinstance(gestor, InstallResult):
        return gestor
    plan = Plan(agente, ACCION_DESINSTALAR, comando_desinstalar(agente, gestor))
    texto_comando = mostrar_comando(plan.comando)

    if dry_run:
        return InstallResult(
            success=True,
            message=f"[dry-run] Ejecutaría: {texto_comando}",
            hint="Ejecuta sin --dry-run para quitarlo.",
        )
    if confirmar is None or not confirmar(plan):
        return InstallResult(
            success=False,
            message=f"Desinstalación de {agente.nombre} no confirmada: no se ha ejecutado nada.",
            hint=f"Comando: {texto_comando}. Repite y confirma, o usa --yes.",
        )

    salida = entorno.ejecutar(plan.comando, TIMEOUT_GESTOR_SEG)
    if salida.codigo != 0:
        return InstallResult(
            success=False,
            message=f"La desinstalación de {agente.nombre} falló (código {salida.codigo}).",
            hint=cola_de_salida(salida.texto) or f"Comando: {texto_comando}",
        )
    resto = entorno.localizar(agente.ejecutable)
    if resto is not None:
        return InstallResult(
            success=False,
            message=(
                f"{agente.gestor} terminó bien, pero {agente.ejecutable} sigue en "
                f"{resto}: no lo instaló {agente.gestor}, o hay otra copia en el PATH."
            ),
            hint="Quítalo con el método con el que lo instalaste.",
        )
    return InstallResult(
        success=True,
        message=f"{agente.nombre} desinstalado: {agente.ejecutable} ya no está en el PATH.",
    )
