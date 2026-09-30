"""Ronda guiada post-PR: foto base, fases, reintento x3, informe."""

from multiagentg.application.postpr.puertos import CheckPort, DiffPort, TasksPort
from multiagentg.domain.postpr import (
    Hallazgo,
    InformeRonda,
    Severidad,
    esquinas_activas,
)


def _con_reintento(
    checks: CheckPort, nombre: str, comando: list[str], intentos: int
) -> tuple[str, str]:
    salida = ""
    for _n in range(intentos):
        ok, salida = checks.ejecutar(nombre, comando)
        if ok:
            return ("verde", salida)
    return ("rojo", salida)


def ejecutar_ronda(
    diff: DiffPort,
    checks: CheckPort,
    tasks: TasksPort,
    *,
    pr: str,
    rama: str,
    base: str = "",
    head: str = "",
    extra: str = "",
    intentos: int = 3,
    full: bool = False,
    solo: tuple[str, ...] = (),
    comando_foto: list[str] | None = None,
) -> InformeRonda:
    ficheros = diff.diferencias(base, head)
    activas = esquinas_activas(ficheros, full=full, solo=solo)
    estado_foto, salida_foto = _con_reintento(
        checks, "foto-base", comando_foto if comando_foto else ["verificar"], intentos
    )
    por_fase = {"foto-base": estado_foto}
    no_resueltos: list[Hallazgo] = []
    if estado_foto == "rojo":
        no_resueltos.append(
            Hallazgo(
                esquina="2-foto-base",
                severidad=Severidad.BLOQUEANTE,
                detalle="la foto base no quedo verde tras los reintentos",
                evidencia=salida_foto,
            )
        )
    pendientes = tasks.pendientes(extra)
    if pendientes:
        por_fase["tareas"] = "propuestas: " + str(len(pendientes))
    if no_resueltos:
        objetivo = "foto-base" if estado_foto == "rojo" else "la fase en rojo"
        siguiente = "en " + rama + " dale " + str(intentos) + " intentos a " + objetivo
    else:
        siguiente = "en " + rama + " todo verde: pide refactor/harden o cierra"
    if extra:
        siguiente += ", extra: " + extra
    return InformeRonda(
        pr=pr,
        rama=rama,
        ficheros=tuple(ficheros),
        foto_base={"estado": estado_foto, "esquinas": ",".join(activas)},
        por_fase=por_fase,
        no_resueltos=tuple(no_resueltos),
        siguiente_prompt=siguiente,
    )
