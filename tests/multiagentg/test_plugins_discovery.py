"""Local plugin discovery: which folders are found, and what finding them grants.

A folder of the plugins folder, or of `<project>/.opencode/plugins/`, is found
without being declared. What this file measures is the boundary of that: a
found plugin carries no hook authorization, its folder is never followed out of
the place it was found in, and an explicit declaration always wins over it.

Everything false here is the loader: a fake that keeps the real contract (a
manifest that does not parse is a `PluginNoCargable`) and writes down every
folder it was asked for, so "refused before loading" is a fact and not a claim.
The real loader reads the same discovery in `test_vendor_plugins.py`.
"""

import builtins
import io
import json
import os
import socket
import subprocess
from itertools import pairwise
from pathlib import Path

import pytest

from multiagentg.infrastructure.plugins import descubrimiento, recarga
from multiagentg.infrastructure.plugins.cargador import (
    HookCargado,
    PluginCargado,
    PluginNoCargable,
)
from multiagentg.infrastructure.plugins.entries import PluginEntries
from multiagentg.infrastructure.plugins.manifiesto import PluginDeclarado
from multiagentg.infrastructure.plugins.puerta import ejecutar_hook
from multiagentg.infrastructure.plugins.recarga import Registro, huella_de
from multiagentg.infrastructure.plugins.registro import Cargado, cargar_declarados

#: The form in which Windows reads back a link to another machine.
RECURSO = r"\\?\UNC\servidor\recurso"


@pytest.fixture
def estado(tmp_path: Path, monkeypatch) -> Path:
    """A state directory of the product, with its plugins folder empty."""
    ruta = tmp_path / "estado"
    (ruta / "plugins").mkdir(parents=True)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(ruta))
    monkeypatch.delenv("MAG_PLUGINS", raising=False)
    monkeypatch.delenv("MAG_PLUGINS_CARPETA", raising=False)
    monkeypatch.delenv("MAG_PLUGINS_PLUGINS_ACTIVOS", raising=False)
    return ruta


@pytest.fixture
def proyecto(tmp_path: Path) -> Path:
    """A project with an empty `.opencode/plugins/`."""
    ruta = tmp_path / "proyecto"
    (ruta / ".opencode" / "plugins").mkdir(parents=True)
    return ruta


@pytest.fixture
def leidas(monkeypatch) -> list[Path]:
    """The fake loader, with every folder it was asked for kept."""
    vistas: list[Path] = []

    def _cargar(ruta: Path) -> PluginCargado:
        vistas.append(ruta)
        try:
            datos = json.loads((ruta / "plugin.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PluginNoCargable(
                f"el plugin {ruta.name!r} no se pudo cargar"
            ) from exc
        return PluginCargado(
            name=datos["name"],
            version=datos["version"],
            path=str(ruta),
            hooks=tuple(
                HookCargado(
                    evento=evento,
                    tipo="command",
                    comando="echo hola",
                    nombre="hook-de-prueba",
                    definicion=None,
                )
                for evento in ("pre_tool_use", "post_tool_use")
            ),
        )

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _cargar)
    return vistas


def _plugin(carpeta: Path, nombre: str, version: str = "1.0.0") -> Path:
    ruta = carpeta / nombre
    ruta.mkdir(parents=True)
    (ruta / "plugin.json").write_text(
        json.dumps({"name": nombre, "version": version}), encoding="utf-8"
    )
    return ruta


def _declarar(estado: Path, *entradas: tuple[str, str], hooks: str = "") -> None:
    """`[[plugins]]` entries, in order; `hooks` goes to the last one."""
    texto = "\n".join(
        f"[[plugins]]\nname = {json.dumps(n)}\nsource = {json.dumps(f)}\n"
        for n, f in entradas
    )
    if hooks:
        texto += f"\n[plugins.hooks]\n{hooks}\n"
    (estado / "plugins.toml").write_text(texto, encoding="utf-8")


def _enlazar(enlace: Path, objetivo: Path) -> None:
    """A directory link the way each platform allows it (a junction on Windows)."""
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(enlace), str(objetivo)],
            capture_output=True,
            check=True,
        )
    else:
        os.symlink(objetivo, enlace, target_is_directory=True)


def _origenes(resultado) -> list[tuple[str, str]]:
    return [(c.declaracion.name, c.origin) for c in resultado.cargados]


# --- Where a plugin is found (R1) ---------------------------------------------


def test_both_roots_are_discovered_global_first_and_by_name(estado, proyecto, leidas):
    for nombre in ("zeta", "alfa"):
        _plugin(estado / "plugins", nombre)
        _plugin(proyecto / ".opencode" / "plugins", f"p-{nombre}")
    resultado = cargar_declarados(cwd=proyecto)
    assert _origenes(resultado) == [
        ("alfa", "global-discovery"),
        ("zeta", "global-discovery"),
        ("p-alfa", "project-discovery"),
        ("p-zeta", "project-discovery"),
    ]
    assert resultado.rechazados == ()


def test_the_configured_folder_is_the_global_root(
    estado, tmp_path, leidas, monkeypatch
):
    _plugin(estado / "plugins", "no-se-lee")
    _plugin(tmp_path / "otra", "uno")
    monkeypatch.setenv("MAG_PLUGINS_CARPETA", str(tmp_path / "otra"))
    assert _origenes(cargar_declarados()) == [("uno", "global-discovery")]


@pytest.mark.parametrize(
    "ruta",
    ["plugins", ".opencode/plugin", ".opencode/Plugins", ".OPENCODE/plugins"],
)
def test_no_other_spelling_of_the_project_folder_is_discovered(
    ruta, estado, tmp_path, leidas
):
    """The spelling is exact also where the filesystem ignores the case."""
    otro = tmp_path / "otro"
    _plugin(otro / ruta, "uno")
    assert cargar_declarados(cwd=otro).cargados == ()
    assert cargar_declarados(cwd=otro, nombre="uno").cargados == ()
    assert leidas == []


