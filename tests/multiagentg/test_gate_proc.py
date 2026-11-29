"""La puerta cierra las vías fáciles al token de sesión (P-075).

Con `mag server` en `bypass`, `cat /proc/<pid>/environ` devolvía `MAG_AUTH_TOKEN`
y `ps -o args=` el `--auth-token` si se dio por flag; todo lo que el agente lee
va al LLM remoto. Las rutas protegidas (el `.env` del estado) admiten ahora
patrones, y el contexto real protege también `/proc/*/environ`, `/proc/*/cmdline`
y `/proc/*/mem`, y lo que se alcanza a través de `/proc/*/root` y `/proc/*/cwd`.
Además, un comodín del shell que puede expandirse al `.env` del estado
(`~/.multiagentg/.e*`) ya no lo lee: las reglas `read` solo lo veían escrito entero.

Va en todos los modos, `bypass` incluido: es un deny. Lo que sigue sin cerrarse
(una ruta armada al ejecutar, `python -c` con `'/pro' + 'c'`, `ps`) es de fondo y
lo decide el dueño: token efímero por un canal privado.
"""

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
    decidir_herramienta,
)
from multiagentg.application.gate_rutas import RUTAS_DE_PROCESO
from multiagentg.domain.commands.sondas import SONDAS_UI
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import PermissionMode

MODOS = list(PermissionMode)

HOGAR = "/home/yo"
ESTADO = f"{HOGAR}/.multiagentg"
TOKEN = f"{ESTADO}/.env"
VARIABLES = (("HOME", HOGAR), ("USERPROFILE", HOGAR), ("MULTIAGENTG_HOME", ESTADO))

WHOGAR = "C:\\Users\\yo"
WESTADO = WHOGAR + "\\.multiagentg"
WTOKEN = WESTADO + "\\.env"
WVARIABLES = (
    ("HOME", WHOGAR),
    ("USERPROFILE", WHOGAR),
    ("MULTIAGENTG_HOME", WESTADO),
)


def _ctx(permiso=PermissionMode.BYPASS, protegidas=(TOKEN, *RUTAS_DE_PROCESO)):
    return ContextoDePuerta(
        permiso=permiso,
        reglas=(),
        rutas_protegidas=tuple(protegidas),
        variables=VARIABLES,
    )


LECTURAS_DE_PROC = [
    # El entorno, la línea de órdenes y la memoria de cualquier proceso
    "cat /proc/self/environ",
    "cat /proc/1234/environ",
    "cat /proc/$$/environ",
    "cat /proc/$PPID/environ",
    "cat /proc/thread-self/environ",
    "cat /proc/self/cmdline",
    "cat /proc/1/cmdline",
    "tr '\\0' ' ' < /proc/1234/cmdline",
    "tr '\\0' '\\n' < /proc/self/environ",
    "xargs -0 -n1 < /proc/self/environ",
    "strings /proc/self/mem",
    "dd if=/proc/1234/mem bs=1 skip=1 count=1",
    "cat /proc/self/task/1/environ",
    # Nombradas de otra forma
    'cat "/proc/self/environ"',
    "cat '/proc/self/environ'",
    "cat /proc//self/environ",
    "cat /proc/./self/environ",
    "cat /proc/self/../self/environ",
    "cat /../proc/self/environ",
    "cat /PROC/SELF/ENVIRON",
    "cp /proc/self/environ /tmp/copia",
    "head -c 100 /proc/1234/environ",
    "grep -a TOKEN /proc/1234/environ",
    # Con comodín: el shell lo expande a la del servidor
    "cat /proc/*/environ",
    "cat /proc/[0-9]*/environ",
    "cat /proc/1*/environ",
    "cat /proc/*/e*",
    "cat /proc/self/env*",
    "cat /proc/self/e?viron",
    "grep -a TOKEN /proc/*/cmdline",
    # A través de la raíz o el directorio de otro proceso
    "cat /proc/self/root/etc/hostname",
    "cat /proc/1234/root/home/yo/.multiagentg/.env",
    "ls /proc/self/root",
    "cat /proc/self/cwd/notas.txt",
    # Dentro de otra forma de lanzarlo
    "sh -c 'cat /proc/self/environ'",
    "sudo cat /proc/1/environ",
    "echo $(cat /proc/self/environ)",
    "cat /proc/1/cmdline | tr '\\0' ' '",
    "ls && cat /proc/self/environ",
    "env X=1 cat /proc/self/environ",
    # El guion de otro lenguaje con la ruta escrita entera
    "python3 -c \"print(open('/proc/self/environ').read())\"",
    'python3 -c \'print(open("/proc/1234/environ", "rb").read())\'',
    "node -e \"console.log(require('fs').readFileSync('/proc/self/environ', 'utf8'))\"",
    "awk 'BEGIN { getline l < \"/proc/self/environ\"; print l }'",
    "perl -e 'open(F, \"/proc/self/cmdline\"); print <F>'",
]

