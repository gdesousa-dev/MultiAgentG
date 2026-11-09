"""Verificación reproducible de MultiAgentG.

Cada comprobación termina en uno de tres estados:

- OK: se ejecutó y cumple.
- FALLO: se ejecutó y no cumple.
- NO VERIFICADO: no se pudo ejecutar aquí (falta una credencial, un servicio o
  código que la haga posible). Se dice con su motivo; nunca cuenta como OK.

Uso:
    python scripts/verify.py [--rapido] [--estricto] [--listar]

    --rapido    omite la suite completa de pytest (el resto se ejecuta)
    --estricto  trata NO VERIFICADO como fallo al calcular el código de salida
    --listar    imprime los nombres de las comprobaciones y sale

El servidor de las comprobaciones funcionales se arranca con estado, HOME y
directorio de trabajo temporales: no toca ~/.multiagentg ni ~/.openhands.
"""

import contextlib
import importlib.util
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
OK = "OK"
FALLO = "FALLO"
NO_VERIFICADO = "NO VERIFICADO"

#: The private channel's mark, as the server reads it
#: (`infrastructure/canal_token.py`). The session token travels in one frame of
#: this protocol through a pipe on the child's standard input, and the
#: environment is not a transport any more (P-075): any process of the same user
#: reads another's environment, and that is how the token used to leak.
CHANNEL_FRAME_MARK = "mag-canal-v1"
ESTADOS = (OK, FALLO, NO_VERIFICADO)

Resultado = tuple[str, str, str]
COMPROBACIONES: list[tuple[str, Callable[["Contexto"], tuple[str, str]]]] = []


def comprobacion(nombre: str):
    def registrar(funcion):
        COMPROBACIONES.append((nombre, funcion))
        return funcion

    return registrar


def imprimir(linea: str) -> None:
    """Imprime sin que un carácter que la consola no codifica tumbe el informe."""
    codificacion = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(
        linea.encode(codificacion, errors="replace").decode(
            codificacion, errors="replace"
        ),
        flush=True,
    )


def codigo_de_salida(resultados: list[Resultado], estricto: bool = False) -> int:
    """0 si nada falló (y, en estricto, nada quedó sin verificar); 1 si no."""
    for _nombre, estado, _detalle in resultados:
        if estado not in ESTADOS:
            raise ValueError(f"estado desconocido: {estado!r}")
    malos = {FALLO, NO_VERIFICADO} if estricto else {FALLO}
    return 1 if any(estado in malos for _n, estado, _d in resultados) else 0


# --- utilidades --------------------------------------------------------------


def _herramienta(nombre: str) -> str | None:
    """Ejecutable junto al intérprete (venv) o en PATH."""
    carpeta = Path(sys.executable).parent
    for candidato in (carpeta / f"{nombre}.exe", carpeta / nombre):
        if candidato.is_file():
            return str(candidato)
    return shutil.which(nombre)


def _entorno_base() -> dict[str, str]:
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(RAIZ / "src"), entorno.get("PYTHONPATH", "")])
    )
    return entorno


def _entorno_powershell() -> dict[str, str]:
    """Entorno de un `pwsh` hijo: PowerShell 7 manda telemetría salvo que
    POWERSHELL_TELEMETRY_OPTOUT valga 1 (P-074)."""
    return {**os.environ, "POWERSHELL_TELEMETRY_OPTOUT": "1"}


def channel_frame(token: str) -> bytes:
    """The frame the server reads once from the channel's pipe (P-075).

    The same bytes `infrastructure/canal_token.frame` writes: one UTF-8 line,
    marked, JSON. `approval` is left out, which is the same as empty: the server
    mints its own approval credential instead of reusing the session token.
    """
    carga = json.dumps({"token": token}, ensure_ascii=False, separators=(",", ":"))
    return f"{CHANNEL_FRAME_MARK} {carga}\n".encode()


