"""Reescritura de los `git` que lanza el servidor vendido (P-077).

La prueba de extremo a extremo, con las rutas del vendor y repositorios con
trampas de verdad, está en `test_vendor_git.py`. Aquí, la pieza pura: qué lista
de argumentos sale de `endurecer` y cómo se engancha sin el vendor.
"""

import os
import pathlib
import subprocess
import types

import pytest

from multiagentg.infrastructure.agent_server import git_seguro as gs

PREFIJO = gs.prefijo_seguro()


def test_las_claves_apagan_fsmonitor_y_hooks():
    claves = dict(gs.CLAVES_SIN_EFECTO)
    assert claves["core.fsmonitor"] == "false"
    assert claves["core.hooksPath"] == os.devnull
    assert claves["protocol.ext.allow"] == "never"
    assert claves["protocol.git.allow"] == "never"


def test_el_prefijo_son_pares_de_c_con_su_clave_y_valor():
    assert PREFIJO[0::2] == ["-c"] * len(gs.CLAVES_SIN_EFECTO)
    assert PREFIJO[1::2] == [f"{k}={v}" for k, v in gs.CLAVES_SIN_EFECTO]


def test_un_git_lleva_las_claves_apagadas_justo_despues_del_ejecutable():
    argv = ["git", "--no-pager", "rev-parse", "--git-dir"]
    assert gs.endurecer(argv) == [
        "git",
        *PREFIJO,
        "--no-pager",
        "rev-parse",
        "--git-dir",
    ]


@pytest.mark.parametrize(
    "ejecutable",
    [
        "git",
        "git.exe",
        "GIT.EXE",
        "/usr/bin/git",
        "C:\\Program Files\\Git\\cmd\\git.exe",
        "C:/Program Files/Git/cmd/git.exe",
        pathlib.PurePosixPath("/usr/bin/git"),
    ],
)
def test_se_reconoce_git_por_nombre_y_por_ruta(ejecutable):
    argv = [ejecutable, "status"]
    assert gs.es_git(argv)
    assert gs.endurecer(argv) == [ejecutable, *PREFIJO, "status"]


@pytest.mark.parametrize(
    "argv",
    [
        ["bash", "-c", "git status"],
        ["gitk", "--all"],
        ["/usr/bin/legit", "status"],
        ["sh", "git"],
        "git status",
        [],
        None,
        [None, "status"],
        ("tmux", "new-session"),
    ],
)
def test_lo_que_no_es_git_se_devuelve_tal_cual(argv):
    assert not gs.es_git(argv)
    assert gs.endurecer(argv) is argv


def test_acepta_una_tupla_y_devuelve_una_lista():
    salida = gs.endurecer(("git", "status"))
    assert salida == ["git", *PREFIJO, "status"]


@pytest.mark.parametrize("comando", ["diff", "show", "log"])
def test_los_comandos_que_generan_un_diff_no_ejecutan_programas_externos(comando):
    salida = gs.endurecer(["git", "--no-pager", comando, "--binary", "HEAD"])
    assert salida == [
        "git",
        *PREFIJO,
        "--no-pager",
        comando,
        "--no-ext-diff",
        "--no-textconv",
        "--binary",
        "HEAD",
    ]


@pytest.mark.parametrize(
    "argv",
    [
        ["git", "-C", "diff", "status"],
        ["git", "-c", "alias.x=diff", "status", "diff"],
        ["git", "--git-dir", "show", "status"],
        ["git", "--no-pager", "status", "--porcelain", "log"],
        ["git", "rev-parse", "--verify", "diff"],
        ["git", "worktree", "add", "-b", "show", "/tmp/x", "HEAD"],
    ],
)
def test_el_nombre_de_un_comando_como_valor_no_cuenta_como_comando(argv):
    salida = gs.endurecer(argv)
    assert "--no-ext-diff" not in salida
    assert salida == ["git", *PREFIJO, *argv[1:]]


def test_las_opciones_globales_con_valor_aparte_no_se_toman_por_el_comando():
    salida = gs.endurecer(["git", "-C", "/repo", "-c", "a=b", "--no-pager", "diff"])
    assert salida[-3:] == ["diff", "--no-ext-diff", "--no-textconv"]


def test_un_git_sin_comando_solo_lleva_el_prefijo():
    assert gs.endurecer(["git", "--version"]) == ["git", *PREFIJO, "--version"]


def test_es_idempotente():
    una = gs.endurecer(["git", "diff", "--cached"])
    assert gs.endurecer(una) == una


def test_no_modifica_la_lista_que_recibe():
    argv = ["git", "diff"]
    gs.endurecer(argv)
    assert argv == ["git", "diff"]


def _repo_falso():
    llamadas = []

    def original(args, cwd, timeout):
        llamadas.append((args, cwd, timeout))
        return "salida"

    return types.SimpleNamespace(_run_git_subprocess=original), llamadas


def test_el_punto_unico_de_run_git_command_lanza_el_git_endurecido():
    modulo, llamadas = _repo_falso()
    gs._envolver_ejecucion(modulo)
    resultado = modulo._run_git_subprocess(["git", "status"], "/repo", 7)
    assert resultado == "salida"
    assert llamadas == [(["git", *PREFIJO, "status"], "/repo", 7)]


def test_el_punto_unico_se_envuelve_una_sola_vez():
    modulo, llamadas = _repo_falso()
    gs._envolver_ejecucion(modulo)
    primero = modulo._run_git_subprocess
    gs._envolver_ejecucion(modulo)
    assert modulo._run_git_subprocess is primero
    modulo._run_git_subprocess(["git", "status"], None, 1)
    assert llamadas[0][0] == ["git", *PREFIJO, "status"]


def test_el_subprocess_de_un_modulo_endurece_solo_sus_git():
    lanzados = []

    class Falso(types.ModuleType):
        PIPE = -1

        class CalledProcessError(Exception):
            pass

        def run(self, argumentos, *args, **kwargs):
            lanzados.append((argumentos, kwargs))
            return "hecho"

    modulo = types.SimpleNamespace(subprocess=Falso("subprocess"))
    gs._envolver_subprocess(modulo)
    assert modulo.subprocess.run(["git", "add", "-A"], check=True) == "hecho"
    assert modulo.subprocess.run(["sh", "-c", "x"]) == "hecho"
    assert lanzados == [
        (["git", *PREFIJO, "add", "-A"], {"check": True}),
        (["sh", "-c", "x"], {}),
    ]
    # El resto del módulo sigue siendo el de subprocess.
    assert modulo.subprocess.PIPE == -1
    assert modulo.subprocess.CalledProcessError is Falso.CalledProcessError


def test_el_subprocess_se_envuelve_una_sola_vez():
    modulo = types.SimpleNamespace(subprocess=subprocess)
    gs._envolver_subprocess(modulo)
    primero = modulo.subprocess
    gs._envolver_subprocess(modulo)
    assert modulo.subprocess is primero
    assert primero.CalledProcessError is subprocess.CalledProcessError
    assert primero.TimeoutExpired is subprocess.TimeoutExpired