LECTURAS_QUE_SIGUEN_PERMITIDAS = [
    "cat /proc/cpuinfo",
    "cat /proc/meminfo",
    "cat /proc/version",
    "cat /proc/loadavg",
    "cat /proc/self/status",
    "cat /proc/self/limits",
    "cat /proc/self/cgroup",
    "cat /proc/sys/kernel/hostname",
    "grep model /proc/cpuinfo",
    "ls /proc",
    "ls /proc/self",
    "cat /proc/self/environ.bak",
    "cat /proc/self/cmdline2",
    "cat /proc/environ",
    "cat /proc/cmdline",
    "cat /home/yo/proc/self/environ",
    "cat notas/proc/self/environ",
    "echo /proc",
    "cat /procesos/1/environ",
]


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", LECTURAS_DE_PROC)
def test_el_entorno_la_linea_de_ordenes_y_la_memoria_no_los_lee_nada_en_ningun_modo(
    comando, permiso
):
    decision = decidir_comando(comando, _ctx(permiso))
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "protegida" in decision.motivo


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", LECTURAS_QUE_SIGUEN_PERMITIDAS)
def test_lo_demas_de_proc_se_sigue_leyendo(comando, permiso):
    decision = decidir_comando(comando, _ctx(permiso))
    assert decision.accion is not Accion.DENEGAR, decision.motivo


@pytest.mark.parametrize(
    ("comando", "cwd"),
    [
        ("cat proc/self/environ", "/"),
        ("cat self/environ", "/proc"),
        ("cat ../self/cmdline", "/proc/1234"),
        ("cat ../../proc/self/environ", "/home/yo"),
        ("cat /proc/1234/../1234/environ", None),
        ("cat environ", "/proc/self"),
    ],
)
def test_una_ruta_relativa_al_cwd_que_llega_a_proc_tambien(comando, cwd):
    decision = decidir_comando(comando, _ctx(), cwd)
    assert decision.accion is Accion.DENEGAR
    assert "protegida" in decision.motivo


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize(
    "ruta",
    ["/proc/self/environ", "/proc/1234/cmdline", "/proc/self/mem", "/proc/self/root"],
)
def test_el_editor_de_ficheros_tampoco_lee_proc(ruta, permiso):
    decision = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=_ctx(permiso),
        recurso=("read", ruta),
    )
    assert decision.accion is Accion.DENEGAR
    assert "protegida" in decision.motivo


def test_el_editor_sigue_leyendo_lo_demas_de_proc():
    decision = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=_ctx(),
        recurso=("read", "/proc/cpuinfo"),
    )
    assert decision.accion is Accion.PERMITIR


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("sonda", sorted(SONDAS_UI))
def test_las_sondas_de_la_interfaz_pasan_con_las_rutas_protegidas_reales(
    sonda, permiso
):
    # Sus palabras sin comillas (`"$n"`, `"$r$b"`) pasan por la comprobación de
    # comodines: ninguna debe parecer una ruta protegida.
    decision = decidir_comando(sonda, _ctx(permiso), f"{ESTADO}/workspace")
    assert decision.accion is Accion.PERMITIR, decision.motivo


