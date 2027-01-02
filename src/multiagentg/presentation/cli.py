"""Command-line interface for MultiAgentG (mag: version, doctor, server,
service, pair, install-agent, uninstall, bench, ladder, health, reset, capas,
loop-post-pr, brain, cerebro, comando, run, acp, tui, deshacer, formato, env,
secreto, mcp, plugins-terminal, conversacion, logs, stats, api)."""

import argparse
import asyncio
import contextlib
import csv
import difflib
import io
import json
import os
import platform
import sys
import time
import zipfile
from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from multiagentg import __version__
from multiagentg.domain.agents import KNOWN_AGENTS, mostrar_comando
from multiagentg.infrastructure import doctor, proceso_privado
from multiagentg.infrastructure.brain_health import red
from multiagentg.infrastructure.git_seguro import endurecer


def _argumentos_del_servidor(parser: argparse.ArgumentParser) -> None:
    """Los que `server` y `pair` comparten: mismo servidor, mismo bind, mismo canal.

    `mag pair` arranca EL MISMO servidor que `mag server` (`_run_server`), con
    la misma política de loopback y el mismo canal privado del token (P-075):
    no hay segundo servidor, ni segundo puerto, ni otro transporte (B-37).
    """
    parser.add_argument(
        "--host",
        default=None,
        help="Host de escucha. Siempre 127.0.0.1: un comodín o una IP de LAN no "
        "arranca. Sin él, el nombre guardado en el estado (B-15).",
    )
    parser.add_argument("--port", type=int, default=doctor.DEFAULT_PORT)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument(
        "--app",
        action="store_true",
        help="Modo aplicación: abre el navegador al estar listo y se queda corriendo.",
    )


def _argumentos_de_los_knobs(
    parser: argparse.ArgumentParser, *, en_el_knob: bool = False
) -> None:
    """La carpeta de estado de `mag server set/unset/get` (B-15).

    La misma que `mag env` y `mag secreto` aceptan, y con el mismo significado:
    sin ella es la del producto (`MULTIAGENTG_HOME` o su valor por defecto), que
    es también la que el servidor lee al arrancar.

    Se declara también en cada knob (`env`, `hostname`, `cors`) porque argparse
    deja de repartir opciones en cuanto entra en el subparser del knob: sin ella,
    escribirlo donde la persona lo escribe —después del valor— caía en
    `parse_known_args` como argumento desconocido y `main` lo contestaba con el
    error del token (P-092), que no venía a cuento. En el knob el valor por
    defecto es `SUPPRESS`: un subparser copia TODAS sus claves sobre el espacio
    de nombres del padre, así que un `""` por defecto habría borrado el que el
    padre ya había leído. Con `SUPPRESS` sólo se copia cuando alguien lo escribe.
    """
    parser.add_argument(
        "--state-dir",
        default=argparse.SUPPRESS if en_el_knob else "",
        help="Carpeta de estado con prefs.toml (por defecto la del doctor).",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mag",
        description="Agente de ejecución de código en local — cerebro remoto + ejecutor local.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"multiagentg {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    version_parser = subparsers.add_parser("version", help="Mostrar versión y entorno.")
    version_parser.add_argument(
        "--verbose",
        action="store_true",
        help="Incluir intérprete, sistema y arquitectura.",
    )

    doctor_parser = subparsers.add_parser(
        "doctor", help="Comprobar el entorno sin modificar nada."
    )
    doctor_parser.add_argument(
        "--port",
        type=int,
        default=doctor.DEFAULT_PORT,
        help=f"Puerto a comprobar (por defecto {doctor.DEFAULT_PORT}).",
    )
    doctor_parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Interfaz a comprobar. MultiAgentG nunca usa 0.0.0.0 por defecto.",
    )
    doctor_parser.add_argument(
        "--proyecto",
        default="",
        help="Directorio de trabajo de un proyecto, el que lleva su capa `.mag` "
        "(P-120): el doctor muestra también esa capa y la fusión con ella.",
    )

    server_parser = subparsers.add_parser(
        "server", help="Arrancar servidor API local (127.0.0.1 + auth)."
    )
    _argumentos_del_servidor(server_parser)
    # P-092: sin flag de token. P-075: el token de sesión entra por el canal
    # privado, una tubería en la entrada estándar con un marco `mag-canal-v1`
    # (`infrastructure/canal_token.py`); no queda en disco, en el entorno, en
    # argv ni en los scripts ni en los registros. El entorno MAG_AUTH_TOKEN solo
    # se acepta en compatibilidad con lanzadores antiguos.
    server_parser.add_argument(
        "--pair",
        action="store_true",
        help="Además emite un enlace de emparejamiento: un solo uso, cinco "
        "minutos, solo de loopback (B-37).",
    )
    server_parser.add_argument(
        "--daemon-instance",
        default=argparse.SUPPRESS,
        metavar="UUID",
        help="Internal: how `mag service` names the worker it launches.",
    )
    # B-15: los knobsdel servidor en el estado. `mag server` a secas arranca el
    # servidor; con `set`/`unset`/`get` cambia la configuración persistida y
    # reinicia el servidor que esté corriendo, que es la única forma de que un
    # cambio llegue a un proceso vivo (`infrastructure/agent_server/relevo.py`).
    server_sub = server_parser.add_subparsers(dest="server_cmd")
    server_sub.default = argparse.SUPPRESS
    set_parser = server_sub.add_parser(
        "set", help="Guarda un knob del servidor en el estado (y reinicia)."
    )
    _argumentos_de_los_knobs(set_parser)
    set_knob = set_parser.add_subparsers(dest="set_knob")
    set_env = set_knob.add_parser("env", help="Una variable del entorno del servidor.")
    _argumentos_de_los_knobs(set_env, en_el_knob=True)
    # El nombre y el valor son opcionales a propósito (B-15): la fila del
    # informe dice que un `set` sin variable, o con una vacía, es un no-op sin
    # error y sin reinicio de más. Un argumento obligatorio haría salir a
    # argparse con código 2 y un Usage, que es un error.
    set_env.add_argument(
        "variable",
        nargs="?",
        default="",
        help="Nombre: letras, dígitos y guiones bajos.",
    )
    set_env.add_argument(
        "valor",
        nargs="?",
        default="",
        help="Valor. Nunca una credencial: va a `mag secreto`.",
    )
    set_hostname = set_knob.add_parser(
        "hostname", help="El nombre de loopback al que escucha el servidor."
    )
    _argumentos_de_los_knobs(set_hostname, en_el_knob=True)
    set_hostname.add_argument(
        "nombre", nargs="?", default="", help="127.0.0.1, localhost o ::1 (ADR 0002)."
    )
    set_cors = set_knob.add_parser(
        "cors", help="Un origen más que la política CORS admite."
    )
    _argumentos_de_los_knobs(set_cors, en_el_knob=True)
    set_cors.add_argument(
        "origen", nargs="?", default="", help="Origen absoluto de esta máquina (P-059)."
    )

    unset_parser = server_sub.add_parser(
        "unset", help="Quita un knob guardado (y reinicia si cambia algo)."
    )
    _argumentos_de_los_knobs(unset_parser)
    unset_knob = unset_parser.add_subparsers(dest="unset_knob")
    unset_env = unset_knob.add_parser("env", help="Una variable guardada.")
    _argumentos_de_los_knobs(unset_env, en_el_knob=True)
    unset_env.add_argument("variable", nargs="?", default="")
    unset_hostname = unset_knob.add_parser(
        "hostname", help="El nombre guardado: vuelve el del bind."
    )
    _argumentos_de_los_knobs(unset_hostname, en_el_knob=True)
    unset_cors = unset_knob.add_parser("cors", help="Un origen guardado.")
    _argumentos_de_los_knobs(unset_cors, en_el_knob=True)
    unset_cors.add_argument("origen", nargs="?", default="")

    get_parser = server_sub.add_parser(
        "get", help="Lo guardado, por nombre: ningún valor de variable se imprime."
    )
    _argumentos_de_los_knobs(get_parser)

    # Spec 028: the same server, detached from the terminal. No option chooses the
    # folder, the host or the port: one service per state folder, on loopback.
    service_parser = subparsers.add_parser(
        "service", help="The background server of this user: one per state folder."
    )
    service_sub = service_parser.add_subparsers(dest="service_cmd", required=True)
    for verb, text in (
        ("status", "Print running, stopped, failed or unmanaged."),
        ("start", "Launch it and print its private credential frame."),
        ("stop", "Stop it. Only the process that `start` launched."),
        ("restart", "Stop it and start it with new credentials."),
    ):
        service_sub.add_parser(verb, help=text)

    # B-37: el emparejamiento es `server` con el enlace emitido. No es un
    # servidor distinto ni un puerto distinto: es la misma app, el mismo canal
    # privado del token y el mismo bind, con una puerta más que se cierra a los
    # cinco minutos.
    pair_parser = subparsers.add_parser(
        "pair",
        help="Emparejar esta máquina: un enlace de un uso, 5 minutos, loopback.",
    )
    _argumentos_del_servidor(pair_parser)

    ia_parser = subparsers.add_parser(
        "install-agent",
        help="Instalar un agente de código (enseña el comando y pide confirmación).",
    )
    ia_parser.add_argument(
        "name", help=f"Agente a instalar: {', '.join(KNOWN_AGENTS)}."
    )
    ia_parser.add_argument(
        "--dry-run", action="store_true", help="Enseñar el comando sin ejecutarlo."
    )
    ia_parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="No preguntar: confirma de antemano el comando que se muestra "
        "(para uso sin terminal interactivo).",
    )

    un_parser = subparsers.add_parser(
        "uninstall",
        help="Quitar un agente de código, o limpiar el estado local de MultiAgentG.",
    )
    un_parser.add_argument(
        "agent",
        nargs="?",
        default="",
        help=f"Agente a quitar ({', '.join(KNOWN_AGENTS)}). Sin nombre, limpia "
        "el estado local: lock y logs, o todo con --purge.",
    )
    un_parser.add_argument(
        "--purge",
        action="store_true",
        help="Sin agente: borrar todo el estado (sesiones, ajustes y secretos).",
    )
    un_parser.add_argument(
        "--dry-run", action="store_true", help="Enseñar qué haría sin hacerlo."
    )
    un_parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="No preguntar: confirma de antemano lo que se muestra "
        "(para uso sin terminal interactivo).",
    )

    bench_parser = subparsers.add_parser(
        "bench",
        help="Medir un cerebro con 30 tareas de verdad (hace 30 peticiones reales).",
        description=(
            "Manda 30 tareas deterministas al cerebro por HTTP, puntúa lo que "
            "contesta (1 si cumple sus comprobaciones, 0 si no) y saca la banda "
            "de la media. Cada tarea consume cuota o saldo del proveedor. Un "
            "error de red o un timeout puntúa 0 en esa tarea y no detiene la "
            "medición; si ninguna tarea obtiene respuesta, el modelo queda "
            "'no medido'. Las llamadas a herramienta se piden como JSON en el "
            "texto. La tarea que pide una función solo mira su forma, salvo con "
            "--ejecutar-codigo. El resultado se imprime, se guarda en el informe "
            "y se registra en model_rankings con source='bench', que es de donde "
            "el router y `mag ladder` leen la banda (P-065). No cambia brains.toml "
            "ni la banda manual que declara."
        ),
    )
    bench_parser.add_argument(
        "--models",
        nargs="+",
        default=None,
        metavar="PERFIL[/MODELO]",
        help=(
            "Perfiles de brains.toml a medir: su modelo principal, o uno de sus "
            "modelos con PERFIL/MODELO (por defecto, el perfil por defecto)."
        ),
    )
    bench_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con brains.toml (por defecto el del doctor).",
    )
    bench_parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Segundos máximos por tarea (por defecto 60).",
    )
    bench_parser.add_argument(
        "--ejecutar-codigo",
        action="store_true",
        help=(
            "Ejecutar la función que escribe el modelo para puntuar lo que hace, "
            "en un subproceso aislado (intérprete aparte, entorno vacío, "
            "directorio temporal, sin red ni procesos hijos, con tope de memoria "
            "y plazo de 10 s, y sin poder leer ficheros fuera de su directorio). "
            "Reduce riesgos pero no es un sandbox: por eso no se hace sin pedirlo."
        ),
    )
    bench_parser.add_argument(
        "--output",
        type=Path,
        default=Path("bench_results.json"),
        help="Informe JSON con lo medido (por defecto bench_results.json).",
    )

    ladder_parser = subparsers.add_parser(
        "ladder",
        help="Mostrar escalera de modelos por bandas.",
        description=(
            "Enseña, por cada perfil de brains.toml, la banda que está en vigor "
            "y de dónde sale: la medición que `mag bench` registró en "
            "model_rankings (con su fecha y la versión del benchmark), o la banda "
            "manual de brains.toml cuando no hay medición válida, con el motivo "
            "de esa caída (P-065). Es la misma decisión que toma el router."
        ),
    )
    ladder_parser.add_argument(
        "--band", choices=["S", "A", "B", "C", "all"], default="all"
    )
    ladder_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con brains.toml y mag.db (por defecto el del doctor).",
    )

    health_parser = subparsers.add_parser(
        "health",
        help="Sondear los cerebros configurados: alcanzable, latencia y modelos en vivo.",
        description=(
            "Pide GET {base_url}/models a cada perfil de brains.toml y dice si "
            "responde, cuánto tarda, si acepta la clave y qué modelos sirve en "
            "vivo. No gasta tokens. Después muestra el registro de fallos que "
            "deja el router en mag.db. Sale con 1 si falta la configuración o "
            "algún cerebro falla, como `mag doctor`; los avisos no fallan."
        ),
    )
    health_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con brains.toml y mag.db (por defecto el del doctor).",
    )
    health_parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        help="Segundos máximos por cerebro (por defecto 5).",
    )
    health_parser.add_argument(
        "--purge-expired",
        action="store_true",
        help="Devolver a ok las entradas vencidas del registro de fallos (mag.db).",
    )

    reset_parser = subparsers.add_parser(
        "reset",
        help="Volver al inicio de la escalera: purgar el registro de fallos.",
        description=(
            "Un proveedor que estaba en cooling y ya se repone no vuelve a "
            "mitad de sesión: el registro de fallos de mag.db lo retiene "
            "hasta la siguiente. `mag reset` purga ahora las entradas ya "
            "vencidas (pasan a ok), que es el «o con `mag reset`» que el plan "
            "promete (§6.6). Es la misma purga que `mag health "
            "--purge-expired`, sola y sin sondear los cerebros. No toca "
            "brains.toml ni los perfiles."
        ),
    )
    reset_parser.add_argument(
        "--state-dir",
        default="",
        help="Carpeta con mag.db, el registro de fallos (por defecto la del doctor).",
    )

    layers_parser = subparsers.add_parser(
        "capas", help="Arquitectura por capas: mapa real y regla de dependencias."
    )
    layers_parser.add_argument(
        "--check", action="store_true", help="Exit 1 si se rompe alguna regla (R1..R6)."
    )
    layers_parser.add_argument(
        "--grafo",
        action="store_true",
        help="El grafo horizontal: cada componente y con quién habla.",
    )
    layers_parser.add_argument(
        "--puertos",
        action="store_true",
        help="Inventario de puertos: qué contrato y quién lo implementa.",
    )

    loop_parser = subparsers.add_parser(
        "loop-post-pr",
        help="Ronda guiada post-PR: foto base, refactor, hardening, tareas e informe.",
    )
    loop_parser.add_argument(
        "--repo", default=".", help="Repo sobre el que corre la ronda."
    )
    loop_parser.add_argument("--pr", default="", help="ID del PR que dispara.")
    loop_parser.add_argument(
        "--base",
        default="",
        help="Base del diff (ej. main): se mira lo que cambió base...head, con head "
        "= HEAD si no se da. Sin --base ni --head, solo los cambios sin commitear.",
    )
    loop_parser.add_argument(
        "--head",
        default="",
        help="Punta del diff (rama, etiqueta o commit). Requiere --base.",
    )
    loop_parser.add_argument("--extra", default="", help="Extra del humano.")
    loop_parser.add_argument(
        "--intentos", type=int, default=3, help="Reintentos por fase y lote."
    )
    loop_parser.add_argument(
        "--full", action="store_true", help="Fuerza las 10 esquinas."
    )
    loop_parser.add_argument(
        "--solo",
        default="",
        help="Limita a esquinas (coma: 6-seguridad,7-contratos-migraciones).",
    )
    loop_parser.add_argument(
        "--comando-foto",
        default="",
        help="Verificación de foto base para otros proyectos "
        '(ej. "pytest -q", "npm test"). Vacío = capas --check de MultiAgentG.',
    )
    loop_parser.add_argument(
        "--permitir-sucio",
        action="store_true",
        help="Arranca con árbol sucio (solo pruebas).",
    )

    brain_parser = subparsers.add_parser(
        "brain", help="Cerebros: listar, conectar, toggles y por defecto."
    )
    brain_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con brains.toml (por defecto el del doctor).",
    )
    brain_sub = brain_parser.add_subparsers(dest="brain_cmd")

    brain_sub.add_parser("list", help="Proveedores y modelos con on/off.")

    providers_parser = brain_sub.add_parser(
        "providers", help="Catálogo para escoger y conectar."
    )
    providers_parser.add_argument(
        "--buscar", default="", help="Filtra por texto (ej. gemi)."
    )

    connect_parser = brain_sub.add_parser(
        "connect", help="Conectar proveedor: descubre modelos solo."
    )
    connect_parser.add_argument("nombre", help="Nombre del perfil (ej. nvidia).")
    connect_parser.add_argument("--base-url", required=True)
    connect_parser.add_argument(
        "--kind",
        default="openai_compatible",
        choices=["local", "openai_compatible"],
    )
    connect_parser.add_argument("--band", default="B")
    connect_parser.add_argument(
        "--catalogo",
        default="",
        help="Clave del catálogo (por defecto el nombre).",
    )
    connect_parser.add_argument(
        "--key", default="", help="Clave para descubrir (no se guarda)."
    )

    toggle_parser = brain_sub.add_parser("toggle", help="on/off a un modelo.")
    toggle_parser.add_argument("perfil")
    toggle_parser.add_argument("modelo")
    toggle_grupo = toggle_parser.add_mutually_exclusive_group(required=True)
    toggle_grupo.add_argument("--on", action="store_true")
    toggle_grupo.add_argument("--off", action="store_true")

    use_parser = brain_sub.add_parser("use", help="Modelo por defecto.")
    use_parser.add_argument("perfil")
    use_parser.add_argument("modelo")

    cerebro_parser = subparsers.add_parser(
        "cerebro",
        help="Cuentas de proveedor: varias por cerebro, con activar/renombrar/borrar.",
        description=(
            "Las cuentas de un proveedor (B-09): varias por cerebro, cada una "
            "con su método de autenticación —clave, oauth, comando o entorno— "
            "y una sola activa. La credencial de una cuenta nunca viaja por la "
            "línea de órdenes: la clave y el token entran por la entrada "
            "estándar, igual que `mag secreto guardar` (P-092), y quedan en el "
            "almacén protegido del sistema (ADR 0061)."
        ),
    )
    cerebro_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con cuentas.toml (por defecto el del doctor).",
    )
    cerebro_sub = cerebro_parser.add_subparsers(dest="cerebro_cmd")
    auth_parser = cerebro_sub.add_parser("auth", help="Las cuentas de los proveedores.")
    auth_sub = auth_parser.add_subparsers(dest="auth_cmd")

    auth_list = auth_sub.add_parser(
        "list", help="Las cuentas por proveedor, sin ninguna credencial."
    )
    auth_list.add_argument(
        "proveedor", nargs="?", default="", help="Solo las cuentas de este proveedor."
    )

    auth_add = auth_sub.add_parser(
        "add",
        help="Añade una cuenta. `clave` y `oauth` leen su credencial de la "
        "entrada estándar.",
    )
    auth_add.add_argument("proveedor", help="Nombre del perfil (ej. fake-openai).")
    auth_add.add_argument("nombre", help="Nombre de la cuenta dentro del proveedor.")
    auth_add.add_argument(
        "--method",
        required=True,
        choices=["clave", "oauth", "comando", "entorno"],
        help="Método de autenticación de la cuenta.",
    )
    auth_add.add_argument(
        "--env",
        required=True,
        help="Variable de entorno con la que responde la cuenta (MAYÚSCULAS).",
    )
    auth_add.add_argument(
        "--command",
        dest="comando",
        default="",
        help="Solo con --method comando: el comando que imprime la credencial. "
        "Pasa por la puerta de ejecución cada vez que hace falta.",
    )

    auth_activate = auth_sub.add_parser(
        "activate", help="La cuenta del proveedor que responde."
    )
    auth_activate.add_argument("proveedor")
    auth_activate.add_argument("nombre")

    auth_rename = auth_sub.add_parser(
        "rename", help="Renombra una cuenta (su credencial no se toca)."
    )
    auth_rename.add_argument("proveedor")
    auth_rename.add_argument("nombre")
    auth_rename.add_argument("nuevo")

    auth_remove = auth_sub.add_parser(
        "remove", help="Borra una cuenta y su credencial guardada."
    )
    auth_remove.add_argument("proveedor")
    auth_remove.add_argument("nombre")

    claves_parser = subparsers.add_parser(
        "claves",
        help="Claves con permiso de la API: ámbito, presupuesto, caducidad y "
        "revocación (B-35).",
        description=(
            "Las claves con permiso (B-35) son credenciales de alcance menor que "
            "el token de sesión: una de solo lectura lee y no escribe en ningún "
            "sitio, y una restringida hace solo lo que nombra su restricción. "
            "Cada una declara su presupuesto de dinero por mes UTC y su fecha de "
            "caducidad, y se revoca surtiendo efecto en la siguiente petición. "
            "El valor se muestra UNA sola vez, al crearla: el registro guarda su "
            "huella y nadie puede recuperarlo, así que guárdala antes de cerrar "
            "la terminal."
        ),
    )
    claves_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con claves.toml (por defecto el del doctor).",
    )
    claves_sub = claves_parser.add_subparsers(dest="claves_cmd")

    claves_crear = claves_sub.add_parser(
        "crear", help="Crea una clave y muestra su valor una sola vez."
    )
    claves_crear.add_argument("nombre", help="Nombre de la clave (a-z, 0-9, _ o -).")
    claves_crear.add_argument(
        "--scope",
        default="read-only",
        choices=["read-only", "restricted"],
        help="Ámbito: solo lectura, o restringido a las rutas que se nombren.",
    )
    claves_crear.add_argument(
        "--ruta",
        dest="rutas",
        action="append",
        default=[],
        help="Ruta que cubre la clave (repetible). Obligatoria con --scope restricted.",
    )
    claves_crear.add_argument(
        "--metodo",
        dest="metodos",
        action="append",
        default=[],
        help="Método admitido en sus rutas (repetible; por defecto GET, HEAD y OPTIONS).",
    )
    claves_crear.add_argument(
        "--presupuesto",
        type=float,
        default=None,
        help="Dinero que la clave puede gastar en un mes UTC (sin valor, sin tope).",
    )
    claves_crear.add_argument(
        "--caduca",
        default="",
        help="Fecha y hora ISO en que la clave muere (2027-01-31, o con hora).",
    )

    claves_sub.add_parser("list", help="Las claves guardadas, sin ningún valor.")

    claves_revocar = claves_sub.add_parser(
        "revocar", help="Revoca una clave: surte efecto en la siguiente petición."
    )
    claves_revocar.add_argument("nombre", help="Nombre de la clave a revocar.")

    carpeta_parser = subparsers.add_parser(
        "carpeta",
        help="Añadir otra carpeta de trabajo al agente.",
    )
    carpeta_parser.add_argument(
        "--state-dir",
        default="",
        help="Carpeta de estado (por defecto la del doctor).",
    )
    carpeta_sub = carpeta_parser.add_subparsers(dest="carpeta_cmd")
    anadir_parser = carpeta_sub.add_parser(
        "añadir",
        help="Escribir una regla external_directory para una carpeta.",
    )
    anadir_parser.add_argument("ruta", help="La carpeta que quieres añadir.")

    comando_parser = subparsers.add_parser(
        "comando", help="Comandos custom (/test...) y /init del repo."
    )
    comando_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con brains.toml y comandos/ (por defecto el del doctor).",
    )
    comando_sub = comando_parser.add_subparsers(dest="comando_cmd")

    comando_sub.add_parser("list", help="Comandos disponibles.")
    run_parser = comando_sub.add_parser("run", help="Renderiza y ejecuta uno.")
    run_parser.add_argument("nombre")
    run_parser.add_argument("args", nargs="*")
    run_parser.add_argument("--repo", default=".", help="Repo de trabajo.")
    init_parser = comando_sub.add_parser("init", help="Perfil del repo.")
    init_parser.add_argument("--repo", default=".", help="Repo de trabajo.")
    init_parser.add_argument(
        "--write",
        action="store_true",
        help="Escribir el perfil en AGENTS.md del repo en vez de imprimirlo.",
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        help="Con --write, sobrescribir un AGENTS.md existente.",
    )

    headless_parser = subparsers.add_parser(
        "run",
        help="Corrida headless del agente: prompt de argv o de stdin, con la "
        "puerta de ejecución (P-111).",
    )
    headless_parser.add_argument(
        "prompt",
        nargs="*",
        help="El prompt. Si se omite, se lee entero de la entrada estándar: "
        'echo "lista src/" | mag run.',
    )
    headless_parser.add_argument(
        "--tools",
        default="",
        help="Comma-separated subset of the default tools; it only narrows them.",
    )
    headless_parser.add_argument(
        "--repo", default=".", help="Repo de trabajo de la corrida."
    )
    headless_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con brains.toml, prefs y gate (por defecto el del doctor).",
    )
    headless_parser.add_argument(
        "--permission",
        choices=["preguntar", "automatico", "bypass"],
        default="",
        help="Modo de permisos de la corrida. Por defecto el guardado en el "
        "estado, y «automatico» si ese es «preguntar»: una corrida sin nadie "
        "delante no puede confirmar. Con --agent, el modo de la definición del "
        "agente manda salvo que lo fijes aquí.",
    )
    headless_parser.add_argument(
        "--agent",
        default="",
        help="Agente declarado en agents.toml con el que corre la corrida "
        "(P-125): su cerebro, su modo, sus reglas y sus herramientas. Uno que "
        "no está declarado ahí no corre.",
    )
    headless_parser.add_argument(
        "--effort",
        default="",
        help="Esfuerzo de razonamiento de esta corrida (por ejemplo high): "
        "sustituye al declarado en el perfil solo para esta corrida.",
    )
    headless_parser.add_argument(
        "--resume",
        default="",
        help="Continúa una conversación ya existente por su id en vez de crear "
        "una nueva; el prompt se añade a esa conversación, con sus ajustes y su "
        "historial.",
    )
    headless_parser.add_argument(
        "--timeout",
        type=float,
        default=600.0,
        help="Segundos máximos de la corrida (por defecto 600).",
    )
    headless_parser.add_argument(
        "--json",
        action="store_true",
        help="Salida legible por máquina: un objeto JSON con el resultado.",
    )
    headless_parser.add_argument(
        "--events",
        action="store_true",
        help="Emitir cada evento del turno como una línea JSON en la salida "
        "de error a medida que ocurre, además del resultado final.",
    )

    acp_parser = subparsers.add_parser(
        "acp",
        help="Servidor ACP sobre stdio: un editor conduce una conversación "
        "del producto (B-39).",
        description=(
            "El producto SIRVE ACP (Agent Client Protocol) por la entrada y "
            "salida estándar de este proceso: un editor que entiende ACP lo "
            "lanza, hace el apretones de manos y conduce una conversación de "
            "las de verdad, la misma que ve el canvas. Cada acción pasa por la "
            "puerta de ejecución, con su allow/ask/deny y su bandeja de "
            "confirmaciones, igual que en el resto del producto. No escucha en "
            "ningún puerto: el transporte es stdio, y ninguna credencial viaja "
            "por él. Se acaba cuando el editor cierra su lado del tubo."
        ),
    )
    acp_parser.add_argument(
        "--repo",
        default=".",
        help="Carpeta de trabajo con la que se crean las conversaciones.",
    )
    acp_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con brains.toml, prefs y la puerta (por defecto el del doctor).",
    )
    acp_parser.add_argument(
        "--agent",
        default="",
        help="Agente declarado en agents.toml con el que corren las sesiones "
        "(P-125): su cerebro, su modo, sus reglas y sus herramientas.",
    )
    acp_parser.add_argument(
        "--permission",
        choices=["preguntar", "automatico", "bypass"],
        default="",
        help="Modo de permisos de las sesiones. Por defecto el guardado en el "
        "estado, «preguntar» incluido: hay un editor delante y su bandeja de "
        "confirmaciones es la que responde.",
    )
    acp_parser.add_argument(
        "--timeout",
        type=float,
        default=600.0,
        help="Segundos máximos de un turno conducido (por defecto 600).",
    )

    tui_parser = subparsers.add_parser(
        "tui",
        help="Interfaz de terminal contra el servidor local: conversaciones, "
        "bandeja de confirmaciones y la puerta de ejecución (P-112).",
        description=(
            "Abre la interfaz de terminal (TUI) contra el servidor que levanta "
            "`mag server`: lista las conversaciones, muestra la transcripción, "
            "manda mensajes y resuelve la bandeja de confirmaciones, con la "
            "puerta de ejecución gobernando como siempre. Habla solo por "
            "loopback (127.0.0.1), con la misma autenticación que el canvas. "
            "La clave de sesión se lee de la variable de entorno "
            "MAG_AUTH_TOKEN (nunca de la línea de órdenes ni de un fichero): "
            "es la que entregó al servidor quien lo lanzó."
        ),
    )
    tui_parser.add_argument(
        "--url",
        default=f"http://127.0.0.1:{doctor.DEFAULT_PORT}",
        help="Dirección del servidor local. Solo loopback: una dirección de "
        "LAN o remota se rechaza antes de abrir ningún socket.",
    )
    tui_parser.add_argument(
        "--tools",
        default="",
        help="Comma-separated subset of the default tools; it only narrows them.",
    )
    tui_parser.add_argument(
        "--repo",
        default=".",
        help="Carpeta de trabajo con la que se crean las conversaciones "
        "nuevas (ctrl+n).",
    )

    deshacer_parser = subparsers.add_parser(
        "deshacer", help="Undo total del repo (instantáneas git)."
    )
    deshacer_parser.add_argument("--repo", default=".")
    deshacer_parser.add_argument("--foto", default="", help="Congelar con mensaje.")
    deshacer_parser.add_argument("--volver", default="", help="Ref a restaurar.")
    deshacer_parser.add_argument(
        "--listar", action="store_true", help="Instantáneas disponibles."
    )

    formato_parser = subparsers.add_parser(
        "formato", help="Formatea por lenguaje (ruff, prettier, rustfmt, gofmt)."
    )
    formato_parser.add_argument("rutas", nargs="*", help="Ficheros o dirs.")
    formato_parser.add_argument(
        "--check", action="store_true", help="No escribe, solo informa."
    )

    env_parser = subparsers.add_parser(
        "env", help="Pool de claves: preview, importar y exportar .env."
    )
    env_parser.add_argument(
        "--state-dir",
        default="",
        help="Dir con .env (por defecto el del doctor).",
    )
    env_sub = env_parser.add_subparsers(dest="env_cmd")

    import_parser = env_sub.add_parser("import", help="Preview (y --apply).")
    import_parser.add_argument("fichero")
    import_parser.add_argument(
        "--apply", action="store_true", help="Fusiona de verdad."
    )
    export_parser = env_sub.add_parser("export", help="Vuelca claves a fichero.")
    export_parser.add_argument("fichero")

    secreto_parser = subparsers.add_parser(
        "secreto",
        help="Claves de proveedores guardadas protegidas por el sistema.",
    )
    secreto_parser.add_argument(
        "--state-dir",
        default="",
        help="Carpeta de estado (por defecto la del doctor).",
    )
    secreto_sub = secreto_parser.add_subparsers(dest="secreto_cmd")
    guardar_parser = secreto_sub.add_parser(
        "guardar",
        help="Guarda una clave; el valor se lee de la entrada estándar.",
    )
    guardar_parser.add_argument(
        "nombre", help="Variable de entorno que lee el perfil (MAG_BRAIN_<X>_API_KEY)."
    )
    quitar_parser = secreto_sub.add_parser("quitar", help="Borra una clave guardada.")
    quitar_parser.add_argument("nombre")
    secreto_sub.add_parser(
        "lista", help="Nombres de las claves guardadas (nunca valores)."
    )

    mcp_parser = subparsers.add_parser(
        "mcp",
        help="Servidores MCP: listar, configurar (remoto con URL o stdio) y quitar "
        "(P-126).",
    )
    mcp_parser.add_argument(
        "--state-dir",
        default=None,
        help="Carpeta de estado (por defecto la del doctor): ahí guarda el vendor "
        "los ajustes que el servidor de agentes lee. Nombrada, manda sobre "
        "cualquier OH_PERSISTENCE_DIR heredado, aunque sea la misma.",
    )
    mcp_sub = mcp_parser.add_subparsers(dest="mcp_cmd")

    mcp_sub.add_parser("list", help="Servidores configurados, sin ningún secreto.")

    add_parser = mcp_sub.add_parser(
        "add",
        help="Configura un servidor. El secreto se lee de la entrada estándar "
        "(nunca de argv) y queda cifrado en los ajustes del vendor.",
    )
    add_parser.add_argument(
        "nombre",
        help="Nombre del servidor: la identidad de sus herramientas es "
        "mcp:<nombre>:<herramienta> (P-042).",
    )
    add_parser.add_argument(
        "--url", default="", help="URL remota (http:// o https://)."
    )
    add_parser.add_argument(
        "--transporte",
        default="",
        choices=["", "http", "streamable-http", "sse", "stdio"],
        help="Transporte del remoto (por defecto http); stdio va con --comando.",
    )
    add_parser.add_argument(
        "--comando", default="", help="Comando de un servidor stdio."
    )
    add_parser.add_argument(
        "--arg",
        dest="args",
        action="append",
        default=[],
        help="Argumento del stdio (repetible). Si empieza por '-' escríbelo con "
        "igual (--arg=-y): suelto, argparse lo leería como otra opción.",
    )
    add_parser.add_argument(
        "--autorizacion",
        default="",
        choices=["", "none", "bearer", "api_key", "header", "basic", "oauth2"],
        help="Estrategia de autorización del remoto (por defecto none).",
    )
    add_parser.add_argument(
        "--header", default="", help="Nombre de cabecera para api_key/header."
    )
    add_parser.add_argument("--usuario", default="", help="Usuario para basic.")
    add_parser.add_argument("--client-id", default="", help="client_id para oauth2.")
    add_parser.add_argument(
        "--scopes", default="", help="Scopes de oauth2, separados por espacios."
    )
    add_parser.add_argument(
        "--descripcion", default="", help="Descripción del servidor."
    )

    quitar_mcp = mcp_sub.add_parser("remove", help="Quita un servidor por su nombre.")
    quitar_mcp.add_argument("nombre")

    auth_mcp = mcp_sub.add_parser(
        "auth",
        help="Autoriza un servidor OAuth2 contra el servidor local en marcha: abre "
        "la URL que imprime y pega la de callback.",
    )
    auth_mcp.add_argument("nombre", help="Servidor OAuth2 ya configurado.")
    auth_mcp.add_argument(
        "--url",
        default=f"http://127.0.0.1:{doctor.DEFAULT_PORT}",
        help="Dirección del servidor local. Solo loopback: una dirección de "
        "LAN o remota se rechaza antes de abrir ningún socket.",
    )

    logout_mcp = mcp_sub.add_parser(
        "logout",
        help="Quita el estado de OAuth guardado de un servidor, sin borrar el "
        "servidor ni su registro estático.",
    )
    logout_mcp.add_argument("nombre")

    plugins_terminal_parser = subparsers.add_parser(
        "plugins-terminal",
        help="Plugins de terminal: los que monta la terminal, con su propio "
        "manifiesto (B-33).",
        description=(
            "Lista los plugins de terminal que están en uso, en el orden que "
            "los decide. Se configuran aparte de los demás: su manifiesto es "
            "`plugins_terminal.toml` de la carpeta de estado, no "
            "`plugins.toml`. La lista es la de esta terminal: se lee de la "
            "carpeta de estado que se nombre y nunca del servidor, así que un "
            "servidor que corre con otra carpeta de estado no se la lleva. "
            "La lista no escribe nada: `plugins_terminal.toml` se escribe a "
            "mano. El manifiesto aparte `plugins.toml` puede escribirse a mano "
            "o cambiarse con `mag plugin add` y `mag plugin remove`; consulta "
            "`docs/guides/plugins.md`."
        ),
    )
    plugins_terminal_parser.add_argument(
        "--state-dir",
        default="",
        help="Carpeta de estado (por defecto la del doctor): ahí están "
        "`plugins_terminal.toml` y la carpeta `plugins/`.",
    )
    plugins_terminal_sub = plugins_terminal_parser.add_subparsers(
        dest="plugins_terminal_cmd"
    )
    plugins_terminal_sub.add_parser(
        "list",
        help="Los plugins en uso, en el orden del manifiesto, con sus opciones.",
        description=(
            "Los plugins en uso, en el orden del manifiesto, con sus opciones. "
            "La lista no escribe nada: `plugins_terminal.toml` se escribe a "
            "mano. El manifiesto aparte `plugins.toml` puede escribirse a mano "
            "o cambiarse con `mag plugin add` y `mag plugin remove`; consulta "
            "`docs/guides/plugins.md`."
        ),
    )

    plugin_parser = subparsers.add_parser(
        "plugin",
        help="Plugins locales de `plugins.toml`: añadir, listar, comprobar, "
        "actualizar y quitar (P-122).",
        description=(
            "Gestiona los plugins locales que declara `plugins.toml` de la "
            "carpeta de estado: añade una carpeta que ya está dentro de la "
            "carpeta de plugins, lista lo declarado con su carga, comprueba o "
            "actualiza su carga y quita una declaración. `list`, `check` y "
            "`update` ven también los plugins descubiertos (carpetas y ficheros "
            "`.ts` o `.js`) en la carpeta de "
            "plugins y en `.opencode/plugins/` del directorio actual, sin "
            "autorizar ninguno de sus hooks. No copia ni borra "
            "código, no descarga nada, no ejecuta hooks y no toca "
            "`plugins_terminal.toml`, que se escribe a mano."
        ),
    )
    plugin_sub = plugin_parser.add_subparsers(dest="plugin_cmd", required=True)
    anadir_plugin = plugin_sub.add_parser(
        "add", help="Declara NAME con la carpeta PATH, que debe existir dentro."
    )
    anadir_plugin.add_argument("nombre", help="Nombre del plugin (a-z, 0-9, _ o -).")
    anadir_plugin.add_argument(
        "ruta", help="Carpeta del plugin: relativa al directorio actual o absoluta."
    )
    listar_plugin = plugin_sub.add_parser(
        "list",
        help="Lo declarado y lo descubierto, con sus hooks, su carga y su origen.",
    )
    listar_plugin.add_argument(
        "--builtin",
        action="store_true",
        help="Incluye el inventario de plugins integrados, que está vacío.",
    )
    comprobar_plugin = plugin_sub.add_parser(
        "check",
        help="Comprueba sin guardar nada: no cambia el registro ni las fuentes.",
    )
    comprobar_plugin.add_argument(
        "nombre",
        nargs="?",
        default=None,
        help="Un plugin declarado o descubierto (por defecto, todos).",
    )
    actualizar_plugin = plugin_sub.add_parser(
        "update",
        help="Recarga en el registro de esta ejecución lo declarado y lo descubierto.",
    )
    actualizar_plugin.add_argument(
        "nombre",
        nargs="?",
        default=None,
        help="Un plugin declarado o descubierto (por defecto, todos).",
    )
    quitar_plugin = plugin_sub.add_parser(
        "remove", help="Quita la declaración NAME; su carpeta no se toca."
    )
    quitar_plugin.add_argument("nombre")

    conversacion_parser = subparsers.add_parser(
        "conversacion",
        help="Exportar o importar una conversación (P-113), sin secretos.",
    )
    conversacion_parser.add_argument(
        "--state-dir",
        default="",
        help="Carpeta de estado (por defecto la del doctor); las conversaciones "
        "viven en <estado>/conversations.",
    )
    conversacion_sub = conversacion_parser.add_subparsers(dest="conversacion_cmd")
    exportar_parser = conversacion_sub.add_parser(
        "export", help="Exportar una conversación a un fichero JSON."
    )
    exportar_parser.add_argument("id", help="Id de la conversación (UUID).")
    exportar_parser.add_argument(
        "--salida",
        type=Path,
        default=None,
        help="Fichero de salida (por defecto conversacion-<id>.json).",
    )
    importar_parser = conversacion_sub.add_parser(
        "import", help="Importar una conversación de un fichero exportado."
    )
    importar_parser.add_argument("fichero", type=Path, help="Fichero a importar.")

    logs_parser = subparsers.add_parser(
        "logs",
        help="Registros de la bitácora por arranque, filtrados por arranque y ámbito.",
        description=(
            "Enseña los registros que el producto escribe en <estado>/logs "
            "(`infrastructure/logs/bitacora.py`), un fichero JSON por ámbito "
            "dentro de cada arranque. Sin `--run` se consulta el último "
            "arranque; con `--run` se elige uno por su sello. El subcomando "
            "`export` escribe el zip de diagnóstico con todas las líneas "
            "enmascaradas: una credencial nunca sale en un export. La "
            "retención vigente se enseña al final de la consulta."
        ),
    )
    logs_parser.add_argument(
        "--state-dir",
        default="",
        help="Carpeta de estado (por defecto la del doctor); la bitácora vive "
        "en <estado>/logs.",
    )
    logs_parser.add_argument(
        "--run",
        default="",
        metavar="SELLO",
        help="Arranque a consultar, por su sello (p. ej. 20261127T093000). "
        "Por defecto, el último arranque.",
    )
    logs_parser.add_argument(
        "--ambito",
        default="",
        metavar="AMBITO",
        help="Filtra por ámbito (server, ui, ...). Por defecto, todos los del "
        "arranque consultado.",
    )
    logs_parser.add_argument(
        "--lineas",
        type=int,
        default=200,
        metavar="N",
        help="Cuántos registros enseñar, los últimos (por defecto 200, el "
        "mismo corte que /api/logs).",
    )
    logs_sub = logs_parser.add_subparsers(dest="logs_cmd")
    logs_export = logs_sub.add_parser(
        "export",
        help="Zip de diagnóstico (manifiesto + logs) con las líneas enmascaradas.",
    )
    logs_export.add_argument("destino", type=Path, help="Fichero zip de salida.")

    stats_parser = subparsers.add_parser(
        "stats",
        help="Contabilidad de /v1: tokens y coste por modelo (lee el servidor local).",
        description=(
            "Enseña lo que la puerta /v1 ha contestado, por modelo y por perfil: "
            "las llamadas, los tokens que el proveedor contó campo a campo y el "
            "dinero, que solo aparece donde un perfil declara su precio "
            "(`[profiles.price]` en brains.toml, o el de un modelo concreto). Sin "
            "precio declarado se cuentan tokens y se dice: ninguna cifra se deduce "
            "de un nombre de modelo. Las cifras son las que GET /api/uso/v1 "
            "publica (la contabilidad de UsoV1, la única que hay): aquí no se "
            "recalcula ni se acumula nada. Esa contabilidad vive en memoria "
            "mientras el servidor vive, así que reiniciarlo la reinicia. Con "
            "--json, el mismo resumen en una línea JSON. Con --csv, las mismas "
            "cifras por día, persona, agente y modelo en un CSV que se genera "
            "y se guarda en la máquina: ningún servicio de informes recibe "
            "nada."
        ),
    )
    stats_parser.add_argument(
        "--url",
        default=f"http://127.0.0.1:{doctor.DEFAULT_PORT}",
        help="Dirección del servidor local. Solo loopback (127.0.0.1, ::1 o "
        "localhost), igual que `mag tui`.",
    )
    stats_parser.add_argument(
        "--perfil",
        default="",
        help="Limita el informe a un perfil (por defecto, todos los contados).",
    )
    stats_parser.add_argument(
        "--dias",
        type=int,
        default=None,
        choices=DIAS_DEL_INFORME,
        metavar="N",
        help="Rango del informe en días: 7, 30 o 90 (por defecto, todo lo "
        "contado desde que el servidor arrancó). Se aplica al registro de "
        "llamadas, que guarda un número acotado de ellas: las más antiguas "
        "pueden no estar ya.",
    )
    stats_parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        metavar="FICHERO",
        help="Escribe el informe en CSV (una fila por día, persona, agente y "
        "modelo) en un fichero local, o en la salida estándar con '-'. Se "
        "genera y se guarda en la máquina: nada se manda a ningún servicio. "
        "El texto pasa por `domain.secretos.hallazgos` antes de escribirse, "
        "así que un CSV con una credencial no se escribe.",
    )
    stats_parser.add_argument(
        "--proyecto",
        default="",
        metavar="NOMBRE",
        help="Filtro por proyecto. NO DISPONIBLE: la contabilidad de /v1 no une "
        "cada llamada a un proyecto; con el flag el comando lo dice y no inventa "
        "el filtro.",
    )
    stats_parser.add_argument(
        "--json",
        action="store_true",
        help="Salida legible por máquina: una línea JSON con el resumen.",
    )

    api_parser = subparsers.add_parser(
        "api",
        help="Llamar por operation id a la API del servidor que ya está en marcha.",
        description=(
            "Lee /openapi.json del servidor local y llama a una de las operaciones "
            "que publica, sin una lista de rutas propia. Sin OPERATION-ID (o con "
            "--list) enseña los ids, su método y su ruta. --param rellena los "
            "parámetros de ruta y de query por nombre; --data manda un cuerpo JSON "
            "y --header añade una cabecera. La respuesta 2xx se imprime tal cual."
        ),
    )
    api_parser.add_argument(
        "operacion",
        nargs="?",
        default="",
        metavar="OPERATION-ID",
        help="El operationId publicado por el servidor (sin él, se listan).",
    )
    api_parser.add_argument(
        "--list",
        dest="listar",
        action="store_true",
        help="Lista los operation ids del esquema que publica el servidor.",
    )
    api_parser.add_argument(
        "--url",
        default=f"http://127.0.0.1:{doctor.DEFAULT_PORT}",
        help="Dirección del servidor local. Solo loopback (ADR 0002).",
    )
    api_parser.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="K=V",
        help="Parámetro de ruta o de query (repetible).",
    )
    api_parser.add_argument(
        "--data",
        default=None,
        metavar="JSON",
        help="Cuerpo de la petición, como JSON.",
    )
    api_parser.add_argument(
        "--header",
        action="append",
        default=[],
        metavar="NOMBRE: VALOR",
        help="Cabecera adicional de la petición (repetible).",
    )

    debug_parser = subparsers.add_parser(
        "debug",
        help="Diagnósticos agregados del servidor local en marcha (opt-in).",
    )
    debug_sub = debug_parser.add_subparsers(dest="debug_cmd", required=True)
    for kind, what in (
        ("heap", "Cifras del montón de memoria."),
        ("cpu", "Diez segundos de pilas de todos los hilos."),
    ):
        one = debug_sub.add_parser(kind, help=what)
        one.add_argument(
            "--directory",
            default=None,
            help="Carpeta absoluta de la máquina del servidor donde queda el "
            "fichero (por defecto, diagnostics en el estado).",
        )
        one.add_argument(
            "--server",
            default=f"http://127.0.0.1:{doctor.DEFAULT_PORT}",
            help="Dirección del servidor local. Solo loopback.",
        )

    return parser


