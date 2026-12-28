"""The terminal plugins: the family configured apart, ordered, with options (B-33).

Everything false in this file is marked as false: the plugin folder is
`falso-de-b33` and carries a file that says so in its own words, so a reader
of the plugins folder knows what it is looking at. The manifest
(`plugins_terminal.toml`), the ordered processing and the options are the
product's own, and no plugin is ever loaded for this file: loading one for
real is `tests/multiagentg/test_vendor_plugins.py`, in its own process. Where
a loaded plugin makes no difference —every case here, which is a decision
about state and never about running— the loader is not touched at all.
"""

from pathlib import Path

import pytest

from multiagentg.infrastructure.plugins.cargador import PluginCargado, PluginNoCargable
from multiagentg.infrastructure.plugins.manifiesto import PluginNoDeclarado
from multiagentg.infrastructure.plugins.registro import (
    cargar_declarados,
)
from multiagentg.infrastructure.plugins.registro import (
    leer_manifiesto as leer_manifiesto_general,
)
from multiagentg.infrastructure.plugins.terminal import (
    ids_declarados,
    leer_manifiesto,
    reclamados,
    resolver,
)

MARCA = "plugin falso de la prueba B-33: no es un plugin real"


def _estado(tmp_path: Path, monkeypatch) -> Path:
    """A state directory of the product, with its plugins folder empty."""
    carpeta_estado = tmp_path / "estado"
    (carpeta_estado / "plugins").mkdir(parents=True)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(carpeta_estado))
    return carpeta_estado


def _plugin(ruta: Path) -> Path:
    """One plugin folder, marked as the fake one this file uses."""
    ruta.mkdir(parents=True, exist_ok=True)
    (ruta / "LEEME.md").write_text(MARCA + "\n", encoding="utf-8")
    return ruta


def _manifiesto(carpeta_estado: Path, texto: str) -> None:
    """`plugins_terminal.toml`, written by hand the way the owner writes it."""
    (carpeta_estado / "plugins_terminal.toml").write_text(texto, encoding="utf-8")


def _nombres(plugins) -> list[str]:
    return [p.nombre for p in plugins]


# --- Configured apart (the manifest is its own file) --------------------------


def test_the_terminal_manifest_is_apart_from_the_general_one(tmp_path, monkeypatch):
    """B-33 point 1: the terminal plugins are configured in their own file.

    `plugins.toml` declares what runs inside the turn and
    `plugins_terminal.toml` what the terminal mounts: a plugin declared in
    one is invisible to the reader of the other, and neither manifest answers
    the other's question.
    """
    estado = _estado(tmp_path, monkeypatch)
    (estado / "plugins.toml").write_text(
        '[[plugins]]\nname = "del-turno"\nsource = "del-turno"\n', encoding="utf-8"
    )
    _manifiesto(estado, 'plugins = ["de-la-terminal"]\n')
    assert [d.name for d in leer_manifiesto_general(estado / "plugins.toml")] == [
        "del-turno"
    ]
    assert [e.id for e in leer_manifiesto(estado / "plugins_terminal.toml")] == [
        "de-la-terminal"
    ]


# --- Ordered enable and disable ------------------------------------------------


def _tres_plugins(estado: Path) -> None:
    for nombre in ("a-uno", "equipo.estado", "equipo.aviso"):
        _plugin(estado / "plugins" / nombre)


