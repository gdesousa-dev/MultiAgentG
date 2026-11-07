"""Reescritura de los `git` que lanza el servidor vendido (P-077).

La prueba de extremo a extremo, con las rutas del vendor y repositorios con
trampas de verdad, está en `test_vendor_git.py`. Aquí, la pieza pura: qué lista
de argumentos sale de `endurecer` y cómo se engancha sin el vendor. Al final, la
carrera de P-096: un driver que se cuela en la config entre la lectura y el
lanzamiento.
"""

import os
import pathlib
import subprocess
import threading
import types

import pytest

from multiagentg.infrastructure import git_seguro as gs

PREFIJO = gs.prefijo_seguro()

#: Plazo de red de seguridad de cada `git` de la carrera (P-102): no es lo que se
#: mide, es el tope para que un `git` colgado no cuelgue el test.
PLAZO_GIT_S = 300.0

#: Vueltas de la carrera: en cada una hay una lectura de la config y un
#: lanzamiento, y el agente está reescribiendo la config sin parar.
VUELTAS_CARRERA = 40


def _entorno_aislado(tmp_path):
    """Un entorno sin la config del usuario real ni la del sistema."""
    casa = tmp_path / "casa"
    casa.mkdir()
    (casa / ".gitconfig").write_text(
        "[user]\n\tname = Prueba\n\temail = prueba@example.com\n", newline="\n"
    )
    entorno = {
        clave: valor
        for clave, valor in os.environ.items()
        if not clave.startswith("GIT_")
    }
    entorno["HOME"] = str(casa)
    entorno["USERPROFILE"] = str(casa)
    entorno["GIT_CONFIG_NOSYSTEM"] = "1"
    entorno["GIT_CONFIG_GLOBAL"] = str(casa / ".gitconfig")
    entorno["GIT_TERMINAL_PROMPT"] = "0"
    return entorno


def _repo_con_carrera(tmp_path, entorno):
    """Un repo con `* filter=carrera` ya commiteado y el driver sin definir.

    El driver se define (se cuela) en la ventana entre la lectura y el
    lanzamiento, como haría un proceso del agente. Devuelve
    (repo, marca, config, config_limpia, config_con_el_driver).
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    marcas = tmp_path / "marcas"
    marcas.mkdir()
    script = tmp_path / "carrera.sh"
    script.write_text(
        "#!/bin/sh\ntouch '" + (marcas / "carrera").as_posix() + "'\ncat\n",
        newline="\n",
    )
    script.chmod(0o755)

    def git(*args, check=True):
        return subprocess.run(
            ["git", *args],
            cwd=repo,
            env=entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=check,
            timeout=PLAZO_GIT_S,
        )

    git("init", "-q", "-b", "main")
    (repo / ".gitattributes").write_text("* filter=carrera\n", newline="\n")
    (repo / "a.txt").write_text("uno\n", newline="\n")
    git("add", "-A")
    git("commit", "-q", "-m", "c1")
    # Mismo tamaño que en el índice: con otro tamaño git ya sabe que cambió y no
    # limpia el fichero, así que el filtro no llegaría a correr.
    (repo / "a.txt").write_text("dos\n", newline="\n")
    config = repo / ".git" / "config"
    limpia = config.read_text(encoding="utf-8")
    con_el_driver = (
        limpia + '[filter "carrera"]\n\tclean = sh ' + script.as_posix() + "\n"
    )
    marca = marcas / "carrera"
    marca.unlink(missing_ok=True)
    return repo, marca, config, limpia, con_el_driver


def test_un_driver_que_se_cuela_entre_la_lectura_y_el_lanzamiento_no_corre(tmp_path):
    """P-096: la carrera entre leer los filtros y lanzar git no deja pasar el driver."""
    entorno = _entorno_aislado(tmp_path)
    repo, marca, config, limpia, con_el_driver = _repo_con_carrera(tmp_path, entorno)
    parar = threading.Event()

    def reescribir():
        while not parar.is_set():
            for contenido in (con_el_driver, limpia):
                if parar.is_set():
                    return
                tmp = config.with_name(config.name + ".tmp")
                try:
                    # Escritura atómica: git nunca lee la config a medias.
                    tmp.write_text(contenido, encoding="utf-8")
                    os.replace(tmp, config)
                except OSError:
                    # git la tenía abierta: se queda lo que había y se reintenta.
                    pass

    hilo = threading.Thread(target=reescribir, daemon=True)
    hilo.start()
    devueltos = 0
    try:
        for vuelta in range(VUELTAS_CARRERA):
            lista = gs.endurecer(["git", "status", "--porcelain"], str(repo), entorno)
            resultado = subprocess.run(
                lista,
                cwd=str(repo),
                env=entorno,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=PLAZO_GIT_S,
            )
            if resultado.returncode == 0 and "a.txt" in resultado.stdout:
                devueltos += 1
            assert not marca.exists(), (
                f"el driver colado corrió en la vuelta {vuelta}: la lectura vio la "
                "config sin el driver y el lanzamiento la vio con él"
            )
    finally:
        parar.set()
        hilo.join(timeout=30)
    assert devueltos, "la ruta no llegó a funcionar ni una vez"
    assert not marca.exists()


# ---------------------------------------------------------------------------
# Los nombres salen también de los atributos comprometidos (P-096)
# ---------------------------------------------------------------------------


def _repo_con_atributos(tmp_path, entorno, attrs, driver=None, variables=("clean",)):
    """Un repo con esos `.gitattributes` ya commiteados y el driver ya definido.

    El driver se define después de commitear los atributos, como en las trampas
    de `test_vendor_git.py`: si se definiera antes, el `clean` ya habría
    transformado el fichero al añadirlo.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    marcas = tmp_path / "marcas"
    marcas.mkdir()

    def git(*args, check=True):
        return subprocess.run(
            ["git", *args],
            cwd=repo,
            env=entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=check,
            timeout=PLAZO_GIT_S,
        )

    git("init", "-q", "-b", "main")
    for carpeta, contenido in attrs.items():
        destino = repo / carpeta / ".gitattributes"
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(contenido, newline="\n")
    (repo / "a.txt").write_text("uno\n", newline="\n")
    git("add", "-A")
    git("commit", "-q", "-m", "atributos")
    (repo / "a.txt").write_text("dos\n", newline="\n")
    if driver is not None:
        for variable in variables:
            script = tmp_path / f"{driver}.{variable}.sh"
            script.write_text(
                "#!/bin/sh\ntouch '"
                + (marcas / f"{driver}.{variable}").as_posix()
                + "'\ncat\n",
                newline="\n",
            )
            script.chmod(0o755)
            git("config", f"filter.{driver}.{variable}", "sh " + script.as_posix())
    return repo, marcas