def _print_version(verbose: bool, stream) -> None:
    stream.write(f"multiagentg {__version__}\n")
    if verbose:
        stream.write(f"python      {platform.python_version()}\n")
        stream.write(f"plataforma  {platform.system()} {platform.release()}\n")
        stream.write(f"arquitectura {platform.machine()}\n")


#: The configuration files the product reads out of the state directory and out
#: of a project's `.mag` layer (P-120): the same names in both, so a name keeps
#: one meaning in the two layers. `brains.toml` is listed apart because it has a
#: reader of its own (`infrastructure/brain_profiles/profiles.py`).
FUENTES_DE_CONFIGURACION = (
    "prefs.toml",
    "permisos.toml",
    "hooks.toml",
    "agents.toml",
    "brains.toml",
)

#: What a missing source means, in the words the readers use. A file that is not
#: there is not an error: it is a layer that declares nothing, and this says what
#: is in force while it does.
FUENTE_AUSENTE = {
    "prefs.toml": "the defaults of `PREFS_DEFECTO` are in force",
    "permisos.toml": "the default rules are in force",
    "hooks.toml": "every hook is in `allow`",
    "agents.toml": "no agent is declared",
    "brains.toml": "no brain profile; `mag health` and `mag brain` refuse here",
}

#: The files a project's `.mag` layer declares (P-120) and the system directory
#: declares too: the same names as the state folder, so one validation serves
#: every layer.
FUENTES_DE_PROYECTO = ("prefs.toml", "permisos.toml", "hooks.toml", "agents.toml")

#: What a value that came from an `{env:}` or `{file:}` reference is printed as.
VALOR_SUSTITUIDO = "<hidden: substituted>"

#: The troubleshooting page, relative to the root of the repository: the steps for
#: the service, the brains and the logs, and what to remove from a report before
#: it is pasted anywhere. `mag doctor` names it at the end of its report because
#: the checks above are where a user starts, and the page is where they continue.
GUIA_DE_DIAGNOSTICO = "docs/guides/troubleshooting.md"


def _linea_de_la_guia() -> str:
    """The line that ends `mag doctor`: where to go when a check is not `[ ok ]`."""
    return (
        f"Troubleshooting: {GUIA_DE_DIAGNOSTICO} — the service, health and log "
        "steps, and what to redact before pasting a report (in this repository)."
    )