def test_everything_discovered_turns_on_and_a_dash_turns_it_off(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _tres_plugins(estado)
    _manifiesto(estado, 'plugins = ["*", "-equipo.estado"]\n')
    resultado = resolver()
    assert _nombres(resultado.activos) == ["a-uno", "equipo.aviso"]
    apagado = [p for p in resultado.plugins if not p.activo]
    assert _nombres(apagado) == ["equipo.estado"]
    assert apagado[0].motivo == "apagado por '-equipo.estado'"


def test_a_later_id_turns_a_plugin_back_on(tmp_path, monkeypatch):
    """The entries are processed in order: the last one that names a plugin wins."""
    estado = _estado(tmp_path, monkeypatch)
    _tres_plugins(estado)
    _manifiesto(estado, 'plugins = ["*", "-equipo.estado", "equipo.estado"]\n')
    resultado = resolver()
    assert _nombres(resultado.activos) == ["a-uno", "equipo.aviso", "equipo.estado"]
    estado_plugin = next(p for p in resultado.plugins if p.nombre == "equipo.estado")
    assert estado_plugin.motivo == "activado por 'equipo.estado'"


def test_a_prefix_wildcard_turns_a_whole_namespace_off(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _tres_plugins(estado)
    _manifiesto(estado, 'plugins = ["*", "-equipo.*"]\n')
    resultado = resolver()
    assert _nombres(resultado.activos) == ["a-uno"]
    assert _nombres(p for p in resultado.plugins if not p.activo) == [
        "equipo.aviso",
        "equipo.estado",
    ]


def test_the_order_of_the_answer_is_the_order_of_the_manifest(tmp_path, monkeypatch):
    """The first entry that names a plugin gives it its position in the answer."""
    estado = _estado(tmp_path, monkeypatch)
    _tres_plugins(estado)
    _manifiesto(estado, 'plugins = ["equipo.aviso", "a-uno", "*", "-equipo.aviso"]\n')
    resultado = resolver()
    assert _nombres(resultado.plugins) == ["equipo.aviso", "a-uno", "equipo.estado"]
    assert _nombres(resultado.activos) == ["a-uno", "equipo.estado"]


# --- Options ------------------------------------------------------------------


def test_the_object_form_carries_the_options_and_they_stay(tmp_path, monkeypatch):
    """B-33 point 3, second half: the options are read and they travel with the plugin.

    They are read from the object form of the entry, they are what the terminal
    surface receives next to the name, and turning a plugin off and back on
    with a bare id gives it its own options back instead of losing them.
    """
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    _manifiesto(
        estado,
        'plugins = [{ name = "falso-de-b33", options = { compacto = true, lineas = 3 } }]\n',
    )
    resultado = resolver()
    assert resultado.plugins[0].opciones == {"compacto": True, "lineas": 3}
    _manifiesto(
        estado,
        'plugins = [{ name = "falso-de-b33", options = { compacto = true, lineas = 3 } },'
        ' "-falso-de-b33", "falso-de-b33"]\n',
    )
    recuperado = resolver()
    assert recuperado.plugins[0].activo is True
    assert recuperado.plugins[0].opciones == {"compacto": True, "lineas": 3}
    assert recuperado.plugins[0].motivo == "activado por 'falso-de-b33'"


# --- What is refused, and with which reason ------------------------------------


def test_an_entry_that_names_nothing_is_refused_with_its_reason(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    _manifiesto(estado, 'plugins = ["falso-de-b3"]\n')
    resultado = resolver()
    assert resultado.plugins == ()
    entrada, motivo = resultado.rechazados[0]
    assert entrada == "falso-de-b3"
    assert "ningún plugin descubierto" in motivo
    assert "falso-de-b33" in motivo


def test_a_folder_whose_name_is_not_an_id_is_refused(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "Mayuscula")
    (estado / "plugins" / "sueltito.txt").write_text(
        "no es una carpeta\n", encoding="utf-8"
    )
    _manifiesto(estado, 'plugins = ["*"]\n')
    resultado = resolver()
    assert resultado.plugins == ()
    (nombre, motivo), _ = resultado.rechazados
    assert nombre == "Mayuscula"
    assert "no es un id de plugin" in motivo


@pytest.mark.parametrize(
    "texto",
    [
        'plugins = ["-"]\n',
        'plugins = [""]\n',
        'plugins = ["Falso"]\n',
        'plugins = ["{a}"]\n',
        'plugins = [{ name = "falso-de-b33", opciones = {} }]\n',
        'plugins = [{ name = "falso-de-b33", options = "no es una tabla" }]\n',
        "plugins = [{ options = {} }]\n",
        "plugins = [3]\n",
        'titulo = "plugins de terminal"\n',
        "plugins = 3\n",
    ],
)
def test_a_manifest_that_is_not_well_formed_is_refused_with_its_reason(
    tmp_path, monkeypatch, texto
):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    _manifiesto(estado, texto)
    with pytest.raises(PluginNoDeclarado):
        leer_manifiesto(estado / "plugins_terminal.toml")
    resultado = resolver()
    assert resultado.plugins == ()
    assert resultado.rechazados


def test_with_no_manifest_nobody_declared_anything(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    assert leer_manifiesto(estado / "plugins_terminal.toml") == ()
    resultado = resolver()
    assert resultado.plugins == ()
    assert resultado.rechazados == ()
    assert resultado.encendido is True


def test_a_corrupt_manifest_is_a_refusal_and_names_nothing(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    _manifiesto(estado, 'plugins = ["\n')
    with pytest.raises(PluginNoDeclarado, match="corrupto"):
        leer_manifiesto(estado / "plugins_terminal.toml")
    resultado = resolver()
    assert resultado.plugins == ()
    assert resultado.rechazados[0][0] == "plugins_terminal.toml"
    assert ids_declarados() == frozenset()


def test_with_the_switch_off_nothing_is_read(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    _manifiesto(estado, 'plugins = ["*"]\n')
    monkeypatch.setenv("MAG_PLUGINS", "0")
    resultado = resolver()
    assert resultado.encendido is False
    assert resultado.plugins == ()
    assert resultado.rechazados == ()


# --- It survives a server with its own state -----------------------------------


def test_the_list_is_the_terminals_own_and_a_server_somewhere_else_keeps_its(
    tmp_path, monkeypatch
):
    """B-33 point 2: the declaration survives a server with its own state.

    What this environment allows of a remote server is its state folder being
    somewhere else (`mag server --data-dir`), and that is enough to make the
    point: the terminal answers from the folder the TERMINAL names, so the
    server's own manifest —here a different plugin list— is not what the
    terminal shows, and a server folder without the plugin does not take it
    away either.
    """
    terminal = _estado(tmp_path, monkeypatch)
    _plugin(terminal / "plugins" / "falso-de-b33")
    _manifiesto(terminal, 'plugins = ["falso-de-b33"]\n')
    servidor = tmp_path / "servidor"
    (servidor / "plugins").mkdir(parents=True)
    _plugin(servidor / "plugins" / "del-servidor")
    _manifiesto(servidor, 'plugins = ["del-servidor"]\n')

    resultado = resolver(entorno={"MULTIAGENTG_HOME": str(terminal)})
    assert _nombres(resultado.activos) == ["falso-de-b33"]
    assert resultado.plugins[0].carpeta == str(terminal / "plugins" / "falso-de-b33")

    # The server's folder answers for the server's own state, which is what
    # makes the two independent instead of one being a copy of the other.
    assert _nombres(resolver(entorno={"MULTIAGENTG_HOME": str(servidor)}).activos) == [
        "del-servidor"
    ]


# --- What the general family's discovery asks ----------------------------------


def test_the_family_names_every_id_it_declares(tmp_path, monkeypatch):
    """Every folder the terminal manifest names, on or off, wildcards included."""
    estado = _estado(tmp_path, monkeypatch)
    _tres_plugins(estado)
    _manifiesto(estado, 'plugins = ["-equipo.estado", "a-uno"]\n')
    assert ids_declarados() == {"a-uno", "equipo.estado"}
    _manifiesto(estado, 'plugins = ["equipo.*"]\n')
    assert ids_declarados() == {"equipo.estado", "equipo.aviso"}
    _manifiesto(estado, 'plugins = ["*"]\n')
    assert ids_declarados() == {"a-uno", "equipo.estado", "equipo.aviso"}


def test_a_manifest_that_names_nothing_claims_nothing(tmp_path, monkeypatch):
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    assert ids_declarados() == frozenset()
    _manifiesto(estado, 'plugins = ["falso-de-b3"]\n')
    assert ids_declarados() == frozenset()


def test_the_names_are_the_callers_and_no_folder_is_looked_at(tmp_path, monkeypatch):
    """`reclamados` answers about the names it is given, found or not."""
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "a-uno")
    _manifiesto(estado, 'plugins = ["-equipo.*", "del-proyecto"]\n')
    assert reclamados(("a-uno", "equipo.estado", "del-proyecto")) == {
        "equipo.estado",
        "del-proyecto",
    }
    _manifiesto(estado, 'plugins = ["\n')
    assert reclamados(("a-uno",)) == frozenset()


def test_a_folder_of_the_terminal_is_not_discovered_for_the_turn(tmp_path, monkeypatch):
    """One plugins folder, two families: a directory carries both entries together.

    A folder declared only in the terminal manifest is the terminal's, so the
    discovery of the turn leaves it out without a word —and it still runs no
    hook of the turn, because declaring it in `plugins.toml` remains the only
    way to give it hooks.
    """
    monkeypatch.setattr(
        "multiagentg.infrastructure.plugins.registro.cargar", _cargar_falso
    )
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    _manifiesto(estado, 'plugins = ["falso-de-b33"]\n')
    resultado = cargar_declarados()
    assert resultado.cargados == ()
    assert resultado.rechazados == ()

    # Declared in NEITHER file, the same folder is discovered, with no hooks:
    (estado / "plugins_terminal.toml").unlink()
    (cargado,) = cargar_declarados().cargados
    assert cargado.origin == "global-discovery"
    assert cargado.declaracion.hooks == ()


# --- The CLI surface, where the order stays visible ----------------------------


@pytest.fixture(scope="module")
def estado_cli(tmp_path_factory) -> Path:
    """A state directory for the terminal, with its fake plugins and manifest."""
    estado = tmp_path_factory.mktemp("estado-terminal") / "estado"
    (estado / "plugins").mkdir(parents=True)
    for nombre in ("a-uno", "equipo.aviso", "equipo.estado", "falso-de-b33"):
        _plugin(estado / "plugins" / nombre)
    (estado / "plugins_terminal.toml").write_text(
        'plugins = ["*", "-equipo.aviso", '
        '{ name = "falso-de-b33", options = { compacto = true, lineas = 3 } }]\n',
        encoding="utf-8",
    )
    return estado


@pytest.fixture(scope="module")
def estado_servidor(tmp_path_factory) -> Path:
    """What the state folder of a server would say: another list, another plugins."""
    servidor = tmp_path_factory.mktemp("estado-servidor") / "servidor"
    (servidor / "plugins").mkdir(parents=True)
    _plugin(servidor / "plugins" / "del-servidor")
    (servidor / "plugins_terminal.toml").write_text(
        'plugins = ["del-servidor"]\n', encoding="utf-8"
    )
    return servidor


def _lineas(capsys) -> list[str]:
    return [linea for linea in capsys.readouterr().out.splitlines() if linea]


def test_the_cli_lists_the_order_the_state_and_the_options(capsys, estado_cli):
    """B-33 point 3, first half: the ordered enable/disable stays visible.

    The surface that prints them is the CLI's own list: one line per plugin,
    in the order the manifest gave them, with the state the last entry left
    and the options of the object form next to the name —which is also how
    the options reach whoever mounts the plugin.
    """
    from multiagentg.presentation import cli

    assert cli.main(["plugins-terminal", "--state-dir", str(estado_cli), "list"]) == 0
    salida = _lineas(capsys)
    salida = [linea.split("\tenabled=")[0] for linea in salida]
    assert salida[0] == "a-uno\tactivo\t(activado por '*')"
    assert salida[1] == "equipo.aviso\tapagado\t(apagado por '-equipo.aviso')"
    assert salida[2] == "equipo.estado\tactivo\t(activado por '*')"
    assert salida[3] == (
        "falso-de-b33\tactivo\topciones: compacto=True, lineas=<integer>\t"
        "(activado por 'falso-de-b33 con opciones')"
    )


def test_the_cli_list_is_the_terminals_own_and_not_the_servers(
    capsys, estado_cli, estado_servidor, monkeypatch
):
    """B-33 point 2, through the CLI: the server's state does not answer.

    The server would run over its own state folder (`mag server
    --data-dir`), which here declares a different plugin list. The terminal
    answers from the folder the command names, so what the server's folder
    says never reaches the list.
    """
    from multiagentg.presentation import cli

    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado_servidor))
    assert cli.main(["plugins-terminal", "--state-dir", str(estado_cli), "list"]) == 0
    salida = capsys.readouterr().out
    assert "falso-de-b33" in salida
    assert "del-servidor" not in salida


def test_the_cli_says_it_when_nobody_declared_anything(capsys, tmp_path):
    from multiagentg.presentation import cli

    assert cli.main(["plugins-terminal", "--state-dir", str(tmp_path), "list"]) == 0
    assert "sin plugins de terminal" in capsys.readouterr().out


def test_the_cli_says_it_when_the_switch_is_off(capsys, estado_cli, monkeypatch):
    from multiagentg.presentation import cli

    monkeypatch.setenv("MAG_PLUGINS", "0")
    assert cli.main(["plugins-terminal", "--state-dir", str(estado_cli), "list"]) == 0
    assert "apagado" in capsys.readouterr().out


def test_the_text_of_the_terminal_manifest_stays_on_its_line(capsys, tmp_path):
    """An option name is any text the file quotes: it cannot write a line."""
    from multiagentg.presentation import cli
    from multiagentg.presentation.tui import _linea_de_terminal

    _plugin(tmp_path / "plugins" / "uno")
    _manifiesto(
        tmp_path,
        'plugins = [{ name = "uno", options = { "a\\nb\\u001b[2K" = 1 } }]\n',
    )
    assert cli.main(["plugins-terminal", "--state-dir", str(tmp_path), "list"]) == 0
    (linea,) = _lineas(capsys)
    assert linea.replace("\t", "").isprintable()
    assert linea.startswith("uno\tactivo\topciones: a\\nb\\x1b[2K=<integer>\t")
    (plugin,) = resolver(entorno={"MULTIAGENTG_HOME": str(tmp_path)}).plugins
    assert _linea_de_terminal(plugin).isprintable()


def test_the_cli_lists_a_refusal_with_its_reason(capsys, tmp_path):
    from multiagentg.presentation import cli

    _plugin(tmp_path / "plugins" / "falso-de-b33")
    _manifiesto(tmp_path, 'plugins = ["falso-de-b3"]\n')
    assert cli.main(["plugins-terminal", "--state-dir", str(tmp_path), "list"]) == 0
    salida = _lineas(capsys)
    assert salida[0].startswith("rechazado: falso-de-b3")
    assert "ningún plugin descubierto" in salida[0]


# --- The local lifecycle of plugins.toml, in the CLI (spec 018) ---------------


def _cargar_falso(ruta: Path) -> PluginCargado:
    """The loader of the CLI cases: the folder, or the reason it is missing."""
    if not ruta.is_dir():
        raise PluginNoCargable(f"la carpeta del plugin {ruta.name!r} no existe")
    return PluginCargado(name=ruta.name, version="1.0.0", path=str(ruta))


def _declarar_plugins(estado: Path, texto: str) -> None:
    (estado / "plugins.toml").write_text(texto, encoding="utf-8")


@pytest.mark.parametrize(
    "argv",
    [
        ["plugin"],
        ["plugin", "add"],
        ["plugin", "add", "uno"],
        ["plugin", "add", "uno", "ruta", "extra"],
        ["plugin", "list", "extra"],
        ["plugin", "list", "--builtin", "extra"],
        ["plugin", "check", "--builtin"],
        ["plugin", "update", "--builtin"],
        ["plugin", "remove"],
        ["plugin", "remove", "uno", "dos"],
    ],
)
def test_the_plugin_grammar_is_closed_and_usage_errors_exit_2(argv, capsys):
    from multiagentg.presentation import cli

    with pytest.raises(SystemExit) as excinfo:
        cli.main(argv)
    assert excinfo.value.code == 2


def test_the_plugin_cli_adds_lists_checks_updates_and_removes(
    tmp_path, monkeypatch, capsys
):
    from multiagentg.presentation import cli

    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    monkeypatch.setattr(
        "multiagentg.infrastructure.plugins.registro.cargar", _cargar_falso
    )
    monkeypatch.chdir(estado / "plugins")

    assert cli.main(["plugin", "add", "falso-de-b33", "falso-de-b33"]) == 0
    assert "añadido" in capsys.readouterr().out

    assert cli.main(["plugin", "list"]) == 0
    listado = capsys.readouterr().out
    assert "falso-de-b33\tfalso-de-b33\thooks: ninguna\tcargado: v1.0.0" in listado

    assert cli.main(["plugin", "list", "--builtin"]) == 0
    assert "builtins: ninguno" in capsys.readouterr().out

    assert cli.main(["plugin", "check"]) == 0
    comprobado = capsys.readouterr().out
    assert "baseline=unknown" in comprobado and "cargado: v1.0.0" in comprobado

    assert cli.main(["plugin", "update"]) == 0
    assert "cargado: v1.0.0" in capsys.readouterr().out

    assert cli.main(["plugin", "remove", "falso-de-b33"]) == 0
    assert "quitado" in capsys.readouterr().out
    assert cli.main(["plugin", "remove", "falso-de-b33"]) == 1
    assert "Error:" in capsys.readouterr().out


def test_the_plugin_cli_refuses_a_duplicate_an_outside_path_and_a_remote_source(
    tmp_path, monkeypatch, capsys
):
    from multiagentg.presentation import cli

    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "uno")
    _plugin(estado / "plugins" / "dos")
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    monkeypatch.chdir(estado / "plugins")
    assert cli.main(["plugin", "add", "uno", "uno"]) == 0
    capsys.readouterr()
    assert cli.main(["plugin", "add", "uno", "dos"]) == 1
    assert "ya está declarado" in capsys.readouterr().out
    assert cli.main(["plugin", "add", "dos", str(fuera)]) == 1
    assert "sale de la carpeta" in capsys.readouterr().out
    assert cli.main(["plugin", "add", "dos", "github:owner/repo"]) == 1
    assert "no es local" in capsys.readouterr().out
    assert cli.main(["plugin", "add", "Falso", "dos"]) == 1
    assert "no válido" in capsys.readouterr().out


def test_the_plugin_cli_check_and_update_fail_when_a_declaration_does_not_load(
    tmp_path, monkeypatch, capsys
):
    from multiagentg.presentation import cli

    estado = _estado(tmp_path, monkeypatch)
    _declarar_plugins(estado, '[[plugins]]\nname = "roto"\nsource = "roto"\n')
    monkeypatch.setattr(
        "multiagentg.infrastructure.plugins.registro.cargar", _cargar_falso
    )
    assert cli.main(["plugin", "check"]) == 1
    assert "error:" in capsys.readouterr().out
    assert cli.main(["plugin", "update"]) == 1
    assert "sin versión anterior:" in capsys.readouterr().out
    assert cli.main(["plugin", "check", "otro"]) == 1
    assert "no está declarado" in capsys.readouterr().out


def test_the_plugin_cli_list_with_an_invalid_manifest_exits_1(
    tmp_path, monkeypatch, capsys
):
    from multiagentg.presentation import cli

    estado = _estado(tmp_path, monkeypatch)
    _declarar_plugins(estado, "[[plugins]\n")
    assert cli.main(["plugin", "list"]) == 1
    assert "corrupto" in capsys.readouterr().out


def test_the_plugin_cli_with_the_switch_off_marks_disabled_and_keeps_writing(
    tmp_path, monkeypatch, capsys
):
    from multiagentg.presentation import cli

    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "uno")
    monkeypatch.chdir(estado / "plugins")
    monkeypatch.setenv("MAG_PLUGINS", "0")

    assert cli.main(["plugin", "add", "uno", "uno"]) == 0
    capsys.readouterr()
    assert cli.main(["plugin", "list"]) == 0
    assert "disabled by MAG_PLUGINS" in capsys.readouterr().out
    assert cli.main(["plugin", "check"]) == 1
    assert "disabled by MAG_PLUGINS" in capsys.readouterr().out
    assert cli.main(["plugin", "update"]) == 1
    assert "disabled by MAG_PLUGINS" in capsys.readouterr().out
    assert cli.main(["plugin", "remove", "uno"]) == 0
    assert "quitado" in capsys.readouterr().out


def test_the_plugin_cli_prints_the_validated_name(tmp_path, monkeypatch, capsys):
    """`add ' uno '` says `uno`: the message shows what was validated, not the raw text."""
    from multiagentg.presentation import cli

    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "uno")
    monkeypatch.chdir(estado / "plugins")
    assert cli.main(["plugin", "add", " uno ", "uno"]) == 0
    assert "plugin uno añadido: uno" in capsys.readouterr().out
    assert cli.main(["plugin", "remove", " uno "]) == 0
    assert "plugin uno quitado" in capsys.readouterr().out