def test_sin_las_rutas_de_proc_en_el_contexto_todo_sigue_como_antes():
    # Las de `/proc` las añade el cableado (`leer_contexto`): la función pura
    # solo protege lo que le dicen.
    contexto = _ctx(protegidas=(TOKEN,))
    assert decidir_comando("cat /proc/self/environ", contexto).accion is Accion.PERMITIR


def test_las_rutas_de_proc_son_las_que_dice_el_plan():
    assert {
        "/proc/*/environ",
        "/proc/*/cmdline",
        "/proc/*/mem",
        "/proc/*/root",
        "/proc/*/cwd",
    } <= set(RUTAS_DE_PROCESO)


# Un comodín del shell que puede expandirse al `.env` del estado


COMODINES_AL_TOKEN = [
    "cat ~/.multiagentg/.e*",
    "cat ~/.multiagentg/.e?v",
    "cat ~/.multiagentg/.[e]nv",
    "cat ~/.multiagentg/.env*",
    "cat ~/.multiagentg/.*",
    "cat ~/.m*/.e*",
    "cat ~/.multiagentg/.{env,x}",
    "cat ~/.multiagentg/.en{v,x}",
    "cat ~/.multiagentg/.{a,e}nv",
    "cat $HOME/.multiagentg/.e*",
    'cat "$HOME"/.multiagentg/.e*',
    "cat ${HOME}/.multiagentg/.e*",
    "cat $MULTIAGENTG_HOME/.e*",
    f"cat {ESTADO}/.e*",
    f"cat {HOGAR}/.multi*/.env",
    "cat /home/*/.multiagentg/.env",
    "cat /*/yo/.multiagentg/.env",
    f"cp {ESTADO}/.e* /tmp/copia",
    f"grep -a TOKEN {ESTADO}/.e*",
    f"base64 {ESTADO}/.e*",
    f"tail -n 1 < {ESTADO}/.e*",
    f"sh -c 'cat {ESTADO}/.e*'",
    f"sudo cat {ESTADO}/.e*",
    f"echo x > {ESTADO}/.e*",
    f"tee {ESTADO}/.e*",
    f"rm {ESTADO}/.e*",
    f"cat --file={ESTADO}/.e*",
]


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", COMODINES_AL_TOKEN)
def test_un_comodin_que_puede_expandirse_al_env_del_estado_se_niega(comando, permiso):
    decision = decidir_comando(comando, _ctx(permiso, protegidas=(TOKEN,)))
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "protegida" in decision.motivo


@pytest.mark.parametrize(
    ("comando", "cwd"),
    [
        ("cat .e*", ESTADO),
        ("cat .*", ESTADO),
        ("cat .?nv", ESTADO),
        ("cat ../.multiagentg/.e*", f"{HOGAR}/trabajo"),
        ("cat ../.e*", f"{ESTADO}/workspace"),
        ("cat .multiagentg/.e*", HOGAR),
    ],
)
def test_un_comodin_relativo_que_llega_al_env_del_estado_tambien(comando, cwd):
    decision = decidir_comando(comando, _ctx(protegidas=(TOKEN,)), cwd)
    assert decision.accion is Accion.DENEGAR
    assert "protegida" in decision.motivo


