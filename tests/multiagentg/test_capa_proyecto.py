"""The per-project configuration layer (P-120).

All configuration lived in the state folder, so two projects on the same
machine could not have different rules. Now the working directory of the
conversation —the one the execution gate already uses— carries its own layer:
what the project declares in `<cwd>/.mag/` wins for the keys it names unless
they are limits, which it only tightens (`test_project_only_tightens.py`),
everything it does not name keeps the value of the state folder, an unknown key
is refused with its reason, and the validation is the one `mag_api` already
had. The state file stays the only file that is written: reading a layer never
copies a value back into it.
"""

from pathlib import Path

import pytest

from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    Confirmaciones,
    EjecucionNoAutorizada,
    autorizar_comando,
    leer_contexto,
)


def _estado(monkeypatch, tmp_path) -> Path:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def _proyecto(destino: Path) -> Path:
    destino.mkdir(parents=True, exist_ok=True)
    return destino


def _capa(proyecto: Path, nombre: str, texto: str) -> Path:
    carpeta = proyecto / ".mag"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / nombre
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def _confirmaciones():
    class _Reloj:
        ahora = 1000.0

        def __call__(self):
            return self.ahora

    return Confirmaciones(reloj=_Reloj())


# prefs.toml: the layer a project declares


def test_la_capa_del_proyecto_manda_en_las_claves_que_declara(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n'
        '[appearance]\ntheme = "light"\n',
        encoding="utf-8",
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "prefs.toml", '[agent]\npermission = "preguntar"\n')

    vivo = mag_api.leer_prefs(str(proyecto))

    assert vivo["agent"]["permission"] == "preguntar"
    assert vivo["agent"]["mode"] == "build"
    assert vivo["appearance"]["theme"] == "light"


def test_sin_proyecto_la_capa_del_estado_es_la_unica(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text(
        '[agent]\npermission = "automatico"\n', encoding="utf-8"
    )
    vacio = _proyecto(tmp_path / "vacio")

    assert mag_api.leer_prefs()["agent"]["permission"] == "automatico"
    assert mag_api.leer_prefs(str(vacio))["agent"]["permission"] == "automatico"


def test_una_clave_desconocida_de_la_capa_se_rechaza_con_su_motivo(
    monkeypatch, tmp_path
):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "prefs.toml", "[general]\ninvento = 1\n")

    with pytest.raises(mag_api.MagApiError, match="clave desconocida: general"):
        mag_api.leer_prefs(str(proyecto))


def test_una_seccion_desconocida_de_la_capa_se_rechaza_con_su_motivo(
    monkeypatch, tmp_path
):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "prefs.toml", "[invento]\nx = 1\n")

    with pytest.raises(mag_api.MagApiError, match="sección desconocida"):
        mag_api.leer_prefs(str(proyecto))


def test_un_valor_fuera_del_contrato_se_rechaza_con_la_misma_validacion(
    monkeypatch, tmp_path
):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "prefs.toml", '[agent]\nmode = "turbo"\n')

    with pytest.raises(mag_api.MagApiError, match="debe ser plan o build"):
        mag_api.leer_prefs(str(proyecto))
    # The same patch, refused the same way by the write that already existed:
    # the layer does not get a validation of its own.
    with pytest.raises(mag_api.MagApiError, match="debe ser plan o build"):
        mag_api.guardar_prefs({"agent": {"mode": "turbo"}})


def test_un_secreto_en_la_capa_se_rechaza_y_no_va_al_fichero(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path / "proyecto")
    clave = "sk-" + "a" * 24
    capa = _capa(proyecto, "prefs.toml", f'[shortcuts]\ncommand_menu = "{clave}"\n')

    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.leer_prefs(str(proyecto))
    assert "almacén protegido" in str(error.value)
    # The reason names the KIND it saw, never the text that was seen.
    assert clave not in str(error.value)
    assert capa.read_text(encoding="utf-8").count(clave) == 1


def test_la_capa_puede_declarar_una_clave_sin_valor_por_defecto(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "prefs.toml", '[agent]\ndefinition = "auditor"\n')

    assert mag_api.leer_prefs(str(proyecto))["agent"]["definition"] == "auditor"
    assert "definition" not in mag_api.leer_prefs()["agent"]