def _valor_imprimible(texto: str) -> str:
    """`texto` as it can be printed, or the kind of credential it carries.

    The rule is the product's own (`domain.secretos.hallazgos`), used here for
    the same reason the Engram adapter and the MCP memory write use it: the
    answer names the KINDS and never repeats the value. A rule pattern or a
    preference that carries a credential is reported as carrying one, and the
    credential itself does not reach the terminal.
    """
    from multiagentg.domain.secretos import hallazgos

    vistos = hallazgos(texto)
    if not vistos:
        return texto
    return "<hidden value: " + " or ".join(vistos) + ">"


def _como_toml(valor) -> str:
    """A value as TOML spells it: a boolean is `true` or `false`, not Python's.

    The merged preferences are read back as Python values; printing them the way
    the file spells them keeps one reading of the same truth.
    """
    if isinstance(valor, bool):
        return "true" if valor else "false"
    return str(valor)


def _resumen_de_fuente(nombre: str, doc, estado: Path) -> str:
    """What one configuration document carries: names and counts, never values.

    The document is the one the readers already returned (tomlkit's), so the
    summary cannot disagree with what the product read. `brains.toml` goes
    through its own reader, because its shape is not ours.
    """
    if nombre == "brains.toml":
        from multiagentg.infrastructure.brain_profiles.profiles import (
            BrainProfilesError,
            load_brain_profiles,
        )

        try:
            tienda = load_brain_profiles(estado)
        except BrainProfilesError as exc:
            return f"not usable: {exc}"
        return (
            f"{len(tienda.profiles)} profiles, "
            f"default {_valor_imprimible(tienda.default_profile)!r}"
        )
    if nombre == "prefs.toml":
        claves = ", ".join(sorted(str(clave) for clave in doc))
        return f"sections: {claves}" if claves else "no section"
    if nombre == "permisos.toml":
        reglas = doc.get("reglas", None) or []
        recordadas = doc.get("recordadas", None) or []
        resumen = f"{len(reglas)} rules"
        if recordadas:
            resumen += f", {len(recordadas)} remembered approvals"
        return resumen
    if nombre == "hooks.toml":
        return f"{len(doc)} hooks"
    if nombre == "agents.toml":
        from multiagentg.infrastructure.agent_server import mag_api
        from multiagentg.infrastructure.managed_config import ManagedConfigError

        try:
            agentes = {
                nombre: defn
                for nombre, defn in mag_api.listar_agentes(estado).items()
                if any(tabla.get("name") == nombre for tabla in doc.get("agents", []))
            }
        except (mag_api.MagApiError, ManagedConfigError) as exc:
            return f"not usable: {exc}"
        visibles = [
            f"{nombre} (color {defn.color})" if defn.color else nombre
            for nombre, defn in agentes.items()
        ]
        return f"{len(visibles)} agents" + (
            ": " + ", ".join(visibles) if visibles else ""
        )
    return f"{len(doc)} keys"


def _fuentes_de_directorio(
    etiqueta: str, carpeta: Path, nombres: tuple[str, ...], estado: Path
) -> list[str]:
    """One line per configuration file of a layer: what it is or why it is not.

    Existence is a fact of the disk; the reading is the product's
    (`mag_api._leer_toml`), so a file this cannot parse is reported with the
    reason that reader gives instead of being swallowed.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    salida = [f"  sources ({etiqueta}):"]
    for nombre in nombres:
        ruta = carpeta / nombre
        if not ruta.is_file():
            salida.append(f"    {nombre:<14}absent: {FUENTE_AUSENTE[nombre]}")
            continue
        try:
            doc = mag_api._leer_toml(ruta, {})
        except mag_api.MagApiError as exc:
            salida.append(f"    {nombre:<14}exists but cannot be read: {exc}")
            continue
        # A manifest of another layer is told by its own tables: the reader of
        # agents answers for the state folder.
        resumen = (
            f"{len(doc.get('agents', []))} agents"
            if nombre == "agents.toml" and carpeta != estado
            else _resumen_de_fuente(nombre, doc, estado)
        )
        salida.append(f"    {nombre:<14}exists ({resumen})")
    return salida


def _fuentes_de_sistema(estado: Path) -> list[str]:
    """One line per file of the system directory: `missing`, what it carries, or
    why it cannot be honoured. It reads and never writes."""
    from multiagentg.infrastructure.agent_server import mag_api
    from multiagentg.infrastructure.managed_config import MISSING

    salida = ["  sources (system layer):"]
    for nombre in FUENTES_DE_PROYECTO:
        fuente, problema = mag_api.revisar_fuente_de_sistema(nombre)
        if fuente.status == MISSING:
            detalle = "missing"
        elif problema:
            detalle = f"exists but cannot be read: {problema}"
        elif nombre == "agents.toml":
            # Its own tables: the reader of agents answers for the merged ones.
            detalle = f"exists ({len(fuente.data.get('agents', []))} agents)"
        else:
            detalle = f"exists ({_resumen_de_fuente(nombre, fuente.data, estado)})"
        salida.append(f"    {nombre:<14}{detalle}")
    return salida


def _linea_gestionada(plataforma: str) -> str:
    """The status of the macOS managed preferences on a platform."""
    if plataforma != "darwin":
        return "  managed: not applicable (macOS only)"
    return "  managed: not read by this version (macOS)"


def _origen_de_las_reglas(
    estado: Path,
    definicion: str,
    no_declarado: str | None = None,
    perfil: str | None = None,
) -> str:
    """Which layer the rule set in force comes from, said with its own file.

    It is the same reading the resolver does, not a second resolution: an agent
    definition carries its own rules (P-125) and, without one, the system's file,
    the state's or the default set is what governs. The rules of a project are
    listed apart: they are limits added to these (ADR-0086). An agent profile the
    product ships adds its rules after those.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    if no_declarado:
        return "the defaults (the agent named is not declared)"
    if perfil:
        de_base = _origen_de_las_reglas(estado, "", None)
        return f"{de_base}, then those of the agent profile {perfil!r}"
    if definicion:
        return f"the agent definition {definicion!r} of agents.toml"
    if mag_api.reglas_de_sistema() is not None:
        return "the system's permisos.toml"
    if (estado / "permisos.toml").is_file():
        return "the state's permisos.toml"
    return "the defaults (no permisos.toml declares any rule)"


def _lineas_de_configuracion(args: argparse.Namespace) -> list[str]:
    """Every configuration source and the merged result, as plain lines.

    Paths, sources and the rule set that the gate resolves
    (`gate_ejecucion.leer_contexto`) — the same reader the execution gate uses,
    never a second one. No value that carries a credential is printed
    (`_valor_imprimible`); the exit code stays the environment's, so a broken
    configuration file is reported here and the checks above still decide.
    """
    from multiagentg.application.command_gate import motivo_de_rechazo
    from multiagentg.domain.risk.reglas import Regla
    from multiagentg.infrastructure import managed_config
    from multiagentg.infrastructure.agent_server import mag_api
    from multiagentg.infrastructure.managed_config import ManagedConfigError

    estado = doctor.default_state_dir()
    proyecto = str(getattr(args, "proyecto", "") or "")
    salida = ["", "Configuration in force (paths and merged result):"]
    origen = "MULTIAGENTG_HOME" if os.environ.get("MULTIAGENTG_HOME") else "default"
    salida.append(f"  state directory {estado} ({origen})")
    db = estado / "mag.db"
    salida.append(f"  database        {db} ({'exists' if db.is_file() else 'absent'})")

    capa = Path(proyecto) / mag_api.CARPETA_MAG if proyecto else None
    if capa is None:
        salida.append("  project layer   none (pass --proyecto to show one)")
    elif not capa.is_dir():
        salida.append(f"  project layer   {capa} is not a directory: absent")
    else:
        salida.append(f"  project layer   {capa} (exists)")

    try:
        sistema = managed_config.current_system_directory()
    except ManagedConfigError as exc:
        sistema = None
        salida.append(f"  system layer    cannot be located: {exc}")
    else:
        salida.append(f"  system layer    {sistema}")

    salida += _fuentes_de_directorio(
        "state directory", estado, FUENTES_DE_CONFIGURACION, estado
    )
    if capa is not None and capa.is_dir():
        salida += _fuentes_de_directorio(
            "project layer", capa, FUENTES_DE_PROYECTO, estado
        )
    if sistema is not None:
        salida += _fuentes_de_sistema(estado)
    salida.append(_linea_gestionada(sys.platform))

    try:
        from multiagentg.infrastructure.agent_server import gate_ejecucion

        contexto = gate_ejecucion.leer_contexto(proyecto or None)
        hooks = mag_api.leer_hooks(estado, proyecto or None)
        fusionadas = mag_api.leer_prefs(proyecto or None)
        ocultas = mag_api.claves_sustituidas(proyecto or None)
        definicion = str(fusionadas.get("agent", {}).get("definition", "") or "")
        origen_reglas = _origen_de_las_reglas(
            estado,
            definicion,
            contexto.agente_no_declarado,
            contexto.builtin_profile,
        )
        retenido = gate_ejecucion.retenido_en(proyecto or None, contexto)
        suyas = (
            tuple(Regla(**fila) for fila in mag_api.reglas_del_proyecto(proyecto) or ())
            if proyecto and motivo_de_rechazo(contexto) is None
            else ()
        )
    except (mag_api.MagApiError, ManagedConfigError) as exc:
        salida.append(f"  merged result   cannot be read: {exc}")
        return salida

    salida.append("  merged result")
    salida.append(
        "    prefs     "
        + ", ".join(
            f"{seccion}.{clave}="
            + (
                VALOR_SUSTITUIDO
                if f"{seccion}.{clave}" in ocultas
                else _valor_imprimible(_como_toml(valor))
            )
            for seccion, valores in fusionadas.items()
            for clave, valor in valores.items()
        )
    )
    modo = VALOR_SUSTITUIDO if "agent.mode" in ocultas else contexto.agente.value
    permiso = (
        VALOR_SUSTITUIDO if "agent.permission" in ocultas else contexto.permiso.value
    )
    salida.append(f"    agent     mode={modo}, permission={permiso}")
    if contexto.configuracion_ilegible:
        salida.append(
            "    agent     the gate denies everything: "
            f"{contexto.configuracion_ilegible}"
        )
    if contexto.agente_no_declarado:
        salida.append(
            f"    agent     {contexto.agente_no_declarado!r} is not declared in "
            "agents.toml: the gate denies everything"
        )
    salida.append(
        "    hooks     " + ", ".join(f"{hook['name']}={hook['mode']}" for hook in hooks)
    )
    if retenido:
        salida.append(
            f"    held back {', '.join(retenido)}: looser than what governs "
            "without the project"
        )
    en_vigor = contexto.reglas[: len(contexto.reglas) - len(suyas)]
    listas = [(en_vigor, origen_reglas)]
    if suyas:
        listas.append(
            (
                suyas,
                "the project layer (.mag/permisos.toml): they only add limits, the "
                "stricter verdict wins",
            )
        )
    listas += [
        (reglas, "what governs without the project: the stricter verdict wins")
        for reglas in dict.fromkeys(tope.reglas for tope in contexto.topes)
        if reglas not in (contexto.reglas, en_vigor)
    ]
    if contexto.reglas_del_sistema is not None:
        listas.append(
            (
                contexto.reglas_del_sistema,
                "the system's permisos.toml: the stricter verdict of the two wins",
            )
        )
    for reglas, origen_de_estas in listas:
        salida.append(f"    rules     {len(reglas)}, from {origen_de_estas}")
        for numero, regla in enumerate(reglas, start=1):
            salida.append(
                f"      {numero:>3}  {_valor_imprimible(regla.herramienta):<8} "
                f"{_valor_imprimible(regla.patron):<28} {regla.veredicto}"
            )
    return salida


def _print_doctor(args: argparse.Namespace, stream) -> int:
    checks = doctor.run_all(port=args.port, host=args.host)
    for check in checks:
        stream.write(check.render() + "\n")
    failures = sum(1 for c in checks if c.status is doctor.Status.FAIL)
    stream.write(f"\n{len(checks)} comprobaciones, {failures} con error.\n")
    for linea in _lineas_de_configuracion(args):
        stream.write(linea + "\n")
    for linea in red.lineas():
        stream.write(linea + "\n")
    stream.write(f"\n{_linea_de_la_guia()}\n")
    return doctor.exit_code(checks)


def _vendor_dir(anchor: Path | None = None) -> Path | None:
    """Raíz vendor con el SDK vendido, si está materializada.

    Puro y sin imports del vendor (testeable sin tenerlo).

    Dos sitios, en orden: el `vendor/` de la raíz de un checkout de fuentes (lo
    que ve el instalador, que clona y hace `uv sync` dentro del clon) y el
    `multiagentg/_vendor/` que la rueda empaqueta dentro de sí
    (`pyproject.toml`, `[tool.hatch.build.targets.wheel.force-include]`), que es
    lo que ve una instalación por `pip install`. Sin el segundo, la rueda
    arrancaba sin el servidor del agente y `/api/*` daba 404.
    """
    base = Path(anchor) if anchor is not None else Path(__file__)
    raiz_paquete = base.resolve().parents[1]
    empaquetado = raiz_paquete / "_vendor"
    if (empaquetado / "openhands").is_dir():
        return empaquetado
    for parent in base.resolve().parents:
        candidate = parent / "vendor"
        if (candidate / "openhands").is_dir():
            return candidate
    return None


def _persistencia_vendor(data_dir: Path, entorno: MutableMapping[str, str]) -> Path:
    """Fija dónde guarda el vendor perfiles, ajustes y caché de skills (P-027).

    Sin `OH_PERSISTENCE_DIR` el vendor usa `~/.openhands`, fuera del estado de
    `mag`. Lo lee al importarse, así que se fija antes. Si el usuario ya lo
    eligió, se respeta.
    """
    from multiagentg.infrastructure.clave_secretos import (
        asegurar_en_entorno,
        cargar_claves,
    )

    # La clave que cifra los secretos del vendor (P-030): sin ella los guarda en
    # claro y `/api/settings` responde 503. Va protegida por el sistema en el
    # estado, no en una variable persistente. Con ella, las claves de los
    # proveedores que dejó el instalador (`mag secreto guardar`).
    asegurar_en_entorno(data_dir, entorno)
    cargar_claves(data_dir, entorno)
    _aplicar_cuentas(data_dir, entorno)
    elegida = entorno.get("OH_PERSISTENCE_DIR")
    if elegida:
        return Path(elegida)
    ruta = (data_dir / "agente").resolve()
    entorno["OH_PERSISTENCE_DIR"] = str(ruta)
    return ruta


def _aplicar_cuentas(data_dir: Path, entorno: MutableMapping[str, str]) -> None:
    """La cuenta activa de cada proveedor responde bajo la variable de su perfil (B-09).

    Después de cargar las claves guardadas: una cuenta activa llena el
    `api_key_env` de su perfil, que es de donde `resolve_api_key` lee. Lo que
    el entorno ya tiene gana, igual que en `cargar_claves`, y una credencial
    que la puerta de ejecución no autoriza deja la variable como está, con su
    aviso en el registro: un proveedor sin clave es un estado que el producto
    ya maneja. El comando de una cuenta se pregunta a la puerta con el
    directorio de estado, no con un espacio de corrida.
    """
    from multiagentg.infrastructure.agent_server.puerta_de_cuentas import (
        autorizar_comando_de_cuenta,
    )
    from multiagentg.infrastructure.cerebros import cuentas

    cuentas.aplicar_a_entorno(data_dir, entorno, autorizar=autorizar_comando_de_cuenta)


def _abrir_cuando_listo(url: str, espera_seg: int = 120) -> bool:
    """Espera al servidor (sondeo) sin colgar: True si respondió 200."""
    import time
    import urllib.request

    intentos = max(1, espera_seg // 2)
    for _n in range(intentos):
        try:
            with urllib.request.urlopen(url, timeout=3) as respuesta:
                if respuesta.status == 200:
                    return True
        except Exception:
            time.sleep(2)
    return False


def _credenciales_del_canal(
    entorno: MutableMapping[str, str], stream
) -> tuple[str | None, str | None]:
    """The session token and the approval credential, from the private channel.

    P-075 (owner's decision of 2026-11-07): the session token leaves disk, the
    state's `.env`, the environment, argv, the page-visible scripts and the logs.
    Whoever launches the server writes one frame into a pipe on its standard
    input and closes it; here it is read exactly once
    (`infrastructure/canal_token.py`). A pipe is the only accepted form: what
    arrives from a redirected file or from a console is not a channel.

    The environment stays only as compatibility with launchers outside this
    repository: the installer's smoke and `scripts/verify.py` used to put it
    there and they now hand it over by the channel (P-075), so what is left is a
    hand-made launcher of the owner's. The token is taken out of the environment
    the moment it is read, so no child inherits it, and every start that uses it
    says so out loud.
    """
    from multiagentg.infrastructure import canal_token

    token, aprobacion = canal_token.read()
    if token:
        return token, aprobacion
    heredado = entorno.pop("MAG_AUTH_TOKEN", None) or None
    if heredado:
        stream.write(
            "Aviso: el token de sesión viajó por la variable de entorno "
            "MAG_AUTH_TOKEN. Ese transporte quedó fuera (P-075): entregarlo por "
            "el canal privado, una tubería en la entrada estándar, no deja rastro "
            "en disco ni en la lista de procesos.\n"
        )
        return heredado, aprobacion
    return None, aprobacion


def _imprimir_enlace_de_emparejamiento(
    args: argparse.Namespace, app, mount, stream
) -> None:
    """The one-time link of `mag pair`, on the terminal that started the server.

    The registry in the app's state issues it (`emparejamiento.py`), with the
    port this server is really served on: the CLI does not make up the code, and
    the code travels nowhere but through the memory of the process. One use,
    five minutes, and only from this machine.

    The QR comes first and is dispensable (`pair_qr.py`): if the encoder or the
    terminal cannot cope with it, the text link stays with its warning and the
    server starts all the same. So nothing written here may escape: starting
    does not depend on a terminal knowing how to draw.
    """
    from multiagentg.infrastructure.agent_server.emparejamiento import (
        Emparejamiento,
        lineas_del_enlace,
    )

    pareja = getattr(app.state, "emparejamiento", None)
    if not isinstance(pareja, Emparejamiento):
        _escribir_sin_fallar(
            stream,
            "Aviso: el emparejamiento no quedó montado: el servidor arrancó sin "
            "la superficie de emparejamiento (B-37) y no hay enlace que emitir.\n",
        )
        return
    enlace = pareja.emitir(f"http://{mount.host}:{mount.port}")
    # The header once: the fallback repeats it only if writing it failed.
    cabecera = False
    try:
        # Imported here: a missing encoder is one more way of having no QR.
        from multiagentg.infrastructure.agent_server import pair_qr

        stream.write(_CABECERA_ENLACE)
        cabecera = True
        pair_qr.escribir(enlace.url, stream)
        for linea in lineas_del_enlace(enlace):
            stream.write(f"    {linea}\n")
        stream.write(_INSTRUCCION_QR)
    except Exception:
        # The warning is constant and never carries the error: not its text, not
        # the URL outside the usual link, not the code, not a stack trace.
        _cerrar_fila(stream)
        _escribir_sin_fallar(stream, AVISO_SIN_QR)
        if not cabecera:
            _escribir_sin_fallar(stream, _CABECERA_ENLACE)
        for linea in lineas_del_enlace(enlace):
            _escribir_sin_fallar(stream, f"    {linea}\n")
        _escribir_sin_fallar(stream, _INSTRUCCION_TEXTO)


#: The pairing output when the QR cannot be drawn: constant, and never the error.
AVISO_SIN_QR = "Aviso: QR no disponible; se conserva el enlace textual.\n"
_CABECERA_ENLACE = "  enlace de emparejamiento (un solo uso, caduca en 5 minutos):\n"
_INSTRUCCION_QR = "    escanea el QR o abre el enlace en esta máquina.\n"
_INSTRUCCION_TEXTO = "    abre el enlace en esta máquina.\n"


def _escribir_sin_fallar(stream, texto: str) -> None:
    """Best effort: a terminal that cannot be written to does not stop the start."""
    with contextlib.suppress(Exception):
        stream.write(texto)


def _cerrar_fila(stream) -> None:
    """Close what a failed drawing left half written, best effort: a terminal's
    colours first, then the line, so that the warning starts on its own."""
    with contextlib.suppress(Exception):
        if stream.isatty():
            stream.write("\x1b[0m")
    _escribir_sin_fallar(stream, "\n")


def _run_server(args: argparse.Namespace, stream, *, emparejar: bool = False) -> int:
    # Spec 028: the worker of `mag service` has no terminal, so its output goes
    # to its log from the first line, before anything here can print.
    instancia = getattr(args, "daemon_instance", "")
    registro_del_servicio = None
    if instancia:
        from multiagentg.infrastructure.logs import bitacora
        from multiagentg.infrastructure.service import log, process, state

        if not state.is_instance(instancia):
            stream.write("Error: --daemon-instance is not a UUID\n")
            return 1
        args.data_dir = Path(args.data_dir or doctor.default_state_dir()).resolve()
        process.give_children_a_hidden_console()
        registro_del_servicio = log.redirect_output(
            bitacora.del_servicio(args.data_dir)
        )
        stream = sys.stdout
    es_relevo = bool(os.environ.get("MAG_RELEVO"))
    if instancia or es_relevo:
        # Only for the launch: the programs the agent runs do not need it.
        os.environ.pop("PYTHONSAFEPATH", None)

    # Spec 028: one server per state folder. The lock is held until this one
    # stops serving, and the one that already has it is never touched. Taken
    # before anything is loaded, so that a refusal is immediate; a replacement
    # takes it later, because it can load while its predecessor leaves.
    from multiagentg.infrastructure.service import state as service_state

    carpeta = Path(args.data_dir or doctor.default_state_dir()).expanduser().resolve()
    candado = service_state.lifetime_lock(carpeta)
    try:
        if not es_relevo and not candado.acquire(
            wait=True, timeout=_ESPERA_DEL_CANDADO_S
        ):
            stream.write(_carpeta_ocupada(carpeta))
            return 1
        return _preparar_servidor(
            args, stream, candado, registro_del_servicio, emparejar=emparejar
        )
    finally:
        candado.release()


#: Longer than the instant for which `mag doctor` takes the lock to look at it.
_ESPERA_DEL_CANDADO_S = 2.0


def _carpeta_ocupada(carpeta: Path) -> str:
    return (
        f"Error: another MultiAgentG server is using {carpeta}; it was left "
        "running. Close it first (`mag service stop` if it is the service).\n"
    )


def _preparar_servidor(
    args: argparse.Namespace,
    stream,
    candado,
    registro_del_servicio,
    *,
    emparejar: bool,
) -> int:
    """Read what the server starts with, and serve once the folder is its own."""
    from multiagentg.infrastructure import canal_token

    # Bind lo decide el montaje del agent-server: siempre 127.0.0.1, haya auth o no.
    # Auth siempre activa, token nuestro, loopback, tiempo constante, .env nunca
    # commiteado. Sin telemetría. Persistencia: FileStore vendido (JSON) convive
    # con SqliteStore epoch/cursor (única BD SQL).
    # El agente corre como este mismo usuario: ningún otro proceso suyo debe poder
    # leer el entorno del servidor (el token) por /proc (P-075).
    if not proceso_privado.no_volcable() and sys.platform.startswith("linux"):
        stream.write(
            "Aviso: no se pudo impedir que otros procesos de este usuario lean "
            "la memoria y el entorno del servidor (prctl).\n"
        )
    # El namespace PEP 420 del vendido solo resuelve con vendor/ en el path, y
    # la sonda VENDOR_AVAILABLE corre al importar agent_server: esto va ANTES
    # de ese import (medido en vivo 2026-09-24). Solo el arranque real toca
    # sys.path.
    vendor = _vendor_dir()
    if vendor is not None and str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))
    # What is loaded here is not what the user started `mag` with, and a key of
    # the store must not pass for one the user exported: the names are noted.
    from multiagentg.infrastructure.launch_environment import recording

    with recording(os.environ):
        _persistencia_vendor(
            Path(args.data_dir) if args.data_dir else doctor.default_state_dir(),
            os.environ,
        )
    # B-15: el entorno que el estado declara (`[server].env`) entra en el
    # entorno de ESTE proceso antes de que nada lo lea, y lo que el entorno ya
    # trae gana: un lanzador que pone una variable está hablando de esta corrida.
    # Sin credenciales: una va al almacén protegido, no a prefs.toml.
    from multiagentg.infrastructure.agent_server import entorno_servidor
    from multiagentg.infrastructure.managed_config import ManagedConfigError

    try:
        with recording(os.environ):
            os.environ.update(entorno_servidor.entorno_del_servidor())
    except ManagedConfigError:
        raise  # the system's refusal stops the start: no default stands in
    except Exception as e:  # un estado ilegible no debe impedir arrancar
        stream.write(f"Aviso: [server] ilegible ({e}); se arranca sin su entorno.\n")
    from multiagentg.infrastructure.agent_server import resolve_bind_host

    try:
        # Sin `--host`, el nombre guardado en el estado; sin ninguno de los dos,
        # el del bind. La decisión de a qué interfaz se escucha sigue siendo una
        # y de siempre: `resolve_bind_host` (ADR 0002).
        host = resolve_bind_host(
            args.host or entorno_servidor.hostname_en_fuerza(), auth_enabled=True
        )
    except ValueError as e:
        stream.write(f"Error: {e}\n")
        return 1

    from multiagentg.infrastructure.api.server import ServerConfig as LegacyConfig

    # P-075: el token de sesión entra por el canal privado (una tubería en la
    # entrada estándar) y la credencial de aprobación viaja en el mismo marco.
    # Solo si no hay canal se acepta el entorno, en compatibilidad con lanzadores
    # ajenos a este repositorio, y se avisa. Sin token en ningún sitio no se
    # arranca con uno generado en silencio (que dejaría /v1 inusable, P-016): se
    # dice por dónde entregarlo.
    try:
        auth_token, aprobacion = _credenciales_del_canal(os.environ, stream)
    except canal_token.ChannelError as e:
        stream.write(f"Error: el canal privado del token no se pudo leer: {e}\n")
        return 1
    if registro_del_servicio is not None:
        registro_del_servicio.hide(
            auth_token, aprobacion, os.environ.get("OH_SECRET_KEY")
        )
    if not auth_token:
        stream.write(
            "Error: sin token de sesión. Entrégalo por el canal privado —una "
            "tubería en la entrada estándar, que es como lo hace la ventana del "
            "producto— o, solo en compatibilidad con lanzadores antiguos, por la "
            "variable de entorno MAG_AUTH_TOKEN; nunca por la línea de órdenes "
            "ni por el disco del estado (P-075).\n"
        )
        return 1

    # B-15: si este arranque es un reemplazo (lo lanzó el servidor anterior con
    # la marca en su entorno), espera a que el puerto que hereda deje de
    # responder antes de abrirlo. Nada se espera en un arranque normal.
    from multiagentg.infrastructure.agent_server import relevo

    relevo.esperar_relevo(os.environ, stream)
    try:
        legacy_cfg = LegacyConfig(
            host=host, port=args.port, data_dir=args.data_dir, auth_token=auth_token
        )
    except ValueError as e:
        stream.write(f"Error: {e}\n")
        return 1

    # El servidor trabaja desde su carpeta de estado: el canvas manda el
    # directorio de trabajo de una conversación sin carpeta como ruta relativa
    # (`workspace/project/<id>`) y el vendor la resuelve contra el directorio
    # actual. Medido el 2026-10-05: caía en `C:\Users\<usuario>` o en el
    # checkout del programa, según desde dónde se lanzara. La ruta absoluta se
    # fija antes de entrar, porque `--data-dir` puede ser relativo.
    legacy_cfg.data_dir = Path(legacy_cfg.data_dir).expanduser().resolve()
    legacy_cfg.data_dir.mkdir(parents=True, exist_ok=True)

    # Already taken, unless this is a replacement: its predecessor is on its way
    # out, and frees it when it ends.
    if not candado.acquire(wait=True, timeout=relevo.ESPERA_S):
        stream.write(_carpeta_ocupada(legacy_cfg.data_dir))
        return 1
    # The mark has done its work: a server the agent starts has no predecessor.
    os.environ.pop(relevo.MARCA, None)
    return _servir(args, stream, legacy_cfg, host, aprobacion, emparejar=emparejar)