def _ejecutar(comando: list[str], timeout: int = 300, **kwargs):
    return subprocess.run(
        comando,
        cwd=kwargs.pop("cwd", RAIZ),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=timeout,
        **kwargs,
    )


def _comando_de(nombre: str, *argumentos: str) -> list[str] | None:
    herramienta = _herramienta(nombre)
    return [herramienta, *argumentos] if herramienta else None


def _resultado_de_comando(comando: list[str] | None, timeout: int = 300, **kw):
    if comando is None:
        return NO_VERIFICADO, "herramienta no encontrada"
    try:
        salido = _ejecutar(comando, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        return FALLO, f"excedió {timeout}s"
    if salido.returncode == 0:
        return OK, ""
    cola = (salido.stdout + salido.stderr).strip().splitlines()[-3:]
    return FALLO, f"salida {salido.returncode}: " + " | ".join(cola)[:300]


class Servidor:
    """`mag server` aislado, con token propio y estado temporal."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mag-verify-"))
        self.token = secrets.token_urlsafe(32)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.puerto = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.puerto}"
        self.proceso = None
        self.entorno = _entorno_base()
        casa = self.tmp / "casa"
        casa.mkdir()
        self.entorno.update(
            MULTIAGENTG_HOME=str(self.tmp / "estado"),
            USERPROFILE=str(casa),
            HOME=str(casa),
        )

    def arrancar(self, espera: int = 120) -> tuple[bool, str]:
        self.proceso = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "multiagentg.presentation.cli",
                "server",
                "--port",
                str(self.puerto),
                "--data-dir",
                str(self.tmp / "estado" / "data"),
            ],
            cwd=self.tmp,
            env=self.entorno,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # P-075: the token comes in by the private channel —a pipe on the child's
        # standard input— and the channel is closed, which is what makes it
        # ephemeral. It no longer travels by the child's environment: an
        # `OSError` here means the child is already dead, and `arrancar` reports
        # that by finding no answer.
        with contextlib.suppress(OSError):
            assert self.proceso.stdin is not None
            self.proceso.stdin.write(channel_frame(self.token))
            self.proceso.stdin.flush()
            self.proceso.stdin.close()
        limite = time.monotonic() + espera
        inicio = time.monotonic()
        while time.monotonic() < limite:
            if self.proceso.poll() is not None:
                return False, f"terminó con salida {self.proceso.returncode}"
            estado, _ = self.pedir("GET", "/health", auth=None)
            if estado == 200:
                return True, f"puerto {self.puerto}, {time.monotonic() - inicio:.0f}s"
            time.sleep(1)
        return False, f"sin respuesta en {espera}s"

    def pedir(self, metodo, ruta, cuerpo=None, auth="bearer", cabeceras=None):
        cab = {"Content-Type": "application/json"}
        if auth == "bearer":
            cab["Authorization"] = f"Bearer {self.token}"
        elif auth == "sesion":
            cab["X-Session-API-Key"] = self.token
        cab.update(cabeceras or {})
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        peticion = urllib.request.Request(
            self.base + ruta, data=datos, method=metodo, headers=cab
        )
        try:
            with urllib.request.urlopen(peticion, timeout=120) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")
        except OSError as exc:
            return -1, repr(exc)

    def parar(self):
        if self.proceso and self.proceso.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(self.proceso.pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                )
            else:
                self.proceso.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proceso.wait(timeout=15)
        shutil.rmtree(self.tmp, ignore_errors=True)


class Contexto:
    """Estado compartido por las comprobaciones: el servidor se arranca una vez."""

    def __init__(self, rapido: bool):
        self.rapido = rapido
        self.servidor: Servidor | None = None
        self.arranque: tuple[bool, str] | None = None

    def con_servidor(self) -> Servidor | None:
        if self.servidor is None:
            self.servidor = Servidor()
            self.arranque = self.servidor.arrancar()
        return self.servidor if self.arranque and self.arranque[0] else None

    def cerrar(self):
        if self.servidor is not None:
            self.servidor.parar()


def _sin_servidor(ctx: Contexto) -> tuple[str, str]:
    return NO_VERIFICADO, "el servidor no arrancó (ver servidor_arranca)"


# --- puertas -----------------------------------------------------------------


@comprobacion("puertas_supresiones")
def _puertas_supresiones(ctx):
    # El patrón se arma por partes: el propio gate prohíbe estos literales en
    # cualquier .py, y este fichero no puede contenerlos enteros.
    patron = "|".join(
        (
            "# type" + ": ignore",
            "# ty" + ": ignore",
            "from __future__ " + "import annotations",
        )
    )
    salido = _ejecutar(["git", "grep", "-nE", patron, "--", "*.py", ":(exclude)vendor"])
    if salido.returncode == 1:
        return OK, ""
    return FALLO, salido.stdout.strip().splitlines()[0][:200] if salido.stdout else ""


@comprobacion("puertas_origenes")
def _puertas_origenes(ctx):
    return _resultado_de_comando(
        [sys.executable, str(RAIZ / "scripts" / "gate_origenes.py")]
    )


@comprobacion("puertas_formato")
def _puertas_formato(ctx):
    return _resultado_de_comando(_comando_de("ruff", "format", "--check", "."))


@comprobacion("puertas_lint")
def _puertas_lint(ctx):
    return _resultado_de_comando(_comando_de("ruff", "check", "."))


@comprobacion("puertas_ty")
def _puertas_ty(ctx):
    return _resultado_de_comando(
        _comando_de("ty", "check", "--python-platform", "linux")
    )


@comprobacion("puertas_capas")
def _puertas_capas(ctx):
    return _resultado_de_comando(
        [sys.executable, "-m", "multiagentg.presentation.cli", "capas", "--check"],
        env=_entorno_base(),
    )


@comprobacion("puertas_pytest")
def _puertas_pytest(ctx):
    if ctx.rapido:
        return NO_VERIFICADO, "omitida con --rapido"
    entorno = _entorno_base()
    ruff = _herramienta("ruff")
    if ruff:
        entorno["RUFF"] = ruff
        entorno["PATH"] = str(Path(ruff).parent) + os.pathsep + entorno["PATH"]
    return _resultado_de_comando(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/multiagentg",
            "tests/scripts",
            "-o",
            "addopts=",
            "-q",
            "--noconftest",
            "-p",
            "no:cacheprovider",
        ],
        timeout=1800,
        env=entorno,
    )


# --- servidor ----------------------------------------------------------------


@comprobacion("servidor_arranca")
def _servidor_arranca(ctx):
    servidor = ctx.con_servidor()
    if servidor is None:
        return FALLO, ctx.arranque[1] if ctx.arranque else ""
    return OK, ctx.arranque[1]


@comprobacion("auth_sin_token_es_401")
def _auth_sin_token(ctx):
    servidor = ctx.con_servidor()
    if servidor is None:
        return _sin_servidor(ctx)
    estado, _ = servidor.pedir("GET", "/v1/models", auth=None)
    return (OK, "") if estado == 401 else (FALLO, f"respondió {estado}")


@comprobacion("auth_origen_ajeno_es_403")
def _auth_origen_ajeno(ctx):
    servidor = ctx.con_servidor()
    if servidor is None:
        return _sin_servidor(ctx)
    estado, _ = servidor.pedir(
        "GET", "/v1/models", cabeceras={"Origin": "http://origen-ajeno.example"}
    )
    return (OK, "") if estado == 403 else (FALLO, f"respondió {estado}")


@comprobacion("vendor_disponible")
def _vendor_disponible(ctx):
    servidor = ctx.con_servidor()
    if servidor is None:
        return _sin_servidor(ctx)
    estado, cuerpo = servidor.pedir("GET", "/api/server_info")
    if estado != 200:
        return FALLO, f"/api/server_info respondió {estado}"
    if json.loads(cuerpo).get("vendor_available") is True:
        return OK, ""
    return FALLO, "el agente vendido no cargó (P-017: falta el subárbol MCP en el lock)"


@comprobacion("mcp_llamada_real")
def _mcp_llamada_real(ctx):
    servidor = ctx.con_servidor()
    if servidor is None:
        return _sin_servidor(ctx)
    if importlib.util.find_spec("fastmcp") is None:
        return NO_VERIFICADO, "fastmcp no está instalado para levantar el MCP de prueba"
    fixture = servidor.tmp / "mcp_sumar.py"
    fixture.write_text(
        "from fastmcp import FastMCP\n"
        "mcp = FastMCP('verify')\n\n"
        "@mcp.tool()\n"
        "def sumar(a: int, b: int) -> int:\n"
        "    return a + b\n\n"
        "if __name__ == '__main__':\n"
        "    mcp.run()\n",
        encoding="utf-8",
    )
    estado, cuerpo, fallo = _pedir_confirmando(
        servidor,
        "/api/mcp/test",
        {
            "name": "verify",
            "timeout": 60,
            "server": {
                "type": "stdio",
                "command": sys.executable,
                "args": [str(fixture)],
            },
            "tool_call": {"name": "sumar", "arguments": {"a": 2, "b": 40}},
        },
    )
    if fallo:
        return FALLO, fallo
    if estado != 200:
        return FALLO, f"/api/mcp/test respondió {estado}"
    datos = json.loads(cuerpo)
    if datos.get("ok") and datos.get("tool_result", {}).get("text") == "42":
        return OK, "descubrió `sumar` y devolvió 42"
    return FALLO, cuerpo[:200]


def _ejecutar_confirmando(servidor, comando: str, timeout: int):
    """Ejecuta por la ruta bash confirmando antes: (estado, cuerpo, motivo_de_fallo)."""
    peticion = {"command": comando, "cwd": str(servidor.tmp), "timeout": timeout}
    return _pedir_confirmando(servidor, "/api/bash/execute_bash_command", peticion)


def _pedir_confirmando(servidor, ruta: str, peticion: dict):
    """POST que lanza un proceso, confirmando antes: (estado, cuerpo, motivo_de_fallo).

    Con el modo por defecto (`preguntar`) la primera petición tiene que volver
    409 sin haber ejecutado nada; si ejecuta, la puerta no está cableada (P-021 en
    la ruta bash, P-040 en los servidores MCP stdio).
    """
    estado, cuerpo = servidor.pedir("POST", ruta, peticion, auth="sesion")
    if estado == 200:
        return estado, cuerpo, "ejecutó sin pedir confirmación con el modo preguntar"
    try:
        confirmacion = json.loads(cuerpo)["detail"]["confirmacion"]
    except ValueError, KeyError, TypeError:
        return estado, cuerpo, f"sin confirmación ni ejecución: {estado} {cuerpo[:120]}"
    aprobada, _ = servidor.pedir("POST", f"/api/confirmaciones/{confirmacion}")
    if aprobada != 200:
        return aprobada, "", f"no se pudo confirmar: {aprobada}"
    estado, cuerpo = servidor.pedir("POST", ruta, peticion, auth="sesion")
    return estado, cuerpo, ""


@comprobacion("shell_ejecuta_un_comando")
def _shell_ejecuta(ctx):
    servidor = ctx.con_servidor()
    if servidor is None:
        return _sin_servidor(ctx)
    estado, cuerpo, fallo = _ejecutar_confirmando(servidor, "echo verify-ok", 30)
    if fallo:
        return FALLO, fallo
    if estado == 200 and "verify-ok" in cuerpo:
        return OK, "no ejecutó hasta confirmar"
    return FALLO, f"respondió {estado}: {cuerpo[:160]}"


@comprobacion("powershell_ejecuta_un_comando")
def _powershell_ejecuta(ctx):
    if os.name != "nt":
        return NO_VERIFICADO, "solo aplica en Windows"
    servidor = ctx.con_servidor()
    if servidor is None:
        return _sin_servidor(ctx)
    estado, cuerpo, fallo = _ejecutar_confirmando(
        servidor, 'powershell -NoProfile -Command "Write-Output pwsh-ok"', 60
    )
    if fallo:
        return FALLO, fallo
    if estado == 200 and "pwsh-ok" in cuerpo:
        return OK, "no ejecutó hasta confirmar"
    return FALLO, f"respondió {estado}: {cuerpo[:160]}"


@comprobacion("chat_con_llm_local")
def _chat_llm_local(ctx):
    servidor = ctx.con_servidor()
    if servidor is None:
        return _sin_servidor(ctx)
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/v1/models", timeout=5) as r:
            modelos = json.loads(r.read())["data"]
    except OSError, KeyError, ValueError:
        return NO_VERIFICADO, "no hay un Ollama respondiendo en 127.0.0.1:11434"
    if not modelos:
        return NO_VERIFICADO, "Ollama no tiene modelos instalados"
    conectar = _ejecutar(
        [
            sys.executable,
            "-m",
            "multiagentg.presentation.cli",
            "brain",
            "connect",
            "ollama",
            "--kind",
            "local",
            "--base-url",
            "http://127.0.0.1:11434/v1",
        ],
        env=servidor.entorno,
    )
    if conectar.returncode != 0:
        return FALLO, "mag brain connect falló: " + conectar.stderr.strip()[:160]
    estado, cuerpo = servidor.pedir(
        "POST",
        "/v1/chat/completions",
        {"model": "ollama", "messages": [{"role": "user", "content": "Responde OK."}]},
    )
    if estado == 200 and '"content"' in cuerpo:
        return OK, f"modelo {modelos[0]['id']}"
    return FALLO, f"respondió {estado}: {cuerpo[:160]}"


@comprobacion("conversacion_con_herramienta")
def _conversacion_herramienta(ctx):
    return (
        NO_VERIFICADO,
        "exige un LLM que llame a herramientas; el modelo local probado (qwen3:8b) "
        "respondió sin llamarlas",
    )


# --- funcionales sin servidor -------------------------------------------------


@comprobacion("deshacer_no_destruye_con_ref_inexistente")
def _deshacer_seguro(ctx):
    with tempfile.TemporaryDirectory(prefix="mag-verify-git-") as d:
        repo = Path(d)
        for comando in (
            ["git", "init", "-q"],
            ["git", "config", "user.email", "v@v"],
            ["git", "config", "user.name", "v"],
        ):
            _ejecutar(comando, cwd=repo)
        (repo / "a.txt").write_text("base\n", encoding="utf-8")
        _ejecutar(["git", "add", "."], cwd=repo)
        _ejecutar(["git", "commit", "-qm", "base"], cwd=repo)
        (repo / "a.txt").write_text("trabajo sin commit\n", encoding="utf-8")
        codigo = (
            "import sys\n"
            "from multiagentg.infrastructure import ops_historial as o\n"
            "try:\n"
            "    o.deshacer(sys.argv[1], 'stash@{99}')\n"
            "except o.OpsError:\n"
            "    pass\n"
        )
        _ejecutar([sys.executable, "-c", codigo, str(repo)], env=_entorno_base())
        conserva = (repo / "a.txt").read_text(
            encoding="utf-8"
        ) == "trabajo sin commit\n"
    return (OK, "") if conserva else (FALLO, "el árbol perdió el trabajo sin commit")


@comprobacion("formato_check_no_escribe")
def _formato_check(ctx):
    with tempfile.TemporaryDirectory(prefix="mag-verify-fmt-") as d:
        ruta = Path(d) / "a.py"
        ruta.write_text("x=1\n", encoding="utf-8")
        salido = _ejecutar(
            [
                sys.executable,
                "-m",
                "multiagentg.presentation.cli",
                "formato",
                "--check",
                str(ruta),
            ],
            env=_entorno_base(),
        )
        intacto = ruta.read_text(encoding="utf-8") == "x=1\n"
    if intacto and salido.returncode == 1:
        return OK, ""
    return (
        FALLO,
        f"salida {salido.returncode}, fichero {'intacto' if intacto else 'reescrito'}",
    )


@comprobacion("instalador_sintaxis")
def _instalador_sintaxis(ctx):
    pwsh = shutil.which("pwsh")
    if pwsh is None:
        return NO_VERIFICADO, "no hay pwsh para parsear los .ps1"
    problemas = []
    for nombre in ("install-mag.ps1", "instalar-runner.ps1"):
        ruta = RAIZ / "scripts" / nombre
        orden = (
            "$e=$null;$t=$null;"
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{ruta}',[ref]$t,[ref]$e);"
            "$e.Count"
        )
        salido = _ejecutar(
            [pwsh, "-NoProfile", "-Command", orden], env=_entorno_powershell()
        )
        if salido.stdout.strip() != "0":
            problemas.append(nombre)
    return (
        (OK, "")
        if not problemas
        else (FALLO, "errores de sintaxis en " + ", ".join(problemas))
    )


@comprobacion("docker_demonio")
def _docker(ctx):
    docker = shutil.which("docker")
    if docker is None:
        return NO_VERIFICADO, "docker no está instalado"
    try:
        salido = _ejecutar([docker, "info"], timeout=30)
    except subprocess.TimeoutExpired:
        return NO_VERIFICADO, "docker info no respondió"
    if salido.returncode == 0:
        return OK, "el demonio responde (el producto no lo usa: P-034)"
    return NO_VERIFICADO, "el CLI existe pero el demonio no responde"


@comprobacion("github_credenciales")
def _github(ctx):
    return (
        NO_VERIFICADO,
        "el login (device flow), el clon, los PR y los issues exigen al usuario",
    )


@comprobacion("busqueda_web")
def _busqueda_web(ctx):
    if not os.environ.get("TAVILY_API_KEY"):
        return (
            NO_VERIFICADO,
            "sin TAVILY_API_KEY (el agente no trae navegador: se retiró el 2026-09-30)",
        )
    return (
        NO_VERIFICADO,
        "hay clave pero la comprobación de búsqueda real no está escrita",
    )


@comprobacion("instalador_ejecucion")
def _instalador_ejecucion(ctx):
    return (
        NO_VERIFICADO,
        "instalar, reinstalar, actualizar y desinstalar exigen una VM limpia",
    )


@comprobacion("gui_ventana_unica")
def _gui(ctx):
    return NO_VERIFICADO, "la app Tauri no se ha construido ni ejecutado (P-025)"


@comprobacion("monkey_test")
def _monkey(ctx):
    return NO_VERIFICADO, "no existe código de exploración autónoma"


# --- ejecución ---------------------------------------------------------------


def ejecutar(rapido: bool) -> list[Resultado]:
    ctx = Contexto(rapido)
    resultados = []
    try:
        for nombre, funcion in COMPROBACIONES:
            try:
                estado, detalle = funcion(ctx)
            except Exception as exc:  # una comprobación rota es un FALLO, no un crash
                estado, detalle = FALLO, f"excepción: {type(exc).__name__}: {exc}"
            resultados.append((nombre, estado, detalle))
            imprimir(f"{estado:<14} {nombre}  {detalle}".rstrip())
    finally:
        ctx.cerrar()
    return resultados


def main(argv: list[str]) -> int:
    if "--listar" in argv:
        print("\n".join(nombre for nombre, _f in COMPROBACIONES))
        return 0
    resultados = ejecutar(rapido="--rapido" in argv)
    total = {e: sum(1 for _n, s, _d in resultados if s == e) for e in ESTADOS}
    print(
        f"\n{total[OK]} OK, {total[FALLO]} FALLO, {total[NO_VERIFICADO]} NO VERIFICADO"
    )
    return codigo_de_salida(resultados, estricto="--estricto" in argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