@pytest.mark.parametrize("ruta", [".opencode/Plugins", ".OPENCODE/plugins"])
def test_a_link_in_another_case_is_not_the_project_folder(
    ruta, estado, tmp_path, leidas
):
    """A link is matched by its own spelling, which is read without following it."""
    otro = tmp_path / "otro"
    padre, hijo = ruta.split("/")
    if hijo == "Plugins":
        (otro / padre).mkdir(parents=True)
        _plugin(otro / "real", "uno")
        _enlazar(otro / padre / hijo, otro / "real")
    else:
        _plugin(otro / "real" / hijo, "uno")
        _enlazar(otro / padre, otro / "real")
    assert cargar_declarados(cwd=otro).cargados == ()
    assert cargar_declarados(cwd=otro, nombre="uno").cargados == ()
    assert leidas == []


def test_a_link_with_the_exact_name_is_the_project_folder(estado, tmp_path, leidas):
    otro = tmp_path / "otro"
    (otro / ".opencode").mkdir(parents=True)
    _plugin(otro / "real", "uno")
    _enlazar(otro / ".opencode" / "plugins", otro / "real")
    for nombre in (None, "uno"):
        resultado = cargar_declarados(cwd=otro, nombre=nombre)
        assert _origenes(resultado) == [("uno", "project-discovery")]


def test_the_default_global_folder_is_matched_by_its_exact_name(
    tmp_path, leidas, monkeypatch
):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "e"))
    monkeypatch.delenv("MAG_PLUGINS_CARPETA", raising=False)
    _plugin(tmp_path / "e" / "Plugins", "uno")
    assert cargar_declarados().cargados == ()
    assert leidas == []


def test_only_immediate_folders_and_direct_files_are_found(estado, proyecto, leidas):
    raiz = proyecto / ".opencode" / "plugins"
    _plugin(raiz / "grupo", "anidado")
    (raiz / "suelto.ts").write_text("throw new Error('ran')", encoding="utf-8")
    (raiz / "suelto.py").write_text("raise SystemExit('ran')", encoding="utf-8")
    resultado = cargar_declarados(cwd=proyecto)
    assert [r.name for r in leidas] == ["grupo"]
    assert [n for n, _ in resultado.rechazados] == ["grupo"]
    assert _origenes(resultado) == [("suelto", "project-discovery")]


@pytest.mark.parametrize("cwd", [None, "", ".", "relativo"])
def test_without_an_absolute_project_only_the_global_folder_is_read(
    cwd, estado, proyecto, leidas, monkeypatch
):
    """The process directory never stands in for a project nobody named."""
    _plugin(proyecto / ".opencode" / "plugins", "del-proyecto")
    _plugin(estado / "plugins", "global")
    (proyecto / "relativo").mkdir()
    monkeypatch.chdir(proyecto)
    assert _origenes(cargar_declarados(cwd=cwd)) == [("global", "global-discovery")]


def test_missing_folders_discover_nothing(tmp_path, leidas, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "vacio"))
    resultado = cargar_declarados(cwd=tmp_path)
    assert (resultado.cargados, resultado.rechazados) == ((), ())


def test_the_switch_off_reads_neither_folder(estado, proyecto, leidas, monkeypatch):
    _plugin(estado / "plugins", "uno")
    _plugin(proyecto / ".opencode" / "plugins", "dos")
    monkeypatch.setenv("MAG_PLUGINS", "0")

    def _bomba(*_args, **_kwargs):
        raise AssertionError("a discovery folder was read with the switch off")

    monkeypatch.setattr(descubrimiento, "listar", _bomba)
    monkeypatch.setattr(descubrimiento, "raiz_de_proyecto", _bomba)
    resultado = cargar_declarados(cwd=proyecto)
    assert resultado.encendido is False
    assert resultado.cargados == ()


# --- What finding a plugin grants: nothing (R2) ---------------------------------


def test_every_hook_of_a_discovered_plugin_is_refused_and_none_runs(
    estado, proyecto, leidas
):
    _plugin(estado / "plugins", "uno")
    _plugin(proyecto / ".opencode" / "plugins", "dos")
    resultado = cargar_declarados(cwd=proyecto)
    assert len(resultado.cargados) == 2
    autorizados: list[str] = []
    for cargado in resultado.cargados:
        assert cargado.declaracion.hooks == ()
        assert cargado.admitidos == ()
        assert len(cargado.rechazados) == 2
        for decision, hook in zip(
            cargado.decisiones, cargado.cargado.hooks, strict=True
        ):
            assert "no está declarado" in decision.motivo
            hecho = ejecutar_hook(
                decision, hook, autorizar=lambda c, _cwd: autorizados.append(c)
            )
            assert hecho.ejecutado is False
    assert autorizados == []


def test_a_discovered_plugin_carries_its_absolute_source(estado, proyecto, leidas):
    ruta = _plugin(proyecto / ".opencode" / "plugins", "uno")
    (cargado,) = cargar_declarados(cwd=proyecto).cargados
    assert Path(cargado.declaracion.source).is_absolute()
    assert Path(cargado.declaracion.source).samefile(ruta)


@pytest.mark.parametrize("nombre", ["Mayusculas", "con espacio", "a.b", "x" * 33])
def test_a_folder_with_an_invalid_name_is_refused_unread(nombre, estado, leidas):
    _plugin(estado / "plugins", nombre)
    resultado = cargar_declarados()
    assert leidas == []
    ((rechazado, motivo),) = resultado.rechazados
    assert rechazado == nombre
    assert "no válido" in motivo


def test_a_name_that_cannot_be_printed_is_escaped():
    """A folder name is data of the repository: it must not forge a line."""
    assert descubrimiento.legible("uno\n\x1b[2Kdos\udcff") == (
        "uno\\n\\x1b[2Kdos\\udcff"
    )
    assert descubrimiento.legible("añadido uno") == "añadido uno"


def test_a_malformed_plugin_is_refused_and_the_rest_still_load(estado, leidas):
    roto = _plugin(estado / "plugins", "a-roto")
    (roto / "plugin.json").write_text("{", encoding="utf-8")
    _plugin(estado / "plugins", "bueno")
    resultado = cargar_declarados()
    assert _origenes(resultado) == [("bueno", "global-discovery")]
    assert [n for n, _ in resultado.rechazados] == ["a-roto"]


def test_discovery_opens_no_connection(estado, proyecto, leidas, monkeypatch):
    def _bomba(*_args, **_kwargs):
        raise AssertionError("discovery opened a socket")

    _plugin(proyecto / ".opencode" / "plugins", "uno")
    monkeypatch.setattr(socket.socket, "connect", _bomba)
    assert cargar_declarados(cwd=proyecto).cargados