def _servir(
    args: argparse.Namespace,
    stream,
    legacy_cfg,
    host: str,
    aprobacion: str | None,
    *,
    emparejar: bool,
) -> int:
    """Mount the server on its state folder and serve until it is asked to stop."""
    from multiagentg.infrastructure.agent_server import relevo

    instancia = getattr(args, "daemon_instance", "")
    os.chdir(legacy_cfg.data_dir)

    try:
        from multiagentg.application.onboarding import completar_arranque

        proyecto = completar_arranque(legacy_cfg.data_dir, crear_proyecto=True)
        if proyecto is not None:
            stream.write(f"Primer arranque: proyecto en {proyecto}\n")
    except Exception as e:
        stream.write(f"Aviso: onboarding sin completar ({e})\n")

    try:
        from multiagentg.infrastructure.logs import bitacora

        run_log = bitacora.iniciar(legacy_cfg.data_dir)
        bitacora.escribir(run_log, "server", "arranque", {"port": args.port})
    except Exception as e:
        stream.write(f"Aviso: bitácora sin iniciar ({e})\n")

    # B-15: el registro de esta corrida, en la carpeta de estado. Con él,
    # `mag server set` sabe a qué puerto pedir el reinicio y con qué nonce, y
    # `/api/server_info` publica la identidad de esta corrida (`arranque`), que
    # es lo que permite decir después «este ya es otro proceso». No lleva ninguna
    # credencial: las dos viajan por el canal privado y de ahí no salen (P-075).
    # La carpeta es la que el producto resuelve para su estado (`MULTIAGENTG_HOME`
    # o la suya), que es la misma de la que `mag server set` sin `--state-dir`
    # lee el registro: `entorno_servidor` la resuelve igual
    # (`_carpeta_de_estado`), y un registro en otra carpeta sería un servidor que
    # el comando que lo busca no encontraría.
    # Unless somebody is serving that folder, and then the record there is of
    # that server: this one, of another folder, leaves its own in its own.
    casa = doctor.default_state_dir().resolve()
    if instancia or (casa != legacy_cfg.data_dir and _otro_la_sirve(casa)):
        casa = legacy_cfg.data_dir
    registro = relevo.escribir(
        casa,
        legacy_cfg.port,
        host,
        instancia,
    )

    try:
        import uvicorn

        from multiagentg.infrastructure.agent_server import (
            VENDOR_AVAILABLE,
            create_app_for_mag,
            mount_for_mag,
        )
        from multiagentg.infrastructure.store.sqlite import SqliteStore

        async def _start_store():
            s = SqliteStore(legacy_cfg.data_dir / "mag.db")
            await s.start()
            return s

        store = asyncio.run(_start_store())

        conversations_path = legacy_cfg.data_dir / "conversations"
        workspace_path = legacy_cfg.data_dir / "workspace"

        mount = mount_for_mag(
            store,
            host=legacy_cfg.host,
            port=legacy_cfg.port,
            auth_token=legacy_cfg.auth_token,
        )

        from multiagentg.presentation.ui import is_built as ui_is_built
        from multiagentg.presentation.ui import ui_dir as ui_dir_of

        static_dir = ui_dir_of() if ui_is_built() else None
        app, mount = create_app_for_mag(
            store,
            host=mount.host,
            port=mount.port,
            auth_token=mount.auth_token,
            approval_token=aprobacion,
            conversations_path=conversations_path,
            workspace_path=workspace_path,
            static_files_path=static_dir,
            emparejar=emparejar,
            registro_relevo=registro,
        )

        stream.write(
            f"MultiAgentG server en http://{mount.host}:{mount.port} "
            f"(auth activa, vendor={'sí' if VENDOR_AVAILABLE else 'stub 3.11'}, "
            f"telemetría=none, /api/* + /v1/*)\n"
        )
        stream.write(
            f"  epoch={mount.epoch[:8]}... cursor={mount.cursor} "
            f"db={legacy_cfg.data_dir / 'mag.db'}\n"
        )
        if not VENDOR_AVAILABLE:
            stream.write(
                "  Aviso: el servidor de agentes vendido no se pudo importar "
                "(faltan sus dependencias, P-017): solo hay /v1/* y las rutas propias.\n"
            )
        if emparejar:
            _imprimir_enlace_de_emparejamiento(args, app, mount, stream)

        import threading
        import webbrowser

        if args.app:
            url_salud = f"http://{mount.host}:{mount.port}/api/server_info"
            url_app = f"http://{mount.host}:{mount.port}/static/"
            servidor = uvicorn.Server(
                uvicorn.Config(app, host=mount.host, port=mount.port, log_level="info")
            )
            # B-15: el objeto servidor queda a mano de `relevo`, que es lo que
            # `POST /api/motor/reiniciar` usa para pedir la salida elegante.
            relevo.instalar_servidor(servidor)
            hilo = threading.Thread(target=relevo.servir, args=(servidor,), daemon=True)
            hilo.start()
            # Un solo exe en ejecución: al abrir, todo arranca; al cerrar
            # esta ventana, el hilo muere y con él el servidor.
            if _abrir_cuando_listo(url_salud):
                stream.write(f"Abriendo {url_app}\n")
                webbrowser.open(url_app)
            else:
                stream.write("El servidor no respondió a tiempo.\n")
                return 1
            hilo.join()
            return 0
        servidor = uvicorn.Server(
            uvicorn.Config(app, host=mount.host, port=mount.port, log_level="info")
        )
        relevo.instalar_servidor(servidor)
        if not instancia:
            relevo.servir(servidor)
            return 0
        from multiagentg.infrastructure.service import farewell, lifecycle

        # What `mag service stop` does: `SIGTERM` on POSIX, which uvicorn hears
        # by itself, and this request on Windows. A browser that keeps a stream
        # open must not make either of them long.
        servidor.config.timeout_graceful_shutdown = relevo.DRENAJE_AL_PARAR_S
        relevo.anunciar_con(
            lambda pid: lifecycle.announce(
                legacy_cfg.data_dir, instancia, mount.host, mount.port, pid
            )
        )
        try:
            farewell.listen(
                instancia,
                os.getpid(),
                lambda: relevo.solicitar_salida(relevo.DRENAJE_AL_PARAR_S),
            )
        except OSError as e:
            stream.write(f"Warning: `mag service stop` will have to force: {e}\n")
        with lifecycle.publication(
            legacy_cfg.data_dir, instancia, mount.host, mount.port, servidor
        ):
            relevo.servir(servidor, dedicado=True)
        return 0
    except Exception as e:
        stream.write(f"Error arrancando servidor: {e}\n")
        import traceback

        stream.write(traceback.format_exc() + "\n")
        return 1


def _run_service(args: argparse.Namespace) -> int:
    """`mag service status/start/stop/restart` (spec 028).

    The output is a contract, byte for byte: the state, or the credential frame,
    on the standard output; and one `error:` line on the other when it failed.
    The frame only goes to a terminal whose user asks for it (`start`, `restart`).
    """
    from multiagentg.infrastructure.service.lifecycle import Service
    from multiagentg.infrastructure.service.log import one_line
    from multiagentg.infrastructure.service.state import ServiceError

    service = Service(doctor.default_state_dir().resolve())
    try:
        if args.service_cmd == "status":
            service.status(lambda word: _escribir_exacto(sys.stdout, f"{word}\n"))
        elif args.service_cmd == "stop":
            service.stop()
            _escribir_exacto(sys.stdout, "stopped\n")
        elif not _user_takes_the_credentials():
            # Refused before anything starts or stops: a service whose
            # credentials nobody receives is of no use.
            _escribir_exacto(
                sys.stderr,
                f"error: {args.service_cmd} prints the service's credentials: "
                "run it in a terminal and answer yes\n",
            )
            return 1
        else:
            launch = service.start if args.service_cmd == "start" else service.restart
            _escribir_exacto(sys.stdout, launch().decode("utf-8"))
    except (ServiceError, OSError) as e:
        _escribir_exacto(sys.stderr, f"error: {one_line(str(e))}\n")
        return 1
    return 0