def test_the_plugin_cli_discovers_the_project_it_runs_in(tmp_path, monkeypatch, capsys):
    """`list`, `check` and `update` read the current project; `add` loads nothing."""
    from multiagentg.presentation import cli

    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "declarado")
    _plugin(estado / "plugins" / "global")
    _declarar_plugins(estado, '[[plugins]]\nname = "declarado"\nsource = "declarado"\n')
    proyecto = tmp_path / "proyecto"
    _plugin(proyecto / ".opencode" / "plugins" / "propio")
    ajeno = tmp_path / "ajeno"
    ajeno.mkdir()
    leidas: list[str] = []

    def _cargar(ruta: Path) -> PluginCargado:
        leidas.append(ruta.name)
        return _cargar_falso(ruta)

    monkeypatch.setattr("multiagentg.infrastructure.plugins.registro.cargar", _cargar)

    def _campos(*argv: str) -> list[list[str]]:
        assert cli.main(["plugin", *argv]) == 0
        return [linea.split("\t") for linea in _lineas(capsys)]

    monkeypatch.chdir(proyecto)
    assert [(c[0], c[4]) for c in _campos("list")] == [
        ("declarado", "origin=manifest"),
        ("global", "origin=global-discovery"),
        ("propio", "origin=project-discovery"),
    ]
    for orden in ("check", "update"):
        assert [c[0] for c in _campos(orden)] == ["declarado", "global", "propio"]
        leidas.clear()
        ((nombre, *resto),) = _campos(orden, "propio")
        assert nombre == "propio"
        assert not any(campo.startswith("origin=") for campo in resto)
        assert leidas == ["propio"]

    monkeypatch.chdir(ajeno)
    assert [c[0] for c in _campos("list")] == ["declarado", "global"]
    for orden in ("check", "update"):
        assert [c[0] for c in _campos(orden)] == ["declarado", "global"]
        assert cli.main(["plugin", orden, "propio"]) == 1
        assert "no está declarado" in capsys.readouterr().out

    leidas.clear()
    assert cli.main(["plugin", "add", "global", str(estado / "plugins/global")]) == 0
    assert cli.main(["plugin", "remove", "global"]) == 0
    assert leidas == []


