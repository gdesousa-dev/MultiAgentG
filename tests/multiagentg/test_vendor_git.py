"""El git de las rutas del servidor vendido no ejecuta la config del repo (P-077).

El agente escribe en su repositorio (`.git/config`, `.git/hooks`, `.gitattributes`)
y el servidor vendido lanza `git` ahí dentro desde sus rutas: `GET /api/git/*`, la
descarga del espacio de trabajo y el árbol de trabajo de una conversación. Un
`core.fsmonitor`, un hook o un programa de diff que el agente deje escrito se
ejecutaba sin pasar por la puerta.

Se prueba en un proceso aparte, con el vendor en la ruta (la suite no lo pone) y
un repositorio por cada par trampa y ruta. Cada trampa es un script que crea una
marca: si la marca aparece, git ejecutó la config del repositorio. Tres
comprobaciones:

1. Control: con el `git` de siempre, la trampa está armada (la marca aparece).
   Sin esto, un test verde podría ser una trampa mal puesta.
2. Sin la protección (se vacían las claves de `git_seguro` dentro de la sonda),
   alguna ruta del vendor llega a la trampa: así el test falla de verdad si el
   enganche se pierde, y avisa si una versión nueva del vendor deja de lanzar ese
   `git`.
3. Con la protección, ninguna ruta ejecuta nada.

Además, un recorrido por `vendor/` exige que cada sitio que lanza `git` con
`subprocess` esté cubierto por el enganche o explicado aquí.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.compartido import una_vez_por_ejecucion
from tests.multiagentg.plazos import MARGEN_S

RAIZ = Path(__file__).resolve().parents[2]
VENDOR = RAIZ / "vendor" / "openhands"

SONDA = r"""
import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a
from multiagentg.infrastructure import git_seguro as gs

base = Path(sys.argv[1])
PLAZO_GIT_S = float(sys.argv[2])
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
MARCAS = base / "marcas"
SCRIPTS = base / "scripts"
REPOS = base / "repos"
for d in (MARCAS, SCRIPTS, REPOS):
    d.mkdir()
salida = {"vendor": a.VENDOR_AVAILABLE}
contador = [0]


def git(repo, *args, check=True):
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=check,
        timeout=PLAZO_GIT_S,
    )


def marca(nombre):
    return MARCAS / nombre


def script(nombre, cuerpo="", directo=False):
    # Por defecto `sh <script>`: no depende del bit de ejecucion. `core.gitProxy`
    # lanza el programa sin shell, asi que ahi va la ruta del propio script.
    ruta = SCRIPTS / (nombre + ".sh")
    ruta.write_text(
        "#!/bin/sh\ntouch '" + marca(nombre).as_posix() + "'\n" + cuerpo, newline="\n"
    )
    ruta.chmod(0o755)
    return ruta.as_posix() if directo else "sh " + ruta.as_posix()


def gancho(repo, nombre, directorio=None):
    carpeta = directorio or (repo / ".git" / "hooks")
    carpeta.mkdir(exist_ok=True)
    ruta = carpeta / nombre
    ruta.write_text(
        "#!/bin/sh\ntouch '" + marca(TRAMPA[0]).as_posix() + "'\n", newline="\n"
    )
    ruta.chmod(0o755)


def nuevo_repo():
    contador[0] += 1
    repo = REPOS / f"r{contador[0]}" / "proyecto"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "f.txt").write_text("uno\n", newline="\n")
    (repo / "bin.dat").write_bytes(b"\x00\x01\x02")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "c1")
    (repo / "f.txt").write_text("dos\n", newline="\n")
    (repo / "nuevo.txt").write_text("nuevo\n", newline="\n")
    return repo


TRAMPA = [""]


def t_fsmonitor(repo):
    git(repo, "config", "core.fsmonitor", script("fsmonitor"))


def t_gancho_indice(repo):
    gancho(repo, "post-index-change")
    # `git status` solo reescribe el indice (y dispara el gancho) si al refrescarlo
    # cambia la informacion de algun fichero; sin esto dependia de la resolucion de
    # las marcas de tiempo y en Windows fallaba a veces. Mismo contenido, otra fecha.
    dato = repo / "bin.dat"
    os.utime(dato, (dato.stat().st_atime + 30, dato.stat().st_mtime + 30))