def _user_takes_the_credentials() -> bool:
    """Whether someone at a terminal says yes to printing the credentials there."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    _escribir_exacto(
        sys.stderr,
        "The credentials of the service will be printed on this terminal. "
        "Type yes to go on: ",
    )
    return sys.stdin.readline().strip().lower() == "yes"


def _escribir_exacto(stream, texto: str) -> None:
    """Write these bytes: a text stream of Windows would change the newlines."""
    stream.flush()
    stream.buffer.write(texto.encode("utf-8"))
    stream.buffer.flush()


def _otro_la_sirve(carpeta: Path) -> bool:
    from multiagentg.infrastructure.service import state

    try:
        return state.lifetime_lock_held(carpeta)
    except state.StateError:
        return True


_AFIRMATIVAS = ("s", "si", "sí", "y", "yes")


def _preguntar(stream, pregunta: str, *, yes: bool) -> bool:
    """Un sí explícito, o `--yes`. Sin nadie que conteste (EOF) es un no.

    Así un CI sin terminal nunca instala ni borra por descuido.
    """
    if yes:
        return True
    try:
        respuesta = input(pregunta)
    except EOFError:
        stream.write("\n")
        return False
    return respuesta.strip().lower() in _AFIRMATIVAS


def _confirmador(stream, *, yes: bool):
    """Quién pregunta antes de tocar el sistema: enseña el comando y espera un sí."""

    def confirmar(plan) -> bool:
        stream.write(f"Comando: {mostrar_comando(plan.comando)}\n")
        acepta = _preguntar(
            stream,
            f"¿{plan.accion.capitalize()} {plan.agente.nombre} "
            "ejecutando ese comando? [s/N] ",
            yes=yes,
        )
        if acepta:
            stream.write("Ejecutando (puede tardar unos minutos)...\n")
        return acepta

    return confirmar


def _confirmador_borrado(stream, *, yes: bool):
    """Lo mismo para borrar estado: enseña la lista entera antes de preguntar."""

    def confirmar(plan) -> bool:
        stream.write(f"Se borrará de {plan.directorio}:\n")
        for ruta in plan.entradas:
            marca = "/" if ruta.is_dir() and not ruta.is_symlink() else ""
            stream.write(f"  {ruta.name}{marca}\n")
        return _preguntar(
            stream, f"¿Borrar {len(plan.entradas)} entradas? [s/N] ", yes=yes
        )

    return confirmar


def _escribir_resultado(result, stream) -> int:
    stream.write(f"{result.message}\n")
    if result.hint:
        stream.write(f"-> {result.hint}\n")
    return 0 if result.success else 1


def _run_install_agent(args: argparse.Namespace, stream) -> int:
    from multiagentg.infrastructure.installer import install_agent

    result = install_agent(
        args.name,
        dry_run=args.dry_run,
        confirmar=_confirmador(stream, yes=args.yes),
    )
    return _escribir_resultado(result, stream)


def _run_uninstall(args: argparse.Namespace, stream) -> int:
    from multiagentg.infrastructure.installer import uninstall, uninstall_agent

    if args.agent:
        if args.purge:
            stream.write(
                "Error: --purge es de la limpieza del estado; quita el nombre del "
                "agente o el flag.\n"
            )
            return 2
        result = uninstall_agent(
            args.agent,
            dry_run=args.dry_run,
            confirmar=_confirmador(stream, yes=args.yes),
        )
    else:
        result = uninstall(
            purge=args.purge,
            dry_run=args.dry_run,
            confirmar=_confirmador_borrado(stream, yes=args.yes),
        )
    return _escribir_resultado(result, stream)


def _run_bench(args: argparse.Namespace, stream) -> int:
    from multiagentg.application.bench import (
        ESCALA_RANKING,
        UnknownTargetError,
        get_suite,
        max_tokens_suite,
        resolve_targets,
        run_bench,
        save_results,
    )
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
        resolve_api_key,
    )
    from multiagentg.infrastructure.brain_profiles.transporte_acotado import (
        transporte_acotado,
    )
    from multiagentg.infrastructure.ejecutor_python import EjecutorPythonLocal
    from multiagentg.infrastructure.store.rankings_sqlite import RankingsSqlite

    if args.timeout <= 0:
        stream.write("Error: --timeout debe ser mayor que 0.\n")
        return 2
    state = Path(args.state_dir) if args.state_dir else None
    base = state or doctor.default_state_dir()
    rankings = RankingsSqlite(base / "mag.db")
    try:
        tienda = load_brain_profiles(state)
    except BrainProfilesError as exc:
        stream.write(f"Error: {exc}\n")
        stream.write(
            "Conecta un cerebro con: mag brain connect <nombre> --base-url <url>\n"
        )
        return 1
    try:
        objetivos = resolve_targets(
            tienda.profiles, tienda.default_profile, args.models or [], resolve_api_key
        )
    except UnknownTargetError as exc:
        stream.write(f"Error: {exc}\n")
        return 2

    tareas = get_suite(EjecutorPythonLocal() if args.ejecutar_codigo else None)
    transporte = transporte_acotado(
        timeout_s=args.timeout, max_tokens=max_tokens_suite(tareas)
    )
    for objetivo in objetivos:
        if not objetivo.blocked:
            stream.write(
                f"Midiendo {objetivo.model_ref}: {len(tareas)} tareas reales, "
                f"hasta {args.timeout:g} s cada una.\n"
            )

    def por_tarea(objetivo, resultado) -> None:
        if resultado.error:
            estado = f"sin respuesta: {resultado.error}"
        elif resultado.passed:
            estado = "ok"
        else:
            estado = "falla: " + "; ".join(resultado.reasons)
        stream.write(
            f"  {objetivo.model_ref} {resultado.task_id:<9}"
            f"{resultado.latency_ms:>6} ms  {estado}\n"
        )
        stream.flush()

    resultados = asyncio.run(
        run_bench(
            objetivos,
            transporte,
            tasks=tareas,
            timeout_s=args.timeout,
            on_task=por_tarea,
            rankings=rankings,
        )
    )
    sin_medir = 0
    for r in resultados:
        if r.total_score is None:
            sin_medir += 1
            stream.write(f"{r.model_ref}: no medido ({r.note})\n")
            continue
        stream.write(
            f"{r.model_ref}: score={r.total_score * ESCALA_RANKING:.2f} band={r.band} "
            f"tasks={len(r.task_results)} ok={r.passed} errores={r.errors}\n"
        )
        categorias = " ".join(
            f"{c}={s * ESCALA_RANKING:.2f}" for c, s in r.by_category().items()
        )
        stream.write(f"  por categoría: {categorias}\n")
    try:
        save_results(resultados, args.output)
    except OSError as exc:
        stream.write(f"Error: no se pudo guardar {args.output}: {exc}\n")
        return 1
    stream.write(f"Resultados guardados en {args.output}\n")
    if rankings.error is not None:
        # La medición quedó en el informe, pero el router no la leerá: sin la
        # fila en model_rankings la banda sigue siendo la de brains.toml.
        stream.write(
            f"Aviso: no se pudo registrar la medición en {rankings.ruta} "
            f"({rankings.error}); la escalera sigue con la banda de brains.toml.\n"
        )
        return 1
    if any(r.measured for r in resultados):
        stream.write(
            "Medición registrada en la escalera; `mag ladder` enseña la banda en vigor.\n"
        )
    return 1 if sin_medir else 0


def _run_ladder(args: argparse.Namespace, stream) -> int:
    from multiagentg.application.ladder import (
        VIGENCIA_MEDICION_MS,
        en_vigor_por_perfil,
        sort_by_intelligence,
    )
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
    )
    from multiagentg.infrastructure.store.rankings_sqlite import RankingsSqlite

    state = Path(args.state_dir) if args.state_dir else None
    base = state or doctor.default_state_dir()
    try:
        tienda = load_brain_profiles(state)
    except BrainProfilesError as exc:
        stream.write(f"Error: {exc}\n")
        stream.write(
            "Conecta un cerebro con: mag brain connect <nombre> --base-url <url>\n"
        )
        return 1
    rankings = RankingsSqlite(base / "mag.db")
    mediciones = rankings.cargar()
    if rankings.error is not None:
        stream.write(
            f"Aviso: no se pudo leer el registro de mediciones de {rankings.ruta} "
            f"({rankings.error}); se muestra la banda de brains.toml.\n"
        )
    vigentes = {
        v.perfil: v
        for v in en_vigor_por_perfil(tienda.profiles, mediciones)
        if args.band == "all" or v.band == args.band
    }
    ordenados = sort_by_intelligence([v.a_ranking() for v in vigentes.values()])
    cabecera = (
        f"{'Model':<26} {'Band':<12} {'Score':<7} {'Source':<8} "
        f"{'Measured (UTC)':<17} {'Bench':<6} Why"
    )
    stream.write(cabecera + "\n")
    stream.write("-" * len(cabecera) + "\n")
    for ranking in ordenados:
        vigente = vigentes[ranking.model_ref]
        puntuacion = f"{vigente.score:.1f}" if vigente.score is not None else "-"
        fecha = _fecha_de_medicion(vigente.measured_at) if vigente.measured_at else "-"
        fila = (
            f"{vigente.ref:<26} {vigente.band:<12} {puntuacion:<7} "
            f"{vigente.source:<8} {fecha:<17} {vigente.bench_version or '-':<6} "
            f"{vigente.motivo}"
        )
        stream.write(fila.rstrip() + "\n")
    if not ordenados:
        stream.write("(ningún perfil con modelos activos en brains.toml)\n")
    stream.write(
        f"Una medición vale {VIGENCIA_MEDICION_MS // (24 * 60 * 60 * 1000)} días; "
        f"pasados, manda la banda manual de brains.toml.\n"
    )
    return 0


def _fecha_de_medicion(medido_ms: int) -> str:
    """La fecha de una medición, en UTC y legible (nada de epoch ms)."""
    return datetime.fromtimestamp(medido_ms / 1000, tz=UTC).strftime("%Y-%m-%d %H:%M")


def _run_health(args: argparse.Namespace, stream) -> int:
    import time

    from multiagentg.application.brain_routing.sonda import Nivel, comprobar_cerebros
    from multiagentg.infrastructure.brain_health import SondaHttp
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BRAINS_FILENAME,
        BrainProfilesError,
        load_brain_profiles,
        resolve_api_key,
    )
    from multiagentg.infrastructure.store.salud_sqlite import (
        SaludNoDisponible,
        SaludSqlite,
    )

    if args.timeout <= 0:
        stream.write("Error: --timeout debe ser mayor que 0.\n")
        return 2
    state = Path(args.state_dir) if args.state_dir else None
    base = state or doctor.default_state_dir()
    try:
        tienda = load_brain_profiles(state)
    except BrainProfilesError as exc:
        falta = not (base / BRAINS_FILENAME).exists()
        checks = (
            doctor.Check(
                "cerebros",
                doctor.Status.FAIL,
                f"no hay {BRAINS_FILENAME} en {base}" if falta else str(exc),
                "Conecta uno con `mag brain connect <nombre> --base-url <url>`.",
            ),
        )
        stream.write(checks[0].render() + "\n")
        stream.write(f"\n{len(checks)} comprobaciones, 1 con error.\n")
        return doctor.exit_code(checks)

    estados = comprobar_cerebros(
        tienda.profiles,
        tienda.default_profile,
        SondaHttp(),
        resolve_api_key,
        timeout_s=args.timeout,
    )
    nivel_a_estado = {
        Nivel.OK: doctor.Status.OK,
        Nivel.AVISO: doctor.Status.WARN,
        Nivel.FALLO: doctor.Status.FAIL,
    }
    checks = tuple(
        doctor.Check(
            e.perfil,
            nivel_a_estado[e.nivel],
            f"{e.modelo}: {e.detalle}" + (" [por defecto]" if e.es_defecto else ""),
            e.pista,
        )
        for e in estados
    )
    for check in checks:
        stream.write(check.render() + "\n")
    errores = sum(1 for c in checks if c.status is doctor.Status.FAIL)
    stream.write(f"\n{len(checks)} comprobaciones, {errores} con error.\n")

    db = base / "mag.db"
    if args.purge_expired:
        if db.exists():
            try:
                purga = SaludSqlite(db).purgar_expirados()
            except SaludNoDisponible as exc:
                stream.write(
                    f"Aviso: no se pudo leer el registro de fallos de mag.db ({exc}); "
                    "no se purgó nada.\n"
                )
            else:
                stream.write(
                    f"Purgadas {purga.persistidas} entradas expiradas del registro.\n"
                )
                if purga.sin_persistir:
                    stream.write(
                        f"Aviso: {purga.sin_persistir} entrada(s) expirada(s) no se "
                        f"pudieron guardar en mag.db ({purga.motivo}) y siguen en "
                        "el registro.\n"
                    )
        else:
            stream.write("Sin registro de fallos que purgar: no existe mag.db.\n")
    if db.exists():
        ahora = int(time.time() * 1000)
        try:
            caidos = SaludSqlite(db).fallos_activos(ahora)
        except SaludNoDisponible as exc:
            stream.write(f"Registro de fallos (mag.db): no se pudo leer ({exc}).\n")
            return doctor.exit_code(checks)
        if not caidos:
            stream.write("Registro de fallos (mag.db): ningún fallo activo.\n")
        else:
            stream.write("Registro de fallos (mag.db):\n")
            for h in caidos.values():
                espera = (
                    f", reintento en {max(0, h.reset_at - ahora) // 1000} s"
                    if h.reset_at is not None
                    else ""
                )
                causa = f", último error: {h.last_error[:80]}" if h.last_error else ""
                stream.write(
                    f"- {h.provider_id}/{h.model_id}: {h.state} "
                    f"(fallos={h.fails}{espera}{causa})\n"
                )
    return doctor.exit_code(checks)


def _run_reset(args: argparse.Namespace, stream) -> int:
    """`mag reset`: volver al inicio de la escalera (plan §6.6, PC-02).

    La recuperación sin flapping retiene a un proveedor repuesto hasta la
    siguiente sesión; el plan permite adelantarlo con `mag reset`. El remedio
    es purgar el registro de fallos, la misma acción que
    `mag health --purge-expired` aplica cuando se la pide: aquí va sola, sin
    sondear cerebros, porque el reinicio solo toca el registro de mag.db.
    """
    from multiagentg.infrastructure.store.salud_sqlite import (
        SaludNoDisponible,
        SaludSqlite,
    )

    base = Path(args.state_dir) if args.state_dir else doctor.default_state_dir()
    db = base / "mag.db"
    if not db.exists():
        stream.write("Sin registro de fallos que purgar: no existe mag.db.\n")
        return 0
    try:
        purga = SaludSqlite(db).purgar_expirados()
    except SaludNoDisponible as exc:
        stream.write(
            f"Aviso: no se pudo leer el registro de fallos de mag.db ({exc}); "
            "no se purgó nada.\n"
        )
        return 0
    stream.write(f"Purgadas {purga.persistidas} entradas expiradas del registro.\n")
    if purga.sin_persistir:
        stream.write(
            f"Aviso: {purga.sin_persistir} entrada(s) expirada(s) no se "
            f"pudieron guardar en mag.db ({purga.motivo}) y siguen en "
            "el registro.\n"
        )
    return 0


def _run_layers(args: argparse.Namespace, stream) -> int:
    from multiagentg.tooling import layers

    if args.check:
        return layers.check()
    if args.grafo:
        stream.write(layers.render_graph() + "\n")
        return 0
    if args.puertos:
        stream.write(layers.render_ports() + "\n")
        return 0
    stream.write(layers.render_map() + "\n\n" + layers.render_violations() + "\n")
    return 0


#: Cuántos ficheros del alcance enseña la ronda antes de resumir el resto.
_MAX_FICHEROS_ALCANCE = 20


def _run_loop_postpr(args: argparse.Namespace, stream) -> int:
    import subprocess

    from multiagentg.application.postpr.orquestador import ejecutar_ronda
    from multiagentg.application.postpr.puertos import DiffError
    from multiagentg.domain.postpr import Severidad
    from multiagentg.infrastructure.postpr import (
        EscanerTareas,
        GitDiff,
        ProcesoChecks,
    )

    if args.intentos < 1:
        stream.write("Error: --intentos debe ser >= 1.\n")
        return 2
    repo = str(Path(args.repo).resolve())
    if not args.permitir_sucio:
        sucio = subprocess.run(
            endurecer(["git", "-C", repo, "status", "--porcelain"]),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        if sucio.returncode != 0 or sucio.stdout.strip():
            stream.write("Error: árbol sucio; commitea antes o usa --permitir-sucio.\n")
            return 2
    etiqueta = args.pr or args.head[:7] or "local"
    rama = "loop/post-" + etiqueta
    solo = tuple(s.strip() for s in args.solo.split(",") if s.strip())
    aqui_src = str(Path(__file__).resolve().parents[2])
    entorno = dict(os.environ)
    ya_este = [x for x in entorno.get("PYTHONPATH", "").split(os.pathsep) if x]
    if aqui_src not in ya_este:
        entorno["PYTHONPATH"] = os.pathsep.join([aqui_src, *ya_este])
    checks = ProcesoChecks(cwd=repo, env=entorno)
    comando_foto = [
        sys.executable,
        "-m",
        "multiagentg.presentation.cli",
        "capas",
        "--check",
    ]
    if args.comando_foto.strip():
        import shlex

        comando_foto = shlex.split(args.comando_foto, posix=False)
    base = args.base
    head = args.head or ("HEAD" if base else "")
    try:
        informe = ejecutar_ronda(
            GitDiff(repo),
            checks,
            EscanerTareas(repo),
            pr=args.pr or etiqueta,
            rama=rama,
            base=base,
            head=head,
            extra=args.extra,
            intentos=args.intentos,
            full=args.full,
            solo=solo,
            comando_foto=comando_foto,
        )
    except DiffError as exc:
        stream.write(f"Error: {exc}\n")
        return 2
    stream.write(f"ronda {informe.rama} sobre PR {informe.pr}\n")
    n = len(informe.ficheros)
    origen = f"{base}...{head}" if base else "cambios sin commitear"
    stream.write(f"  alcance: {n} fichero{'' if n == 1 else 's'} ({origen})\n")
    for ruta in informe.ficheros[:_MAX_FICHEROS_ALCANCE]:
        stream.write(f"    {ruta}\n")
    if n > _MAX_FICHEROS_ALCANCE:
        stream.write(f"    ... y {n - _MAX_FICHEROS_ALCANCE} más\n")
    stream.write(f"  esquinas: {informe.foto_base.get('esquinas', '')}\n")
    for fase, estado in informe.por_fase.items():
        stream.write(f"  {fase}: {estado}\n")
    bloqueantes = [
        h for h in informe.no_resueltos if h.severidad == Severidad.BLOQUEANTE
    ]
    for hallazgo in informe.no_resueltos:
        stream.write(
            f"  [{hallazgo.severidad}] {hallazgo.esquina}: {hallazgo.detalle}\n"
        )
    stream.write("siguiente: " + informe.siguiente_prompt + "\n")
    return 1 if bloqueantes else 0


def _run_brain(args: argparse.Namespace, stream) -> int:
    import getpass
    import re

    from multiagentg.domain.brain import modelos_activos
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.brain_discovery import discovery
    from multiagentg.infrastructure.brain_profiles import profiles
    from multiagentg.infrastructure.brain_profiles.profiles import BrainProfilesError

    state = Path(args.state_dir) if args.state_dir else None

    def estado_clave(perfil) -> str:
        if not perfil.api_key_env:
            return "sin clave (no pide)"
        if doctor is not None and profiles.resolve_api_key(perfil) is not None:
            return "clave ok"
        return "falta clave"

    try:
        if args.brain_cmd == "list" or args.brain_cmd is None:
            tienda = profiles.load_brain_profiles(state)
            stream.write(f"default: {tienda.default_profile}\n")
            for nombre, perfil in tienda.profiles.items():
                stream.write(
                    f"- {nombre} [{perfil.kind}/{perfil.band}] {estado_clave(perfil)}\n"
                )
                activos = modelos_activos(perfil)
                for modelo in perfil.models or ():
                    marca = "on" if modelo.id in activos else "off"
                    stream.write(f"    [{marca}] {modelo.id} ({modelo.origen})\n")
                if not perfil.models:
                    stream.write(f"    [on] {perfil.model} (único)\n")
            return 0
        if args.brain_cmd == "connect":
            if args.key:
                clave = args.key
            elif args.kind == "local":
                clave = ""
            else:
                clave = getpass.getpass("clave (no se muestra, no se guarda): ")
            fuente = args.catalogo or args.nombre
            base_url = discovery.normalizar_base_url(fuente, args.base_url)
            bloqueo = discovery.motivo_de_bloqueo(base_url)
            if bloqueo:
                stream.write(bloqueo + "\n")
                return 1
            aviso_clave = discovery.aviso_clave_en_claro(base_url, clave)
            vivos = discovery.vivo(base_url, clave)
            modelos = discovery.fusionar(discovery.catalogo(fuente), vivos)
            if not modelos:
                stream.write("sin modelos: revisa base_url/clave.\n")
                if aviso_clave:
                    stream.write("aviso: " + aviso_clave + "\n")
                return 1
            env_nombre = (
                ""
                if args.kind == "local"
                else "MAG_BRAIN_"
                + re.sub(r"[^A-Z0-9]", "_", args.nombre.upper())
                + "_API_KEY"
            )
            profiles.conectar_perfil(
                state,
                name=args.nombre,
                kind=args.kind,
                base_url=base_url,
                band=args.band,
                api_key_env=env_nombre,
                modelos=modelos,
                modelo_por_defecto=modelos[0].id,
            )
            stream.write(
                f"conectado {args.nombre}: {len(modelos)} modelos "
                f"({len(vivos)} en vivo).\n"
            )
            if base_url != args.base_url:
                stream.write(f"base_url guardada: {base_url}\n")
            if aviso_clave:
                stream.write("aviso: " + aviso_clave + "\n")
            if not vivos:
                stream.write("aviso: " + discovery.aviso_sin_vivos(base_url) + "\n")
            if env_nombre:
                stream.write(
                    f"persiste la clave: setx {env_nombre} *** (nueva terminal).\n"
                )
            return 0
        if args.brain_cmd == "toggle":
            profiles.fijar_enabled(state, args.perfil, args.modelo, bool(args.on))
            stream.write(
                f"{args.perfil}/{args.modelo}: {'on' if args.on else 'off'}.\n"
            )
            return 0
        if args.brain_cmd == "use":
            profiles.fijar_defecto(state, args.perfil, args.modelo)
            stream.write(f"por defecto: {args.perfil}/{args.modelo}.\n")
            return 0
        if args.brain_cmd == "providers":
            try:
                tienda = profiles.load_brain_profiles(state)
                conectados = set(tienda.profiles)
            except BrainProfilesError:
                conectados = set()
            texto = args.buscar.strip().lower()
            for nombre in discovery.proveedores_conocidos():
                if texto and texto not in nombre:
                    continue
                marca = "conectado" if nombre in conectados else "nuevo"
                total = len(discovery.catalogo(nombre))
                stream.write(f"- {nombre} [{marca}] {total} modelos conocidos\n")
            stream.write("conecta con: mag brain connect <nombre> --base-url <url>\n")
            return 0
    except BrainProfilesError as exc:
        stream.write(f"Error: {exc}\n")
        return 1
    return 2


def _run_headless(args: argparse.Namespace, stream) -> int:
    """`mag run`: la corrida headless del agente (P-111).

    El prompt viene de argv o de la entrada estándar; la corrida monta la
    conversación que `/api/conversations` vende, la corre entera con la puerta
    de ejecución y responde con el texto del agente (o un objeto JSON con
    `--json`), más un código de salida que dice cómo acabó.
    """
    # El namespace PEP 420 del vendido solo resuelve con vendor/ en el path, y
    # la sonda VENDOR_AVAILABLE corre al importar agent_server: esto va ANTES
    # de ese import, igual que en `_run_server`.
    vendor = _vendor_dir()
    if vendor is not None and str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))
    from multiagentg.infrastructure.agent_server.headless import (
        HeadlessNotReady,
        prompt_of,
        run,
    )

    try:
        prompt = prompt_of(args.prompt)
    except HeadlessNotReady as e:
        stream.write(f"Error: {e}\n")
        return 1
    if not prompt:
        stream.write("Error: el prompt está vacío.\n")
        return 1

    def _emitir_eventos(items) -> None:
        for item in items:
            sys.stderr.write(json.dumps(item, ensure_ascii=False, default=str) + "\n")

    try:
        resultado = run(
            prompt,
            repo=args.repo,
            state_dir=args.state_dir or None,
            permission=args.permission,
            agent=args.agent,
            timeout_s=args.timeout,
            tools=args.tools,
            resume=args.resume,
            effort=args.effort,
            on_events=_emitir_eventos if args.events else None,
        )
    except HeadlessNotReady as e:
        stream.write(f"Error: {e}\n")
        return 1
    if args.json:
        stream.write(resultado.as_json() + "\n")
    else:
        if resultado.agent:
            stream.write(f"(agente declarado: {resultado.agent})\n")
        stream.write((resultado.text or "(el agente no dejó texto)") + "\n")
    if resultado.held_back:
        sys.stderr.write(
            "Aviso: the project asks for more than you have without it, and it is "
            f"held back: {', '.join(resultado.held_back)}.\n"
        )
    if resultado.permission_fixed_by:
        sys.stderr.write(
            f"Aviso: the run used the permission mode «{resultado.permission}»: "
            f"{resultado.permission_fixed_by} fixes it, and --permission does not "
            "change it.\n"
        )
    elif resultado.permission != resultado.stored_permission:
        # El modo guardado pide confirmaciones y aquí no hay quien las dé: se
        # dice en voz alta en vez de cambiarlo en silencio.
        sys.stderr.write(
            f"Aviso: corrida sin nadie delante con el modo «{resultado.permission}» "
            f"(el estado tiene «{resultado.stored_permission}»); fíjalo con "
            "--permission o cámbialo con PUT /api/modos.\n"
        )
    if resultado.timed_out:
        sys.stderr.write(
            f"Aviso: la corrida superó {args.timeout:g} s y se interrumpió; "
            f"la conversación {resultado.conversation_id} sigue en el canvas.\n"
        )
    for motivo in resultado.blocked:
        sys.stderr.write(f"Aviso: la puerta rechazó una acción: {motivo}\n")
    return resultado.exit_code()


def _run_acp(args: argparse.Namespace, stream) -> int:
    """`mag acp`: el producto sirve ACP por stdio (B-39).

    No hay salida que imprimir: este proceso ES el transporte. Todo lo que
    escribe en su salida estándar son las tramas JSON-RPC del protocolo, así
    que los diagnósticos van a la salida de error y nada más. Lo que no se
    puede montar —sin cerebros, sin servidor vendido, un repo que no existe—
    se dice con su motivo y devuelve 1 sin abrir el tubo.
    """
    from multiagentg.infrastructure.agent_server.acp_servidor import (
        ACPNoListo,
        montar_y_servir,
    )

    try:
        montar_y_servir(
            repo=args.repo,
            state_dir=args.state_dir or None,
            agent=args.agent,
            permission=args.permission,
            timeout_s=args.timeout,
        )
    except ACPNoListo as e:
        sys.stderr.write(f"Error: {e}\n")
        return 1
    except KeyboardInterrupt:
        # El editor cerró su lado o alguien paró el proceso: no es un fallo.
        pass
    return 0


def _run_tui(args: argparse.Namespace, stream) -> int:
    """`mag tui`: la interfaz de terminal contra el servidor local (P-112).

    No levanta ningún servidor: habla con el que `mag server` ya tiene en
    marcha, con la clave de sesión leída del entorno (P-075: nunca de la
    línea de órdenes ni del disco). Sin clave, o con un servidor que no es de
    loopback, se dice por qué y no se abre nada.
    """
    from multiagentg.domain.tool_set import UnknownTool, parse_choice
    from multiagentg.infrastructure.agent_server import tui_client
    from multiagentg.presentation import tui

    try:
        token = tui_client.token_de_entorno(os.environ)
    except tui_client.SinToken as e:
        stream.write(f"Error: {e}\n")
        return 1
    try:
        tui_client.asegurar_loopback(args.url)
    except ValueError as e:
        stream.write(f"Error: {e}\n")
        return 1
    try:
        tools = parse_choice(args.tools) if args.tools else ()
    except UnknownTool as e:
        stream.write(f"Error: {e}\n")
        return 1
    return tui.run(args.url, token, args.repo, tools)


def _run_carpeta(args: argparse.Namespace, stream) -> int:
    """`mag carpeta añadir <ruta>`: add another folder the agent may reach (row 20).

    Writes the `external_directory` allow rule for the folder into the user's
    permisos.toml, expanding the path the way the gate expands it, so the rule
    names what the gate will decide on. Idempotent: adding the same folder
    twice stores one rule. A system permisos.toml is not edited — nothing the
    state holds would take effect then — and the command says so.
    """
    if getattr(args, "carpeta_cmd", None) != "añadir":
        stream.write("Uso: mag carpeta añadir <ruta>\n")
        return 2

    import os

    from multiagentg.application.gate_rutas import forma_canonica
    from multiagentg.infrastructure.agent_server import mag_api

    hogar = str(Path.home())
    variables = (("HOME", hogar), ("USERPROFILE", hogar)) if hogar else ()
    expandida = forma_canonica(args.ruta, variables, os.getcwd())
    if not expandida:
        stream.write(f"Error: no se pudo resolver la carpeta {args.ruta!r}.\n")
        return 1
    canonica = Path(expandida)
    if not canonica.is_dir():
        stream.write(f"Error: {canonica} no es una carpeta.\n")
        return 1
    canonica = canonica.resolve()
    patron = str(canonica).replace(os.sep, "/") + "/*"

    if mag_api.reglas_de_sistema() is not None:
        stream.write(
            "Error: las reglas en vigor son las del permisos.toml del sistema; "
            "nada se escribió (las reglas del estado no surtirían efecto).\n"
        )
        return 1

    estado = Path(args.state_dir) if args.state_dir else doctor.default_state_dir()
    archivo = estado / "permisos.toml"

    import tomlkit

    doc = tomlkit.document()
    if archivo.exists():
        try:
            doc = tomlkit.parse(archivo.read_text(encoding="utf-8"))
        except Exception as exc:
            stream.write(f"Error: no se pudo leer {archivo}: {exc}\n")
            return 1
    reglas = doc.get("reglas")
    if reglas is None:
        reglas = tomlkit.aot()
        doc["reglas"] = reglas
    for item in reglas:
        if (
            str(item.get("herramienta", "")) == "external_directory"
            and str(item.get("patron", "")) == patron
            and str(item.get("veredicto", "")) == "allow"
        ):
            stream.write(f"ya estaba: external_directory {patron} allow\n")
            return 0
    fila = tomlkit.table()
    fila["herramienta"] = "external_directory"
    fila["patron"] = patron
    fila["veredicto"] = "allow"
    reglas.append(fila)
    try:
        estado.mkdir(parents=True, exist_ok=True)
        archivo.write_text(tomlkit.dumps(doc), encoding="utf-8")
    except OSError as exc:
        stream.write(f"Error: no se pudo escribir {archivo}: {exc}\n")
        return 1
    stream.write(f"escrita la regla: external_directory {patron} allow\n")
    return 0


def _run_comando(args: argparse.Namespace, stream) -> int:
    from pathlib import Path as _Ruta

    from multiagentg.application import comandos as motor
    from multiagentg.infrastructure import comandos_tienda as tienda
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
    )

    base_estado = _Ruta(args.state_dir) if args.state_dir else None
    dirs = []
    try:
        estado = base_estado or doctor.default_state_dir()
        dirs = [estado / "comandos"]
    except Exception:
        pass

    if args.comando_cmd == "list" or args.comando_cmd is None:
        vistos = []
        for d in dirs:
            try:
                for f in sorted(_Ruta(d).glob("*.md")):
                    if f.stem not in vistos:
                        vistos.append(f.stem)
            except OSError:
                continue
        vistos.append("init")
        for nombre in sorted(set(vistos)):
            stream.write(f"- {nombre}\n")
        return 0
    if args.comando_cmd == "init":
        repo = _Ruta(args.repo)
        perfil = tienda.analizar_repo(repo)
        texto = tienda.PLANTILLA_INIT.format(**perfil)
        if not args.write:
            stream.write(texto)
            return 0
        if not repo.is_dir():
            stream.write(f"Error: el repo {repo} no es un directorio.\n")
            return 1
        destino = tienda.escribir_init(repo, texto, force=args.force)
        if destino is None:
            stream.write(
                f"Error: {repo / 'AGENTS.md'} ya existe; usa --force para "
                "sobrescribirlo.\n"
            )
            return 1
        stream.write(f"escrito: {destino}\n")
        return 0
    # run
    texto = tienda.cargar(args.nombre, [str(d) for d in dirs])
    if texto is None:
        stream.write(f"Error: comando {args.nombre!r} no existe.\n")
        return 1
    _desc, _agente, _modelo, cuerpo = motor.parsear_frontal(texto)
    repo = _Ruta(args.repo)
    prompt = tienda.renderizar(cuerpo, list(args.args), repo)
    try:
        from multiagentg.infrastructure import reglas as reglas_repo

        prompt = reglas_repo.contexto(repo) + prompt
    except Exception:
        pass
    try:
        tienda_store = load_brain_profiles(base_estado)
    except BrainProfilesError as e:
        stream.write(f"Error: {e}\n")
        return 1
    from multiagentg.application.brain_routing.router import BrainRouter
    from multiagentg.infrastructure.brain_hooks import TomlHookGate
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )
    from multiagentg.infrastructure.brain_profiles.profiles import resolve_api_key
    from multiagentg.infrastructure.store.rankings_sqlite import RankingsSqlite

    try:
        resultado = BrainRouter(
            tienda_store,
            LiteLLMTransport(),
            key_resolver=resolve_api_key,
            hook_gate=TomlHookGate(base_estado),
            rankings=RankingsSqlite(
                (base_estado or doctor.default_state_dir()) / "mag.db"
            ),
        ).chat([{"role": "user", "content": prompt}])
    except Exception as e:
        stream.write(f"Error ejecutando: {e}\n")
        return 1
    stream.write(resultado.text + "\n")
    if resultado.band_drop:
        # Plan §6.3: al bajar de banda se avisa en la sesión, no en un log.
        stream.write(
            f"aviso: bajada de banda {resultado.from_band} → {resultado.to_band}; "
            f"responde {resultado.profile_name} ({resultado.responded_model}).\n"
        )
    return 0


def _run_deshacer(args: argparse.Namespace, stream) -> int:
    from pathlib import Path as _Ruta

    from multiagentg.infrastructure import ops_historial as ops

    repo = str(_Ruta(args.repo).resolve())
    try:
        if args.foto:
            ref = ops.instantanea(repo, args.foto)
            stream.write(f"congelado {ref}.\n")
            return 0
        if args.volver:
            ref = ops.deshacer(repo, args.volver)
            stream.write(f"restaurado {ref}.\n")
            return 0
        for ref, mensaje in ops.lista(repo):
            stream.write(f"{ref} {mensaje}\n")
        return 0
    except ops.OpsError as e:
        stream.write(f"Error: {e}\n")
        return 1


def _run_formato(args: argparse.Namespace, stream) -> int:
    from pathlib import Path as _Ruta

    from multiagentg.infrastructure import formato

    objetivos = [str(r) for r in args.rutas] or ["."]
    fallos = 0
    for objetivo in objetivos:
        ruta = _Ruta(objetivo)
        if ruta.is_dir():
            trabajos = formato.paseo(ruta, check=args.check)
        elif ruta.is_file():
            estado, detalle = formato.formatear(ruta, check=args.check)
            trabajos = [(str(ruta), estado, detalle)]
        else:
            stream.write(f"no existe: {objetivo}\n")
            fallos += 1
            continue
        for cual, estado, detalle in trabajos:
            stream.write(f"{estado}: {cual} ({detalle})\n")
            if estado == "error" or (args.check and estado == "cambiado"):
                fallos += 1
    return 1 if fallos else 0


def _run_env(args: argparse.Namespace, stream) -> int:
    from pathlib import Path as _Ruta

    from multiagentg.infrastructure import doctor, env_pool

    base = _Ruta(args.state_dir) if args.state_dir else doctor.default_state_dir()
    destino = base / ".env"
    if args.env_cmd == "export":
        pares = env_pool.leer_env(destino)
        if not pares:
            stream.write("sin claves que exportar.\n")
            return 1
        env_pool.escribir_privado(args.fichero, "".join(f"{k}={v}\n" for k, v in pares))
        stream.write(f"exportadas {len(pares)} a {args.fichero}.\n")
        return 0
    pares = env_pool.leer_env(args.fichero)
    if not pares:
        stream.write("el fichero no trae claves.\n")
        return 1
    for linea in env_pool.vista_previa(pares):
        stream.write(linea + "\n")
    if not args.apply:
        stream.write("preview: repite con --apply para fusionar.\n")
        return 0
    n = env_pool.fusionar(destino, pares)
    stream.write(f"fusionadas {n} en {destino}.\n")
    return 0


def _carpeta_de_los_knobs(args: argparse.Namespace):
    """The state folder the knobs live in, or None for the product's own.

    None is the honest answer for "the one the doctor resolves": every reader of
    `prefs.toml` uses that one, so the command and the server agree without a
    second notion of where the state is.
    """
    return Path(args.state_dir) if getattr(args, "state_dir", "") else None


def _reinicio_del_servidor(args: argparse.Namespace, stream) -> int:
    """Restart the running server after a change, and say what happened.

    Only reached when something CHANGED: a change that changes nothing neither
    restarts nor announces (B-15). The answer is the one measured by
    `relevo.solicitar_reinicio`, never an assumption: the process that served
    the port stopped answering and a different run answers it now.

    When that server is the per-user service (spec 028), the restart is one more
    lifecycle command: it takes its turn, and it ends when the replacement is the
    one `mag service` knows.
    """
    from multiagentg.infrastructure.agent_server import relevo
    from multiagentg.infrastructure.service.lifecycle import Service
    from multiagentg.infrastructure.service.state import ServiceError

    carpeta = _carpeta_de_los_knobs(args)
    registro = relevo.leer(carpeta)
    try:
        if registro is not None and registro.instancia:
            with Service(Path(registro.carpeta)).handoff() as reemplazado:
                resultado = relevo.solicitar_reinicio(carpeta=carpeta)
                if resultado.estado == "reiniciado":
                    reemplazado()
        else:
            resultado = relevo.solicitar_reinicio(carpeta=carpeta)
    except (relevo.RelevoError, ServiceError) as e:
        stream.write(f"Aviso: el cambio está guardado, pero {e}\n")
        return 1
    if resultado.estado == "sin-servidor":
        stream.write(
            "no había servidor corriendo: el cambio aplica al próximo arranque.\n"
        )
    elif resultado.estado == "registro-ajeno":
        stream.write("el registro era de otra corrida: no se reinició nada.\n")
    else:
        stream.write("servidor reiniciado.\n")
    return 0


def _transicion_de_knob(
    args: argparse.Namespace, stream, mensaje: str, cambiado: bool
) -> int:
    """Announce one change by NAME —never by value— and restart when it did.

    The value of a variable never goes to the stream: a variable of the server's
    environment may hold anything, and the audit row is precisely about not
    printing what is stored (B-15).
    """
    stream.write(mensaje)
    if not cambiado:
        return 0
    return _reinicio_del_servidor(args, stream)


def _nombre_del_knob(args: argparse.Namespace, knob: str) -> str:
    """What the knob names, or "" when the person left it out (B-15).

    Each knob writes its thing under its own name in the namespace (`variable`,
    `nombre`, `origen`), so a single place reads all three and answers "" when
    nobody wrote one. That is what the no-op row measures: the command has
    nothing to store because nothing was named.
    """
    for campo in ("variable", "nombre", "origen"):
        if hasattr(args, campo):
            return str(getattr(args, campo) or "")
    return ""


def _run_server_knobs(args: argparse.Namespace, stream) -> int:
    """`mag server set/unset/get`: the persisted knobs of the server (B-15).

    Everything here writes the state folder's `prefs.toml` and nothing else. The
    messages name what was stored and never its value; the only reason a
    restart happens is a change that did change the file.
    """
    from multiagentg.infrastructure.agent_server import entorno_servidor

    carpeta = _carpeta_de_los_knobs(args)
    comando = getattr(args, "server_cmd", "")
    knob = getattr(args, f"{comando}_knob", "")
    if comando == "set" and not _nombre_del_knob(args, knob).strip():
        # Un `set` sin variable, sin nombre o sin origen no es un error: nadie
        # dijo QUÉ guardar, así que no hay nada que escribir ni que reiniciar
        # (B-15, fila del no-op). `unset hostname` no lleva argumento por diseño
        # —borra el nombre guardado, el que sea—, así que este atajo es sólo del
        # `set`.
        stream.write(f"sin cambio: falta el {knob}.\n")
        return 0
    if comando == "get":
        estado = entorno_servidor.leer(carpeta=carpeta)
        stream.write(f"hostname: {estado.hostname or '(el del bind)'}\n")
        for origen in estado.cors:
            stream.write(f"cors: {origen}\n")
        for nombre in sorted(estado.env):
            stream.write(f"env: {nombre} guardada\n")
        if not (estado.hostname or estado.cors or estado.env):
            stream.write("(nada guardado)\n")
        return 0
    if comando not in ("set", "unset"):
        stream.write("uso: mag server {set|unset|get}\n")
        return 2

    try:
        if knob == "env":
            if comando == "set" and not (args.valor or "").strip():
                # Un valor vacío es una variable que nadie puso: no se guarda,
                # no se reinicia y no es un error (B-15).
                stream.write("sin cambio: el valor está vacío.\n")
                return 0
            if comando == "set":
                cambiado, _ = entorno_servidor.fijar_variable(
                    args.variable, args.valor, carpeta=carpeta
                )
                texto = (
                    f"sin cambio: {args.variable} ya estaba guardada.\n"
                    if not cambiado
                    else f"env: {args.variable} guardada.\n"
                )
            else:
                cambiado, _ = entorno_servidor.quitar_variable(
                    args.variable, carpeta=carpeta
                )
                texto = (
                    f"sin cambio: {args.variable} no estaba guardada.\n"
                    if not cambiado
                    else f"env: {args.variable} borrada.\n"
                )
            return _transicion_de_knob(args, stream, texto, cambiado)
        if knob == "hostname":
            if comando == "set":
                cambiado, _ = entorno_servidor.fijar_hostname(
                    args.nombre, carpeta=carpeta
                )
                texto = (
                    "sin cambio: hostname ya estaba guardado.\n"
                    if not cambiado
                    else f"hostname: {args.nombre} guardado.\n"
                )
            else:
                cambiado, _ = entorno_servidor.quitar_hostname(carpeta=carpeta)
                texto = (
                    "sin cambio: no había hostname guardado.\n"
                    if not cambiado
                    else "hostname borrado: el bind usa su valor por defecto.\n"
                )
            return _transicion_de_knob(args, stream, texto, cambiado)
        if knob == "cors":
            if comando == "set":
                cambiado, _ = entorno_servidor.fijar_origen(
                    args.origen, carpeta=carpeta
                )
                texto = (
                    f"sin cambio: {args.origen} ya estaba admitido.\n"
                    if not cambiado
                    else f"cors: {args.origen} guardado.\n"
                )
            else:
                cambiado, _ = entorno_servidor.quitar_origen(
                    args.origen, carpeta=carpeta
                )
                texto = (
                    f"sin cambio: {args.origen} no estaba admitido.\n"
                    if not cambiado
                    else f"cors: {args.origen} borrado.\n"
                )
            return _transicion_de_knob(args, stream, texto, cambiado)
    except ValueError as e:
        # The two refusals this command can give are the domain's and this
        # module's own, and both say what is wrong with the value in words.
        stream.write(f"Error: {e}\n")
        return 1
    stream.write(
        "uso: mag server "
        + (
            "set {env VAR VALOR|hostname NOMBRE|cors ORIGEN}\n"
            if comando == "set"
            else "unset {env VAR|hostname|cors ORIGEN}\n"
        )
    )
    return 2


def _run_secreto(args: argparse.Namespace, stream) -> int:
    from pathlib import Path as _Ruta

    from multiagentg.infrastructure import clave_secretos, doctor

    estado = _Ruta(args.state_dir) if args.state_dir else doctor.default_state_dir()
    try:
        if args.secreto_cmd == "guardar":
            # Por la entrada estándar: un argumento se vería en la lista de
            # procesos del usuario (P-092).
            clave_secretos.guardar_clave(estado, args.nombre, sys.stdin.read())
            stream.write(f"clave {args.nombre} guardada en {estado}.\n")
            return 0
        if args.secreto_cmd == "quitar":
            if clave_secretos.quitar_clave(estado, args.nombre):
                stream.write(f"clave {args.nombre} borrada.\n")
                return 0
            stream.write(f"la clave {args.nombre} no estaba guardada.\n")
            return 1
        if args.secreto_cmd == "lista":
            for nombre in clave_secretos.nombres_de_claves(estado):
                stream.write(nombre + "\n")
            return 0
    except clave_secretos.ClaveSecretosError as e:
        stream.write(f"Error: {e}\n")
        return 1
    stream.write("uso: mag secreto {guardar,quitar,lista}\n")
    return 1


def _aviso_sin_perfil(estado: Path, proveedor: str, stream) -> None:
    """Aviso cuando ningún perfil con ese nombre declarará la variable (solo lee).

    La cuenta se guarda igual: responde en cuanto exista un perfil con su
    nombre y declare su `api_key_env`. El aviso nombra los dos casos —sin
    `brains.toml` legible y con perfiles que no lo nombran— porque en los dos
    la cuenta queda esperando a que el perfil exista.
    """
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
    )

    try:
        perfiles = load_brain_profiles(estado).profiles
    except BrainProfilesError:
        perfiles = {}
    if proveedor not in perfiles:
        stream.write(
            f"aviso: la cuenta responde cuando un perfil llamado {proveedor!r} "
            "declare su api_key_env; hoy no hay ninguno.\n"
        )


def _run_cerebro(args: argparse.Namespace, stream) -> int:
    """Cuentas de proveedor (B-09): varias por cerebro, una sola activa.

    La credencial no se muestra, no se acepta por argv y no se escribe en
    claro en ningún sito: `clave` y `oauth` la leen de la entrada estándar y
    la guarda el almacén protegido (ADR 0061), `entorno` la lee del entorno y
    `comando` la obtiene de un comando que la puerta de ejecución autoriza.
    """
    from multiagentg.domain.cuenta import CuentaError
    from multiagentg.infrastructure import clave_secretos
    from multiagentg.infrastructure.cerebros import cuentas

    estado = Path(args.state_dir) if args.state_dir else doctor.default_state_dir()
    try:
        if args.cerebro_cmd == "auth":
            return _run_cerebro_auth(args, estado, stream, cuentas)
    except (CuentaError, clave_secretos.ClaveSecretosError) as e:
        stream.write(f"Error: {e}\n")
        return 1
    stream.write("uso: mag cerebro auth {list,add,activate,rename,remove}\n")
    return 1


def _run_claves(args: argparse.Namespace, stream) -> int:
    """Claves con permiso de la API (B-35): crear, listar y revocar.

    El valor de una clave se muestra UNA vez, al crearla, y no se admite por la
    línea de órdenes en ningún sentido: ni como argumento para crearla --se
    acuña aquí, con `secrets`-- ni para entregarla a nadie. Lo que queda en
    disco es su huella (`claves.toml` del directorio de estado), así que una
    clave perdida se revoca y se crea otra: no se recupera.
    """
    from multiagentg.domain.clave_api import ClaveApiError
    from multiagentg.infrastructure.cerebros import claves_api

    estado = Path(args.state_dir) if args.state_dir else doctor.default_state_dir()
    try:
        if args.claves_cmd == "crear":
            valor = claves_api.crear(
                estado,
                args.nombre,
                args.scope,
                rutas=tuple(args.rutas),
                metodos=tuple(args.metodos),
                monthly_usd=args.presupuesto,
                caduca_en=args.caduca or None,
            )
            limites = _limites_de_la_clave(args)
            stream.write(
                f"clave {args.nombre!r} creada ({args.scope}{limites}). "
                "Su valor, que no se vuelve a mostrar:\n"
            )
            stream.write(f"{valor}\n")
            stream.write(
                "El registro guarda su huella, no su valor: guárdala ahora o "
                "revócala y crea otra.\n"
            )
            return 0
        if args.claves_cmd == "list":
            guardadas = claves_api.listar(estado)
            if not guardadas:
                stream.write(
                    "sin claves con permiso: mag claves crear <nombre> "
                    "[--scope read-only|restricted] [--ruta RUTA] [--metodo METODO] "
                    "[--presupuesto USD] [--caduca FECHA]\n"
                )
                return 0
            for clave in guardadas:
                vivo = "viva" if clave.vigente() else "muerta"
                stream.write(
                    f" {vivo:>5}  {clave.nombre}  {clave.scope}"
                    f"  rutas={','.join(clave.rutas) or '-'}"
                    f"  metodos={','.join(sorted(clave.metodos))}"
                    f"  presupuesto={_dinero(clave.monthly_usd)}"
                    f"  caduca={_fecha(clave.caduca_en)}\n"
                )
            return 0
        if args.claves_cmd == "revocar":
            if claves_api.revocar(estado, args.nombre):
                stream.write(
                    f"clave {args.nombre!r} revocada: la siguiente petición con "
                    "ella es 401, sin rearrancar nada.\n"
                )
                return 0
            stream.write(f"no hay ninguna clave llamada {args.nombre!r}.\n")
            return 1
    except ClaveApiError as e:
        stream.write(f"Error: {e}\n")
        return 1
    stream.write("uso: mag claves {crear,list,revocar}\n")
    return 1


def _limites_de_la_clave(args: argparse.Namespace) -> str:
    """Lo que la nueva clave declara, en una línea para el terminal."""
    from multiagentg.domain.clave_api import RESTRINGIDO

    if args.scope != RESTRINGIDO:
        return ""
    rutas = ",".join(args.rutas) or "ninguna"
    metodos = ",".join(args.metodos) or "GET,HEAD,OPTIONS"
    return f"; rutas: {rutas}; métodos: {metodos}"


def _dinero(valor: float | None) -> str:
    return "-" if valor is None else f"{valor} USD/mes"


def _fecha(instante) -> str:
    return "-" if instante is None else instante.isoformat()


def _run_cerebro_auth(args: argparse.Namespace, estado: Path, stream, cuentas) -> int:
    if args.auth_cmd == "list":
        tienda = cuentas.cargar(estado)
        if args.proveedor:
            bloque = tienda.get(args.proveedor)
            if bloque is None:
                stream.write(f"el proveedor {args.proveedor!r} no tiene cuentas.\n")
                return 1
            tienda = {args.proveedor: bloque}
        if not tienda:
            stream.write(
                "sin cuentas: mag cerebro auth add <proveedor> <nombre> "
                "--method {clave,oauth,comando,entorno} --env VARIABLE\n"
            )
            return 0
        for proveedor, bloque in tienda.items():
            stream.write(f"{proveedor} (activa: {bloque.activa or 'ninguna'})\n")
            for cuenta in bloque.cuentas:
                marca = "*" if cuenta.nombre == bloque.activa else " "
                extra = f"  {cuenta.comando}" if cuenta.comando else ""
                stream.write(
                    f" {marca} {cuenta.nombre}  {cuenta.metodo}  {cuenta.env}{extra}\n"
                )
        return 0
    if args.auth_cmd == "add":
        secreto = ""
        if args.method in ("clave", "oauth"):
            # Por la entrada estándar: un argumento se vería en la lista de
            # procesos del usuario (P-092), igual que `mag secreto guardar`.
            secreto = sys.stdin.read()
        cuenta = cuentas.agregar(
            estado,
            proveedor=args.proveedor,
            nombre=args.nombre,
            metodo=args.method,
            env=args.env,
            comando=args.comando,
            secreto=secreto,
        )
        if cuenta.es_guardada():
            stream.write(
                f"cuenta {args.proveedor}/{cuenta.nombre} guardada "
                f"({cuenta.metodo}, variable {cuenta.env}): su credencial quedó "
                "en el almacén protegido y no se muestra.\n"
            )
        else:
            stream.write(
                f"cuenta {args.proveedor}/{cuenta.nombre} guardada "
                f"({cuenta.metodo}, variable {cuenta.env}): no guarda ninguna "
                "credencial.\n"
            )
        _aviso_sin_perfil(estado, args.proveedor, stream)
        return 0
    if args.auth_cmd == "activate":
        cuenta = cuentas.activar(estado, args.proveedor, args.nombre)
        stream.write(f"{args.proveedor}: responde {cuenta.nombre} ({cuenta.metodo}).\n")
        return 0
    if args.auth_cmd == "rename":
        cuenta = cuentas.renombrar(estado, args.proveedor, args.nombre, args.nuevo)
        stream.write(
            f"{args.proveedor}/{args.nombre} ahora se llama {cuenta.nombre}.\n"
        )
        return 0
    if args.auth_cmd == "remove":
        activa = cuentas.borrar(estado, args.proveedor, args.nombre)
        if activa:
            stream.write(
                f"{args.proveedor}: borrada {args.nombre}; ahora responde {activa}.\n"
            )
        else:
            stream.write(
                f"{args.proveedor}: borrada {args.nombre}; el proveedor se quedó "
                "sin cuentas.\n"
            )
        return 0
    stream.write("uso: mag cerebro auth {list,add,activate,rename,remove}\n")
    return 1


#: The OAuth deadlines of `mag mcp auth` (spec 016, design.md): every HTTP
#: request is finite and every poll is counted on `time.monotonic`.
PLAZO_HTTP_OAUTH_S = 35.0
PLAZO_CALLBACK_READY_S = 5.0
PLAZO_OAUTH_S = 120.0
INTERVALO_CALLBACK_S = 0.25
INTERVALO_OAUTH_S = 1.0
#: The states of the vendored job that end the wait.
ESTADOS_FINALES = ("succeeded", "failed")


def _cuerpo_oauth(nombre: str, servidor) -> dict[str, object]:
    """The vendored start body, from the stored server and never from its view.

    `MCPTestRequest` wants `name`, one server spec and a timeout. The spec is
    built from the stored `MCPServer`: its URL, its transport and its complete
    auth configuration (the static authentication and any state already
    acquired). Its secrets go to the loopback server, which owns them, in the
    form the vendor model dumps them.
    """
    auth = getattr(servidor, "auth", None)
    especificacion: dict[str, object] = {
        "type": getattr(servidor, "transport", None) or "http",
        "url": servidor.url,
    }
    if auth is not None:
        datos = auth.model_dump(
            mode="python",
            context={"expose_secrets": "plaintext"},
            exclude_none=True,
            exclude_defaults=True,
        )
        if datos:
            especificacion["auth"] = datos
    return {"name": nombre, "server": especificacion, "timeout": 120}


def _motivo_oauth(respuesta: Mapping[str, object]) -> str:
    """The safe reason of a vendor answer: its status word and error kind.

    The route's `error` text and any HTTP detail may carry what the OAuth
    exchange said, and none of it is printed (R3/R6): these fixed words come
    from the state the job reports and the coarse class it gives.
    """
    palabra = str(respuesta.get("status") or "").strip()
    clase = str(respuesta.get("error_kind") or "").strip()
    partes: list[str] = []
    if palabra:
        partes.append(palabra)
    if respuesta.get("ok") is False and palabra != "failed":
        partes.append("sin ok")
    if clase:
        partes.append(clase)
    return ", ".join(partes) or "sin detalle"


def _error_oauth(operacion: str, error) -> str:
    """A failed call as fixed text: the operation and the HTTP status, no more.

    `ErrorTui.detalle` is not printed: it is the server's own answer and could
    carry what the exchange said (R3).
    """
    if error.status_code:
        return f"Error: {operacion}: el servidor respondió HTTP {error.status_code}."
    return f"Error: {operacion}: el servidor local no respondió."


class _PalabrasDelTrabajo:
    """The job's status words, each printed once, when it changes.

    One instance lives for the whole flow, so a word is not repeated when the
    wait restarts after the callback. The terminal words are printed by the
    closing step only, so a job that answers `succeeded` from the callback is
    not painted twice.
    """

    def __init__(self, stream, nombre: str) -> None:
        self._stream = stream
        self._nombre = nombre
        self.ultima = ""

    def pinta(self, respuesta: Mapping[str, object]) -> None:
        palabra = str(respuesta.get("status") or "").strip()
        if palabra and palabra not in ESTADOS_FINALES and palabra != self.ultima:
            self._stream.write(f"{self._nombre}: {palabra}\n")
            self.ultima = palabra


def _seguir_oauth(
    cliente,
    trabajo: str,
    palabras: _PalabrasDelTrabajo,
    *,
    plazo: float,
    intervalo: float,
    esperar_callback: bool = False,
    primera: Mapping[str, object] | None = None,
) -> Mapping[str, object] | None:
    """Poll the job until it ends, the callback is ready or the deadline is up.

    The deadline is counted with `time.monotonic()`, so a clock change cannot
    stretch it, and the poll interval is the caller's. `None` means the
    deadline; the caller turns it into the fixed error.
    """
    inicio = time.monotonic()
    respuesta = (
        dict(primera) if primera is not None else cliente.estado_oauth_mcp(trabajo)
    )
    while True:
        palabras.pinta(respuesta)
        palabra = str(respuesta.get("status") or "").strip()
        if palabra in ESTADOS_FINALES:
            return respuesta
        if esperar_callback and respuesta.get("callback_ready"):
            return respuesta
        if time.monotonic() - inicio >= plazo:
            return None
        time.sleep(intervalo)
        respuesta = cliente.estado_oauth_mcp(trabajo)


def _leer_callback() -> str:
    """Read the pasted callback URL exactly once, without echoing it.

    On a TTY it is `getpass` with a fixed, non-secret prompt, so the value
    never appears on screen; piped, it is one line of the standard input.
    Empty input or EOF is `""`, and the caller refuses before any POST.
    """
    if sys.stdin.isatty():
        import getpass

        return (getpass.getpass("pega la URL de callback: ") or "").strip()
    return (sys.stdin.readline() or "").strip()


def _cerrar_oauth_guardando(
    nombre: str, respuesta: Mapping[str, object], stream, estado: Path, explicito: bool
) -> int:
    """Only a succeeded job with a valid state is persisted, and it is kept.

    A terminal answer that is not that is a fixed error, with the previous
    persisted content untouched (R3, R6).
    """
    from multiagentg.infrastructure.mcp import configuracion

    palabra = str(respuesta.get("status") or "").strip()
    if palabra:
        stream.write(f"{nombre}: {palabra}\n")
    if palabra != "succeeded" or not respuesta.get("ok"):
        stream.write(
            f"Error: {nombre} no quedó autorizado ({_motivo_oauth(respuesta)}).\n"
        )
        return 1
    datos = respuesta.get("oauth_state")
    if not isinstance(datos, Mapping):
        stream.write(
            f"Error: {nombre} quedó autorizado pero el servidor no devolvió "
            "estado de OAuth que guardar.\n"
        )
        return 1
    try:
        configuracion.guardar_oauth(nombre, datos, estado, explicito=explicito)
    except configuracion.McpInvalida as e:
        stream.write(f"Error: {e}\n")
        return 1
    stream.write(f"{nombre}: autorizado y estado de OAuth guardado.\n")
    return 0


def _mcp_auth_por_las_rutas(
    cliente,
    nombre: str,
    cuerpo: Mapping[str, object],
    stream,
    estado: Path,
    explicito: bool,
) -> int:
    """The three routes of the job: start, status (polled) and callback."""
    arranque = cliente.empezar_oauth_mcp(cuerpo)
    if not arranque.get("ok"):
        stream.write(
            f"Error: no se pudo empezar la autenticación de {nombre} "
            f"({_motivo_oauth(arranque)}).\n"
        )
        return 1
    trabajo = str(arranque.get("job_id") or "")
    autorizacion = str(arranque.get("authorization_url") or "")
    if not trabajo or not autorizacion:
        stream.write(
            "Error: la ruta de OAuth no devolvió una tarea o una dirección de "
            f"autorización para {nombre}.\n"
        )
        return 1
    # The only URL printed: the one the person has to open.
    stream.write(
        f"abre esta dirección en el navegador para autorizar {nombre}: {autorizacion}\n"
    )
    palabras = _PalabrasDelTrabajo(stream, nombre)
    visto = _seguir_oauth(
        cliente,
        trabajo,
        palabras,
        plazo=PLAZO_CALLBACK_READY_S,
        intervalo=INTERVALO_CALLBACK_S,
        esperar_callback=True,
    )
    if visto is None:
        stream.write(
            f"Error: {nombre} no ofreció su callback en {PLAZO_CALLBACK_READY_S:g} s.\n"
        )
        return 1
    if str(visto.get("status") or "").strip() not in ESTADOS_FINALES:
        pegado = _leer_callback()
        if not pegado:
            stream.write(
                "Error: no se pegó ninguna URL de callback; no se envió nada.\n"
            )
            return 1
        visto = cliente.enviar_callback_oauth_mcp(trabajo, pegado)
        if str(visto.get("status") or "").strip() not in ESTADOS_FINALES:
            visto = _seguir_oauth(
                cliente,
                trabajo,
                palabras,
                plazo=PLAZO_OAUTH_S,
                intervalo=INTERVALO_OAUTH_S,
                primera=visto,
            )
            if visto is None:
                stream.write(
                    f"Error: {nombre} no terminó su autorización en "
                    f"{PLAZO_OAUTH_S:g} s.\n"
                )
                return 1
    return _cerrar_oauth_guardando(nombre, visto, stream, estado, explicito)


def _mcp_auth(args: argparse.Namespace, stream, estado: Path, explicito: bool) -> int:
    """`mag mcp auth`: one OAuth job through the running loopback server (R2).

    It reads the stored server first (so every refusal happens before a route
    is called), then starts the job, prints the authorization URL once, waits
    for the callback, reads the pasted URL without echoing it, submits it and
    follows the job to its end. No path prints a token, a client secret, the
    callback URL or the `oauth_state` (R3, R6).
    """
    from multiagentg.infrastructure.agent_server import tui_client
    from multiagentg.infrastructure.mcp import configuracion

    nombre = args.nombre
    try:
        base = tui_client.asegurar_loopback(args.url)
        token = tui_client.token_de_entorno(os.environ)
        servidor = configuracion.servidor_oauth(nombre, estado, explicito=explicito)
    except (ValueError, tui_client.SinToken, configuracion.McpInvalida) as e:
        stream.write(f"Error: {e}\n")
        return 1
    cuerpo = _cuerpo_oauth(nombre, servidor)
    try:
        with tui_client.ClienteTui(
            base, token, timeout_s=PLAZO_HTTP_OAUTH_S
        ) as cliente:
            return _mcp_auth_por_las_rutas(
                cliente, nombre, cuerpo, stream, estado, explicito
            )
    except tui_client.ErrorTui as e:
        stream.write(_error_oauth(f"la autenticación de {nombre}", e) + "\n")
        return 1


def _mcp_logout(args: argparse.Namespace, stream, estado: Path, explicito: bool) -> int:
    """`mag mcp logout`: remove NAME's whole OAuth state, keeping the server."""
    from multiagentg.infrastructure.mcp import configuracion

    nombre = args.nombre
    try:
        quitado = configuracion.cerrar_sesion(nombre, estado, explicito=explicito)
    except configuracion.McpInvalida as e:
        stream.write(f"Error: {e}\n")
        return 1
    if quitado:
        stream.write(
            f"{nombre}: estado de OAuth quitado (el servidor sigue configurado).\n"
        )
    else:
        stream.write(f"{nombre}: no tenía estado de OAuth guardado.\n")
    return 0