# --- Links never leave the folder they were found in (R2) -------------------------


def test_a_link_that_leaves_either_root_is_refused_before_loading(
    estado, proyecto, tmp_path, leidas
):
    fuera = _plugin(tmp_path / "fuera", "ajeno")
    _enlazar(proyecto / ".opencode" / "plugins" / "uno", fuera)
    _enlazar(estado / "plugins" / "dos", fuera)
    resultado = cargar_declarados(cwd=proyecto)
    assert leidas == []
    assert [n for n, _ in resultado.rechazados] == ["dos", "uno"]
    assert all("enlace" in motivo for _, motivo in resultado.rechazados)
    assert all(str(fuera) not in motivo for _, motivo in resultado.rechazados)
    for nombre in ("uno", "dos"):
        elegido = cargar_declarados(cwd=proyecto, nombre=nombre)
        assert [n for n, _ in elegido.rechazados] == [nombre]
    assert leidas == []


def test_a_link_from_the_project_to_the_global_root_leaves_the_project(
    estado, proyecto, leidas
):
    """Each root contains its own: the other one is outside for a link."""
    _enlazar(
        proyecto / ".opencode" / "plugins" / "puente",
        _plugin(estado / "plugins", "uno"),
    )
    resultado = cargar_declarados(cwd=proyecto)
    assert _origenes(resultado) == [("uno", "global-discovery")]
    assert [n for n, _ in resultado.rechazados] == ["puente"]


def test_a_plugin_with_a_link_inside_that_leaves_is_refused_before_loading(
    estado, proyecto, tmp_path, leidas
):
    """The loader follows `skills/` or `hooks/`: a link there is a way out too."""
    fuera = tmp_path / "secretos"
    fuera.mkdir()
    ruta = _plugin(proyecto / ".opencode" / "plugins", "uno")
    (ruta / "hondo").mkdir()
    _enlazar(ruta / "hondo" / "skills", fuera)
    resultado = cargar_declarados(cwd=proyecto)
    assert leidas == []
    ((nombre, motivo),) = resultado.rechazados
    assert nombre == "uno"
    assert "enlace" in motivo


class _EnlaceAFichero:
    """A directory entry that is a symbolic link to a file.

    Windows asks for a privilege to create a real one, and it is the link a git
    repository can carry, so the entry is written by hand on every platform.
    """

    def __init__(self, ruta: Path) -> None:
        self.path = str(ruta)

    def is_symlink(self) -> bool:
        return True

    def is_junction(self) -> bool:
        return False

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        return False


class _Entradas(list):
    """What `os.scandir` answers: the entries, closed when they were read."""

    def __enter__(self) -> _Entradas:
        return self

    def __exit__(self, *_error: object) -> None:
        return None


@pytest.mark.parametrize(
    ("objetivo", "sale"), [("../../../ajeno.json", True), ("otro.json", False)]
)
def test_a_link_to_a_file_out_of_the_root_is_an_impediment(
    objetivo, sale, tmp_path, monkeypatch
):
    """`hooks.json` or `plugin.json` can be the link, and not only a folder."""
    raiz = tmp_path / "raiz"
    enlace = raiz / "uno" / "hooks" / "hooks.json"
    enlace.parent.mkdir(parents=True)
    (tmp_path / "ajeno.json").write_text("{}", encoding="utf-8")
    original = os.scandir

    def _scandir(ruta):
        if Path(ruta) == enlace.parent:
            return _Entradas([_EnlaceAFichero(enlace)])
        return original(ruta)

    monkeypatch.setattr(os, "scandir", _scandir)
    monkeypatch.setattr(descubrimiento, "es_enlace", lambda ruta: ruta == enlace)
    monkeypatch.setattr(os, "readlink", lambda _ruta: objetivo)
    motivo = descubrimiento.impedimento(raiz / "uno", raiz)
    assert motivo == (descubrimiento.ENLACE_FUERA if sale else "")


def test_a_link_to_the_discovery_folder_itself_is_refused(estado, leidas):
    """The folder that holds the plugins is not one of them."""
    raiz = estado / "plugins"
    _enlazar(raiz / "todo", raiz)
    for nombre in (None, "todo"):
        resultado = cargar_declarados(nombre=nombre)
        assert [n for n, _ in resultado.rechazados] == ["todo"]
        assert "enlace" in resultado.rechazados[0][1]
    assert leidas == []


def test_a_link_inside_that_reaches_a_second_link_out_is_refused(
    estado, tmp_path, leidas
):
    """`uno/skills` stays inside, and what it points at does not."""
    raiz = estado / "plugins"
    fuera = tmp_path / "secretos"
    fuera.mkdir()
    dos = _plugin(raiz, "dos")
    _enlazar(dos / "salida", fuera)
    _enlazar(_plugin(raiz, "uno") / "skills", dos)
    assert [n for n, _ in cargar_declarados().rechazados] == ["dos", "uno"]
    assert leidas == []


def test_a_plugin_with_links_that_stay_inside_loads(estado, leidas):
    raiz = estado / "plugins"
    ruta = _plugin(raiz, "uno")
    (ruta / "comun").mkdir()
    _enlazar(ruta / "skills", ruta / "comun")
    _enlazar(ruta / "comun" / "ciclo", ruta)
    assert _origenes(cargar_declarados()) == [("uno", "global-discovery")]


def test_a_project_folder_that_links_out_of_the_project_is_refused(
    estado, tmp_path, leidas
):
    """A repository cannot point discovery at another place of the machine."""
    _plugin(tmp_path / "ajeno", "uno")
    otro = tmp_path / "otro"
    (otro / ".opencode").mkdir(parents=True)
    _enlazar(otro / ".opencode" / "plugins", tmp_path / "ajeno")
    resultado = cargar_declarados(cwd=otro)
    assert leidas == []
    ((nombre, motivo),) = resultado.rechazados
    assert nombre == ".opencode/plugins"
    assert "enlace" in motivo
    _declarar(estado, ("uno", str(tmp_path / "ajeno" / "uno")))
    assert cargar_declarados(cwd=otro, nombre="uno").cargados == ()
    assert leidas == []