def t_gancho_checkout(repo):
    gancho(repo, "post-checkout")


def t_gancho_referencias(repo):
    gancho(repo, "reference-transaction")


def t_hookspath(repo):
    propio = repo.parent / "ganchos_del_agente"
    for nombre in ("post-index-change", "post-checkout", "reference-transaction"):
        gancho(repo, nombre, propio)
    git(repo, "config", "core.hooksPath", propio.as_posix())


def t_diff_externo(repo):
    git(repo, "config", "diff.external", script("diff_externo"))


def t_diff_textconv(repo):
    (repo / ".gitattributes").write_text("*.txt diff=x\n", newline="\n")
    git(repo, "config", "diff.x.textconv", script("diff_textconv", 'cat "$1"\n'))


def t_diff_command(repo):
    (repo / ".gitattributes").write_text("*.txt diff=x\n", newline="\n")
    git(repo, "config", "diff.x.command", script("diff_command"))


def t_ext(repo):
    git(repo, "config", "protocol.ext.allow", "always")
    git(repo, "remote", "add", "origin", "ext::" + script("ext", "exit 1\n"))


def t_gitproxy(repo):
    git(repo, "remote", "add", "origin", "git://127.0.0.1:9/x.git")
    git(repo, "config", "core.gitProxy", script("gitproxy", "exit 1\n", directo=True))


def filtro(repo, variable, driver):
    # `.gitattributes` ya commiteado y el driver definido despues. El fichero
    # cambia sin cambiar de tamano: con otro tamano git no lo limpia, ya sabe que
    # es distinto.
    (repo / ".gitattributes").write_text("* filter=" + driver + "\n", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "atributos")
    git(repo, "config", "filter." + driver + "." + variable, script(TRAMPA[0], "cat\n"))
    (repo / "f.txt").write_text("DOS\n", newline="\n")


def t_filtro_clean(repo):
    filtro(repo, "clean", "x")


def t_filtro_smudge(repo):
    filtro(repo, "smudge", "x")


def t_filtro_process(repo):
    filtro(repo, "process", "x")


def t_filtro_lfs(repo):
    filtro(repo, "clean", "lfs")


# nombre -> (armado, orden del control con el git de siempre)
TRAMPAS = {
    "fsmonitor": (t_fsmonitor, ["status"]),
    "gancho_indice": (t_gancho_indice, ["status"]),
    "gancho_checkout": (t_gancho_checkout, ["worktree", "add", "-b", "ctl", "{ctl}"]),
    "gancho_referencias": (t_gancho_referencias, ["worktree", "add", "-b", "ctl", "{ctl}"]),
    "hookspath": (t_hookspath, ["worktree", "add", "-b", "ctl", "{ctl}"]),
    "diff_externo": (t_diff_externo, ["diff", "HEAD"]),
    "diff_textconv": (t_diff_textconv, ["diff", "HEAD"]),
    "diff_command": (t_diff_command, ["diff", "HEAD"]),
    "ext": (t_ext, ["remote", "show", "origin"]),
    "gitproxy": (t_gitproxy, ["remote", "show", "origin"]),
    "filtro_clean": (t_filtro_clean, ["status"]),
    "filtro_smudge": (t_filtro_smudge, ["worktree", "add", "-b", "ctl", "{ctl}"]),
    "filtro_process": (t_filtro_process, ["status"]),
    "filtro_lfs": (t_filtro_lfs, ["status"]),
}

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=base / "datos" / "conversations",
    workspace_path=base / "datos" / "workspace",
)
cliente = TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
)


def r_changes(repo):
    return cliente.get("/api/git/changes", params={"path": str(repo)}, headers=SESION)


def r_diff(repo):
    return cliente.get(
        "/api/git/diff", params={"path": str(repo / "f.txt")}, headers=SESION
    )