def _run_mcp(args: argparse.Namespace, stream) -> int:
    """Servidores MCP desde la línea de órdenes (P-126).

    Escribe el mismo manifiesto que lee el servidor de agentes
    (`agent_settings.mcp_config`), por la misma puerta que siembra el
    producto sus propios servidores: el almacén de ajustes del vendor, con
    el secreto cifrado por la clave que protege el sistema. Un servidor
    remoto no se contacta al configurarlo.
    """
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.mcp import configuracion

    estado = Path(args.state_dir) if args.state_dir else doctor.default_state_dir()
    # Whether the flag was given, not whether it looks like the default: an
    # explicitly named default directory still wins over inherited state (R7).
    explicito = args.state_dir is not None
    # El vendor en el path, como en `mag server` y `mag conversacion`: sin él no
    # hay almacén de ajustes que escribir (P-126).
    vendor = _vendor_dir()
    if vendor is not None and str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))
    try:
        if args.mcp_cmd == "add":
            peticion = configuracion.Peticion(
                nombre=args.nombre,
                url=args.url,
                transporte=args.transporte,
                comando=args.comando,
                args=tuple(args.args or ()),
                autorizacion=args.autorizacion,
                # El secreto entra por la entrada estándar: un argumento se vería
                # en la lista de procesos (P-092), igual que `mag secreto guardar`.
                secreto=_secreto_de_stdin(args.autorizacion),
                header=args.header,
                usuario=args.usuario,
                client_id=args.client_id,
                scopes=args.scopes,
                descripcion=args.descripcion,
            )
            vista = configuracion.anadir(peticion, estado, explicito=explicito)
            stream.write(
                f"servidor {vista.nombre} configurado ({vista.transporte}, "
                f"{vista.destino or 'sin destino'}).\n"
            )
            return 0
        if args.mcp_cmd == "list":
            servidores = configuracion.listar(estado, explicito=explicito)
            if not servidores:
                stream.write("sin servidores MCP configurados.\n")
                return 0
            for vista in servidores:
                linea = f"{vista.nombre}\t{vista.transporte}\t{vista.destino}"
                if vista.autorizacion and vista.autorizacion != "none":
                    linea += f"\tauth={vista.autorizacion}"
                    if vista.cabecera:
                        linea += f":{vista.cabecera}"
                # The persisted credential state, never the live health: a
                # server is not probed to be listed (R5 of spec 016).
                linea += f"\toauth={vista.oauth}"
                if not vista.activo:
                    linea += "\tapagado"
                stream.write(linea + "\n")
            return 0
        if args.mcp_cmd == "remove":
            if configuracion.quitar(args.nombre, estado, explicito=explicito):
                stream.write(f"servidor {args.nombre} quitado.\n")
                return 0
            stream.write(f"el servidor {args.nombre!r} no estaba configurado.\n")
            return 1
        if args.mcp_cmd == "auth":
            return _mcp_auth(args, stream, estado, explicito)
        if args.mcp_cmd == "logout":
            return _mcp_logout(args, stream, estado, explicito)
    except configuracion.McpInvalida as e:
        stream.write(f"Error: {e}\n")
        return 1
    except ImportError as e:
        stream.write(
            f"Error: falta el servidor de agentes vendido ({e.name}): "
            "`mag mcp` escribe los ajustes que él lee.\n"
        )
        return 1
    stream.write("uso: mag mcp {list,add,remove,auth,logout}\n")
    return 1


