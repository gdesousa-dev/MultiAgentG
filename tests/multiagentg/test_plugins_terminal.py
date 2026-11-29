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


# --- What the general family's sweep asks --------------------------------------


def test_the_family_names_every_id_it_declares(tmp_path, monkeypatch):
    """The sweep of the general family asks which ids this manifest claims.

    A folder the terminal manifest names —including through a wildcard— is a
    declared plugin, so the general sweep does not refuse it as undeclared: a
    plugin can carry both families in one directory.
    """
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


def test_the_general_sweep_does_not_refuse_a_folder_the_terminal_manifest_declares(
    tmp_path, monkeypatch
):
    """One plugins folder, two families: a directory carries both entries together.

    A folder declared only in the terminal manifest is not an undeclared
    plugin for the general family, so the sweep of `plugins.toml` does not
    report it —and it still runs no hook of the turn, because declaring it in
    `plugins.toml` remains the only way to give it hooks.
    """
    estado = _estado(tmp_path, monkeypatch)
    _plugin(estado / "plugins" / "falso-de-b33")
    _manifiesto(estado, 'plugins = ["falso-de-b33"]\n')
    resultado = cargar_declarados()
    assert resultado.cargados == ()
    assert resultado.rechazados == ()

    # Declared in NEITHER file, the same folder is refused with that fact:
    (estado / "plugins_terminal.toml").unlink()
    assert cargar_declarados().rechazados == (
        (
            "falso-de-b33",
            "no está declarado en plugins.toml: un plugin que no se declara no corre",
        ),
    )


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
    assert salida[0] == "a-uno\tactivo\t(activado por '*')"
    assert salida[1] == "equipo.aviso\tapagado\t(apagado por '-equipo.aviso')"
    assert salida[2] == "equipo.estado\tactivo\t(activado por '*')"
    assert salida[3] == (
        "falso-de-b33\tactivo\topciones: compacto=True, lineas=3\t"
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


def test_the_cli_lists_a_refusal_with_its_reason(capsys, tmp_path):
    from multiagentg.presentation import cli

    _plugin(tmp_path / "plugins" / "falso-de-b33")
    _manifiesto(tmp_path, 'plugins = ["falso-de-b3"]\n')
    assert cli.main(["plugins-terminal", "--state-dir", str(tmp_path), "list"]) == 0
    salida = _lineas(capsys)
    assert salida[0].startswith("rechazado: falso-de-b3")
    assert "ningún plugin descubierto" in salida[0]
