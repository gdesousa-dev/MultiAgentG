"""C9 (contexto-repomap): símbolos y PageRank con un presupuesto de tokens.

La prueba primero, como manda la doctrina: esto estaba rojo antes de tallar
nada. Lo que se exige aquí es lo que el registro promete para el module —un mapa
de un repo grande que cabe en un presupuesto de tokens, cacheado en disco y
determinista— más las garantías del corte (R1, R4/R6 y la repetibilidad).

Buena parte de las pruebas miden de verdad: generan un repo en un temporal y
piden el mapa. Es lento a propósito (unos segundos la más grande) porque la
alternativa sería mockear `tree_sitter`, `networkx` y `diskcache` a la vez, que
es justo lo que la doctrina llama «prueba que se pasa sola».

El mapa puede pasarse del presupuesto hasta un 15 %: es la tolerancia del
componente (`ok_err = 0.15`), que se queda con el árbol que más se acerque aunque
se pase un poco en vez de devolver uno mucho más pequeño. Las pruebas de tamaño
llevan ese margen escrito en vez de esconderlo.
"""

import ast
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from typing import NoReturn

import pytest

from multiagentg.application.repomap import (
    RepoMap,
    filter_important_files,
    find_src_files,
    get_scm_fname,
    is_important,
)
from multiagentg.infrastructure.repomap import CACHE_DIR, DiskRepoIO, DiskTagCache
from multiagentg.tooling import modules, layers

module = "contexto-repomap"
REPO = Path(__file__).resolve().parents[2]
NUCLEO = REPO / "src" / "multiagentg" / "application" / "repomap"
ADAPTADORES = REPO / "src" / "multiagentg" / "infrastructure" / "repomap"
QUERIES = NUCLEO / "queries"

#: Los dos ficheros que vienen del componente; el resto los escribimos nosotros.
DEL_componente = ("important.py", "repomap.py")

#: El criterio del registro dice «un repo de 100.000 líneas». Medido en el
#: taller: 500 ficheros y 101.500 líneas se mapean en 7,8 s en esta máquina.
GRANDE_FICHEROS = 500
GRANDE_LINEAS = 200

#: Tolerancia del componente: acepta un árbol que se pase del presupuesto hasta un
#: 15 % si es lo que más se acerca.
TOLERANCIA = 1.15

#: Lo que el núcleo no puede importar porque sería tocar el mundo (R4).
PROHIBIDO_EN_EL_NUCLEO = {
    "diskcache",
    "sqlite3",
    "shutil",
    "tempfile",
    "urllib",
    "requests",
    "httpx",
    "socket",
    "http",
    "pathspec",
}