def _run_plugins_terminal(args: argparse.Namespace, stream) -> int:
    """`mag plugins-terminal list`: the CLI-only plugins, in the order that decides them.

    The list is the terminal's own: it is read from the state directory this
    command names and never from the server, so a server that runs with
    another state directory does not take it away. It writes nothing:
    `plugins_terminal.toml` is written by hand. The separate `plugins.toml`
    manifest may be written by hand or changed with `mag plugin add` and
    `mag plugin remove` (`docs/guides/plugins.md`).
    """
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.plugins import terminal
    from multiagentg.infrastructure.plugins.descubrimiento import legible

    estado = Path(args.state_dir) if args.state_dir else doctor.default_state_dir()
    resultado = terminal.resolver(
        entorno={**os.environ, "MULTIAGENTG_HOME": str(estado)}
    )
    if not resultado.encendido:
        stream.write(
            "el sistema de plugins está apagado (MAG_PLUGINS): no hay nada que listar.\n"
        )
        return 0
    if not resultado.plugins and not resultado.rechazados:
        stream.write(
            f"sin plugins de terminal ({terminal.FICHERO} no declara ninguno).\n"
        )
        return 0
    for plugin in resultado.plugins:
        situacion = "activo" if plugin.activo else "apagado"
        linea = f"{plugin.nombre}\t{situacion}"
        if plugin.opciones:
            linea += f"\topciones: {legible(plugin.opciones_a_la_vista())}"
        linea += f"\t({legible(plugin.motivo)})"
        linea += "".join(f"\t{legible(campo)}" for campo in plugin.etiquetas())
        stream.write(_cabe_en(linea + "\n", stream))
    for entrada, motivo in resultado.rechazados:
        rechazo = f"rechazado: {legible(entrada)} — {legible(motivo)}\n"
        stream.write(_cabe_en(rechazo, stream))
    return 0


def _cabe_en(texto: str, stream) -> str:
    """`texto` with what the encoding of `stream` cannot carry escaped.

    A redirected output of Windows writes a code page, and one name outside it
    would end the command with nothing listed.
    """
    codificacion = getattr(stream, "encoding", None) or "utf-8"
    return texto.encode(codificacion, "backslashreplace").decode(codificacion)


def _run_plugin(args: argparse.Namespace, stream) -> int:
    """`mag plugin`: the local lifecycle of `plugins.toml`, printed as it comes.

    The grammar, the output and the exit codes live here; what each command
    means (strict reads, atomic writes, registry lifetime) lives in
    `infrastructure.plugins.lifecycle`, which answers lines and a code.
    `add` and `remove` never load a source, not even with the switch off. The
    other three discover the plugins of the project the command runs in.
    """
    from multiagentg.infrastructure.plugins import lifecycle
    from multiagentg.infrastructure.plugins.descubrimiento import legible

    if args.plugin_cmd == "add":
        try:
            fuente = lifecycle.anadir(args.nombre, args.ruta)
        except lifecycle.PluginLifecycleError as exc:
            stream.write(_cabe_en(f"Error: {legible(str(exc))}\n", stream))
            return 1
        añadido = f"plugin {args.nombre.strip()} añadido: {legible(fuente)}\n"
        stream.write(_cabe_en(añadido, stream))
        return 0
    if args.plugin_cmd == "remove":
        try:
            lifecycle.quitar(args.nombre)
        except lifecycle.PluginLifecycleError as exc:
            stream.write(_cabe_en(f"Error: {legible(str(exc))}\n", stream))
            return 1
        stream.write(_cabe_en(f"plugin {args.nombre.strip()} quitado\n", stream))
        return 0
    if args.plugin_cmd == "list":
        salida = lifecycle.listar(con_builtin=args.builtin, cwd=Path.cwd())
    elif args.plugin_cmd == "check":
        salida = lifecycle.comprobar(args.nombre, cwd=Path.cwd())
    else:
        salida = lifecycle.actualizar(args.nombre, cwd=Path.cwd())
    for linea in salida.lineas:
        stream.write(_cabe_en(linea + "\n", stream))
    return salida.codigo


def _secreto_de_stdin(autorizacion: str) -> str:
    """El secreto de la estrategia pedida, leído de la entrada estándar.

    Sin estrategia que lleve secreto no se lee nada: `mag mcp add` con
    `--autorizacion none` no se queda esperando una tubería vacía.
    """
    if (autorizacion or "none").lower() not in (
        "bearer",
        "api_key",
        "header",
        "basic",
        "oauth2",
    ):
        return ""
    return sys.stdin.read().strip()


