"""The runtime settings as policy: what each value means (B-42).

These are the models of `domain/settings.py`, without a file, a process or a
server in sight: what a section declares, what a malformed value says, when a
cap cutstext, when an idle shell is unloaded and which globs a walker skips.
The configuration side —defaults, patch, validation, project layer— is
`test_ajustes_config.py`.
"""

import pytest

from multiagentg.domain.settings import (
    POLITICAS_UPDATE,
    IdleUnload,
    OutputCaps,
    SettingsError,
    TerminalSetting,
    UpdatePolicy,
    WatcherSetting,
)

# --- [terminal] -------------------------------------------------------------


def test_un_shell_vacio_es_lo_de_antes():
    assert TerminalSetting.from_dict({}).shell == ""
    assert TerminalSetting.from_dict(None).shell == ""
    assert TerminalSetting.from_dict({"shell": "  /bin/zsh  "}).shell == "/bin/zsh"


def test_un_shell_que_no_es_texto_se_nombra():
    with pytest.raises(SettingsError, match=r"terminal\.shell"):
        TerminalSetting.from_dict({"shell": 7})


# --- [updates] --------------------------------------------------------------


def test_la_politica_por_defecto_avisa_y_la_otra_no_mira():
    assert UpdatePolicy.from_dict({}).mode == "notify"
    assert UpdatePolicy.from_dict({}).consulta is True
    apagada = UpdatePolicy.from_dict({"mode": "disable"})
    assert apagada.mode == "disable"
    assert apagada.consulta is False


def test_una_politica_desconocida_dice_cuales_hay():
    with pytest.raises(SettingsError, match="notify, disable"):
        UpdatePolicy.from_dict({"mode": "auto"})
    assert POLITICAS_UPDATE == ("notify", "disable")


# --- [watcher] --------------------------------------------------------------


def test_sin_globs_nada_se_salta():
    ajuste = WatcherSetting.from_dict({})
    assert ajuste.ignore == ()
    assert ajuste.cubre("src/multiagentg/mag_api.py") is False


def test_un_directorio_cubre_lo_que_tiene_dentro_a_cualquier_profundidad():
    ajuste = WatcherSetting.from_dict({"ignore": [".git/", "node_modules"]})
    assert ajuste.cubre(".git") is True
    assert ajuste.cubre(".git/refs/heads/main") is True
    assert ajuste.cubre("client/node_modules/left-pad/index.js") is True
    assert ajuste.cubre("src/node_modules_helpers.py") is False


def test_un_glob_de_fichero_cubre_por_nombre_y_por_patron():
    ajuste = WatcherSetting.from_dict({"ignore": ["*.lock", "dist/**"]})
    assert ajuste.cubre("uv.lock") is True
    assert ajuste.cubre("desktop-tauri/Cargo.lock") is True
    assert ajuste.cubre("dist/bundle/app.js") is True
    assert ajuste.cubre("src/index.ts") is False


def test_una_lista_que_no_es_lista_o_un_glob_vacio_se_nombra():
    with pytest.raises(SettingsError, match=r"watcher\.ignore"):
        WatcherSetting.from_dict({"ignore": "node_modules"})
    with pytest.raises(SettingsError, match=r"watcher\.ignore"):
        WatcherSetting.from_dict({"ignore": ["node_modules", "   "]})


# --- [tool_output] ----------------------------------------------------------


def test_sin_topes_nada_se_corta():
    topes = OutputCaps.from_dict({})
    assert topes.capped is False
    texto = "una\nlinea\notra"
    assert topes.truncate(texto) == texto


def test_el_tope_de_lineas_corta_por_lineas_enteras_y_avisa():
    topes = OutputCaps.from_dict({"max_lines": 2})
    cortado = topes.truncate("a\nb\nc\nd")
    assert cortado.startswith("a\nb\n")
    assert "[output cut at 4 lines / 7 bytes" in cortado
    assert "tool_output.max_lines" in cortado


def test_el_tope_de_bytes_no_corta_un_caracter_por_la_mitad():
    topes = OutputCaps.from_dict({"max_bytes": 4})
    cortado = topes.truncate("añbñcñ")
    # Cuatro bytes son "añb" (1 + 2 + 1), y el recorte no deja un medio carácter.
    assert cortado.startswith("añb")
    assert "output cut at 1 lines / 9 bytes" in cortado


def test_un_texto_dentro_de_los_topes_no_se_toca():
    topes = OutputCaps.from_dict({"max_lines": 10, "max_bytes": 100})
    texto = "a\nb\nc"
    assert topes.truncate(texto) == texto


def test_un_tope_que_no_es_entero_positivo_se_nombra():
    for carga in ({"max_lines": -1}, {"max_bytes": 2.5}, {"max_lines": True}):
        with pytest.raises(SettingsError, match="tool_output"):
            OutputCaps.from_dict(carga)


# --- [idle] -----------------------------------------------------------------


def test_con_el_knob_a_cero_nada_se_descarga():
    assert IdleUnload.from_dict({}).enabled is False
    assert IdleUnload.from_dict({"unload_after": 0}).due(0.0, 10_000.0) is False


def test_pasado_el_plazo_la_shell_se_descarga_y_antes_no():
    ajuste = IdleUnload.from_dict({"unload_after": 60})
    assert ajuste.due(100.0, 159.0) is False
    assert ajuste.due(100.0, 160.0) is True


def test_un_plazo_que_no_es_entero_se_nombra():
    with pytest.raises(SettingsError, match=r"idle\.unload_after"):
        IdleUnload.from_dict({"unload_after": "mucho"})
