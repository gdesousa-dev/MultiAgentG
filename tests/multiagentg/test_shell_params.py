"""The four parameters of the shell tool: `work_dir`, `timeout_ms`,
`background` and `output_file` (B-27).

Three halves, for what each one proves:

- the gate, directly: which of the four decides something and which decides
  nothing, and what a working directory outside the workspace follows;
- the managed output file, with its cap and the masking that keeps a secret out
  of it;
- the tool, in a process of its own with the vendored tree in the path (the
  suite does not put it there): a real shell runs each parameter, a millisecond
  timeout cuts, a background command does not hold the turn and says so when it
  ends, and a directory the gate refuses never runs.

The probe decides with the gate's own function but with a context built by
hand: what is measured is the wrapper, not how the configuration is read.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    ParametrosDeShell,
    decidir_comando,
    decidir_shell,
    directorio_de_trabajo,
)
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import Regla

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import sys
import time
from pathlib import Path

from multiagentg.application.command_gate import ContextoDePuerta
from multiagentg.domain.risk.modes import PermissionMode

import multiagentg.infrastructure.agent_server.terminal_params as tp

datos = Path(sys.argv[1])
espacio = datos / "espacio"
salidas = espacio / "observations"
espacio.mkdir(parents=True)
salidas.mkdir(parents=True)
fuera = datos / "fuera"
fuera.mkdir()
secreto = datos / "secreto"
secreto.mkdir()

WINDOWS = sys.platform == "win32"
CONTEXTO = {"reglas": (), "protegidas": ()}


# El guion de cada plataforma: el terminal del producto es el de la máquina.
DECIR = "Write-Output {}" if WINDOWS else "echo {}"
DORMIR = "Start-Sleep -Seconds 30" if WINDOWS else "sleep 30"


class Espacio:
    working_dir = str(espacio)


class Estado:
    workspace = Espacio()
    persistence_dir = str(salidas.parent)
    env_observation_persistence_dir = str(salidas)
    reglas = ()


tp._contexto = lambda cwd: ContextoDePuerta(
    permiso=PermissionMode.BYPASS,
    reglas=tuple(CONTEXTO["reglas"]),
    rutas_protegidas=tuple(CONTEXTO["protegidas"]),
)

from openhands.tools.terminal.definition import TerminalTool

from openhands.sdk.conversation.secret_registry import SecretRegistry
from openhands.sdk.secret.secrets import StaticSecret

from pydantic import SecretStr

# El registro de secretos de verdad, con uno suyo: así el enmascaramiento que se
# mide es el del producto y no un doble de guión.
REGISTRO_SECRETOS = SecretRegistry(
    secret_sources={"prueba": StaticSecret(value=SecretStr("CLAVE-SECRETA"))}
)

HERRAMIENTA = tp._extender(TerminalTool.create(conv_state=Estado())[0], Estado())


class Conversacion:
    # Lo justo de una conversación: su estado, su directorio y sus avisos.
    def __init__(self, con_secretos=True):
        self.state = Estado()
        self.avisos = []
        if con_secretos:
            self.state.secret_registry = REGISTRO_SECRETOS

    def _on_event_with_state_lock(self, evento):
        self.avisos.append(str(getattr(evento, "llm_message", None)))


def correr(comando, conversation, **parametros):
    accion = HERRAMIENTA.action_type(command=comando, **parametros)
    return HERRAMIENTA(accion, conversation)


salida = {}

# 1. El esquema lleva los cuatro parámetros.
salida["esquema"] = sorted(HERRAMIENTA.action_type.model_fields)

# 2. work_dir dentro y fuera del espacio.
salida["dentro"] = {
    "codigo": correr(DECIR.format("dentro"), Conversacion(), work_dir=str(espacio))
    .metadata.exit_code,
    "texto": correr(DECIR.format("dentro"), Conversacion(), work_dir=str(espacio)).text,
}
salida["fuera"] = {
    "codigo": correr(DECIR.format("fuera"), Conversacion(), work_dir=str(fuera))
    .metadata.exit_code,
    "texto": correr(DECIR.format("fuera"), Conversacion(), work_dir=str(fuera)).text,
}

# 3. Un directorio protegido se niega y no corre.
antes = len(list(salidas.glob("terminal_*")))
CONTEXTO["protegidas"] = (str(secreto),)
obs = correr(DECIR.format("nada"), Conversacion(), work_dir=str(secreto))
salida["protegido"] = {
    "error": obs.is_error,
    "texto": obs.text,
    "ficheros": len(list(salidas.glob("terminal_*"))) - antes,
}
CONTEXTO["protegidas"] = ()

# 4. Un directorio que solo se sabe al expandir se niega.
obs = correr(DECIR.format("nada"), Conversacion(), work_dir="../$DIR")
salida["incierto"] = {"error": obs.is_error, "texto": obs.text}

# 5. timeout_ms corta de verdad.
inicio = time.monotonic()
obs = correr(DORMIR, Conversacion(), timeout_ms=1200)
salida["timeout_ms"] = {
    "error": obs.is_error,
    "segundos": round(time.monotonic() - inicio, 1),
    "codigo": obs.metadata.exit_code,
}

# 6. En segundo plano no bloquea y avisa al acabar, con su fichero gestionado.
conv = Conversacion()
antes = len(list(salidas.glob("terminal_*")))
inicio = time.monotonic()
trabajo = (
    "echo hola-del-trabajo CLAVE-SECRETA; exit 3"
    if not WINDOWS
    else "echo hola-del-trabajo CLAVE-SECRETA & exit 3"
)
obs = correr(
    trabajo, conv, background=True, output_file="trabajo.log", timeout_ms=120000
)
limite = time.monotonic() + 120
while time.monotonic() < limite and not conv.avisos:
    time.sleep(0.25)
fichero = salidas / "trabajo.log"
contenido = fichero.read_text(encoding="utf-8") if fichero.exists() else None
salida["segundo_plano"] = {
    "no_espera": (time.monotonic() - inicio) < 5,
    "codigo": obs.exit_code,
    "avisos": conv.avisos,
    "fichero_existe": fichero.exists(),
    "salida": contenido,
    "secreto_fuera": contenido is not None and "CLAVE-SECRETA" not in contenido,
}

# 7. Un nombre de salida que no es un nombre se niega.
obs = correr(DECIR.format("ok"), Conversacion(), background=True, output_file="../ fuga")
salida["nombre"] = {"error": obs.is_error, "texto": obs.text}

# 9. Un trabajo en segundo plano corre en el directorio que se le pide.
conv3 = Conversacion()
# La ruta bash del vendor lanza un `sh -c` (o `cmd /c` en Windows): la orden es
# la de ese shell, no la de la terminal del agente.
donde = "cd" if WINDOWS else "pwd"
correr(
    donde,
    conv3,
    background=True,
    work_dir=str(fuera),
    output_file="donde.log",
    timeout_ms=120000,
)
limite = time.monotonic() + 120
while time.monotonic() < limite and not conv3.avisos:
    time.sleep(0.25)
fichero_donde = salidas / "donde.log"
contenido_donde = (
    fichero_donde.read_text(encoding="utf-8") if fichero_donde.exists() else None
)
salida["fondo_fuera"] = {
    "avisos": conv3.avisos,
    "donde": contenido_donde,
}

# 10. A background job with no timeout runs to its end.
conv4 = Conversacion()
largo = "ping -n 4 127.0.0.1 >nul" if WINDOWS else "sleep 3"
correr(largo, conv4, background=True)
limite = time.monotonic() + 120
while time.monotonic() < limite and not conv4.avisos:
    time.sleep(0.25)
salida["fondo_sin_plazo"] = {"avisos": conv4.avisos}

print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    base = tmp_path_factory.mktemp("shell_params")
    cwd = base / "cwd"
    cwd.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    hogar = base / "home"
    entorno["HOME"] = str(hogar)
    entorno["USERPROFILE"] = str(hogar)
    entorno["MULTIAGENTG_HOME"] = str(hogar)
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA, str(base / "datos")],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    lineas = [x for x in resultado.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, resultado.stdout[-2000:] + resultado.stderr[-3000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


# --- La puerta ---------------------------------------------------------------


def _ctx(**kwargs):
    return ContextoDePuerta(**kwargs)


def test_el_directorio_de_trabajo_se_resuelve_contra_el_de_la_conversacion():
    ctx = _ctx()
    assert directorio_de_trabajo("sub", ctx, "/espacio") == ("/espacio/sub", "")
    assert directorio_de_trabajo("   ", ctx, "/espacio") == (None, "")


def test_un_directorio_que_no_se_puede_decidir_se_niega():
    ctx = _ctx()
    for texto in ("$DIR", "proy*", "{a,b}"):
        ruta, motivo = directorio_de_trabajo(texto, ctx, "/espacio")
        assert ruta is None and "ejecutar" in motivo


def test_el_directorio_fuera_sigue_la_regla_que_ya_gobierna_las_rutas():
    ctx = _ctx(
        permiso=PermissionMode.BYPASS,
        reglas=(Regla("read", "/fuera/*", "deny"), Regla("bash", "*", "allow")),
    )
    decision = decidir_shell("ls", ParametrosDeShell(work_dir="/fuera/tmp"), ctx, "/e")
    assert decision.accion is Accion.DENEGAR
    assert "fuera" in decision.motivo


def test_el_directorio_dentro_del_espacio_no_anade_ninguna_negativa():
    ctx = _ctx(
        permiso=PermissionMode.BYPASS,
        reglas=(Regla("read", "*", "allow"), Regla("bash", "*", "allow")),
    )
    assert decidir_shell(
        "ls", ParametrosDeShell(work_dir="/e/src"), ctx, "/e"
    ).accion is (Accion.PERMITIR)


def test_un_directorio_protegido_se_niega_en_cualquier_modo():
    ctx = _ctx(permiso=PermissionMode.BYPASS, rutas_protegidas=("/datos/.env",))
    decision = decidir_shell(
        "cat entorno", ParametrosDeShell(work_dir="/datos/.env"), ctx, "/e"
    )
    assert decision.accion is Accion.DENEGAR
    assert "protegida" in decision.motivo


def test_un_directorio_no_convierte_una_lectura_en_algo_que_escribir():
    """En modo `plan` se permite leer: un directorio no lo cambia."""

    ctx = _ctx(agente=AgentMode.PLAN, permiso=PermissionMode.BYPASS)
    assert (
        decidir_shell("ls", ParametrosDeShell(work_dir="/e/src"), ctx, "/e").accion
        is Accion.PERMITIR
    )
    assert (
        decidir_shell("ls", ParametrosDeShell(work_dir="/e/src"), ctx, "/e").accion
        is decidir_shell("ls", ParametrosDeShell(), ctx, "/e").accion
    )


def test_lo_que_nombra_una_ruta_relativa_depende_del_directorio():
    ctx = _ctx(
        permiso=PermissionMode.BYPASS, reglas=(Regla("read", "/e/privado/*", "deny"),)
    )
    dentro = decidir_shell(
        "cat secreto.txt", ParametrosDeShell(work_dir="privado"), ctx, "/e"
    )
    fuera = decidir_shell("cat secreto.txt", ParametrosDeShell(), ctx, "/e")
    assert dentro.accion is Accion.DENEGAR
    assert fuera.accion is Accion.PERMITIR


def test_en_segundo_plano_no_decide_nada_distinto_al_mismo_comando():
    ctx = _ctx(permiso=PermissionMode.BYPASS, reglas=(Regla("bash", "*", "allow"),))
    primero = decidir_shell("pytest -q", ParametrosDeShell(), ctx, "/e")
    segundo = decidir_shell("pytest -q", ParametrosDeShell(background=True), ctx, "/e")
    assert primero == segundo


def test_el_tiempo_y_la_salida_no_cambian_la_decision():
    """Ni el plazo ni el fichero de salida añaden ninguna ruta que decidir."""

    ctx = _ctx(permiso=PermissionMode.PREGUNTAR)
    solo = decidir_shell("ls", ParametrosDeShell(), ctx, "/e")
    con_todo = decidir_shell(
        "ls", ParametrosDeShell(timeout_ms=1500, output_file="a.log"), ctx, "/e"
    )
    assert solo == con_todo


def test_la_confirmacion_que_la_puerta_ya_pidio_no_se_pide_otra_vez():
    """El comando ya pasó por la puerta: el parámetro no lo vuelve a preguntar.

    En `preguntar` cada acción pide confirmación, y se responde en la bandeja. Si
    el parámetro re-decidiera el comando, la orden que el dueño acaba de aceptar
    se negaría desde la herramienta, que no puede pedir nada. Con las reglas por
    defecto el directorio queda dispensado (`read *` en allow) y no añade nada.
    """

    ctx = _ctx(permiso=PermissionMode.PREGUNTAR)
    assert decidir_comando("ls", ctx, "/e").accion is Accion.CONFIRMAR
    decision = decidir_shell("ls", ParametrosDeShell(work_dir="/e/src"), ctx, "/e")
    assert decision.accion is Accion.PERMITIR


def test_si_ninguna_regla_dispensa_el_directorio_la_herramienta_se_niega():
    """El directorio no lo nombra nadie más que el parámetro: lo pediría la puerta.

    Una herramienta no puede pedir una confirmación, así que lo que el modo
    exigiría para ese directorio se devuelve con su motivo, como cualquier otra
    superficie que no tiene a nadie delante.
    """

    ctx = _ctx(permiso=PermissionMode.PREGUNTAR, reglas=())
    decision = decidir_shell("ls", ParametrosDeShell(work_dir="/e/src"), ctx, "/e")
    assert decision.accion is Accion.CONFIRMAR
    assert "directorio" in decision.motivo


# --- El fichero de salida gestionado -----------------------------------------


class _Registro:
    def mask_secrets_in_output(self, texto):
        return texto.replace("CLAVE-SECRETA", "<secret-hidden>")


class _Conv:
    class state:
        secret_registry = _Registro()


def test_la_salida_gestionada_lleva_su_tope(tmp_path, monkeypatch):
    from multiagentg.infrastructure.agent_server import terminal_params as tp

    monkeypatch.setattr(tp, "_TOPE_DE_SALIDA", 10)
    ruta = str(tmp_path / "salida.txt")
    escrito = tp._escribir_salida(ruta, "0123456789ABCDEF", _Conv())
    assert "salida completa" in escrito
    contenido = Path(ruta).read_text(encoding="utf-8")
    assert contenido.startswith("01234")
    assert "BCDEF" in contenido
    assert "recortó por el medio" in contenido


def test_ningun_secreto_llega_al_fichero_de_salida(tmp_path):
    from multiagentg.infrastructure.agent_server import terminal_params as tp

    ruta = str(tmp_path / "secreto.txt")
    tp._escribir_salida(ruta, "token CLAVE-SECRETA y poco más", _Conv())
    contenido = Path(ruta).read_text(encoding="utf-8")
    assert "CLAVE-SECRETA" not in contenido
    assert "<secret-hidden>" in contenido


def test_sin_quien_enmascare_no_se_escribe_el_fichero(tmp_path):
    from multiagentg.infrastructure.agent_server import terminal_params as tp

    class SinRegistro:
        class state:
            secret_registry = None

    ruta = str(tmp_path / "no.txt")
    escrito = tp._escribir_salida(ruta, "texto", SinRegistro())
    assert "no hay fichero gestionado" in escrito
    assert not Path(ruta).exists()


def test_el_nombre_de_salida_es_un_solo_nombre():
    from multiagentg.infrastructure.agent_server import terminal_params as tp

    class Conv:
        class state:
            env_observation_persistence_dir = "/obs"

    con_log = tp._ruta_gestionada(
        type("P", (), {"output_file": "build.log"})(), Conv(), "abc123"
    )
    assert con_log is not None
    assert Path(con_log) == Path("/obs/build.log")
    automatica = tp._ruta_gestionada(
        type("P", (), {"output_file": None})(), Conv(), "abc123"
    )
    assert automatica is not None
    assert Path(automatica) == Path("/obs/terminal_abc123.txt")
    for nombre in ("../fuga", "a/b", "C:/x"):
        with pytest.raises(ValueError):
            tp._ruta_gestionada(
                type("P", (), {"output_file": nombre})(), Conv(), "abc123"
            )


# --- La herramienta, con el vendor en la ruta ---------------------------------


def test_el_esquema_lleva_los_cuatro_parametros(sonda):
    assert sonda["esquema"] == [
        "background",
        "command",
        "is_input",
        "output_file",
        "reset",
        "timeout",
        "timeout_ms",
        "work_dir",
    ]


def test_el_comando_corre_en_el_directorio_que_se_pide(sonda):
    assert sonda["dentro"]["codigo"] == 0
    assert "dentro" in sonda["dentro"]["texto"]


def test_un_directorio_fuera_del_espacio_pasa_por_la_misma_puerta(sonda):
    """Fuera del espacio se va solo si la regla `read` lo permite (B-27)."""

    assert sonda["fuera"]["codigo"] == 0
    assert "fuera" in sonda["fuera"]["texto"]


def test_un_directorio_protegido_no_corre(sonda):
    assert sonda["protegido"]["error"] is True
    assert "protegida" in sonda["protegido"]["texto"]
    assert sonda["protegido"]["ficheros"] == 0


def test_un_directorio_que_solo_se_sabe_al_expandir_no_corre(sonda):
    assert sonda["incierto"]["error"] is True
    assert "ejecutar" in sonda["incierto"]["texto"]


def test_el_timeout_en_milisegundos_corta(sonda):
    """1,2 s de plazo cortan un `sleep` de 30 s: no se redondea a segundos."""

    assert sonda["timeout_ms"]["error"] is False
    assert sonda["timeout_ms"]["segundos"] < 10
    assert sonda["timeout_ms"]["codigo"] == -1


def test_en_segundo_plano_no_bloquea_y_avisa_al_acabar(sonda):
    caso = sonda["segundo_plano"]
    assert caso["no_espera"] is True
    assert caso["codigo"] is None  # `None` es lo que el vendor ya llama "corriendo"
    assert len(caso["avisos"]) == 1
    aviso = caso["avisos"][0]
    assert "3" in aviso  # el código de salida del trabajo
    assert "trabajo.log" in aviso
    assert caso["fichero_existe"] is True
    assert caso["salida"]


def test_a_background_job_with_no_timeout_is_not_cut(sonda):
    avisos = sonda["fondo_sin_plazo"]["avisos"]
    assert len(avisos) == 1
    assert "digo 0;" in avisos[0]


def test_un_nombre_de_salida_que_no_es_un_nombre_se_niega(sonda):
    assert sonda["nombre"]["error"] is True
    assert "nombre de fichero" in sonda["nombre"]["texto"]


def test_la_salida_completa_queda_en_el_fichero_gestionado(sonda):
    salida = sonda["segundo_plano"]["salida"]
    assert salida is not None
    assert "hola-del-trabajo" in salida


def test_el_fichero_gestionado_no_lleva_el_secreto_de_la_salida(sonda):
    caso = sonda["segundo_plano"]
    assert caso["secreto_fuera"] is True
    assert "CLAVE-SECRETA" not in (caso["salida"] or "")
    assert "<secret-hidden>" in (caso["salida"] or "")


def test_un_trabajo_en_segundo_plano_corre_en_el_directorio_pedido(sonda):
    """El directorio llega a la ruta bash que lo ejecuta, no se queda en el texto."""

    contenido = sonda["fondo_fuera"]["donde"]
    assert contenido is not None
    assert "fuera" in contenido
    assert sonda["fondo_fuera"]["avisos"]