def _run_conversacion(args: argparse.Namespace, stream) -> int:
    """Exporta o importa una conversación de la persistencia del servidor (P-113).

    Trabaja sobre los ficheros que el servidor ya escribe (`<estado>/conversations`),
    no sobre una copia: no hace falta.token ni servidor en marcha, que es lo que
    permite mover o respaldar una conversación con un script. El fichero de
    exportación nunca lleva una clave; lo que no sea de este formato se rechaza
    con su motivo.
    """
    from multiagentg.infrastructure import doctor

    estado = Path(args.state_dir) if args.state_dir else doctor.default_state_dir()
    conversaciones = estado / "conversations"
    # El vendido en el path, como en `mag server`: con él, la importación valida
    # además con los modelos del servidor, que son los que deciden si lo
    # importado se carga.
    vendor = _vendor_dir()
    if vendor is not None and str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))

    from multiagentg.infrastructure.agent_server import exportacion

    try:
        if args.conversacion_cmd == "export":
            documento = exportacion.exportar(conversaciones, args.id)
            salida = args.salida or Path(f"conversacion-{documento['id']}.json")
            if salida.parent and not salida.parent.exists():
                salida.parent.mkdir(parents=True, exist_ok=True)
            salida.write_text(
                json.dumps(documento, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            stream.write(
                f"exportada {documento['id']} a {salida} "
                f"({len(documento['eventos'])} eventos, sin secretos).\n"
            )
            return 0
        if args.conversacion_cmd == "import":
            documento = exportacion.leer_fichero(args.fichero)
            carpeta = exportacion.importar(conversaciones, documento)
            stream.write(
                f"importada {carpeta} en {conversaciones} "
                f"({len(documento['eventos'])} eventos).\n"
            )
            return 0
    except exportacion.ErrorDeFormato as e:
        stream.write(f"Error: {e}\n")
        return 1
    except OSError as e:
        stream.write(f"Error: {e}\n")
        return 1
    stream.write("uso: mag conversacion {export,import}\n")
    return 1


#: `mag debug <kind>` and the route that captures it.
_DEBUG_ROUTES = {
    "heap": "/api/debug/heap-dump",
    "cpu": "/api/debug/cpu-profile",
}


def _run_debug(args: argparse.Namespace, stream) -> int:
    """Ask the running server for one aggregate capture. It starts no server.

    The session token is taken out of this process's environment and travels only
    in the header. The path printed is a file of the server's machine: nothing
    is downloaded.
    """
    import httpx

    from multiagentg.infrastructure.agent_server.tui_client import (
        SinToken,
        asegurar_loopback,
        token_de_entorno,
    )

    try:
        base = asegurar_loopback(args.server)
        token = token_de_entorno()
    except (ValueError, SinToken) as e:
        sys.stderr.write(f"Error: {e}\n")
        return 1
    query = {} if args.directory is None else {"directory": args.directory}
    try:
        answer = httpx.post(
            base + _DEBUG_ROUTES[args.debug_cmd],
            params=query,
            headers={"Authorization": f"Bearer {token}"},
            timeout=120,
            trust_env=False,
        )
        body = answer.json()
        if answer.status_code != 200:
            detail = body["detail"]
            sys.stderr.write(f"Error {answer.status_code}: {detail}\n")
            return 1
        result = {"path": body["path"], "format": body["format"]}
    except httpx.HTTPError, ValueError, KeyError, TypeError:
        sys.stderr.write("Error: el servidor local no contestó como se esperaba\n")
        return 1
    stream.write(json.dumps(result, separators=(",", ":")) + "\n")
    return 0


def _run_logs(args: argparse.Namespace, stream) -> int:
    """Registros de la bitácora por arranque (B-22), filtrados por arranque y
    por ámbito; la exportación no lleva ninguna credencial.

    Se lee con el propio `bitacora`, no con un lector paralelo: `registros`
    devuelve sus líneas JSON ya parseadas y `exportar` enmascara cada línea
    antes de escribir el zip. La consulta enseña lo que el fichero local ya
    tiene; lo que sale de la máquina es la exportación, y eso va enmascarado.
    """
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.diagnostics import publish
    from multiagentg.infrastructure.logs import bitacora

    base = Path(args.state_dir) if args.state_dir else doctor.default_state_dir()
    arranques = bitacora.arranques(base)
    if args.run and args.run not in arranques:
        lista = ", ".join(arranques) if arranques else "(ninguno)"
        stream.write(f"arranque {args.run} no existe. Arranques: {lista}\n")
        return 1
    if args.logs_cmd == "export":
        destino = Path(args.destino)
        try:
            bitacora.exportar(base, destino, runs=[args.run] if args.run else None)
            with zipfile.ZipFile(destino) as zip:
                manifiesto = json.loads(zip.read("manifest.json"))
        except publish.Collision:
            stream.write(f"Error: {destino} ya existe; no se sobrescribe.\n")
            return 1
        except OSError as e:
            stream.write(f"Error: {e}\n")
            return 1
        stream.write(
            f"diagnóstico en {destino}: {len(manifiesto['arranques'])} arranques, "
            f"{manifiesto['lineas_enmascaradas']} líneas enmascaradas.\n"
        )
        return 0
    if not arranques:
        stream.write(f"sin arranques en {base / 'logs'}.\n")
        return 1
    run = args.run or arranques[-1]
    ambito = args.ambito or None
    registros = bitacora.registros(base / "logs" / run, ambito)
    if not registros:
        ambitos = ", ".join(sorted(p.stem for p in (base / "logs" / run).glob("*.log")))
        detalle = f" en el ámbito '{ambito}'" if ambito else ""
        pista = f" Ámbitos: {ambitos}" if ambitos else ""
        stream.write(f"sin registros de {run}{detalle}.{pista}\n")
        return 1
    if args.lineas > 0:
        registros = registros[-args.lineas :]
    for registro in registros:
        extra = registro.get("extra") or {}
        cola_extra = f" {json.dumps(extra, ensure_ascii=False)}" if extra else ""
        stream.write(
            f"{registro.get('ts', '')} [{registro.get('ambito', '')}] "
            f"{registro.get('mensaje', '')}{cola_extra}\n"
        )
    max_bytes, max_dias = bitacora.limites()
    stream.write(
        f"-- {len(registros)} registros de {run} · retención: "
        f"{max_bytes / 1024 / 1024:g} MiB por fichero, {max_dias} días por "
        "arranque\n"
    )
    return 0


class ErrorStats(RuntimeError):
    """The `/v1` accounting could not be read, with its reason and no secret.

    The session token travels only in the request header, so none of these
    messages carries it: not its value, not a hint of it.
    """


@dataclass(slots=True)
class _Cuenta:
    """What is being summed for a group of calls (one model).

    The same rule as the accumulator of `UsoV1`: a token field nobody counted
    does not appear, and money is None while no call of the group has a price.
    No sum of money is invented from a model name.
    """

    llamadas: int = 0
    tokens: dict[str, int] = field(default_factory=dict)
    dinero: float = 0.0
    con_precio: int = 0

    def sumar(self, tokens: Mapping[str, int], dinero: float | None) -> None:
        self.llamadas += 1
        for campo, valor in tokens.items():
            self.tokens[campo] = self.tokens.get(campo, 0) + valor
        if dinero is not None:
            self.dinero += dinero
            self.con_precio += 1

    def fila(self) -> dict[str, object]:
        """The count as it is read, with the same shape as the accumulators."""
        return {
            "llamadas": self.llamadas,
            "tokens": dict(self.tokens),
            "dinero": round(self.dinero, 6) if self.con_precio else None,
            "llamadas_con_precio": self.con_precio,
        }


def _entero(valor: object) -> int:
    """The published integer, or 0. A boolean is not a counted number."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        return 0
    return valor


def _flotante(valor: object) -> float | None:
    """The published number, or None. What is not a number is not converted."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def _tokens_publicados(valor: object) -> dict[str, int]:
    """The counted tokens of a published payload, field by field.

    A field that is not an integer is not counted: what the provider did not
    count arrives absent and stays absent here, neither a zero nor an invented
    sum.
    """
    if not isinstance(valor, Mapping):
        return {}
    return {
        str(campo): entero
        for campo, entero in valor.items()
        if isinstance(entero, int) and not isinstance(entero, bool)
    }


def _acumulado_publicado(valor: object) -> dict[str, object]:
    """A published accumulator (per profile, or the total), read with its shape.

    Nothing is recalculated: these are the figures the server already summed.
    The only thing done here is giving them one shape so they can be shown
    together.
    """
    if not isinstance(valor, Mapping):
        return {"llamadas": 0, "tokens": {}, "dinero": None, "llamadas_con_precio": 0}
    return {
        "llamadas": _entero(valor.get("llamadas")),
        "tokens": _tokens_publicados(valor.get("tokens")),
        "dinero": _flotante(valor.get("dinero")),
        "llamadas_con_precio": _entero(valor.get("llamadas_con_precio")),
    }


@dataclass(frozen=True, slots=True)
class _Fila:
    """A kept call, read as it is: day, person, agent and model.

    Nothing is calculated here: these are the fields the call publishes, and
    what it does not publish is absent. An identity nobody declared reads as
    `(sin identidad)` instead of being invented, and an instant nobody left
    reads as `None` instead of being moved to today —a row with an invented
    date would claim a day nobody answered on.
    """

    dia: str
    persona: str
    agente: str
    modelo: str
    tokens: dict[str, int]
    dinero: float | None
    momento: datetime | None


def _identidad(llamada: Mapping[str, object], campo: str, vacio: str) -> str:
    """The identity the call publishes for `campo`, or the marker when empty."""
    valor = str(llamada.get(campo) or "").strip()
    return valor or vacio


def _momento_publicado(valor: object) -> datetime | None:
    """The published instant, in UTC, or None when it is not there.

    `Llamada` carries the moment as ISO 8601 with its offset (B-36), written
    by `datetime.isoformat()` on a UTC instant. An instant without an offset
    is read as UTC —the accounting's own calendar—, and a value that cannot be
    read at all is None: the row then has no day, which is said instead of
    being placed in one.
    """
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        leido = datetime.fromisoformat(valor.strip())
    except ValueError:
        return None
    if leido.tzinfo is None:
        return leido.replace(tzinfo=UTC)
    return leido.astimezone(UTC)


def _filas_del_registro(
    contabilidad: Mapping[str, object],
    filtro: str = "",
    desde: datetime | None = None,
) -> list[_Fila]:
    """The kept calls as rows, with the profile filter and the range applied.

    The registry is the only place where each call's day, identities and model
    are left, so every registry view of the report is read from here and from
    nowhere else. `desde` is the start of the range; a range is a question
    about the KEPT calls —the registry holds the last ones, not all of them—,
    which is why the report says which is which.
    """
    filas: list[_Fila] = []
    registro = contabilidad.get("llamadas")
    if not isinstance(registro, list):
        return filas
    for llamada in registro:
        if not isinstance(llamada, Mapping):
            continue
        if filtro and str(llamada.get("perfil") or "") != filtro:
            continue
        momento = _momento_publicado(llamada.get("momento"))
        if desde is not None and (momento is None or momento < desde):
            continue
        filas.append(
            _Fila(
                dia=momento.date().isoformat() if momento is not None else "",
                persona=_identidad(llamada, "persona", "(sin identidad)"),
                agente=_identidad(llamada, "agente", "(sin agente)"),
                modelo=str(llamada.get("modelo") or "(sin modelo)"),
                tokens=_tokens_publicados(llamada.get("tokens")),
                dinero=_flotante(llamada.get("dinero")),
                momento=momento,
            )
        )
    return filas


def _resumen_de_uso(
    contabilidad: Mapping[str, object],
    perfil: str = "",
    dias: int | None = None,
    ahora: datetime | None = None,
) -> dict[str, object]:
    """The readable summary of the `/v1` accounting, recalculating nothing.

    `perfiles` and `totales` are the accumulators the server publishes as they
    are. Every registry view —by model, by day and by person— is read from the
    call registry, the only place where each call's day, identities and model
    are left; that registry keeps a bounded number of calls, so when more were
    counted than kept, the summary says it: the model rows sum the kept ones
    and the accumulators are of all the counted ones. The price is not looked
    up here: it arrives with each call, and without it the money is None.

    `dias` is the range report: 7, 30 or 90 days ending now. It filters the
    registry rows by the instant each call was answered (`Llamada.momento`,
    B-36); the accumulators and the totals keep being of everything counted
    since the server started, because that is what they are. A row with no
    instant cannot be placed in a range and is left out of one, which is
    counted and said instead of being moved to "today" —and it is counted over
    the whole registry, not over the range, because a call with no instant is
    not a call that fell outside the range.
    """
    filtro = perfil.strip()
    desde = _desde_de_rango(dias, ahora)
    guardadas = 0
    por_modelo: dict[str, _Cuenta] = {}
    por_dia: dict[str, _Cuenta] = {}
    por_persona: dict[tuple[str, str], _Cuenta] = {}
    sin_fecha = sum(
        1
        for fila in _filas_del_registro(contabilidad, filtro=filtro)
        if fila.momento is None
    )
    for fila in _filas_del_registro(contabilidad, filtro=filtro, desde=desde):
        guardadas += 1
        por_modelo.setdefault(fila.modelo, _Cuenta()).sumar(fila.tokens, fila.dinero)
        if fila.dia:
            por_dia.setdefault(fila.dia, _Cuenta()).sumar(fila.tokens, fila.dinero)
            clave = (fila.persona, fila.agente)
            por_persona.setdefault(clave, _Cuenta()).sumar(fila.tokens, fila.dinero)
    # Most calls first, and the name at a tie: this is a spending report. The
    # days read as a calendar, so they are not reordered by size.
    orden = sorted(por_modelo, key=lambda m: (-por_modelo[m].llamadas, m))
    orden_dias = sorted(por_dia)
    orden_personas = sorted(por_persona, key=lambda c: (-por_persona[c].llamadas, c))

    perfiles: list[dict[str, object]] = []
    publicados = contabilidad.get("perfiles")
    if isinstance(publicados, Mapping):
        for nombre in sorted(publicados):
            if filtro and str(nombre) != filtro:
                continue
            fila = _acumulado_publicado(publicados[nombre])
            fila["perfil"] = str(nombre)
            ultimo = publicados[nombre]
            fila["ultimo_modelo"] = (
                str(ultimo.get("ultimo_modelo"))
                if isinstance(ultimo, Mapping) and ultimo.get("ultimo_modelo")
                else ""
            )
            perfiles.append(fila)

    tope = contabilidad.get("tope")
    # With a filter, the total of the report is the chosen profile's: showing
    # the global one beside a report of a single profile would say a figure
    # that is not the one being read.
    totales = (
        _acumulado_publicado(perfiles[0] if perfiles else None)
        if filtro
        else _acumulado_publicado(contabilidad.get("totales"))
    )
    return {
        "fuente": "/api/uso/v1",
        "filtros": {"perfil": filtro or None, "dias": dias},
        "tope": tope if isinstance(tope, int) and not isinstance(tope, bool) else None,
        "totales": totales,
        "perfiles": perfiles,
        "por_modelo": [{"modelo": m, **por_modelo[m].fila()} for m in orden],
        "por_dia": [{"dia": d, **por_dia[d].fila()} for d in orden_dias],
        "por_persona": [
            {
                "persona": persona,
                "agente": agente,
                **por_persona[(persona, agente)].fila(),
            }
            for persona, agente in orden_personas
        ],
        "llamadas_guardadas": guardadas,
        "rango": _rango_publicado(dias, desde),
        "llamadas_sin_fecha": sin_fecha,
    }


def _desde_de_rango(dias: int | None, ahora: datetime | None) -> datetime | None:
    """The start of the range, or None when the whole accounting is asked for."""
    if dias is None:
        return None
    momento = ahora or datetime.now(UTC)
    return momento - timedelta(days=dias)


def _rango_publicado(dias: int | None, desde: datetime | None) -> dict | None:
    """The range as it reads back: which days the rows are from, and until when."""
    if dias is None or desde is None:
        return None
    return {"dias": dias, "desde": desde.isoformat()}


def _texto_tokens(tokens: object) -> str:
    """The counted tokens in one line, with the name of each field."""
    if not isinstance(tokens, Mapping) or not tokens:
        return "sin tokens contados"
    return " ".join(
        f"{str(campo).removesuffix('_tokens')}={valor}"
        for campo, valor in tokens.items()
    )


def _texto_dinero(dinero: object) -> str:
    """The money, or "sin precio": never a zero where nobody declared a price."""
    valor = _flotante(dinero)
    if valor is None:
        return "sin precio"
    texto = f"{valor:.6f}".rstrip("0").rstrip(".")
    return texto or "0"


def _texto_de_fila(
    nombre: str, fila: Mapping[str, object], extra: str = "", ancho: int = 26
) -> str:
    """One row of the report: who, how many calls, tokens and money."""
    llamadas = _entero(fila.get("llamadas"))
    cuerpo = f"{_texto_tokens(fila.get('tokens'))}  {_texto_dinero(fila.get('dinero'))}"
    con_precio = _entero(fila.get("llamadas_con_precio"))
    if con_precio:
        cuerpo += f" ({con_precio} con precio)"
    if extra:
        cuerpo += f" · {extra}"
    llamada = f"{llamadas} llamada{'' if llamadas == 1 else 's'}"
    if not nombre:
        return f"{llamada}  {cuerpo}"
    return f"{nombre:<{ancho}} {llamada:>13}  {cuerpo}"


def _filas(valor: object) -> list[Mapping[str, object]]:
    """The rows of a published list, without what is not shaped like a row."""
    if not isinstance(valor, list):
        return []
    return [fila for fila in valor if isinstance(fila, Mapping)]


def _guardadas_de(informe: Mapping[str, object]) -> int:
    """How many calls of the registry went into the summary (the filtered ones)."""
    return _entero(informe.get("llamadas_guardadas"))


def _imprimir_uso(informe: Mapping[str, object], url: str, stream) -> None:
    """The report as text: by day, by model, by person, per profile, totals."""
    filtros = informe.get("filtros")
    perfil = filtros.get("perfil") if isinstance(filtros, Mapping) else None
    filtro = str(perfil) if isinstance(perfil, str) else ""
    de_quien = f" del perfil «{filtro}»" if filtro else ""
    stream.write(f"mag stats — contabilidad de /v1 de {url} (vive en memoria)\n")
    rango = informe.get("rango")
    if isinstance(rango, Mapping):
        stream.write(
            f"rango: últimos {_entero(rango.get('dias'))} días "
            f"(desde {rango.get('desde', '')})\n"
        )
    tope = informe.get("tope")
    if isinstance(tope, int) and not isinstance(tope, bool):
        stream.write(
            f"tope: {tope} llamadas por perfil mientras el servidor vive "
            "(MAG_V1_MAX_LLAMADAS)\n"
        )

    filas_modelo = _filas(informe.get("por_modelo"))
    filas_perfil = _filas(informe.get("perfiles"))
    guardadas = _guardadas_de(informe)

    filas_dia = _filas(informe.get("por_dia"))
    if filas_dia:
        stream.write(f"por día{de_quien}:\n")
        for fila in filas_dia:
            stream.write(
                "  " + _texto_de_fila(str(fila.get("dia") or "-"), fila) + "\n"
            )
    else:
        stream.write("por día: sin llamadas guardadas con fecha\n")

    filas_persona = _filas(informe.get("por_persona"))
    if filas_persona:
        stream.write(f"por persona{de_quien}:\n")
        for fila in filas_persona:
            quien = f"{fila.get('persona') or '-'} / {fila.get('agente') or '-'}"
            stream.write("  " + _texto_de_fila(str(quien), fila) + "\n")
    else:
        stream.write("por persona: sin llamadas guardadas con identidad\n")

    if filas_modelo:
        stream.write(f"por modelo{de_quien}:\n")
        for fila in filas_modelo:
            stream.write(
                "  " + _texto_de_fila(str(fila.get("modelo") or "-"), fila) + "\n"
            )
    else:
        stream.write("por modelo: sin llamadas contadas todavía\n")

    if filas_perfil:
        stream.write(f"por perfil{de_quien}:\n")
        for fila in filas_perfil:
            ultimo = str(fila.get("ultimo_modelo") or "")
            extra = f"último modelo: {ultimo}" if ultimo else ""
            stream.write(
                "  "
                + _texto_de_fila(str(fila.get("perfil") or "-"), fila, extra)
                + "\n"
            )

    totales = informe.get("totales")
    contadas = _entero(totales.get("llamadas")) if isinstance(totales, Mapping) else 0
    if isinstance(totales, Mapping):
        stream.write("totales" + de_quien + ": " + _texto_de_fila("", totales) + "\n")

    stream.write("notas:\n")
    stream.write(
        "  - el dinero solo aparece donde un perfil declara su precio "
        "(`[profiles.price]`, o el de un modelo del perfil): sin precio se "
        "cuentan tokens y se dice.\n"
    )
    sin_fecha = _entero(informe.get("llamadas_sin_fecha"))
    if sin_fecha:
        stream.write(
            f"  - {sin_fecha} llamadas guardadas no llevan fecha ni identidad "
            "(las contó un servidor anterior a B-36, o quien las contó no las "
            "atribuyó a nadie): no se agrupan por día ni por persona, y no se "
            "les inventa ninguna de las dos cosas.\n"
        )
    if rango is not None:
        stream.write(
            "  - el rango se aplica al registro de llamadas, que guarda un "
            "número acotado de ellas: las filas son de las guardadas que caen "
            "dentro del rango; los acumulados y los totales son de todas las "
            "contadas desde que el servidor arrancó, y una llamada sin instante "
            "no cae en ningún día.\n"
        )
    elif guardadas < contadas:
        stream.write(
            f"  - el registro de llamadas de UsoV1 guarda un número acotado: las "
            f"{guardadas} guardadas son las que suman las filas por modelo, por "
            f"día y por persona; los acumulados y los totales son de las "
            f"{contadas} contadas.\n"
        )
    if guardadas == 0:
        stream.write(
            "  - la contabilidad vive en memoria mientras el servidor vive: "
            "reiniciarlo la reinicia, y sin llamadas por /v1 no hay nada que "
            "enseñar.\n"
        )


def _uso_de_v1(base_url: str, token: str) -> dict[str, object]:
    """GET /api/uso/v1 of the local server: the accounting as it is published.

    The same rules as `mag tui` (`tui_client`): loopback only, the session key in
    the header and never in the URL, no proxy environment variable in between.
    The token appears in no error message.
    """
    import httpx

    try:
        with httpx.Client(
            base_url=base_url,
            timeout=60.0,
            trust_env=False,
            headers={"authorization": f"Bearer {token}"},
        ) as cliente:
            respuesta = cliente.get("/api/uso/v1")
    except httpx.HTTPError as e:
        raise ErrorStats(
            f"el servidor {base_url} no respondió ({type(e).__name__}); la "
            "contabilidad de /v1 vive en el servidor (`mag server`), en memoria, "
            "y se reinicia con él"
        ) from e
    if respuesta.status_code != 200:
        raise ErrorStats(
            f"GET /api/uso/v1 respondió {respuesta.status_code}: "
            f"{respuesta.text.strip()[:200]}"
        )
    try:
        datos = respuesta.json()
    except ValueError as e:
        raise ErrorStats("GET /api/uso/v1 no devolvió un objeto JSON") from e
    if not isinstance(datos, dict):
        raise ErrorStats("GET /api/uso/v1 no devolvió un objeto")
    return datos


def _lectura_de_stats(url: str):
    """Who reads the accounting: loopback and session key, like `mag tui`.

    It returns the reader already assembled, so a test can hand its own in its
    place (a fake transport that answers what the server answers).
    """
    from multiagentg.infrastructure.agent_server import tui_client

    try:
        token = tui_client.token_de_entorno(os.environ)
    except tui_client.SinToken as e:
        raise ErrorStats(str(e)) from e
    try:
        base = tui_client.asegurar_loopback(url)
    except ValueError as e:
        raise ErrorStats(str(e)) from e

    def leer() -> dict[str, object]:
        return _uso_de_v1(base, token)

    return leer


#: The day ranges the report can be asked for, in days. A range is not a free
#: number on purpose: the CSV reads the call registry, which is bounded, and a
#: range someone invents is a report nobody asked for. The three are the ones
#: the deep audit (B-36) names.
DIAS_DEL_INFORME = (7, 30, 90)

#: The counted token fields, in the order the CSV writes them. A field nobody
#: counted is an empty cell: an empty cell means "the provider said nothing",
#: and a zero in its place would read as "the provider counted zero" —the same
#: rule the accumulator of `UsoV1` applies (`CAMPOS_DE_TOKENS`).
CAMPOS_DEL_CSV = (
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
)

#: The CSV columns: the grain of the report —one row per day, person, agent and
#: model— and exactly what the accounting counted for them.
CABECERA_DEL_CSV = (
    "dia",
    "persona",
    "agente",
    "modelo",
    "llamadas",
    *CAMPOS_DEL_CSV,
    "dinero_usd",
    "llamadas_con_precio",
)

#: What the `/v1` accounting does not record, with the proof of where it shows.
_SIN_PROYECTO = (
    "la contabilidad de /v1 no une cada llamada a un proyecto: GET /api/uso/v1 "
    "publica `tope`, `perfiles`, `llamadas` y `totales`, y cada llamada guardada "
    "(`infrastructure/agent_server/uso_v1.py`, `Llamada`) lleva perfil, modelo, "
    "tokens, dinero, el instante de la respuesta y las identidades de su "
    "dinero. Los proyectos registrados se listan en otra ruta "
    "(GET /api/projects) y no están unidos a la contabilidad, así que no hay "
    "filtro por proyecto que aplicar."
)


def _filas_csv(filas: list[_Fila]) -> list[list[str]]:
    """The CSV rows: one per day, person, agent and model, sorted by that key.

    The grain is the one the report asks for (B-36): a row per day, person,
    agent and model, with the sum of the calls of that group —the same sum the
    per-model rows show, at a finer key. A group with no counted field leaves
    the cell empty, and a group with no priced call leaves the money empty:
    an empty cell is "nobody counted that", and a zero would be a number.
    """
    grupos: dict[tuple[str, str, str, str], _Cuenta] = {}
    for fila in filas:
        if not fila.dia:
            # Without an instant the call has no day to sit in, and a day is
            # not invented for it.
            continue
        clave = (fila.dia, fila.persona, fila.agente, fila.modelo)
        grupos.setdefault(clave, _Cuenta()).sumar(fila.tokens, fila.dinero)
    salida: list[list[str]] = []
    for clave in sorted(grupos):
        cuenta = grupos[clave]
        carga = cuenta.fila()
        tokens = carga.get("tokens")
        contados = tokens if isinstance(tokens, Mapping) else {}
        dinero = carga.get("dinero")
        # One cell per column of the header, counted or empty: the columns do
        # not move, so a spreadsheet reads the same name in every row.
        celdas = [
            str(contados[campo]) if campo in contados else ""
            for campo in CAMPOS_DEL_CSV
        ]
        salida.append(
            [
                *clave,
                str(_entero(carga.get("llamadas"))),
                *celdas,
                "" if not isinstance(dinero, float) else f"{dinero:.6f}",
                str(_entero(carga.get("llamadas_con_precio"))),
            ]
        )
    return salida


def _texto_csv(filas: list[_Fila]) -> str:
    """The CSV text: header plus one row per group, with CRLF line endings."""
    buffer = io.StringIO(newline="")
    escritor = csv.writer(buffer)
    escritor.writerow(CABECERA_DEL_CSV)
    for fila in _filas_csv(filas):
        escritor.writerow(fila)
    return buffer.getvalue()


def _escribir_csv(texto: str, destino: Path, stream) -> int:
    """The CSV goes to one local file (or to stdout), and nowhere else.

    Before a byte is written the whole text goes through
    `domain.secretos.hallazgos`, the same rule the log export applies: a CSV
    never carries a credential, so if one were seen the file is not written and
    the kinds are said, never the value. The generating itself opens no socket:
    the figures came from the local server read and the CSV is written with the
    standard library on this machine.
    """
    from multiagentg.domain.secretos import hallazgos

    vistos = hallazgos(texto)
    if vistos:
        stream.write(
            "Error: el CSV lleva una credencial ("
            + ", ".join(vistos)
            + "): no se escribe ningún fichero.\n"
        )
        return 1
    if str(destino) == "-":
        stream.write(texto)
        return 0
    try:
        destino.write_text(texto, encoding="utf-8", newline="")
    except OSError as e:
        stream.write(f"Error: {e}\n")
        return 1
    filas = texto.count("\r\n") - 1
    stream.write(f"CSV escrito en {destino}: {filas} filas de uso.\n")
    return 0


def _run_stats(
    args: argparse.Namespace, stream, lectura=None, ahora: datetime | None = None
) -> int:
    """`mag stats`: what the `/v1` gate answered, by day, model, person and
    profile.

    The figures are the ones `GET /api/uso/v1` publishes: the per-profile
    accumulators and the totals are read as they are, and the per-day,
    per-person and per-model rows are the sum of the call registry —the only
    place where each call's day, identities and model are left (`Llamada`,
    B-36). Nothing is recalculated and nothing is invented: what the accounting
    does not have, this report does not have.

    `--dias` (7, 30 or 90) filters the registry by the instant each call was
    answered, which is a question about the calls the registry still keeps.
    `--csv` writes the report to one local file (or to stdout with `-`) as a
    row per day, person, agent and model: the CSV is generated and read on
    this machine, with the standard library, and its text goes through
    `domain.secretos.hallazgos` before anything is written.
    """
    if args.csv is not None and args.json:
        stream.write(
            "Error: --csv y --json no se combinan: el CSV se escribe en un "
            "fichero (o en la salida estándar con '-') y la línea JSON es el "
            "resumen. Pide uno de los dos.\n"
        )
        return 2
    if args.proyecto:
        stream.write(f"Error: --proyecto no se puede aplicar: {_SIN_PROYECTO}\n")
        return 2
    try:
        leer = lectura if lectura is not None else _lectura_de_stats(args.url)
        contabilidad = leer()
    except ErrorStats as e:
        stream.write(f"Error: {e}\n")
        return 1
    informe = _resumen_de_uso(
        contabilidad, perfil=args.perfil, dias=args.dias, ahora=ahora
    )
    if args.csv is not None:
        filas = _filas_del_registro(
            contabilidad,
            filtro=args.perfil.strip(),
            desde=_desde_de_rango(args.dias, ahora),
        )
        return _escribir_csv(_texto_csv(filas), args.csv, stream)
    if args.json:
        stream.write(json.dumps(informe, ensure_ascii=False) + "\n")
        return 0
    _imprimir_uso(informe, args.url, stream)
    return 0


class ErrorApi(RuntimeError):
    """An API command error whose message is safe to show without a traceback."""


@dataclass(frozen=True)
class _OperacionApi:
    """The wire contract of one operation id from the server's own schema."""

    metodo: str
    ruta: str
    parametros: tuple[Mapping[str, object], ...]


#: Every HTTP method OpenAPI allows below a path item. The other path-item fields
#: (`summary`, `parameters`, `$ref`, ...) are not operations.
_METODOS_API = ("get", "put", "post", "delete", "options", "head", "patch", "trace")

#: A real deadline for both discovery and invocation: a CLI call never waits forever.
PLAZO_API_S = 5.0


def _operaciones_del_esquema(esquema: object) -> dict[str, _OperacionApi]:
    """Index the operation ids published by one OpenAPI document.

    There is deliberately no fallback catalog: if the running server adds,
    removes or renames an operation, this command sees exactly that change.
    """
    if not isinstance(esquema, Mapping):
        raise ErrorApi("GET /openapi.json no devolvió un objeto JSON")
    rutas = esquema.get("paths")
    if not isinstance(rutas, Mapping):
        raise ErrorApi("GET /openapi.json no publica un objeto `paths`")
    operaciones: dict[str, _OperacionApi] = {}
    for ruta, elemento in rutas.items():
        if not isinstance(ruta, str) or not isinstance(elemento, Mapping):
            continue
        comunes = elemento.get("parameters", [])
        for metodo in _METODOS_API:
            definicion = elemento.get(metodo)
            if not isinstance(definicion, Mapping):
                continue
            identificador = definicion.get("operationId")
            if not isinstance(identificador, str) or not identificador:
                continue
            propios = definicion.get("parameters", [])
            parametros = [
                *(comunes if isinstance(comunes, list) else []),
                *(propios if isinstance(propios, list) else []),
            ]
            operaciones[identificador] = _OperacionApi(
                metodo=metodo.upper(),
                ruta=ruta,
                parametros=tuple(
                    parametro
                    for parametro in parametros
                    if isinstance(parametro, Mapping)
                ),
            )
    return {clave: operaciones[clave] for clave in sorted(operaciones)}


def _pares_de_api(
    valores: Sequence[str], separador: str, opcion: str
) -> dict[str, str]:
    """Parse repeatable CLI values without discarding separators in the value."""
    pares: dict[str, str] = {}
    for valor in valores:
        clave, encontrado, contenido = valor.partition(separador)
        clave = clave.strip()
        if not encontrado or not clave:
            raise ErrorApi(
                f"{opcion} ha de llevar la forma {opcion} {separador.join(['k', 'v'])}"
            )
        pares[clave] = contenido.strip()
    return pares


def _cuerpo_de_api(texto: str | None) -> tuple[bool, object]:
    """Decode --data, preserving the difference between no body and JSON null."""
    if texto is None:
        return False, None
    try:
        return True, json.loads(texto)
    except ValueError as e:
        raise ErrorApi(f"--data no es JSON válido: {e}") from e


def _detalle_de_api(respuesta) -> str:
    """Return the server's own detail, whether it is text, an object or a list."""
    try:
        cuerpo = respuesta.json()
    except ValueError:
        return respuesta.text.strip()[:500] or f"HTTP {respuesta.status_code}"
    detalle = cuerpo.get("detail", cuerpo) if isinstance(cuerpo, Mapping) else cuerpo
    if isinstance(detalle, str):
        return detalle[:500]
    return json.dumps(detalle, ensure_ascii=False)[:500]


def _asegurar_respuesta_api(respuesta, metodo: str, ruta: str) -> None:
    """Accept every 2xx status and turn every other status into a concise error."""
    if 200 <= respuesta.status_code < 300:
        return
    raise ErrorApi(
        f"{metodo} {ruta} respondió {respuesta.status_code}: "
        f"{_detalle_de_api(respuesta)}"
    )


def _run_api(args: argparse.Namespace, stream) -> int:
    """Discover and call one operation of the already running local server.

    Discovery and invocation share the session key in both headers accepted by
    the server. Only loopback is admitted (ADR 0002), proxies are ignored and a
    finite timeout covers both requests. A successful response body is written
    verbatim; errors carry the server's detail rather than a traceback.
    """
    import httpx

    from multiagentg.infrastructure.agent_server import tui_client

    try:
        base = tui_client.asegurar_loopback(args.url)
        token = tui_client.token_de_entorno(os.environ)
        parametros = _pares_de_api(args.param, "=", "--param")
        cabeceras = _pares_de_api(args.header, ":", "--header")
        con_cuerpo, cuerpo = _cuerpo_de_api(args.data)
    except (ValueError, tui_client.SinToken, ErrorApi) as e:
        stream.write(f"Error: {e}\n")
        return 1

    try:
        with httpx.Client(
            base_url=base,
            timeout=PLAZO_API_S,
            trust_env=False,
            headers={
                "authorization": f"Bearer {token}",
                tui_client.HEADER_CLAVE: token,
            },
        ) as cliente:
            try:
                respuesta = cliente.get("/openapi.json")
            except httpx.HTTPError as e:
                raise ErrorApi(
                    f"el servidor {base} no respondió ({type(e).__name__}); "
                    f"comprueba que `mag server` está en marcha y vuelve a "
                    f"intentarlo (plazo {PLAZO_API_S:g} s)"
                ) from e
            _asegurar_respuesta_api(respuesta, "GET", "/openapi.json")
            try:
                esquema = respuesta.json()
            except ValueError as e:
                raise ErrorApi("GET /openapi.json no devolvió JSON válido") from e
            operaciones = _operaciones_del_esquema(esquema)
            if args.listar or not args.operacion:
                for identificador, operacion in operaciones.items():
                    stream.write(
                        f"{identificador}\t{operacion.metodo} {operacion.ruta}\n"
                    )
                return 0

            operacion = operaciones.get(args.operacion)
            if operacion is None:
                stream.write(f"Error: operation id desconocido «{args.operacion}».")
                cercanos = difflib.get_close_matches(
                    args.operacion, list(operaciones), n=5, cutoff=0.0
                )
                if cercanos:
                    stream.write(" Los más parecidos:\n")
                    for cercano in cercanos:
                        stream.write(f"  {cercano}\n")
                else:
                    stream.write(" El servidor no publica operation ids.\n")
                return 1

            de_ruta = {
                str(parametro.get("name"))
                for parametro in operacion.parametros
                if parametro.get("in") == "path" and parametro.get("name")
            }
            faltantes = sorted(de_ruta - parametros.keys())
            if faltantes:
                raise ErrorApi(
                    "faltan parámetros de ruta: "
                    + ", ".join(f"--param {nombre}=..." for nombre in faltantes)
                )
            ruta = operacion.ruta
            for nombre in de_ruta:
                ruta = ruta.replace(
                    "{" + nombre + "}", quote(parametros[nombre], safe="")
                )
            query = {
                nombre: valor
                for nombre, valor in parametros.items()
                if nombre not in de_ruta
            }
            try:
                if con_cuerpo:
                    respuesta = cliente.request(
                        operacion.metodo,
                        ruta,
                        params=query,
                        headers=cabeceras,
                        json=cuerpo,
                    )
                else:
                    respuesta = cliente.request(
                        operacion.metodo,
                        ruta,
                        params=query,
                        headers=cabeceras,
                    )
            except httpx.HTTPError as e:
                raise ErrorApi(
                    f"{operacion.metodo} {ruta} no obtuvo respuesta "
                    f"({type(e).__name__}); comprueba que `mag server` está en "
                    f"marcha y vuelve a intentarlo (plazo {PLAZO_API_S:g} s)"
                ) from e
            _asegurar_respuesta_api(respuesta, operacion.metodo, operacion.ruta)
            stream.write(respuesta.text)
            return 0
    except ErrorApi as e:
        stream.write(f"Error: {e}\n")
        return 1


def _rechazar_token_en_argv(flag: str) -> int:
    # P-092: el token dejó de admitirse por la línea de órdenes, y P-075 lo
    # sacó además del disco y del entorno. Se contesta por dónde va el
    # secreto en lugar de un "unrecognized arguments" pelado.
    sys.stdout.write(
        f"Error: {flag!r} no se admite: el token de sesión viaja solo por "
        "el canal privado, una tubería en la entrada estándar con un marco "
        "`mag-canal-v1` (`infrastructure/canal_token.py`), que es como lo "
        "entrega la ventana del producto.\n"
    )
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    from multiagentg.infrastructure.managed_config import ManagedConfigError

    try:
        return _ejecutar(argv)
    except ManagedConfigError as e:
        sys.stderr.write(f"Error: system configuration: {e}\n")
        return 1


def _ejecutar(argv: Sequence[str] | None) -> int:
    crudos = list(sys.argv[1:] if argv is None else argv)
    if crudos[:1] == ["server"]:
        retirado = next(
            (
                argumento
                for argumento in crudos[1:]
                if argumento == "--auth-token" or argumento.startswith("--auth-token=")
            ),
            None,
        )
        if retirado is not None:
            # The server subparsers would otherwise consume the flag's value as
            # a knob and exit before the private-channel guardian can answer.
            return _rechazar_token_en_argv(retirado)
    parser = build_parser()
    args, extra = parser.parse_known_args(crudos)
    if extra and getattr(args, "command", "") == "server":
        return _rechazar_token_en_argv(extra[0])
    if extra:
        parser.error(f"unrecognized arguments: {' '.join(extra)}")

    if args.command == "version":
        _print_version(args.verbose, sys.stdout)
        return 0
    if args.command == "doctor":
        return _print_doctor(args, sys.stdout)
    if args.command == "server":
        if getattr(args, "server_cmd", ""):
            return _run_server_knobs(args, sys.stdout)
        return _run_server(args, sys.stdout, emparejar=args.pair)
    if args.command == "service":
        return _run_service(args)
    if args.command == "pair":
        return _run_server(args, sys.stdout, emparejar=True)
    if args.command == "install-agent":
        return _run_install_agent(args, sys.stdout)
    if args.command == "uninstall":
        return _run_uninstall(args, sys.stdout)
    if args.command == "bench":
        return _run_bench(args, sys.stdout)
    if args.command == "ladder":
        return _run_ladder(args, sys.stdout)
    if args.command == "health":
        return _run_health(args, sys.stdout)
    if args.command == "reset":
        return _run_reset(args, sys.stdout)
    if args.command == "capas":
        return _run_layers(args, sys.stdout)
    if args.command == "loop-post-pr":
        return _run_loop_postpr(args, sys.stdout)
    if args.command == "brain":
        return _run_brain(args, sys.stdout)
    if args.command == "cerebro":
        return _run_cerebro(args, sys.stdout)
    if args.command == "claves":
        return _run_claves(args, sys.stdout)
    if args.command == "comando":
        return _run_comando(args, sys.stdout)
    if args.command == "carpeta":
        return _run_carpeta(args, sys.stdout)
    if args.command == "run":
        return _run_headless(args, sys.stdout)
    if args.command == "acp":
        return _run_acp(args, sys.stdout)
    if args.command == "tui":
        return _run_tui(args, sys.stdout)
    if args.command == "deshacer":
        return _run_deshacer(args, sys.stdout)
    if args.command == "formato":
        return _run_formato(args, sys.stdout)
    if args.command == "env":
        return _run_env(args, sys.stdout)
    if args.command == "secreto":
        return _run_secreto(args, sys.stdout)
    if args.command == "mcp":
        return _run_mcp(args, sys.stdout)
    if args.command == "plugins-terminal":
        return _run_plugins_terminal(args, sys.stdout)
    if args.command == "plugin":
        return _run_plugin(args, sys.stdout)
    if args.command == "conversacion":
        return _run_conversacion(args, sys.stdout)
    if args.command == "logs":
        return _run_logs(args, sys.stdout)
    if args.command == "stats":
        return _run_stats(args, sys.stdout)
    if args.command == "api":
        return _run_api(args, sys.stdout)
    if args.command == "debug":
        return _run_debug(args, sys.stdout)

    parser.print_help(sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