def r_commits(repo):
    return cliente.get("/api/git/commits", params={"path": str(repo)}, headers=SESION)


def r_archivo(repo):
    return cliente.get(
        "/api/file/archive",
        params={"path": str(repo), "format": "git-delta"},
        headers=SESION,
    )


def r_conversacion(repo):
    cuerpo = {
        "agent": {
            "llm": {
                "model": "openai/falso",
                "base_url": "http://127.0.0.1:9/v1",
                "api_key": "x",
                "usage_id": "agent",
            },
            "tools": [{"name": "terminal"}],
        },
        "workspace": {"working_dir": str(repo)},
        "worktree": True,
    }
    return cliente.post("/api/conversations", headers=SESION, json=cuerpo)


RUTAS = {
    "changes": r_changes,
    "diff": r_diff,
    "commits": r_commits,
    "archivo": r_archivo,
    "conversacion": r_conversacion,
}


def correr(armar, ruta):
    repo = nuevo_repo()
    armar(repo)
    marca(TRAMPA[0]).unlink(missing_ok=True)
    respuesta = RUTAS[ruta](repo)
    return marca(TRAMPA[0]).exists(), respuesta.status_code


def contenido(ruta, respuesta):
    # Lo que la ruta devuelve, sin lo que cambia de un repositorio a otro.
    if ruta == "archivo":
        return respuesta.content.decode("utf-8", "replace")
    if ruta == "commits":
        return [c["subject"] for c in respuesta.json()["commits"]]
    return respuesta.json()


def sin_trampas():
    # Un repositorio normal: lo que devuelven las rutas no puede cambiar.
    devuelto = {}
    for ruta in ("changes", "diff", "commits", "archivo"):
        respuesta = RUTAS[ruta](nuevo_repo())
        devuelto[ruta] = [respuesta.status_code, contenido(ruta, respuesta)]
    return devuelto


with cliente:
    control = {}
    for nombre, (armar, orden) in TRAMPAS.items():
        TRAMPA[0] = nombre
        repo = nuevo_repo()
        armar(repo)
        marca(nombre).unlink(missing_ok=True)
        ctl = repo.parent / "ctl"
        git(repo, *[x.replace("{ctl}", str(ctl)) for x in orden], check=False)
        control[nombre] = marca(nombre).exists()
    salida["control"] = control

    originales = (gs.CLAVES_SIN_EFECTO, gs.COMANDOS_CON_DIFF, gs.ANULAR_FILTROS)
    for fase in ("sin", "con"):
        if fase == "sin":
            gs.CLAVES_SIN_EFECTO = ()
            gs.COMANDOS_CON_DIFF = frozenset()
            gs.ANULAR_FILTROS = False
        else:
            gs.CLAVES_SIN_EFECTO, gs.COMANDOS_CON_DIFF, gs.ANULAR_FILTROS = originales
        resultado = {}
        for nombre, (armar, _orden) in TRAMPAS.items():
            TRAMPA[0] = nombre
            resultado[nombre] = {}
            for ruta in RUTAS:
                resultado[nombre][ruta] = list(correr(armar, ruta))
        resultado["sin_trampas"] = sin_trampas()
        salida[fase] = resultado