def _con_ciclos(raiz: Path) -> Path:
    """A plugin whose inside links back to itself twice, all of it in the root."""
    ruta = _plugin(raiz, "uno")
    (ruta / "comun").mkdir()
    _enlazar(ruta / "skills", ruta / "comun")
    _enlazar(ruta / "comun" / "ciclo", ruta)
    _enlazar(ruta / "comun" / "otro", ruta)
    return ruta


def _contar_carpetas(monkeypatch, tope: int) -> list[str]:
    """Every folder that is listed; past `tope` the walk is not going to end."""
    abiertas: list[str] = []
    original = os.scandir

    def _contada(ruta):
        abiertas.append(str(ruta))
        assert len(abiertas) <= tope, "the walk follows the links"
        return original(ruta)

    monkeypatch.setattr(os, "scandir", _contada)
    return abiertas


def test_the_reload_registry_does_not_walk_through_links(estado, leidas, monkeypatch):
    """The fingerprint lists each real folder once, whatever links to what."""
    ruta = _con_ciclos(estado / "plugins")
    huella = None
    _contar_carpetas(monkeypatch, 60)
    registro = Registro()
    for _ in range(2):
        assert _origenes(cargar_declarados(registro=registro)) == [
            ("uno", "global-discovery")
        ]
        huella = huella_de(ruta)
    assert len(leidas) == 1
    assert huella is not None
    # The links are part of the declaration, and what is behind them is not.
    assert [s.ruta for s in huella] == [
        "comun/ciclo",
        "comun/otro",
        "plugin.json",
        "skills",
        "#",
    ]


def test_a_link_that_appears_changes_the_fingerprint(estado, monkeypatch):
    ruta = _con_ciclos(estado / "plugins")
    _contar_carpetas(monkeypatch, 60)
    antes = huella_de(ruta)
    _enlazar(ruta / "nuevo", ruta / "comun")
    assert huella_de(ruta) != antes


def test_a_chain_of_double_links_is_walked_once_per_folder(estado, leidas, monkeypatch):
    """Without a cycle, two links per folder still double the paths at each step."""
    ruta = _plugin(estado / "plugins", "uno")
    carpetas = [ruta / f"n{i:02}" for i in range(17)]
    for carpeta in carpetas:
        carpeta.mkdir()
    for carpeta, siguiente in pairwise(carpetas):
        _enlazar(carpeta / "a", siguiente)
        _enlazar(carpeta / "b", siguiente)
    _contar_carpetas(monkeypatch, 60)
    assert cargar_declarados(registro=Registro()).cargados


def test_a_plugin_with_too_many_entries_is_refused_before_loading(
    estado, leidas, monkeypatch
):
    monkeypatch.setattr(descubrimiento, "TOPE_DE_ENTRADAS", 5)
    _plugin(estado / "plugins", "chico")
    grande = _plugin(estado / "plugins", "grande")
    for i in range(6):
        (grande / f"f{i}").write_text("", encoding="utf-8")
    resultado = cargar_declarados()
    assert _origenes(resultado) == [("chico", "global-discovery")]
    ((nombre, motivo),) = resultado.rechazados
    assert nombre == "grande"
    assert "más de 5 entradas" in motivo


def test_the_fingerprint_stops_at_its_own_bound(estado, monkeypatch):
    monkeypatch.setattr(recarga, "TOPE_DE_ENTRADAS", 5)
    ruta = _plugin(estado / "plugins", "uno")
    for i in range(9):
        (ruta / f"d{i}").mkdir()
    abiertas = _contar_carpetas(monkeypatch, 5)
    assert huella_de(ruta)[-1].mtime_ns == 5
    assert abiertas == [str(ruta)]


@pytest.mark.parametrize(
    ("enlaces", "destino"),
    [
        ({"a": "b"}, "b"),
        ({"a": "b", "b": "c"}, "c"),
        ({"a": "../fuera"}, None),
        ({"a": "../raiz/b"}, None),
        ({"a": "//servidor/recurso"}, None),
        # What Windows answers for a share; anywhere else it is a file name.
        ({"a": RECURSO}, None if os.name == "nt" else RECURSO),
        ({"a": "/etc"}, None),
        ({"a": "a"}, None),
        # `..` goes up from where the link lands and not from its text: the
        # first one looks like it leaves and stays, the second one the opposite.
        ({"a": "d/l/../../../x", "d/l": "../p/q/r"}, "x"),
        ({"a": "d/l/../../x", "d/l": "../p"}, None),
    ],
)
def test_a_link_is_followed_one_step_at_a_time_and_never_outside(
    enlaces, destino, tmp_path, monkeypatch
):
    """Nothing outside the root is asked for, not even to learn what it is."""
    raiz = tmp_path / "raiz"
    raiz.mkdir()
    consultadas: list[Path] = []

    def _es_enlace(ruta: Path) -> bool:
        consultadas.append(ruta)
        return ruta.relative_to(raiz).as_posix() in enlaces

    monkeypatch.setattr(descubrimiento, "es_enlace", _es_enlace)
    monkeypatch.setattr(
        descubrimiento.os,
        "readlink",
        lambda ruta: enlaces[Path(ruta).relative_to(raiz).as_posix()],
    )
    esperado = None if destino is None else raiz / destino
    assert descubrimiento.destino_dentro(raiz / "a", raiz) == esperado
    assert all(ruta.is_relative_to(raiz) for ruta in consultadas)


def test_an_absolute_link_inside_the_root_is_followed(tmp_path, monkeypatch):
    raiz = tmp_path / "raiz"
    (raiz / "b").mkdir(parents=True)
    _enlazar(raiz / "a", raiz / "b")
    assert descubrimiento.destino_dentro(raiz / "a", raiz) == raiz / "b"