# ------------------------------------------------------------------ utillaje
class Tokens:
    """Contador de tokens del test: un carácter de cada cuatro.

    El puerto `TokenCounter` solo pide `token_count`, así que no hace falta
    tiktoken (que no es dependencia del proyecto) para probar el presupuesto.
    """

    def token_count(self, text: str) -> int:
        return max(1, len(text) // 4)


class MapaEspia(RepoMap):
    """Un `RepoMap` que cuenta los ficheros que parsea de verdad.

    Contar lecturas no serviría: el mapa lee cada fichero dos veces por pasada
    (una para sacar los símbolos con tree-sitter y otra para dibujar el árbol), y
    lo que la caché de disco evita es el **parseo**, no la lectura. Medido: en la
    segunda pasada las lecturas siguen ahí y los parseos son cero.
    """

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.parseados: list[str] = []

    def get_tags_raw(self, fname, rel_fname):
        self.parseados.append(fname)
        return super().get_tags_raw(fname, rel_fname)


class CacheRota:
    """Un `TagCache` que falla siempre: obliga a la política de recuperación."""

    def _fallo(self) -> NoReturn:
        from multiagentg.application.repomap import TagCacheError

        raise TagCacheError("el disco está lleno")

    def get(self, key: str) -> object:
        self._fallo()

    def __getitem__(self, key: str) -> object:
        self._fallo()

    def __setitem__(self, key: str, value: object) -> None:
        self._fallo()

    def __len__(self) -> int:
        return 0

    def recreate(self) -> "CacheRota":
        self._fallo()


def _fuente(i: int, lineas: int) -> str:
    """Un fichero de unas `lineas` líneas con defs que se referencian entre sí."""
    cuerpo = "".join(
        f"def funcion_{i}_{j}(a, b):\n    return clase_{i}().metodo_0(a) + b\n"
        for j in range(lineas // 2)
    )
    return (
        f"class clase_{i}:\n    def metodo_0(self, x):\n        return x\n\n{cuerpo}\n"
    )


@pytest.fixture
def repo_pequeno(tmp_path: Path) -> Path:
    """Un fichero muy referenciado, otro que nadie mira y tres que lo usan."""
    (tmp_path / "comun.py").write_text(
        "class ClaseComun:\n"
        + "".join(
            f"    def metodo_comun_{j}(self):\n        return {j}\n" for j in range(20)
        ),
        encoding="utf-8",
    )
    (tmp_path / "suelto.py").write_text(
        "class ClaseSuelta:\n"
        + "".join(
            f"    def metodo_suelto_{j}(self):\n        return {j}\n" for j in range(20)
        ),
        encoding="utf-8",
    )
    for i, nombre in enumerate(("alfa.py", "beta.py", "gamma.py")):
        (tmp_path / nombre).write_text(
            "from comun import ClaseComun\n\n"
            + "".join(
                f"def usar_{i}_{j}():\n    return ClaseComun().metodo_comun_{j}()\n"
                for j in range(10)
            ),
            encoding="utf-8",
        )
    (tmp_path / "README.md").write_text(
        "# demo\n\nUn proyecto de prueba.\n", encoding="utf-8"
    )
    return tmp_path


@pytest.fixture
def repo_grande(tmp_path: Path) -> Path:
    """El repo del criterio de aceptación: 500 ficheros, 100.000 líneas."""
    for i in range(GRANDE_FICHEROS):
        (tmp_path / f"modulo_{i:04d}.py").write_text(
            _fuente(i, GRANDE_LINEAS), encoding="utf-8"
        )
    return tmp_path


def _cache(root: Path) -> Path:
    """Dónde poner la caché en las pruebas: fuera del repo que se mapea.

    El adaptador la pone dentro del repo por defecto, como el componente. Aquí se
    saca porque `find_src_files` recorre el disco y devolvería también
    `cache.db`, que acabaría dentro del propio mapa.
    """
    return root.parent / f"{root.name}-cache"


def _mapa(root: Path, presupuesto: int = 1024, chat=None, io=None, cache=None, **extra):
    """Un mapa del repo `root` con los adaptadores de verdad, salvo lo que se pase."""
    with ExitStack() as recursos:
        if cache is None:
            cache = recursos.enter_context(DiskTagCache(root, _cache(root)))
        mapa = RepoMap(
            map_tokens=presupuesto,
            root=str(root),
            main_model=Tokens(),
            io=io if io is not None else DiskRepoIO(),
            tags_cache=cache,
        )
        ficheros = find_src_files(str(root))
        return mapa.get_repo_map(list(chat or []), ficheros, **extra)


def _defs_en(mapa: str, prefijo: str) -> int:
    return sum(1 for j in range(20) if f"{prefijo}_{j}(" in mapa)


# ------------------------------------------------------------ comportamiento
def test_encuentra_los_ficheros_fuente_del_repo(repo_pequeno: Path) -> None:
    """El recorrido del disco es del componente y sigue siendo suyo.

    Ojo con el nombre, que engaña: el componente devuelve **todos** los ficheros del
    árbol, no solo los de código. Ya decide el mapa qué se puede parsear.
    """
    nombres = sorted(Path(f).name for f in find_src_files(str(repo_pequeno)))
    assert nombres == [
        "README.md",
        "alfa.py",
        "beta.py",
        "comun.py",
        "gamma.py",
        "suelto.py",
    ]
    # Un fichero suelto también vale como repo.
    assert find_src_files(str(repo_pequeno / "comun.py")) == [
        str(repo_pequeno / "comun.py")
    ]


def test_el_mapa_cabe_en_el_presupuesto_de_tokens(repo_grande: Path) -> None:
    """Criterio del registro: 100.000 líneas mapeadas dentro del presupuesto."""
    ficheros = find_src_files(str(repo_grande))
    assert len(ficheros) == GRANDE_FICHEROS
    lineas = sum(
        len(p.read_text(encoding="utf-8").splitlines())
        for p in repo_grande.glob("*.py")
    )
    assert lineas >= 100_000

    presupuesto = 1024
    mapa = _mapa(repo_grande, presupuesto)
    assert mapa is not None
    usado = Tokens().token_count(mapa)
    assert usado > presupuesto // 2, f"el mapa apenas ocupa nada: {usado} tokens"
    assert usado <= presupuesto * TOLERANCIA, (
        f"{usado} tokens con presupuesto {presupuesto}"
    )
    # Y de verdad es un mapa: ficheros con sus símbolos.
    assert "modulo_0000.py" in mapa
    assert "│" in mapa


def test_la_segunda_llamada_no_vuelve_a_parsear(repo_pequeno: Path) -> None:
    """Criterio del registro: la caché de disco evita volver a parsear."""
    ficheros = find_src_files(str(repo_pequeno))
    with DiskTagCache(repo_pequeno, _cache(repo_pequeno)) as cache:
        primero = MapaEspia(
            map_tokens=1024,
            root=str(repo_pequeno),
            main_model=Tokens(),
            io=DiskRepoIO(),
            tags_cache=cache,
        )
        uno = primero.get_repo_map([], ficheros)
        assert len(primero.parseados) == len(ficheros), "la primera pasada parsea todo"

    # Instancia nueva, caché nueva, mismo directorio: el parseo ya está pagado.
    with DiskTagCache(repo_pequeno, _cache(repo_pequeno)) as cache:
        segundo = MapaEspia(
            map_tokens=1024,
            root=str(repo_pequeno),
            main_model=Tokens(),
            io=DiskRepoIO(),
            tags_cache=cache,
        )
        dos = segundo.get_repo_map([], ficheros)
        assert segundo.parseados == []
        assert dos == uno


def test_la_cache_vive_donde_se_le_diga(repo_pequeno: Path) -> None:
    """Por defecto dentro del repo, como el componente; y se puede sacar de ahí."""
    with DiskTagCache(repo_pequeno) as cache:
        cache["x"] = 1
    assert (repo_pequeno / CACHE_DIR).is_dir()

    fuera = repo_pequeno.parent / "otro-sitio"
    with DiskTagCache(repo_pequeno, fuera) as otra:
        otra["y"] = 2
        assert (fuera / "cache.db").is_file()
        assert otra["y"] == 2


@pytest.mark.parametrize("falla", [False, True])
def test_la_cache_cierra_sqlite_al_salir_del_contexto(
    tmp_path: Path, falla: bool
) -> None:
    """El cierre es real incluso al abortar el mapa, también medible en 3.11."""
    cache = DiskTagCache(tmp_path)
    conexion = cache._cache._con
    try:
        with cache:
            cache["dato"] = 42
            if falla:
                raise ValueError("mapa abortado")
    except ValueError as err:
        assert falla
        assert str(err) == "mapa abortado"
    else:
        assert not falla
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        conexion.execute("SELECT 1")

    # Cerrar la conexión no borra la caché persistida.
    with DiskTagCache(tmp_path) as reabierta:
        assert reabierta["dato"] == 42


def test_close_es_idempotente(tmp_path: Path) -> None:
    cache = DiskTagCache(tmp_path)
    conexion = cache._cache._con
    cache.close()
    cache.close()
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        conexion.execute("SELECT 1")


def test_recrear_no_pierde_el_dueno_de_la_conexion(tmp_path: Path) -> None:
    """Recuperarse de una caché rota no deja una nueva conexión sin dueño."""
    with DiskTagCache(tmp_path) as cache:
        cache["viejo"] = 1
        anterior = cache._cache._con
        recuperada = cache.recreate()
        assert recuperada is cache
        assert recuperada.get("viejo") is None
        assert len(recuperada) == 0
        recuperada["nuevo"] = 2
        actual = recuperada._cache._con
        with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
            anterior.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        actual.execute("SELECT 1")


def test_el_mapa_es_determinista(repo_pequeno: Path) -> None:
    """Sin red y con la misma entrada, el mapa sale igual dos veces."""
    uno = _mapa(repo_pequeno, 4096)
    dos = _mapa(repo_pequeno, 4096)
    assert uno is not None
    assert uno == dos


def test_el_mapa_sale_igual_en_otro_proceso(repo_pequeno: Path) -> None:
    """«Determinista» quiere decir también entre procesos, no solo en este.

    El componente recorría conjuntos al montar el grafo (`idents`, `defines[ident]`,
    `definers`, los ficheros sin etiquetas) y el orden de un conjunto de cadenas
    depende de PYTHONHASHSEED. No cambia qué aristas tiene el grafo, pero sí el
    orden en que `nx.pagerank` suma los pesos, y con miles de rangos casi
    empatados eso cambia qué ficheros entran en el mapa: medido antes de
    ordenar los recorridos, un repo de 500 ficheros daba tres mapas distintos
    (mismo tamaño, distinto contenido) con tres semillas.
    """
    sonda = repo_pequeno.parent / "sonda.py"
    sonda.write_text(
        "import hashlib, pathlib, sys\n"
        "from multiagentg.application.repomap import RepoMap, find_src_files\n"
        "from multiagentg.infrastructure.repomap import DiskRepoIO, DiskTagCache\n"
        "class Tokens:\n"
        "    def token_count(self, text):\n"
        "        return max(1, len(text) // 4)\n"
        "root = pathlib.Path(sys.argv[1])\n"
        "with DiskTagCache(root, root.parent / 'sonda-cache') as cache:\n"
        "    mapa = RepoMap(\n"
        "    map_tokens=4096,\n"
        "    root=str(root),\n"
        "    main_model=Tokens(),\n"
        "    io=DiskRepoIO(),\n"
        "    tags_cache=cache,\n"
        ").get_repo_map([], find_src_files(str(root)))\n"
        "print(hashlib.sha256(mapa.encode()).hexdigest())\n",
        encoding="utf-8",
    )

    def resumen(semilla: str) -> str:
        resultado = subprocess.run(
            [sys.executable, str(sonda), str(repo_pequeno)],
            capture_output=True,
            text=True,
            check=True,
            cwd=str(REPO),
            env={
                **os.environ,
                "PYTHONHASHSEED": semilla,
                "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
            },
        )
        return resultado.stdout.strip()

    assert resumen("1") == resumen("12345"), "el mapa cambia con la semilla del hash"
    aqui = _mapa(repo_pequeno, 4096)
    assert aqui is not None
    assert resumen("1") == hashlib.sha256(aqui.encode()).hexdigest()


def test_lo_muy_referenciado_sobrevive_al_corte(repo_pequeno: Path) -> None:
    """El PageRank decide qué entra cuando el presupuesto no da para todo."""
    mapa = _mapa(repo_pequeno, 300)
    assert mapa is not None
    comun = _defs_en(mapa, "metodo_comun")
    suelto = _defs_en(mapa, "metodo_suelto")
    assert comun > 0, "el fichero que tres ficheros referencian debería entrar"
    assert suelto < 20, "con este presupuesto algo tenía que quedarse fuera"
    assert comun > suelto, f"el ranking no manda: {comun} frente a {suelto}"


def test_los_ficheros_del_chat_no_salen_en_el_mapa(repo_pequeno: Path) -> None:
    """Lo que ya está en el contexto no se repite: ahí está la mitad del ahorro."""
    mapa = _mapa(repo_pequeno, 4096, chat=[str(repo_pequeno / "comun.py")])
    assert mapa is not None
    assert "comun.py" not in mapa
    assert "suelto.py" in mapa


def test_los_ficheros_que_explican_el_repo_se_reconocen() -> None:
    """El trozo de `special.py`: qué ficheros importan aunque no tengan símbolos."""
    importantes = filter_important_files(
        ["README.md", "pyproject.toml", "motor.py", ".gitignore", "datos.csv"]
    )
    assert importantes == ["README.md", "pyproject.toml", ".gitignore"]
    assert is_important("LICENSE")
    assert not is_important("motor.py")


def test_el_readme_sale_en_el_mapa_cuando_hay_sitio(repo_pequeno: Path) -> None:
    """Con presupuesto de sobra el mapa incluye los ficheros sin símbolos.

    Medido, porque el componente promete otra cosa: `filter_important_files` existe
    para poner esos ficheros al principio de la lista y que sobrevivan al corte,
    pero la rama nunca dispara —los ficheros sin símbolos ya van añadidos al
    final de `ranked_tags`, así que el filtro los descarta por repetidos—. Con un
    presupuesto que obliga a cortar, el README se cae como cualquier otro.
    """
    mapa = _mapa(repo_pequeno, 4096)
    assert mapa is not None
    lineas = [ln for ln in mapa.splitlines() if ln and not ln.startswith(("│", "⋮"))]
    assert "README.md" in lineas
    assert "suelto.py:" in lineas


def test_un_presupuesto_cero_no_da_mapa(repo_pequeno: Path) -> None:
    """Presupuesto cero = sin mapa; qué se hace con eso lo decide quien llama."""
    assert _mapa(repo_pequeno, 0) is None


def test_si_la_cache_se_rompe_el_mapa_sigue_saliendo(repo_pequeno: Path) -> None:
    """Política de recuperación del componente: sin caché hay mapa, solo más lento."""
    mapa = _mapa(repo_pequeno, 4096, cache=CacheRota())
    assert mapa is not None
    assert "comun.py" in mapa


def test_un_enlace_roto_no_tumba_el_mapa(repo_pequeno: Path) -> None:
    """El mapa recorre ficheros que nadie eligió: uno ilegible no lo para."""
    os.symlink(repo_pequeno / "no_existe.py", repo_pequeno / "roto.py")
    ficheros = find_src_files(str(repo_pequeno))
    assert any(f.endswith("roto.py") for f in ficheros)
    mapa = _mapa(repo_pequeno, 4096)
    assert mapa is not None
    assert "comun.py" in mapa


def test_las_consultas_de_tree_sitter_vienen_en_el_paquete() -> None:
    """Las consultas se instalan con el código: nada se descarga al usarlo.

    Este es el punto que rompió al primer proveedor que se probó:
    `tree-sitter-language-pack` desde 1.x baja los parsers en runtime, y el
    mapa tiene que salir sin red (HANDOFF §4.16).
    """
    consultas = sorted(QUERIES.glob("*-tags.scm"))
    assert len(consultas) >= 20, f"solo hay {len(consultas)} consultas versionadas"
    python = get_scm_fname("python")
    assert python is not None
    assert Path(python).is_file()
    assert Path(python).parent == QUERIES
    assert get_scm_fname("klingon") is None


# ---------------------------------------------------------------------- corte
def _import_roots(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.append(node.module)
    return found


def test_no_quedan_imports_del_vendor() -> None:
    """R1: el corte no sigue enlazado a los árboles vendidos."""
    offenders = [
        f"{path.name}:{root}"
        for paquete in (NUCLEO, ADAPTADORES)
        for path in sorted(paquete.rglob("*.py"))
        for root in _import_roots(path)
        if root.split(".")[0] in {"aider", "openhands", "vendor", "legacy"}
    ]
    assert not offenders, "el corte sigue enlazado al vendor: " + "; ".join(offenders)


def test_el_nucleo_no_abre_red_ni_disco() -> None:
    """R4: el núcleo pide por un puerto; lo que toca el mundo está en R6."""
    for path in sorted(NUCLEO.rglob("*.py")):
        for root in _import_roots(path):
            head = root.split(".")[0]
            assert head not in PROHIBIDO_EN_EL_NUCLEO, f"{path.name} importa {root}"
            assert not root.startswith("multiagentg.infrastructure"), (
                f"{path.name}: {root}"
            )


def test_el_puerto_de_la_cache_tiene_su_adaptador() -> None:
    """R6: el puerto declarado tiene su adaptador registrado."""
    puerto = "multiagentg.application.repomap.sources:TagCache"
    assert (
        layers.PORTS[puerto] == "multiagentg.infrastructure.repomap.cache:DiskTagCache"
    )


def test_los_ficheros_llevan_su_procedencia() -> None:
    """Cada fichero dice de dónde viene; los nuestros lo dicen también."""
    modulos = sorted(NUCLEO.glob("*.py")) + sorted(ADAPTADORES.glob("*.py"))
    assert len(modulos) == 7, [m.name for m in modulos]
    for modulo in modulos:
        head = modulo.read_text(encoding="utf-8").split("\n\n")[0]
        assert "NOTICES.md" in head, f"{modulo.name} no remite a la atribución"
        if modulo.name in DEL_componente:
            assert "componentes/aider/" in head, f"{modulo.name} no dice de dónde viene"
            assert "Apache-2.0" in head, f"{modulo.name} no dice su licencia"
            assert "module    : C9" in head, f"{modulo.name} no dice qué module lo cortó"
        else:
            assert "nuestr" in head, f"{modulo.name} no dice que es nuestro"


def test_la_puerta_reexporta_lo_que_dice() -> None:
    """R3: lo que anuncia `__all__` está, y el paquete no arrastra el vendor."""
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, multiagentg.application.repomap as r; "
            "mods = {m.split('.')[0] for m in sys.modules}; "
            "print(sorted(mods & {'aider', 'openhands'}), len(r.__all__), sep='|')",
        ],
        capture_output=True,
        text=True,
        check=True,
        cwd=str(REPO),
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
        },
    )
    arrastra, _, reexporta = probe.stdout.strip().partition("|")
    assert arrastra == "[]", f"el paquete arrastra: {probe.stdout.strip()}"
    assert reexporta == "11", f"la puerta reexporta {reexporta.strip()}, no 11"