def _ruta_del_include(salida):
    """La ruta del fichero controlado de la lista de `endurecer`, o None."""
    for argumento in salida:
        if argumento.startswith("include.path="):
            return argumento[len("include.path=") :]
    return None


def test_los_nombres_de_los_atributos_se_leen_de_la_raiz_y_de_info(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(
        tmp_path,
        entorno,
        {"": "* filter=raiz\n*.bin filter=otro\n"},
    )
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text(
        "*.png filter=lfs\n", newline="\n"
    )
    assert gs.nombres_en_los_atributos(["git", "status"], 1, str(repo), entorno) == [
        "lfs",
        "otro",
        "raiz",
    ]


def test_un_nombre_con_igual_o_corchetes_se_lee(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(
        tmp_path, entorno, {"": "* filter=a=b\n* filter=c]d\n"}
    )
    assert gs.nombres_en_los_atributos(["git", "status"], 1, str(repo), entorno) == [
        "a=b",
        "c]d",
    ]


def test_un_nombre_con_comilla_o_barra_se_queda_fuera(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(
        tmp_path, entorno, {"": '* filter=a"b\n* filter=c\\d\n'}
    )
    assert gs.nombres_en_los_atributos(["git", "status"], 1, str(repo), entorno) == []


def test_sin_atributos_no_hay_nombres_que_fijar(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(tmp_path, entorno, {"": "*.txt text=auto\n"})
    assert gs.nombres_en_los_atributos(["git", "status"], 1, str(repo), entorno) == []


def test_sin_saber_la_raiz_del_arbol_no_hay_nombres(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    _repo_con_atributos(tmp_path, entorno, {"": "* filter=x\n"})
    # Sin `cwd` ni opciones de ubicación no se sabe de qué árbol se trata.
    assert gs.nombres_en_los_atributos(["git", "status"], 1, None, entorno) == []


def test_la_raiz_sale_de_las_opciones_de_ubicacion(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(tmp_path, entorno, {"": "* filter=x\n"})
    assert gs.nombres_en_los_atributos(
        ["git", "-C", str(repo), "status"], 3, None, entorno
    ) == ["x"]
    assert gs.nombres_en_los_atributos(
        ["git", "--work-tree", str(repo), "status"], 3, None, entorno
    ) == ["x"]


def test_el_include_se_lee_del_mismo_sitio_que_el_lanzamiento(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(tmp_path, entorno, {"": "* filter=x\n"}, driver="x")
    desde_c = gs.endurecer(["git", "-C", str(repo), "status"], None, entorno)
    desde_git_dir = gs.endurecer(
        ["git", "--git-dir", str(repo / ".git"), "status"], str(repo), entorno
    )
    desde_work_tree = gs.endurecer(
        ["git", "--work-tree", str(repo), "status"], None, entorno
    )
    for salida in (desde_c, desde_git_dir, desde_work_tree):
        assert _ruta_del_include(salida) is not None
        # El include va después de los `-c` de la config y antes del comando.
        assert salida[-1] == "status"


def test_el_include_fija_los_nombres_vacios_y_no_requeridos(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(
        tmp_path, entorno, {"": "* filter=lfa\n*.bin filter=lfb\n"}
    )
    salida = gs.endurecer(["git", "status"], str(repo), entorno)
    with open(_ruta_del_include(salida), encoding="utf-8") as fichero:
        cuerpo = fichero.read()
    assert cuerpo == (
        '[filter "lfa"]\n\tclean =\n\tsmudge =\n\tprocess =\n\trequired = false\n'
        '[filter "lfb"]\n\tclean =\n\tsmudge =\n\tprocess =\n\trequired = false\n'
    )
    # El include va después de los `-c` de la config y antes del comando.
    assert salida[-1] == "status"


def test_la_ruta_del_include_no_cambia_con_los_mismos_nombres(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(tmp_path, entorno, {"": "* filter=x\n"})
    una = gs.endurecer(["git", "status"], str(repo), entorno)
    otra = gs.endurecer(["git", "status"], str(repo), entorno)
    assert una == otra


def test_sin_nombres_que_fijar_no_se_escribe_ningun_include(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(tmp_path, entorno, {"": "* text=auto\n"}, driver="x")
    salida = gs.endurecer(["git", "status"], str(repo), entorno)
    assert not any("include.path" in a for a in salida)
    assert "filter.x.clean=" in salida  # el driver de la config sí se anula con -c


def test_lfs_con_las_ordenes_de_git_lfs_no_se_fija_en_el_include(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(tmp_path, entorno, {"": "*.png filter=lfs\n"})
    for nombre, valor in (
        ("filter.lfs.clean", "git-lfs clean -- %f"),
        ("filter.lfs.smudge", "git-lfs smudge -- %f"),
        ("filter.lfs.process", "git-lfs filter-process"),
    ):
        subprocess.run(
            ["git", "config", nombre, valor],
            cwd=repo,
            env=entorno,
            check=True,
            capture_output=True,
        )
    salida = gs.endurecer(["git", "status"], str(repo), entorno)
    assert _ruta_del_include(salida) is None


def test_lfs_sin_ordenes_en_la_config_si_se_fija_en_el_include(tmp_path):
    """Con el nombre a secas el agente escribiría ahí su script (P-089)."""
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(tmp_path, entorno, {"": "*.png filter=lfs\n"})
    salida = gs.endurecer(["git", "status"], str(repo), entorno)
    assert _ruta_del_include(salida) is not None


def test_un_nombre_con_igual_se_puede_fijar_en_el_include(tmp_path):
    """Un `-c` no apaga `[filter "a=b"]`; una sección del fichero sí."""
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(tmp_path, entorno, {"": "* filter=a=b\n"})
    salida = gs.endurecer(["git", "status"], str(repo), entorno)
    assert _ruta_del_include(salida) is not None


@pytest.mark.parametrize("nombre", ['a"b', "a\\b"])
def test_un_nombre_que_no_cabe_en_una_seccion_se_queda_con_los_c(tmp_path, nombre):
    entorno = _entorno_aislado(tmp_path)
    repo, _ = _repo_con_atributos(tmp_path, entorno, {"": f"* filter={nombre}\n"})
    salida = gs.endurecer(["git", "status"], str(repo), entorno)
    assert _ruta_del_include(salida) is None


def test_el_include_no_cambia_el_contenido_del_indice_ni_del_arbol(tmp_path):
    entorno = _entorno_aislado(tmp_path)
    repo, marcas = _repo_con_atributos(
        tmp_path,
        entorno,
        {"": "* filter=x\n"},
        driver="x",
        variables=("clean", "smudge"),
    )

    def endurecido(*args):
        return subprocess.run(
            gs.endurecer(["git", *args], str(repo), entorno),
            cwd=repo,
            env=entorno,
            check=True,
            capture_output=True,
            timeout=PLAZO_GIT_S,
        )

    # `commit` limpia el fichero para compararlo con el índice, como `status`,
    # así que también tiene que ir endurecido.
    endurecido("add", "-A")
    indice = subprocess.run(
        ["git", "cat-file", "-p", ":a.txt"],
        cwd=repo,
        env=entorno,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_GIT_S,
    ).stdout
    endurecido("commit", "-q", "-m", "dos")
    arbol = tmp_path / "wt"
    endurecido("worktree", "add", "-q", "-b", "rama", str(arbol))
    assert indice == "dos\n"
    assert (arbol / "a.txt").read_text(encoding="utf-8") == "dos\n"
    assert list(marcas.iterdir()) == []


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