@pytest.mark.parametrize("fuera", [True, False])
def test_a_folder_swapped_for_a_link_during_the_read_is_not_loaded(
    fuera, estado, tmp_path, monkeypatch
):
    """The folder is looked at again right before its own load."""
    raiz = estado / "plugins"
    _plugin(raiz, "a-uno")
    dos = _plugin(raiz, "b-dos")
    objetivo = _plugin(tmp_path / "fuera" if fuera else raiz / "a-uno", "otro")
    leidas: list[str] = []

    def _cargar(ruta: Path) -> PluginCargado:
        leidas.append(ruta.name)
        if ruta.name == "a-uno":
            dos.rename(tmp_path / "apartado")
            _enlazar(dos, objetivo)
        return PluginCargado(name=ruta.name, version="", path=str(ruta))

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _cargar)
    resultado = cargar_declarados()
    assert leidas == ["a-uno"]
    ((nombre, motivo),) = resultado.rechazados
    assert nombre == "b-dos"
    assert "enlace" in motivo


# --- Precedence, aliases and the cap (R3) -----------------------------------------


def test_the_same_name_is_explicit_then_global_then_project(estado, proyecto, leidas):
    raiz = proyecto / ".opencode" / "plugins"
    for nombre in ("tres", "dos", "uno"):
        _plugin(estado / "plugins", nombre, "global")
    for nombre in ("dos", "uno"):
        _plugin(raiz, nombre, "proyecto")
    _plugin(estado / "plugins", "real-uno", "explicito")
    _declarar(estado, ("uno", "real-uno"))
    resultado = cargar_declarados(cwd=proyecto)
    versiones = {
        c.declaracion.name: (c.cargado.version, c.origin) for c in resultado.cargados
    }
    assert versiones["uno"] == ("explicito", "manifest")
    assert versiones["dos"] == ("global", "global-discovery")
    assert versiones["tres"] == ("global", "global-discovery")
    # The folder the declaration already uses is an alias under its own name.
    assert [n for n, _ in resultado.rechazados] == ["real-uno"]


def test_a_refused_declaration_still_wins_its_name(estado, proyecto, leidas):
    _plugin(proyecto / ".opencode" / "plugins", "uno")
    _declarar(estado, ("uno", "../fuera"))
    resultado = cargar_declarados(cwd=proyecto)
    assert leidas == []
    assert [n for n, _ in resultado.rechazados] == ["uno"]


@pytest.mark.parametrize("declarado", [False, True])
def test_a_project_plugin_never_replaces_the_users_one(
    declarado, estado, proyecto, leidas
):
    _plugin(estado / "plugins", "uno", "usuario")
    _plugin(proyecto / ".opencode" / "plugins", "uno", "proyecto")
    if declarado:
        _declarar(estado, ("uno", "uno"))
    for nombre in (None, "uno"):
        resultado = cargar_declarados(cwd=proyecto, nombre=nombre)
        assert [c.cargado.version for c in resultado.cargados] == ["usuario"]
        assert resultado.rechazados == ()
        ((ignorado, motivo),) = resultado.avisos
        assert ignorado == "uno"
        assert "proyecto se ignora" in motivo


def test_a_later_alias_of_a_folder_is_one_refusal_and_no_load(estado, proyecto, leidas):
    raiz = proyecto / ".opencode" / "plugins"
    _enlazar(raiz / "a-alias", _plugin(raiz, "real"))
    _enlazar(estado / "plugins" / "b-alias", _plugin(estado / "plugins", "a-global"))
    resultado = cargar_declarados(cwd=proyecto)
    assert [n for n, _ in _origenes(resultado)] == ["a-global", "a-alias"]
    assert [n for n, _ in resultado.rechazados] == ["b-alias", "real"]
    assert "'a-alias'" in resultado.rechazados[1][1]
    assert len(leidas) == 2
    assert cargar_declarados(cwd=proyecto).rechazados == resultado.rechazados


def test_two_declarations_of_one_folder_load_it_once(estado, leidas):
    _plugin(estado / "plugins", "real")
    _declarar(estado, ("uno", "real"), ("dos", "./real"))
    resultado = cargar_declarados()
    assert _origenes(resultado) == [("uno", "manifest")]
    assert [n for n, _ in resultado.rechazados] == ["dos", "real"]
    assert len(leidas) == 1


def test_an_alias_of_a_folder_that_was_refused_is_not_an_alias(
    estado, proyecto, leidas
):
    """Only an admitted folder is taken: an outside source takes nothing."""
    ruta = _plugin(proyecto / ".opencode" / "plugins", "uno")
    _declarar(estado, ("otro", str(ruta)))
    sin_proyecto = cargar_declarados()
    assert [n for n, _ in sin_proyecto.rechazados] == ["otro"]
    con_proyecto = cargar_declarados(cwd=proyecto)
    assert _origenes(con_proyecto) == [("otro", "manifest")]


def test_the_cap_follows_the_order_and_no_refusal_consumes_it(
    estado, proyecto, leidas, monkeypatch
):
    monkeypatch.setenv("MAG_PLUGINS_PLUGINS_ACTIVOS", "3")
    raiz = proyecto / ".opencode" / "plugins"
    _enlazar(raiz / "a-alias", _plugin(raiz, "b-real"))
    (raiz / "No Valido").mkdir()
    _plugin(estado / "plugins", "explicito")
    _declarar(estado, ("explicito", "explicito"))
    _plugin(estado / "plugins", "g-uno")
    _plugin(estado / "plugins", "g-dos")
    resultado = cargar_declarados(cwd=proyecto)
    assert [n for n, _ in _origenes(resultado)] == ["explicito", "g-dos", "g-uno"]
    motivos = dict(resultado.rechazados)
    assert set(motivos) == {"No Valido", "b-real", "a-alias"}
    assert "tope" in motivos["a-alias"]
    assert len(leidas) == 3


# --- Explicit sources (R4) ----------------------------------------------------------


def test_an_explicit_declaration_authorizes_a_project_plugin(estado, proyecto, leidas):
    ruta = _plugin(proyecto / ".opencode" / "plugins", "uno")
    _declarar(estado, ("uno", str(ruta)), hooks='pre_tool = "allow"')
    (cargado,) = cargar_declarados(cwd=proyecto).cargados
    assert cargado.origin == "manifest"
    assert [d.punto for d in cargado.admitidos] == ["pre_tool"]
    assert [d.punto for d in cargado.rechazados] == ["post_tool"]