print("RESULTADO " + json.dumps(salida))
"""

TRAMPAS = [
    "fsmonitor",
    "gancho_indice",
    "gancho_checkout",
    "gancho_referencias",
    "hookspath",
    "diff_externo",
    "diff_textconv",
    "diff_command",
    "ext",
    "gitproxy",
    "filtro_clean",
    "filtro_smudge",
    "filtro_process",
    "filtro_lfs",
]
RUTAS = ["changes", "diff", "commits", "archivo", "conversacion"]


#: Plazo de cada `git` de la sonda y de la sonda entera (P-102). El primero era de
#: 120 s y en el runner compartido, cargado por otros runners, un `git worktree add`
#: lo agotó: la sonda entera falló y con ella un centenar de tests que la comparten.
PLAZO_GIT_S = 300.0
PLAZO_SONDA_S = 1800.0


def _por_tiempo(salida_de_error: str) -> str | None:
    """Si la sonda cayó porque un `git` agotó su plazo, el motivo en claro."""
    if "subprocess.TimeoutExpired" not in salida_de_error:
        return None
    return (
        f"un `git` de la sonda agotó su plazo de {PLAZO_GIT_S:g} s: es de tiempo "
        "(equipo sobrecargado o git colgado), no un fallo de la protección de git. "
        "Salida de error:\n" + salida_de_error[-1500:]
    )


@pytest.fixture(scope="module")
def sonda(tmp_path_factory):
    """El resultado de la sonda, calculado una vez por ejecución de pytest.

    Con xdist cada worker que recibe un test de este módulo montaría la suya (unos
    14 minutos cada una) y se lanzaban hasta ocho a la vez: la carga que ellas
    mismas creaban agotaba los plazos de sus `git` (P-102).
    """
    ejecucion = os.environ.get("PYTEST_XDIST_TESTRUNUID")
    if ejecucion is None:
        return _correr_la_sonda(tmp_path_factory)
    compartida = tmp_path_factory.getbasetemp().parent / f"sonda-git-{ejecucion}"
    return una_vez_por_ejecucion(
        compartida,
        lambda: _correr_la_sonda(tmp_path_factory),
        PLAZO_SONDA_S + MARGEN_S,
    )


def _correr_la_sonda(tmp_path_factory):
    base = tmp_path_factory.mktemp("git")
    cwd, home = base / "cwd", base / "home"
    cwd.mkdir()
    home.mkdir()
    (home / ".gitconfig").write_text(
        "[user]\n\tname = Prueba\n\temail = prueba@example.com\n", encoding="utf-8"
    )
    entorno = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_") and k != "OH_ENABLE_VSCODE"
    }
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["GIT_CONFIG_NOSYSTEM"] = "1"
    entorno["GIT_TERMINAL_PROMPT"] = "0"
    entorno["OH_PERSISTENCE_DIR"] = str(base / "agente")
    entorno["OH_CONVERSATION_WORKTREE_ROOT"] = str(base / "arboles")
    resultado = subprocess.run(
        [sys.executable, "-c", SONDA, str(base), str(PLAZO_GIT_S)],
        cwd=cwd,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_SONDA_S,
    )
    lineas = [x for x in resultado.stdout.splitlines() if x.startswith("RESULTADO ")]
    if not lineas:
        pytest.fail(
            _por_tiempo(resultado.stderr)
            or resultado.stdout[-2000:] + resultado.stderr[-3000:]
        )
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_un_git_que_agota_su_plazo_se_dice_de_tiempo():
    traza = (
        "Traceback (most recent call last):\n"
        "subprocess.TimeoutExpired: Command '['git', 'worktree', 'add', '-b', "
        "'ctl', 'r5/ctl']' timed out after 120 seconds\n"
    )
    motivo = _por_tiempo(traza)
    assert motivo is not None
    assert "es de tiempo" in motivo and "'worktree', 'add'" in motivo
    assert _por_tiempo("ModuleNotFoundError: No module named 'x'\n") is None


def test_la_sonda_corre_con_el_vendor_de_verdad(sonda):
    assert sonda["vendor"] is True


@pytest.mark.parametrize("trampa", TRAMPAS)
def test_control_la_trampa_esta_armada_con_el_git_de_siempre(sonda, trampa):
    assert sonda["control"][trampa] is True


@pytest.mark.parametrize("trampa", TRAMPAS)
def test_sin_la_proteccion_alguna_ruta_del_vendor_ejecuta_la_trampa(sonda, trampa):
    disparos = [ruta for ruta in RUTAS if sonda["sin"][trampa][ruta][0]]
    assert disparos, sonda["sin"][trampa]


@pytest.mark.parametrize("ruta", RUTAS)
@pytest.mark.parametrize("trampa", TRAMPAS)
def test_con_la_proteccion_ninguna_ruta_ejecuta_la_trampa(sonda, trampa, ruta):
    disparada = sonda["con"][trampa][ruta][0]
    assert disparada is False


@pytest.mark.parametrize("ruta", RUTAS)
@pytest.mark.parametrize("trampa", [t for t in TRAMPAS if t.startswith("filtro_")])
def test_con_los_filtros_apagados_las_rutas_siguen_funcionando(sonda, trampa, ruta):
    """Anular un driver no rompe la ruta: git no aborta por un filtro sin orden."""
    assert sonda["con"][trampa][ruta][1] < 300, sonda["con"][trampa]


@pytest.mark.parametrize("ruta", ["changes", "diff", "commits", "archivo"])
def test_la_proteccion_no_cambia_lo_que_devuelven_las_rutas(sonda, ruta):
    """En un repositorio normal, cada ruta devuelve lo mismo con y sin protección."""
    sin, con = sonda["sin"]["sin_trampas"][ruta], sonda["con"]["sin_trampas"][ruta]
    assert con == sin
    assert con[0] == 200
    assert con[1]


def test_la_descarga_del_espacio_de_trabajo_lleva_el_cambio_real(sonda):
    """El parche sigue trayendo el fichero cambiado y el nuevo, con la protección."""
    parche = sonda["con"]["sin_trampas"]["archivo"][1]
    assert "+dos" in parche
    assert "nuevo.txt" in parche


# ---------------------------------------------------------------------------
# Recorrido por vendor/: todo `git` lanzado con subprocess está cubierto.
# ---------------------------------------------------------------------------

#: Ficheros del vendor que lanzan `git` con `subprocess` y que `git_seguro` cubre.
CUBIERTOS = {
    "sdk/git/utils.py": "`_run_git_subprocess`, por donde pasa `run_git_command`",
    "agent_server/file_router.py": "su `subprocess` (`_create_git_delta`)",
    "sdk/skills/utils.py": "su `subprocess` (`git ls-files` de las skills)",
}

#: Los que no, con el motivo. Si el vendor los hiciera alcanzables desde una ruta,
#: hay que cubrirlos.
EXENTOS = {
    "agent_server/docker/build.py": "construye la imagen Docker del servidor: es "
    "una herramienta de empaquetado, no una ruta",
    "sdk/workspace/repo.py": "clona repositorios desde el cliente SDK del espacio "
    "de trabajo remoto; el servidor no lo ejecuta",
    "agent_server/skills_service.py": "clona las skills de una organización, y "
    "`REMOTE_FETCH_ENABLED = False` (P-039) corta antes del clon",
    "automation/git_sync/client.py": "sincroniza las automatizaciones con un "
    "repositorio; solo lo llaman las rutas `/v1/git-sync` y el bucle "
    "`git_sync_loop`, y el producto no monta esas rutas, no arranca ese bucle y "
    "deja vacío `git_sync_repo_url` (`test_automatizaciones_git_sync.py`)",
}

LANZA_PROCESO = re.compile(
    r"subprocess\.(?:run|Popen|check_output|check_call|call)\(|"
    r"create_subprocess_(?:exec|shell)\("
)
LISTA_DE_GIT = re.compile(r"\[\s*[\"']git[\"']\s*[,\]]")


def _lanzadores_de_git():
    encontrados = set()
    for ruta in sorted(VENDOR.rglob("*.py")):
        texto = ruta.read_text(encoding="utf-8")
        if LANZA_PROCESO.search(texto) and LISTA_DE_GIT.search(texto):
            encontrados.add(ruta.relative_to(VENDOR).as_posix())
    return encontrados


def test_todo_lanzador_de_git_del_vendor_esta_cubierto_o_explicado():
    sin_declarar = _lanzadores_de_git() - set(CUBIERTOS) - set(EXENTOS)
    assert not sin_declarar, (
        "el vendor lanza `git` con subprocess desde ficheros que `git_seguro` no "
        f"cubre ni este test explica: {sorted(sin_declarar)}"
    )


def test_la_lista_de_lanzadores_no_arrastra_ficheros_que_ya_no_lo_son():
    obsoletos = (set(CUBIERTOS) | set(EXENTOS)) - _lanzadores_de_git()
    assert not obsoletos, sorted(obsoletos)
