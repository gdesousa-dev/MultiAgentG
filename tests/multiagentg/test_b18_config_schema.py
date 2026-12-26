"""The published schema of `prefs.toml`, its layers, its substitution and its
migration warnings (B-18).

The configuration of the product is ONE TOML file, read from the state folder
with a project's own layer over it (P-120). Until B-18 its contract was
implicit in a reader: nothing outside it could say what the file accepts. Now
`domain/config.py` publishes the schema as data, the reader derives its
defaults, its valid keys and its validation from it, a text value may declare
a `{env:}`/`{file:}` reference, and a key written under a name the product no
longer uses warns with the new one.

What is real here and what is a fixture: the schema, the layers, the
substitution and the warning mechanism are the product's. The migration table
(`config.RENOMBRES`) is EMPTY because the history of this file shows no key of
`prefs.toml` was ever renamed, so the tests that prove the warning declare one
entry of their own —a legacy key the product never had— instead of inventing a
migration that did not happen.
"""

import json
import logging
import re
from pathlib import Path

import pytest

from multiagentg.domain import config
from multiagentg.domain.secretos import hallazgos
from multiagentg.infrastructure.agent_server import mag_api


def _estado(monkeypatch, tmp_path):
    """A state folder of its own, with no warning already emitted."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    mag_api._AVISADOS.clear()
    return tmp_path


def _proyecto(tmp_path) -> Path:
    destino = tmp_path / "proyecto"
    destino.mkdir(parents=True, exist_ok=True)
    return destino


def _capa(proyecto, texto: str):
    carpeta = proyecto / mag_api.CARPETA_MAG
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / "prefs.toml"
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def _estado_con(state, texto: str):
    state.joinpath("prefs.toml").write_text(texto, encoding="utf-8")
    return state / "prefs.toml"


# The schema the product publishes


def test_the_published_schema_is_json_ready_and_carries_no_user_value():
    esquema = config.esquema()
    texto = json.dumps(esquema, ensure_ascii=False)

    assert texto  # a consumer reads it without importing a reader
    # The published schema is the contract, never a user's value: the only
    # values in it are the product's own defaults, and none of them is a
    # credential.
    assert hallazgos(texto) == ()
    assert sorted(esquema["secciones"]) == [
        "agent",
        "appearance",
        "general",
        "idle",
        "media",
        "notifications",
        "shortcuts",
        "terminal",
        "tool_output",
        "updates",
        "watcher",
    ]
    apariencia = esquema["secciones"]["appearance"]["claves"]["theme"]
    assert apariencia["tipo"] == "enum"
    assert apariencia["valores"] == ["dark", "light", "auto"]
    assert apariencia["defecto"] == "dark"
    assert apariencia["sustituible"] is True
    # A key valid without an announced default is published WITHOUT a default,
    # which is how a consumer reads "absent is its value" (P-125).
    assert "defecto" not in esquema["secciones"]["agent"]["claves"]["definition"]
    # The layers and their precedence are part of the publication.
    assert [capa["nombre"] for capa in esquema["capas"]] == [
        "estado",
        "proyecto",
        "system",
        "managed",
    ]
    assert "project layer wins" in esquema["precedencia"]
    # A reference is only accepted where the value IS text.
    assert esquema["secciones"]["notifications"]["claves"]["enabled"][
        "sustituible"
    ] is (False)
    assert [forma["forma"] for forma in esquema["sustitucion"]] == [
        "{env:VAR}",
        "{file:ruta}",
    ]
    # The migration table is published too, empty by evidence (see the module).
    assert esquema["renombres"] == {}


def test_the_defaults_the_schema_publishes_are_the_ones_the_product_projects():
    """The reader derives its contract from the schema: one source, no copy."""
    assert config.defectos() == mag_api.PREFS_DEFECTO
    assert config.claves_sin_defecto() == mag_api.CLAVES_SIN_DEFECTO
    assert "definition" not in mag_api.PREFS_DEFECTO["agent"]
    assert mag_api._claves_validas("agent") == ("mode", "permission", "definition")
    assert mag_api._claves_validas("media") == ("image",)
    assert mag_api.leer_prefs()["appearance"]["theme"] == "dark"


def test_the_guide_names_every_key_the_schema_publishes():
    """The guide is the prose of the schema: the table is read and compared,
    so a key cannot be documented in one place and missing in the other."""
    raiz = Path(__file__).resolve().parents[2]
    guia = (raiz / "docs" / "guides" / "config-schema.md").read_text(encoding="utf-8")
    # Only the schema's own table: the guide names keys elsewhere too, as
    # pointers to where a knob is applied.
    inicio = guia.index("## The schema")
    final = guia.index("## ", inicio + 3)
    filas = re.findall(
        r"^\| `([a-z0-9_]+\.[a-z0-9_.]+)` \|", guia[inicio:final], re.MULTILINE
    )

    del_esquema: set[str] = set()
    for seccion, claves in config.SECCIONES.items():
        for clave, entrada in claves.items():
            if entrada.tipo == "tabla":
                del_esquema.update(
                    f"{seccion}.{clave}.{hija}" for hija in entrada.tabla
                )
            else:
                del_esquema.add(f"{seccion}.{clave}")

    assert set(filas) == del_esquema


# Validation against the published schema


def test_an_invalid_value_fails_against_the_published_schema(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path)
    _capa(proyecto, '[appearance]\ntheme = "turbo"\n')

    with pytest.raises(mag_api.MagApiError, match="theme debe ser dark, light o auto"):
        mag_api.leer_prefs(str(proyecto))


def test_the_same_contract_refuses_the_write(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    vivo = mag_api.leer_prefs()

    with pytest.raises(mag_api.MagApiError, match="debe ser plan o build"):
        mag_api.guardar_prefs({"agent": {"mode": "turbo"}})
    with pytest.raises(
        mag_api.MagApiError, match=r"notifications\.enabled debe ser bool"
    ):
        mag_api.guardar_prefs({"notifications": {"enabled": "si"}})
    with pytest.raises(mag_api.MagApiError, match="debe ser entero positivo"):
        mag_api.guardar_prefs({"media": {"image": {"max_width": 0}}})

    assert vivo["appearance"]["theme"] == "dark"


# The two layers, with the precedence the schema publishes


def test_two_layers_merge_with_the_precedence_the_schema_documents(
    monkeypatch, tmp_path
):
    estado = _estado(monkeypatch, tmp_path)
    _estado_con(
        estado,
        '[appearance]\ntheme = "light"\n[general]\ntabs = "vertical"\n'
        '[agent]\nmode = "build"\n',
    )
    proyecto = _proyecto(tmp_path)
    _capa(proyecto, '[appearance]\ntheme = "dark"\n')

    vivo = mag_api.leer_prefs(str(proyecto))

    # The project layer wins, per key, for the key it names...
    assert vivo["appearance"]["theme"] == "dark"
    # ...and a key it does not name keeps the value of the state folder.
    assert vivo["general"]["tabs"] == "vertical"
    assert vivo["agent"]["mode"] == "build"
    # Without a project the state layer is the whole configuration.
    assert mag_api.leer_prefs()["appearance"]["theme"] == "light"
    # The read never writes the layer back (P-120).
    assert not list(proyecto.joinpath(mag_api.CARPETA_MAG).glob("*.bak"))


# {env:} and {file:} substitution


def test_a_reference_resolves_from_the_environment(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    monkeypatch.setenv("MAG_MENU", "ctrl+p")
    ruta = _estado_con(estado, '[shortcuts]\ncommand_menu = "{env:MAG_MENU}"\n')

    assert mag_api.leer_prefs()["shortcuts"]["command_menu"] == "ctrl+p"
    # What the file declares is what stays: a read never writes the value back.
    assert "{env:MAG_MENU}" in ruta.read_text(encoding="utf-8")


def test_a_reference_resolves_from_a_file_of_the_projects_layer(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    _estado_con(estado, '[appearance]\ntheme = "dark"\n')
    proyecto = _proyecto(tmp_path)
    proyecto.joinpath("combo.txt").write_text("ctrl+alt+l\n", encoding="utf-8")
    _capa(proyecto, '[shortcuts]\ntoggle_theme = "{file:combo.txt}"\n')

    # A relative path is relative to the folder of the layer that declares it:
    # the project's directory for a project's layer.
    assert (
        mag_api.leer_prefs(str(proyecto))["shortcuts"]["toggle_theme"] == "ctrl+alt+l"
    )


def test_a_relative_file_reference_of_the_state_layer_is_read_from_the_state_folder(
    monkeypatch,
    tmp_path,
):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("combo.txt").write_text("ctrl+j", encoding="utf-8")
    _estado_con(estado, '[shortcuts]\ncommand_menu = "{file:combo.txt}"\n')

    assert mag_api.leer_prefs()["shortcuts"]["command_menu"] == "ctrl+j"


def test_an_absolute_file_reference_resolves(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    fuera.joinpath("combo.txt").write_text("ctrl+o", encoding="utf-8")
    ruta = str(fuera / "combo.txt").replace("\\", "/")
    _estado_con(estado, f'[shortcuts]\ncommand_menu = "{{file:{ruta}}}"\n')

    assert mag_api.leer_prefs()["shortcuts"]["command_menu"] == "ctrl+o"


def test_a_missing_environment_variable_is_an_error_not_an_empty_value(
    monkeypatch,
    tmp_path,
):
    _estado(monkeypatch, tmp_path)
    monkeypatch.delenv("MAG_MENU_AUSENTE", raising=False)
    proyecto = _proyecto(tmp_path)
    _capa(proyecto, '[shortcuts]\ncommand_menu = "{env:MAG_MENU_AUSENTE}"\n')

    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.leer_prefs(str(proyecto))
    # The reason names the key and the variable that is missing...
    assert "MAG_MENU_AUSENTE" in str(error.value)
    assert "shortcuts.command_menu" in str(error.value)
    # ...and it never answers with a value nobody declared.
    assert str(error.value) != ""
    assert "None" not in str(error.value)


def test_a_missing_file_is_an_error_naming_the_path(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path)
    _capa(proyecto, '[shortcuts]\ntoggle_theme = "{file:no-existe.txt}"\n')

    with pytest.raises(mag_api.MagApiError, match=r"no-existe\.txt"):
        mag_api.leer_prefs(str(proyecto))


def test_a_reference_in_a_key_that_is_not_text_is_refused(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    monkeypatch.setenv("MAG_SI", "true")
    proyecto = _proyecto(tmp_path)
    _capa(proyecto, '[notifications]\nenabled = "{env:MAG_SI}"\n')

    # A number or a boolean cannot become text by wishing: refused with its
    # reason instead of coerced into something the product did not declare.
    with pytest.raises(mag_api.MagApiError, match="no acepta una referencia"):
        mag_api.leer_prefs(str(proyecto))


def test_a_reference_is_stored_as_declared_never_as_resolved(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    monkeypatch.setenv("MAG_MENU", "ctrl+p")
    ruta = _estado_con(estado, '[shortcuts]\ncommand_menu = "{env:MAG_MENU}"\n')

    assert mag_api.leer_prefs()["shortcuts"]["command_menu"] == "ctrl+p"
    mag_api.guardar_prefs({"appearance": {"theme": "light"}})

    escrito = ruta.read_text(encoding="utf-8")
    assert "{env:MAG_MENU}" in escrito
    assert "ctrl+p" not in escrito
    # The resolved value survives the write because the reference does.
    assert mag_api.leer_prefs()["shortcuts"]["command_menu"] == "ctrl+p"


def test_a_resolved_value_is_named_nowhere_in_a_reason(monkeypatch, tmp_path):
    """A `{file:}` may point at a file with credentials; the read never echoes it."""
    estado = _estado(monkeypatch, tmp_path)
    credencial = "sk-" + "a" * 24
    estado.joinpath("credencial.txt").write_text(credencial, encoding="utf-8")
    _estado_con(estado, '[shortcuts]\ncommand_menu = "{file:credencial.txt}"\n')
    monkeypatch.delenv("MAG_MENU_AUSENTE", raising=False)
    proyecto = _proyecto(tmp_path)
    _capa(proyecto, '[appearance]\ntheme = "{env:MAG_MENU_AUSENTE}"\n')

    # The reference resolves: a file with credentials is what the form is for.
    assert mag_api.leer_prefs()["shortcuts"]["command_menu"] == credencial
    # The error of another key names what is missing, never the value that was
    # resolved for a different one.
    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.leer_prefs(str(proyecto))
    assert credencial not in str(error.value)


# Migration warnings


def _con_renombre(monkeypatch, antiguo: str, nuevo: str):
    monkeypatch.setattr(config, "RENOMBRES", {antiguo: nuevo})


def test_a_legacy_key_warns_with_the_name_of_the_new_one(monkeypatch, tmp_path, caplog):
    estado = _estado(monkeypatch, tmp_path)
    _con_renombre(monkeypatch, "appearance.dark_mode", "appearance.theme")
    _estado_con(estado, '[appearance]\ndark_mode = "light"\n')

    with caplog.at_level(logging.WARNING, logger="multiagentg.agent_server"):
        vivo = mag_api.leer_prefs()

    # The key the product no longer has does not silently configure anything...
    assert vivo["appearance"]["theme"] == "dark"
    # ...and the warning names the old key and the new one.
    assert "appearance.dark_mode" in caplog.text
    assert "appearance.theme" in caplog.text
    # Once per process, not once per read: a read happens per decision.
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="multiagentg.agent_server"):
        mag_api.leer_prefs()
    assert caplog.text == ""


def test_the_read_of_a_projects_layer_refuses_a_legacy_key_naming_the_new_one(
    monkeypatch,
    tmp_path,
):
    """A project's layer declares keys the product has (P-120): a legacy one is
    not an exception, but its refusal says which key holds it now instead of
    answering "unknown" to a file written by an older revision."""
    _estado(monkeypatch, tmp_path)
    _con_renombre(monkeypatch, "shortcuts.commandMenu", "shortcuts.command_menu")
    proyecto = _proyecto(tmp_path)
    capa = _capa(proyecto, '[shortcuts]\ncommandMenu = "ctrl+p"\n')

    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.leer_prefs(str(proyecto))

    assert "shortcuts.commandMenu" in str(error.value)
    assert "shortcuts.command_menu" in str(error.value)
    # The layer is not rewritten by a read (P-120).
    assert "commandMenu" in capa.read_text(encoding="utf-8")


def test_the_write_refuses_a_legacy_key_naming_the_new_one(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    _con_renombre(monkeypatch, "appearance.dark_mode", "appearance.theme")

    with pytest.raises(
        mag_api.MagApiError, match=r"clave desconocida: appearance\.dark_mode"
    ) as error:
        mag_api.guardar_prefs({"appearance": {"dark_mode": "dark"}})

    assert "appearance.theme" in str(error.value)


def test_a_legacy_key_of_the_schema_is_not_a_warning(monkeypatch, tmp_path, caplog):
    """A key the schema has is current, however old the file that carries it."""
    estado = _estado(monkeypatch, tmp_path)
    _estado_con(estado, '[agent]\nmode = "build"\npermission = "bypass"\n')

    with caplog.at_level(logging.WARNING, logger="multiagentg.agent_server"):
        assert mag_api.leer_prefs()["agent"]["permission"] == "bypass"

    assert caplog.text == ""