def test_a_project_source_is_refused_outside_its_own_project(
    estado, proyecto, tmp_path, leidas
):
    ruta = _plugin(proyecto / ".opencode" / "plugins", "uno")
    _declarar(estado, ("uno", str(ruta)))
    otro = tmp_path / "otro"
    (otro / ".opencode" / "plugins").mkdir(parents=True)
    for cwd in (otro, None):
        resultado = cargar_declarados(cwd=cwd)
        assert resultado.cargados == ()
        assert "sale de la carpeta de plugins" in dict(resultado.rechazados)["uno"]
    assert leidas == []


def test_a_relative_source_never_reaches_the_project(estado, proyecto, leidas):
    """Only an absolute source may name the project folder."""
    _plugin(proyecto / ".opencode" / "plugins", "uno")
    _declarar(estado, ("uno", "../../proyecto/.opencode/plugins/uno"))
    resultado = cargar_declarados(cwd=proyecto)
    assert leidas == []
    assert [n for n, _ in resultado.rechazados] == ["uno"]


def test_an_absolute_source_elsewhere_in_the_project_is_refused(
    estado, proyecto, leidas
):
    ruta = _plugin(proyecto / "plugins", "uno")
    _declarar(estado, ("uno", str(ruta)))
    assert cargar_declarados(cwd=proyecto).cargados == ()
    assert leidas == []


# --- The selected read (R5) -----------------------------------------------------------


def test_a_selected_name_loads_one_plugin_and_lists_no_sibling(
    estado, proyecto, leidas, monkeypatch
):
    raiz = proyecto / ".opencode" / "plugins"
    _enlazar(raiz / "a-alias", _plugin(raiz, "uno", "proyecto"))
    _plugin(estado / "plugins", "uno", "global")
    _plugin(estado / "plugins", "dos", "global")

    def _bomba(*_args, **_kwargs):
        raise AssertionError("a selected read listed the siblings")

    monkeypatch.setattr(descubrimiento, "listar", _bomba)
    for nombre, version in (("uno", "global"), ("dos", "global")):
        leidas.clear()
        resultado = cargar_declarados(cwd=proyecto, nombre=nombre)
        assert [c.cargado.version for c in resultado.cargados] == [version]
        assert resultado.rechazados == ()
        assert len(leidas) == 1


@pytest.mark.parametrize("nombre", ["otro", "../uno", "uno/", ".", "", " uno ", "UNO"])
def test_a_selected_name_that_is_not_there_is_unknown(nombre, estado, leidas):
    _plugin(estado / "plugins", "uno")
    resultado = cargar_declarados(nombre=nombre)
    assert leidas == []
    ((rechazado, motivo),) = resultado.rechazados
    assert rechazado == nombre
    assert "no está declarado" in motivo


def test_a_selected_name_does_not_match_a_folder_in_another_case(estado, leidas):
    _plugin(estado / "plugins", "Uno")
    assert cargar_declarados(nombre="uno").cargados == ()
    assert leidas == []


def test_a_selected_name_does_not_match_a_link_in_another_case(
    estado, proyecto, leidas
):
    """The full read and the selected one give the same plugin for a name."""
    raiz = proyecto / ".opencode" / "plugins"
    _enlazar(raiz / "Foo", _plugin(raiz, "real", "proyecto"))
    _plugin(estado / "plugins", "foo", "global")
    completa = cargar_declarados(cwd=proyecto)
    elegida = cargar_declarados(cwd=proyecto, nombre="foo")
    versiones = {c.declaracion.name: c.cargado.version for c in completa.cargados}
    assert versiones["foo"] == "global"
    assert [c.cargado.version for c in elegida.cargados] == ["global"]


# --- The terminal's own plugins are not discovered (R5) ------------------------------


@pytest.mark.parametrize("entrada", ["uno", "-uno", "*"])
def test_a_plugin_the_terminal_declares_is_not_discovered(
    entrada, estado, proyecto, leidas
):
    _plugin(proyecto / ".opencode" / "plugins", "uno")
    (estado / "plugins_terminal.toml").write_text(
        f"plugins = [{json.dumps(entrada)}]\n", encoding="utf-8"
    )
    resultado = cargar_declarados(cwd=proyecto)
    assert (resultado.cargados, resultado.rechazados) == ((), ())
    elegido = cargar_declarados(cwd=proyecto, nombre="uno")
    assert "no está declarado" in dict(elegido.rechazados)["uno"]
    assert leidas == []


def test_a_prefix_wildcard_of_the_terminal_covers_its_folders_only(estado, leidas):
    (estado / "plugins" / "equipo.estado").mkdir()
    _plugin(estado / "plugins", "uno")
    (estado / "plugins_terminal.toml").write_text(
        'plugins = ["equipo.*"]\n', encoding="utf-8"
    )
    resultado = cargar_declarados()
    assert _origenes(resultado) == [("uno", "global-discovery")]
    assert resultado.rechazados == ()


def test_a_declaration_wins_over_the_terminal_exclusion(estado, leidas):
    _plugin(estado / "plugins", "uno")
    (estado / "plugins_terminal.toml").write_text('plugins = ["*"]\n', encoding="utf-8")
    _declarar(estado, ("uno", "uno"))
    assert _origenes(cargar_declarados()) == [("uno", "manifest")]
    assert _origenes(cargar_declarados(nombre="uno")) == [("uno", "manifest")]


# --- The origin and the reload registry (R6) -------------------------------------------


def test_the_origin_is_the_manifest_unless_it_is_said():
    declaracion = PluginDeclarado(name="uno", source="uno")
    cargado = PluginCargado(name="uno", version="", path=".")
    assert Cargado(declaracion, cargado, ()).origin == "manifest"


def test_the_registry_keeps_two_folders_of_the_same_name_apart(
    estado, proyecto, leidas
):
    """The registry is keyed by the folder: a project does not take a global entry."""
    propia = _plugin(proyecto / ".opencode" / "plugins", "uno", "proyecto")
    registro = Registro()
    (antes,) = cargar_declarados(registro=registro, cwd=proyecto).cargados
    assert antes.cargado.version == "proyecto"
    comun = _plugin(estado / "plugins", "uno", "global")
    for _ in range(2):
        (con,) = cargar_declarados(registro=registro, cwd=proyecto).cargados
        (sin,) = cargar_declarados(registro=registro).cargados
        assert (con.cargado.version, sin.cargado.version) == ("global", "global")
    assert len(leidas) == 2
    assert registro.entrada(propia) is not registro.entrada(comun)