def test_las_dependencias_nuevas_estan_declaradas() -> None:
    """Las ocho dependencias del module están en pyproject y en el registro."""
    import tomllib

    datos = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    declaradas = datos["project"]["dependencies"]
    module = next(c for c in modules.modules if c.id == "C9")
    assert len(module.deps_new) == 8
    for dependencia in module.deps_new:
        assert any(
            d.split(">=")[0].split("==")[0] == dependencia for d in declaradas
        ), f"falta {dependencia} en pyproject.toml"
    # El proveedor de gramáticas va pinado: desde 1.x descarga en runtime.
    assert "tree-sitter-language-pack==0.13.0" in declaradas


def test_el_corte_se_puede_repetir() -> None:
    """Repetibilidad: el corte vuelve a salir igual desde el componente."""
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        pytest.skip("sin ruff no se puede comprobar el corte (lo instala `uv sync`)")

    # La cantera completa no va en git; el fragmento que necesita C9 vive
    # como fixture en tests/componentes (Apache-2.0, atribuido en NOTICES.md).
    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "tool"), "C9", "--check"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(REPO),
        env={
            **os.environ,
            "RUFF": ruff,
            "MAG_components_DIR": str(REPO / "tests" / "componentes"),
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
        },
        timeout=900,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]


def test_cada_linea_viene_de_una_decision_revisada() -> None:
    """La evidencia del corte está escrita, incluidas las unidades que no entraron."""
    plan_path = REPO / "analisis" / "C9.json"
    if not plan_path.is_file():
        pytest.skip("falta analisis/C9.json: ejecuta scripts/tool C9")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    unidades = [u for m in plan["modulos"] for u in m["unidades"]]
    assert len(plan["modulos"]) == 8
    for unit in unidades:
        assert unit["veredicto"] in {"tal-cual", "adaptar", "descartar"}, unit["id"]
        assert unit["motivo"], f"{unit['id']} entró sin motivo escrito"
        assert unit["de_donde_sale"], f"{unit['id']} entró sin decir de dónde sale"
        assert unit["lineas"] > 0

    # El id es la clave del estado: si dos unidades lo comparten, la segunda se
    # da por creada sin escribirse. Pasó de verdad con las dos puertas.
    ids = [u["id"] for u in unidades]
    assert len(set(ids)) == len(ids), f"ids repetidos: {ids}"

    # 14 unidades de código y una de datos: las consultas de tree-sitter también
    # se copian, se comprueban y se commitean como parte del corte.
    assert len([u for u in unidades if u["tipo"] != "datos"]) == 14
    datos = [u for u in unidades if u["tipo"] == "datos"]
    assert len(datos) == 1
    assert len(list(QUERIES.iterdir())) == 32

    # Lo que se dejó fuera también lleva su motivo: el plan dice por qué no está.
    fuera = [d for m in plan["modulos"] for d in m["descartadas"]]
    assert len(fuera) == 6
    for dropped in fuera:
        assert dropped["motivo"], f"{dropped['nombre']} salió sin motivo escrito"

    estado = json.loads((REPO / "analisis" / "C9.estado.json").read_text("utf-8"))
    assert len(estado["hechas"]) == len(unidades)


def test_el_registro_ve_el_chip_como_hecho() -> None:
    """El cierre: el cuaderno y el árbol cuentan lo mismo."""
    module = next(c for c in modules.modules if c.id == "C9")
    assert module.layer == "application"
    assert module.package == "repomap"
    assert dict(modules.statuses(REPO))[module] is modules.ChipState.HECHO
    assert modules.leftover_vendored_imports(module, REPO) == []