# --- The guides, and the two terminal descriptions (R10) ----------------------


def test_both_terminal_descriptions_say_the_terminal_manifest_is_handwritten(capsys):
    from multiagentg.presentation import cli

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["plugins-terminal", "--help"])
    assert excinfo.value.code == 0
    ayuda = " ".join(capsys.readouterr().out.split())
    assert "plugins_terminal.toml" in ayuda
    assert "se escribe a mano" in ayuda
    assert "mag plugin add" in ayuda and "mag plugin remove" in ayuda
    assert "docs/guides/plugins.md" in ayuda

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["plugins-terminal", "list", "--help"])
    assert excinfo.value.code == 0
    lista = " ".join(capsys.readouterr().out.split())
    assert "plugins_terminal.toml" in lista
    assert "se escribe a mano" in lista
    assert "mag plugin add" in lista and "mag plugin remove" in lista
    assert "docs/guides/plugins.md" in lista


def test_the_plugin_guides_document_the_lifecycle_and_cross_link():
    raiz = Path(__file__).resolve().parents[2]
    guia = (raiz / "docs" / "guides" / "plugins.md").read_text(encoding="utf-8")
    terminal = (raiz / "docs" / "guides" / "terminal-plugins.md").read_text(
        encoding="utf-8"
    )
    for comando in (
        "mag plugin add",
        "mag plugin list",
        "mag plugin check",
        "mag plugin update",
        "mag plugin remove",
    ):
        assert comando in guia, comando
    assert "terminal-plugins.md" in guia
    assert "plugins.md" in terminal
    assert "plugins_terminal.toml" in terminal
    assert "written by hand" in terminal


def test_the_guides_say_that_discovery_authorizes_no_hook():
    guias = Path(__file__).resolve().parents[2] / "docs" / "guides"
    plugins = (guias / "plugins.md").read_text(encoding="utf-8")
    terminal = (guias / "terminal-plugins.md").read_text(encoding="utf-8")
    assert "Discovery never authorizes a hook" in " ".join(plugins.split())
    assert ".opencode/plugins/" in plugins
    assert "origin" in plugins
    assert "not discovered for the turn" in " ".join(terminal.split())


def test_an_entry_says_which_control_decided_it(tmp_path):
    (tmp_path / "plugins" / "a").mkdir(parents=True)
    manifest = tmp_path / "plugins_terminal.toml"
    manifest.write_text('plugins = ["a", "-*"]\n', encoding="utf-8")
    (plugin,) = resolver(manifest, {"MULTIAGENTG_HOME": str(tmp_path)}).plugins
    assert (plugin.deciding_control, plugin.control_origin) == ("-*", "terminal")
    assert (plugin.origin, plugin.runtime_grant) == ("global-discovery", None)