# --- Direct files and the parts of a package (spec 030) ---------------------------


def _fichero(ruta: Path) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("throw new Error('ran')", encoding="utf-8")
    return ruta


def _enlace_a_fichero(monkeypatch, enlace: Path, objetivo: str) -> None:
    """`enlace` read as a symbolic link, which Windows asks a privilege to make."""
    monkeypatch.setattr(descubrimiento, "es_enlace", lambda ruta: ruta == enlace)
    monkeypatch.setattr(os, "readlink", lambda _ruta: objetivo)


@pytest.mark.parametrize("sufijo", [".ts", ".js"])
def test_a_direct_file_is_a_server_entry_that_nobody_opened(
    sufijo, estado, proyecto, leidas, monkeypatch
):
    ruta = _fichero(proyecto / ".opencode" / "plugins" / f"suelto{sufijo}").resolve()
    abrir, abrir_fd = io.open, os.open

    def _vigilado(original):
        def _abrir(fichero, *args, **kwargs):
            assert not str(fichero).endswith((".ts", ".js")), "a plugin was opened"
            return original(fichero, *args, **kwargs)

        return _abrir

    monkeypatch.setattr(io, "open", _vigilado(abrir))
    monkeypatch.setattr(builtins, "open", _vigilado(abrir))
    monkeypatch.setattr(os, "open", _vigilado(abrir_fd))
    for nombre in (None, "suelto"):
        (cargado,) = cargar_declarados(cwd=proyecto, nombre=nombre).cargados
        assert cargado.cargado == PluginCargado(
            name="suelto",
            version="",
            path=str(ruta),
            hooks=(),
            entries=PluginEntries(
                package=ruta, server=ruta, origin="project-discovery"
            ),
        )
        assert cargado.declaracion == PluginDeclarado("suelto", str(ruta))
        assert cargado.decisiones == ()
    assert leidas == []


def test_other_files_of_the_root_are_not_plugins(estado, leidas):
    raiz = estado / "plugins"
    for nombre in ("a.tsx", "b.mjs", "c.TS", "d.Js", "e.ts.bak", "f", ".ts", ".js"):
        _fichero(raiz / nombre)
    resultado = cargar_declarados()
    assert (resultado.cargados, resultado.rechazados) == ((), ())
    for nombre in ("a", "b", "c", "d", "e", "f"):
        assert cargar_declarados(nombre=nombre).candidatos == ()


def test_a_folder_named_like_a_file_is_not_a_direct_file(estado, leidas):
    """It stays what it was: a folder whose name is not a plugin name."""
    _plugin(estado / "plugins", "falso.ts")
    ((nombre, motivo),) = cargar_declarados().rechazados
    assert (nombre, "no válido" in motivo) == ("falso.ts", True)
    assert cargar_declarados(nombre="falso").candidatos == ()
    assert leidas == []


@pytest.mark.parametrize("fichero", ["Malo.ts", "con espacio.js", "a.d.ts"])
def test_a_direct_file_with_an_invalid_name_is_refused(fichero, estado, leidas):
    _fichero(estado / "plugins" / fichero)
    resultado = cargar_declarados()
    ((nombre, motivo),) = resultado.rechazados
    assert nombre == fichero.rsplit(".", 1)[0]
    assert "no válido" in motivo
    assert resultado.cargados == ()


def test_a_direct_file_that_links_out_of_the_root_is_refused(
    estado, tmp_path, leidas, monkeypatch
):
    enlace = _fichero(estado / "plugins" / "uno.ts").resolve()
    _fichero(tmp_path / "ajeno.ts")
    _enlace_a_fichero(monkeypatch, enlace, "../../ajeno.ts")
    for nombre in (None, "uno"):
        resultado = cargar_declarados(nombre=nombre)
        ((rechazado, motivo),) = resultado.rechazados
        assert (rechazado, motivo) == ("uno", descubrimiento.ENLACE_FUERA)
        assert resultado.cargados == ()


def test_a_direct_file_that_links_inside_the_root_is_the_real_file(
    estado, leidas, monkeypatch
):
    raiz = (estado / "plugins").resolve()
    enlace = _fichero(raiz / "uno.ts")
    real = _fichero(raiz / "comun" / "impl.mts")
    _enlace_a_fichero(monkeypatch, enlace, "comun/impl.mts")
    (cargado,) = cargar_declarados(nombre="uno").cargados
    assert cargado.cargado.path == str(real)
    assert cargado.cargado.entries == PluginEntries(
        package=real, server=real, origin="global-discovery"
    )


def test_two_direct_files_that_are_one_are_loaded_once(estado, leidas, monkeypatch):
    raiz = (estado / "plugins").resolve()
    enlace = _fichero(raiz / "dos.ts")
    _fichero(raiz / "uno.ts")
    _enlace_a_fichero(monkeypatch, enlace, "uno.ts")
    resultado = cargar_declarados()
    assert _origenes(resultado) == [("dos", "global-discovery")]
    ((nombre, motivo),) = resultado.rechazados
    assert nombre == "uno"
    assert "mismo fichero" in motivo


def test_one_name_in_one_root_is_the_first_entry_and_a_refusal_for_the_rest(
    estado, leidas, monkeypatch
):
    """The folder, then `.js`, then `.ts`; the later ones take no cap slot."""
    raiz = estado / "plugins"
    _fichero(raiz / "foo.ts")
    _fichero(raiz / "foo.js")
    _plugin(raiz, "foo")
    _fichero(raiz / "bar.ts")
    _fichero(raiz / "bar.js")
    _fichero(raiz / "zeta.ts")
    monkeypatch.setenv("MAG_PLUGINS_PLUGINS_ACTIVOS", "3")
    resultado = cargar_declarados()
    assert [Path(c.cargado.path).name for c in resultado.cargados] == [
        "bar.js",
        "foo",
        "zeta.ts",
    ]
    assert [r.name for r in leidas] == ["foo"]
    assert [n for n, _ in resultado.rechazados] == ["bar", "foo", "foo"]
    assert "'bar.js'" in resultado.rechazados[0][1]
    assert all("'foo'" in m for _, m in resultado.rechazados[1:])
    (elegido,) = cargar_declarados(nombre="bar").candidatos
    assert elegido.declaracion.source.endswith("bar.js")
    assert cargar_declarados(nombre="foo").rechazados == ()