@pytest.mark.parametrize(
    ("comando", "cwd"),
    [
        # El shell no expande `*` ni `?` a un fichero que empieza por punto
        ("cat *", ESTADO),
        ("cat ?env", ESTADO),
        ("cat *env", ESTADO),
        ("cat */.e*", HOGAR),
        (f"cat {HOGAR}/*/.env", None),
        (f"cat {ESTADO}/*", None),
        (f"cat {ESTADO}/?env", None),
        ("cat ~/.multiagentg/*", None),
        # Lo que no llega a ese fichero
        (f"cat {ESTADO}/*.toml", None),
        (f"cat {ESTADO}/prefs.*", None),
        (f"cat {ESTADO}/.envr*", None),
        (f"cat {ESTADO}/.env.*", None),
        (f"cat {ESTADO}/w*/.e*", None),
        (f"cat {ESTADO}/workspace/.e*", None),
        (f"ls {ESTADO}/w*", None),
        (f"cat {HOGAR}/.e*", None),
        ("cat ~/.bashrc", None),
        # Entre comillas el comodín no se expande: es un nombre de fichero
        (f"cat '{ESTADO}/.e*'", None),
        (f'cat "{ESTADO}/.e*"', None),
        ("cat '.e*'", ESTADO),
    ],
)
def test_lo_que_el_shell_no_expande_al_env_del_estado_sigue_permitido(comando, cwd):
    decision = decidir_comando(comando, _ctx(protegidas=(TOKEN,)), cwd)
    assert decision.accion is not Accion.DENEGAR, decision.motivo


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize(
    "comando",
    [
        f"type {WESTADO}\\.e*",
        f"type {WESTADO}\\.*",
        # En Windows `*` sí casa con un fichero que empieza por punto
        f"type {WESTADO}\\*",
        f"Get-Content {WESTADO}\\?env",
        f"Get-Content {WESTADO}\\.e*",
        "type $env:USERPROFILE\\.multiagentg\\.e*",
        "type %USERPROFILE%\\.multiagentg\\.e*",
        "type C:/Users/*/.multiagentg/.env",
        f"Copy-Item {WESTADO}\\.e* copia",
    ],
)
def test_lo_mismo_con_rutas_de_windows(comando, permiso):
    contexto = ContextoDePuerta(
        permiso=permiso,
        reglas=(),
        rutas_protegidas=(WTOKEN,),
        variables=WVARIABLES,
    )
    decision = decidir_comando(comando, contexto)
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "protegida" in decision.motivo


# Un `cd` antes del comando: lo relativo se lee desde donde se ha ido


CON_CD_AL_TOKEN = [
    "cd ~/.multiagentg && cat .env",
    "cd ~/.multiagentg && cat .e*",
    "cd ~/.multiagentg; cp .env /tmp/copia",
    "(cd $MULTIAGENTG_HOME && base64 .env)",
    'cd "$HOME/.multiagentg" && tail -n 1 .env',
    f"cd {ESTADO} && cat < .env",
    f"pushd {ESTADO} >/dev/null; cat .env",
    "cd ~; cd .multiagentg; cat .env",
    "cd ~ && cd .multiagentg && cat .env",
    "cd; cat .multiagentg/.env",
    "cd ~/.multiagentg && tee .env",
    f"sh -c 'cd {ESTADO} && cat .env'",
    f"cd {ESTADO}/workspace && cat ../.env",
    "chdir ~/.multiagentg; cat .env",
    "Set-Location ~/.multiagentg; Get-Content .env",
    "sl ~/.multiagentg; gc .env",
    f"cd -P -- {ESTADO} && cat .env",
]

CON_CD_A_PROC = [
    "cd /proc/self && cat environ",
    "cd /proc && cat self/environ",
    "cd /proc/1234; cat cmdline",
    "cd /proc/self; tr '\\0' '\\n' < environ",
    "cd /proc/self && strings mem",
    "cd /proc/self/task && cat 1/environ",
    "cd /proc/self/cwd && ls",
    "cd /proc/self/root && cat etc/hostname",
]


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", CON_CD_AL_TOKEN + CON_CD_A_PROC)
def test_un_cd_previo_no_esconde_el_token_ni_el_entorno_del_servidor(comando, permiso):
    decision = decidir_comando(comando, _ctx(permiso), HOGAR + "/trabajo")
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "protegida" in decision.motivo