def test_leer_la_capa_no_escribe_el_fichero_del_estado(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text(
        '[agent]\npermission = "preguntar"\n', encoding="utf-8"
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "prefs.toml", '[agent]\npermission = "bypass"\n')

    mag_api.leer_prefs(str(proyecto))

    assert estado.joinpath("prefs.toml").read_text(encoding="utf-8") == (
        '[agent]\npermission = "preguntar"\n'
    )
    assert not list(proyecto.joinpath(".mag").glob("*.bak"))


# permisos.toml: the project's rules are limits added to the ones in force


def test_las_reglas_del_proyecto_no_sustituyen_a_las_del_estado(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "rm *"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(
        proyecto,
        "permisos.toml",
        '[[reglas]]\nherramienta = "bash"\npatron = "rm *"\nveredicto = "ask"\n',
    )

    assert mag_api.reglas_del_proyecto(str(proyecto)) == [
        {"herramienta": "bash", "patron": "rm *", "veredicto": "ask"}
    ]
    assert mag_api.leer_permisos() == [
        {"herramienta": "bash", "patron": "rm *", "veredicto": "deny"}
    ]


def test_un_proyecto_sin_reglas_deja_las_del_estado(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "rm *"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "permisos.toml", "# sin reglas: el estado manda\n")

    assert mag_api.reglas_del_proyecto(str(proyecto)) is None
    assert leer_contexto(str(proyecto)).reglas == (Regla("bash", "rm *", "deny"),)


def test_una_regla_mala_de_la_capa_se_rechaza_con_su_motivo(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(
        proyecto,
        "permisos.toml",
        '[[reglas]]\nherramienta = "bash"\npatron = "rm *"\nveredicto = "quizas"\n',
    )

    with pytest.raises(mag_api.MagApiError, match="veredicto no válido"):
        mag_api.reglas_del_proyecto(str(proyecto))


def test_una_clave_desconocida_de_la_capa_de_permisos_se_rechaza(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "permisos.toml", "recordadas = []\n")

    with pytest.raises(mag_api.MagApiError, match="clave desconocida"):
        mag_api.reglas_del_proyecto(str(proyecto))


# hooks.toml: one hook at a time


def test_los_hooks_del_proyecto_solo_endurecen(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("hooks.toml").write_text(
        'pre_tool = "deny"\npost_tool = "ask"\n', encoding="utf-8"
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "hooks.toml", 'pre_tool = "allow"\npre_message = "deny"\n')

    assert mag_api.modo_hook("pre_tool", cwd=str(proyecto)) == "deny"
    assert mag_api.modo_hook("post_tool", cwd=str(proyecto)) == "ask"
    assert mag_api.modo_hook("pre_message", cwd=str(proyecto)) == "deny"
    assert mag_api.modo_hook("pre_message") == "allow"


def test_un_hook_desconocido_en_la_capa_se_rechaza(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "hooks.toml", 'invento = "ask"\n')

    with pytest.raises(mag_api.MagApiError, match="hook desconocido"):
        mag_api.modo_hook("pre_tool", cwd=str(proyecto))


def test_un_modo_malo_en_la_capa_se_rechaza(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "hooks.toml", 'pre_tool = "quizas"\n')

    with pytest.raises(mag_api.MagApiError, match="mode debe ser uno de"):
        mag_api.modo_hook("pre_tool", cwd=str(proyecto))


# The gate: the decision takes the layer of the conversation's directory


def test_el_contexto_lee_la_capa_del_directorio_de_la_conversacion(
    monkeypatch, tmp_path
):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    estado.joinpath("permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "make *"\nveredicto = "allow"\n',
        encoding="utf-8",
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "prefs.toml", '[agent]\npermission = "automatico"\n')
    _capa(
        proyecto,
        "permisos.toml",
        '[[reglas]]\nherramienta = "bash"\npatron = "make *"\nveredicto = "deny"\n',
    )
    _capa(proyecto, "hooks.toml", 'pre_tool = "ask"\n')

    contexto = leer_contexto(str(proyecto))

    assert contexto.permiso is PermissionMode.AUTOMATICO
    assert contexto.agente.value == "build"
    assert contexto.reglas == (
        Regla("bash", "make *", "allow"),
        Regla("bash", "make *", "deny"),
    )
    assert contexto.pre_tool == "ask"


def test_sin_directorio_de_conversacion_el_contexto_es_el_del_estado(
    monkeypatch, tmp_path
):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text(
        '[agent]\npermission = "automatico"\n', encoding="utf-8"
    )

    assert leer_contexto().permiso is PermissionMode.AUTOMATICO
    assert leer_contexto(None).permiso is PermissionMode.AUTOMATICO


def test_a_corrupt_project_layer_denies_everything(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text(
        '[agent]\npermission = "bypass"\n', encoding="utf-8"
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "prefs.toml", "esto no es [toml")

    assert leer_contexto(str(proyecto)).configuracion_ilegible
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("ls", str(proyecto), _confirmaciones())
    assert error.value.status_code == 403


def test_autorizar_un_comando_usa_la_capa_del_directorio(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    otro = _proyecto(tmp_path / "otro")
    _capa(proyecto, "prefs.toml", '[agent]\npermission = "preguntar"\n')

    autorizar_comando("touch x", str(otro), _confirmaciones())
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("touch x", str(proyecto), _confirmaciones())
    assert error.value.status_code == 409


def test_las_reglas_del_proyecto_no_levantan_lo_que_el_estado_deniega(
    monkeypatch, tmp_path
):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "preguntar"\n', encoding="utf-8"
    )
    estado.joinpath("permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "rm *"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(
        proyecto,
        "permisos.toml",
        '[[reglas]]\nherramienta = "bash"\npatron = "rm *"\nveredicto = "allow"\n',
    )

    for directorio in (proyecto, estado):
        with pytest.raises(EjecucionNoAutorizada) as error:
            autorizar_comando("rm x", str(directorio), _confirmaciones())
        assert error.value.status_code == 403


# A repository file that cannot be read never loosens anything either

#: The sections other modules model: a project may declare them.
OTHER_SECTIONS = (
    "[presupuesto]\nmonthly_user = 5\n[websearch]\nenabled = false\n"
    "[code_mode]\ntimeout_s = 9\n[image_gen]\nenabled = false\n"
    '[server]\nhostname = "localhost"\n'
)


def test_the_other_sections_of_a_project_do_not_break_the_read(monkeypatch, tmp_path):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text('[agent]\nmode = "plan"\n', "utf-8")
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, "prefs.toml", OTHER_SECTIONS + '[appearance]\ntheme = "auto"\n')

    merged = mag_api.leer_prefs(str(proyecto))
    context = leer_contexto(str(proyecto))

    assert merged["agent"]["mode"] == "plan"
    assert merged["appearance"]["theme"] == "auto"
    assert set(merged) == set(mag_api.PREFS_DEFECTO)
    assert context.configuracion_ilegible is None
    assert context.agente.value == "plan"


@pytest.mark.parametrize(
    "name, text",
    [
        ("prefs.toml", "[invented]\nkey = 1\n"),
        ("prefs.toml", '[agent]\nmode = "turbo"\n'),
        ("prefs.toml", "agent = = 1\n"),
        ("permisos.toml", "reglas = = 1\n"),
        ("permisos.toml", "other = 1\n"),
        ("hooks.toml", "pre_tool = = 1\n"),
        ("hooks.toml", 'pre_tool = "maybe"\n'),
    ],
)
def test_a_project_file_that_cannot_be_read_never_loosens_the_state(
    monkeypatch, tmp_path, name, text
):
    estado = _estado(monkeypatch, tmp_path)
    estado.joinpath("prefs.toml").write_text('[agent]\nmode = "plan"\n', "utf-8")
    estado.joinpath("hooks.toml").write_text('pre_tool = "deny"\n', "utf-8")
    estado.joinpath("permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "git push*"\nveredicto = "deny"\n',
        "utf-8",
    )
    proyecto = _proyecto(tmp_path / "proyecto")
    _capa(proyecto, name, text)

    context = leer_contexto(str(proyecto))

    assert context.configuracion_ilegible
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("ls", str(proyecto), _confirmaciones())
    assert error.value.status_code == 403