def test_one_folder_that_is_both_roots_gives_each_plugin_once(
    estado, proyecto, leidas, monkeypatch
):
    """The plugins folder can be the project's: that repeats a root, not a name."""
    raiz = proyecto / ".opencode" / "plugins"
    monkeypatch.setenv("MAG_PLUGINS_CARPETA", str(raiz))
    _plugin(raiz, "uno")
    _fichero(raiz / "dos.ts")
    _fichero(raiz / "uno.ts")
    resultado = cargar_declarados(cwd=proyecto)
    assert _origenes(resultado) == [
        ("dos", "global-discovery"),
        ("uno", "global-discovery"),
    ]
    assert [n for n, _ in resultado.rechazados] == ["uno"]
    assert resultado.avisos == ()


def test_candidates_are_ordered_by_name_and_not_by_file(estado, leidas):
    """`a.ts` sorts after `a-b` as a file name and before it as a plugin name."""
    raiz = estado / "plugins"
    _fichero(raiz / "a.ts")
    _plugin(raiz, "a-b")
    assert [n for n, _ in _origenes(cargar_declarados())] == ["a", "a-b"]


def test_across_roots_a_direct_file_follows_the_same_precedence(
    estado, proyecto, leidas
):
    _fichero(proyecto / ".opencode" / "plugins" / "uno.ts")
    _plugin(estado / "plugins", "uno")
    _fichero(estado / "plugins" / "uno.js")
    resultado = cargar_declarados(cwd=proyecto)
    assert _origenes(resultado) == [("uno", "global-discovery")]
    assert [n for n, _ in resultado.rechazados] == ["uno"]
    assert len(leidas) == 1


def test_the_cap_counts_direct_files(estado, leidas, monkeypatch):
    for nombre in ("a.ts", "b.ts"):
        _fichero(estado / "plugins" / nombre)
    monkeypatch.setenv("MAG_PLUGINS_PLUGINS_ACTIVOS", "1")
    resultado = cargar_declarados()
    assert [n for n, _ in _origenes(resultado)] == ["a"]
    assert "tope" in resultado.rechazados[0][1]


def test_the_terminal_keeps_the_names_it_declares_also_for_files(estado, leidas):
    _fichero(estado / "plugins" / "mio.ts")
    (estado / "plugins_terminal.toml").write_text(
        'plugins = ["mio"]\n', encoding="utf-8"
    )
    assert cargar_declarados().candidatos == ()


def test_a_declaration_cannot_point_at_a_direct_file(estado, leidas):
    """Declared or cached, the answer is the same: only a folder is declared."""
    _fichero(estado / "plugins" / "uno.ts")
    registro = Registro()
    assert cargar_declarados(registro=registro).cargados
    _declarar(estado, ("uno", "uno.ts"), hooks='pre_tool = "allow"')
    for con in (registro, None):
        resultado = cargar_declarados(registro=con)
        ((nombre, motivo),) = resultado.rechazados
        assert (nombre, "fichero" in motivo) == ("uno", True)
        assert resultado.cargados == ()


def test_a_direct_file_swapped_during_the_read_is_not_loaded(
    estado, tmp_path, leidas, monkeypatch
):
    """The kind and the place are looked at again right before it is taken."""
    raiz = (estado / "plugins").resolve()
    ruta = _fichero(raiz / "b.ts")
    _plugin(raiz, "a")
    fuera = tmp_path / "fuera"
    fuera.mkdir()

    def _cargar(carpeta: Path) -> PluginCargado:
        ruta.unlink()
        _enlazar(ruta, fuera)
        return PluginCargado(name=carpeta.name, version="", path=str(carpeta))

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _cargar)
    resultado = cargar_declarados()
    assert [n for n, _ in _origenes(resultado)] == ["a"]
    assert [n for n, _ in resultado.rechazados] == ["b"]


def test_a_package_carries_its_parts_with_the_origin_of_the_candidate(
    estado, proyecto, leidas
):
    propio = _plugin(proyecto / ".opencode" / "plugins", "propio").resolve()
    _fichero(propio / "tui.ts")
    declarado = _plugin(estado / "plugins", "declarado").resolve()
    _fichero(declarado / "dist" / "s.js")
    (declarado / "package.json").write_text(
        json.dumps({"name": "otro", "exports": {"./server": "./dist/s.js"}}),
        encoding="utf-8",
    )
    _declarar(estado, ("declarado", "declarado"))
    uno, dos = cargar_declarados(cwd=proyecto).cargados
    assert uno.cargado.entries == PluginEntries(
        package=declarado, name="otro", server=declarado / "dist" / "s.js"
    )
    assert dos.cargado.entries == PluginEntries(
        package=propio,
        tui=propio / "tui.ts",
        origin="project-discovery",
        terminal_only=True,
    )
    assert [d.veredicto.value for d in uno.decisiones] == ["rechazado"] * 2


def test_a_package_whose_parts_are_refused_does_not_load(estado, leidas):
    ruta = _plugin(estado / "plugins", "uno")
    (ruta / "package.json").write_text(
        json.dumps({"name": "uno", "exports": {"./server": "../dos/s.js"}}),
        encoding="utf-8",
    )
    _plugin(estado / "plugins", "dos")
    resultado = cargar_declarados()
    assert [n for n, _ in _origenes(resultado)] == ["dos"]
    ((nombre, motivo),) = resultado.rechazados
    assert (nombre, "'./server'" in motivo) == ("uno", True)


def test_a_package_swapped_while_it_loads_does_not_give_the_parts_of_another(
    estado, tmp_path, leidas, monkeypatch
):
    ruta = _plugin(estado / "plugins", "uno")
    fuera = tmp_path / "fuera"
    _fichero(fuera / "server.ts")

    def _cargar(carpeta: Path) -> PluginCargado:
        ruta.rename(tmp_path / "apartado")
        _enlazar(ruta, fuera)
        return PluginCargado(name="uno", version="", path=str(carpeta))

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _cargar)
    resultado = cargar_declarados()
    assert resultado.cargados == ()
    assert resultado.rechazados == (("uno", descubrimiento.CAMBIADA),)