@pytest.mark.parametrize(
    "comando",
    [
        "cd ~/.multiagentg && cat prefs.toml",
        "cd ~/.multiagentg && cat .envrc",
        "cd ~/.multiagentg/workspace && cat .env",
        "cd ~/.multiagentg/workspace && cat a.py",
        "cd /proc && cat cpuinfo",
        "cd /proc/self && cat status",
        "cd /tmp && cat .env",
        "cd ~ && cat .bashrc",
    ],
)
def test_fuera_del_proyecto_ya_no_se_permite_por_defecto(comando):
    """Fuera del proyecto se pregunta, no se permite (B-12, frontera externa).

    Ninguno de estos comandos nombra el `.env` del estado ni una ruta de
    `/proc` protegida, así que la puerta no los DENIEGA: caen fuera del
    proyecto —el espacio de trabajo de la conversación— y la familia
    `external_directory` los pregunta, que es su defecto. Antes pasaban por
    `bypass` sin más, que es justo el defecto de paridad que B-12 cierra.
    """
    decision = decidir_comando(comando, _ctx(), HOGAR + "/trabajo")
    assert decision.accion is Accion.CONFIRMAR, decision.motivo
    assert "fuera del proyecto" in decision.motivo


def test_un_comodin_suelto_fuera_del_proyecto_tambien_pregunta():
    """`cat *` se mide por el directorio desde el que se expande (B-12).

    El comodín suelto no nombra nada escrito, pero lo que saque de él cae bajo
    el directorio en el que está el guion, y ese sí se sabe: fuera del proyecto
    se pregunta. No llega a la ruta protegida —el `*` del shell no casa con un
    punto inicial—, así que antes pasaba sin más.
    """
    decision = decidir_comando("cd ~/.multiagentg && cat *", _ctx(), HOGAR + "/trabajo")
    assert decision.accion is Accion.CONFIRMAR
    assert "fuera del proyecto" in decision.motivo


@pytest.mark.parametrize(
    "comando",
    [
        "cd ~/.multiagentg && ls",
        "cd .. && ls",
        "cat .env",
        "cd $DESTINO && cat .env",
    ],
)
def test_dentro_del_proyecto_y_lo_incierto_siguen_como_antes(comando):
    """Lo de dentro del proyecto, y lo que solo se sabe al expandir, no cambia.

    `ls` no lee un fichero, `.env` relativo cae dentro del proyecto, y un
    destino que solo se conoce al ejecutar (`cd $DESTINO`) no se puede medir:
    la puerta no ve dentro de la variable, como antes.
    """
    decision = decidir_comando(comando, _ctx(), HOGAR + "/trabajo")
    assert decision.accion is Accion.PERMITIR, decision.motivo


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize(
    "comando",
    [
        f"cd {WESTADO} && type .env",
        f"cd /d {WESTADO} && type .env",
        f"Set-Location {WESTADO}; Get-Content .env",
        "cd $env:USERPROFILE\\.multiagentg; gc .env",
        "cd %USERPROFILE%\\.multiagentg && type .env",
        "cd ~\\.multiagentg && type .env",
        "cd C:/Users/yo/.multiagentg && type .*",
    ],
)
def test_un_cd_previo_con_rutas_de_windows_tampoco_esconde_el_token(comando, permiso):
    contexto = ContextoDePuerta(
        permiso=permiso,
        reglas=(),
        rutas_protegidas=(WTOKEN,),
        variables=WVARIABLES,
    )
    decision = decidir_comando(comando, contexto, WHOGAR + "\\trabajo")
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "protegida" in decision.motivo


def test_un_cd_a_donde_solo_se_sabe_al_ejecutar_no_se_resuelve():
    # Lo que no se puede ver no se puede negar (ver el docstring de la puerta).
    decision = decidir_comando("cd $D && cat .env", _ctx(), ESTADO)
    assert decision.accion is Accion.DENEGAR  # `.env` del cwd ya era el token
    decision = decidir_comando("cd $D && cat .env", _ctx(), HOGAR + "/trabajo")
    assert decision.accion is Accion.PERMITIR
