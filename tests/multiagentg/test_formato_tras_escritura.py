"""Formato tras una escritura del agente, sin el vendor (P-116).

El seam real es `Agent._execute_action_event` del vendor; aquí, con un agente de
mentira que solo escribe un fichero desformateado y devuelve una observación, se
comprueba el reparto fino: qué se formatea (lo que la edición tocó, con el mismo
`formato` de `mag formato`), qué no (lo que solo se leyó, lo que no se tocó) y
cómo lo gobierna `post_tool`. Con ruff delante, el fichero acaba pasando
`mag formato --check` (su `formato.formatear(check=True)`) sin ninguna orden
adicional.
"""

import shutil
from pathlib import Path

import pytest

from multiagentg.infrastructure import formato
from multiagentg.infrastructure.agent_server import formato_tras_escritura, mag_api
from multiagentg.infrastructure.agent_server.gate_ejecucion import rutas_editadas


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def _saltear_si_no_hay_ruff():
    """Salta si no hay con qué formatear Python (ruff en PATH o junto al venv)."""
    if shutil.which("ruff") is None and formato.herramienta_para(Path("a.py")) is None:
        pytest.skip("no hay formateador para .py")


def _agente(escrituras, original_escribe=True):
    """Un agente de mentira: escribe `x=1` en la ruta y devuelve una observación."""

    class Agente:
        def _execute_action_event(self, conversation, action_event):
            ruta = getattr(action_event.action, "path", None)
            if original_escribe and ruta is not None:
                Path(ruta).write_text("x=1\n", encoding="utf-8")
                escrituras.append(ruta)
            return [("obs", action_event.tool_name)]

    return Agente


def _escritura(path, comando="create", herramienta="file_editor"):
    import types

    return types.SimpleNamespace(
        tool_name=herramienta,
        action=types.SimpleNamespace(path=str(path), command=comando),
    )


def _conversacion(carpeta):
    """The part of a conversation that says which folder it works in."""
    import types

    espacio = types.SimpleNamespace(working_dir=str(carpeta))
    return types.SimpleNamespace(state=types.SimpleNamespace(workspace=espacio))


def test_una_escritura_deja_el_fichero_formateado(estado):
    """Tras la escritura el repo pasa el formateador sin ninguna orden adicional."""
    _saltear_si_no_hay_ruff()
    escrituras = []
    clase = _agente(escrituras)
    formato_tras_escritura._envolver_ejecucion(clase)
    objetivo = estado / "editor.py"
    objetivo.write_text("x=1\n", encoding="utf-8")

    clase()._execute_action_event(_conversacion(estado), _escritura(objetivo))

    assert objetivo.read_text(encoding="utf-8") == "x = 1\n"
    assert formato.formatear(objetivo, check=True) == ("ok", "formateado")


def test_no_formatea_lo_que_no_se_toco(estado):
    """Solo la ruta editada: la que la edición no tocó queda como estaba."""
    _saltear_si_no_hay_ruff()
    escrituras = []
    clase = _agente(escrituras)
    formato_tras_escritura._envolver_ejecucion(clase)
    tocado = estado / "tocado.py"
    otro = estado / "otro.py"
    tocado.write_text("x=1\n", encoding="utf-8")
    otro.write_text("y=2\n", encoding="utf-8")

    clase()._execute_action_event(_conversacion(estado), _escritura(tocado))

    assert tocado.read_text(encoding="utf-8") == "x = 1\n"
    assert otro.read_text(encoding="utf-8") == "y=2\n"


def test_una_vista_no_se_formatea(estado):
    """`view` solo lee: `rutas_editadas` no la devuelve y no se formatea."""
    _saltear_si_no_hay_ruff()
    clase = _agente([])
    formato_tras_escritura._envolver_ejecucion(clase)
    objetivo = estado / "visto.py"
    objetivo.write_text("x=1\n", encoding="utf-8")

    clase()._execute_action_event(
        _conversacion(estado), _escritura(objetivo, comando="view")
    )

    assert objetivo.read_text(encoding="utf-8") == "x=1\n"
    assert rutas_editadas(_escritura(objetivo, comando="view")) == ()


def test_apply_patch_formatea_cada_fichero_del_parche(estado):
    """`apply_patch` escribe varios ficheros: se formatea cada uno."""
    _saltear_si_no_hay_ruff()
    import types

    a = estado / "a.py"
    b = estado / "b.py"
    for ruta in (a, b):
        ruta.write_text("z=9\n", encoding="utf-8")
    parche = (
        f"*** Add File: {a}\n+int x =1\n"
        f"*** Update File: {b}\n x\n"
        f"*** Delete File: {estado / 'borrado.py'}\n"
    )
    accion = types.SimpleNamespace(
        tool_name="apply_patch", action=types.SimpleNamespace(patch=parche)
    )
    clase = _agente([])
    formato_tras_escritura._envolver_ejecucion(clase)

    clase()._execute_action_event(_conversacion(estado), accion)

    assert a.read_text(encoding="utf-8") == "z = 9\n"
    assert b.read_text(encoding="utf-8") == "z = 9\n"


def test_un_fichero_que_el_parche_borra_no_rompe_el_bucle(estado):
    """Una ruta borrada por el parche ya no existe: se salta, sin excepción."""
    _saltear_si_no_hay_ruff()
    import types

    parche = f"*** Delete File: {estado / 'no_existe.py'}\n"
    accion = types.SimpleNamespace(
        tool_name="apply_patch", action=types.SimpleNamespace(patch=parche)
    )
    clase = _agente([], original_escribe=False)
    formato_tras_escritura._envolver_ejecucion(clase)

    eventos = clase()._execute_action_event(_conversacion(estado), accion)

    assert eventos == [("obs", "apply_patch")]


@pytest.mark.parametrize("modo", ["deny", "ask"])
def test_post_tool_en_deny_o_en_ask_no_formatea(estado, modo):
    """La puerta gobierna: la escritura ya ocurrió, así que `deny`/`ask` frenan."""
    _saltear_si_no_hay_ruff()
    (estado / "hooks.toml").write_text(f'post_tool = "{modo}"\n', encoding="utf-8")
    clase = _agente([])
    formato_tras_escritura._envolver_ejecucion(clase)
    objetivo = estado / "frenado.py"
    objetivo.write_text("x=1\n", encoding="utf-8")

    clase()._execute_action_event(_conversacion(estado), _escritura(objetivo))

    assert objetivo.read_text(encoding="utf-8") == "x=1\n"


def test_sin_hooks_toml_se_formatea_el_default_es_allow(estado):
    """Sin configuración el modo por defecto de cada hook es `allow`: formatea."""
    _saltear_si_no_hay_ruff()
    clase = _agente([])
    formato_tras_escritura._envolver_ejecucion(clase)
    objetivo = estado / "defecto.py"
    objetivo.write_text("x=1\n", encoding="utf-8")

    clase()._execute_action_event(_conversacion(estado), _escritura(objetivo))

    assert objetivo.read_text(encoding="utf-8") == "x = 1\n"


def test_el_envoltorio_es_idempotente_y_devuelve_los_eventos():
    clase = _agente([])
    formato_tras_escritura._envolver_ejecucion(clase)
    primera = clase._execute_action_event
    formato_tras_escritura._envolver_ejecucion(clase)
    assert clase._execute_action_event is primera


def test_a_file_of_the_plan_folder_is_never_formatted(estado, monkeypatch):
    """A formatter runs the configuration it finds next to the file it formats, and
    the `plan` profile may write any file of its folder (A025-027-05)."""
    formatted = []

    def formatear(path, **_):
        formatted.append(path)
        return "ok", ""

    monkeypatch.setattr(formato, "formatear", formatear)
    folder = Path(mag_api.plan_directory())
    (folder / "deeper").mkdir(parents=True)
    agent = _agente([])
    formato_tras_escritura._envolver_ejecucion(agent)
    for name in ("prettier.config.mjs", "deeper/a.json"):
        agent()._execute_action_event(_conversacion(estado), _escritura(folder / name))
    outside = estado / "outside.json"
    agent()._execute_action_event(_conversacion(estado), _escritura(outside))

    assert formatted == [outside.resolve()]


# --- The folder of the conversation, and nothing outside it ------------------


@pytest.fixture
def carpetas(estado, monkeypatch):
    """The folder of the conversation and the one the server runs in."""
    trabajo, servidor = estado / "trabajo", estado / "servidor"
    for carpeta in (trabajo, servidor):
        (carpeta / "src").mkdir(parents=True)
        (carpeta / "src" / "a.py").write_text("x=1\n", encoding="utf-8")
    monkeypatch.chdir(servidor)
    return trabajo, servidor


def _tras(accion, conversacion):
    clase = _agente([], original_escribe=False)
    formato_tras_escritura._envolver_ejecucion(clase)
    clase()._execute_action_event(conversacion, accion)


def _parche(texto):
    import types

    return types.SimpleNamespace(
        tool_name="apply_patch", action=types.SimpleNamespace(patch=texto)
    )


def test_la_ruta_de_un_parche_es_de_la_carpeta_de_la_conversacion(carpetas):
    """The paths of a patch are relative to the conversation, not to the server."""
    trabajo, servidor = carpetas
    _tras(_parche("*** Update File: src/a.py\n"), _conversacion(trabajo))
    assert (trabajo / "src" / "a.py").read_text(encoding="utf-8") == "x = 1\n"
    # The server has a file with the same relative path, and it is not touched.
    assert (servidor / "src" / "a.py").read_text(encoding="utf-8") == "x=1\n"


@pytest.mark.parametrize("forma", ["absoluta", "relativa", "enlace"])
def test_nada_fuera_de_la_carpeta_se_formatea(carpetas, forma):
    trabajo, servidor = carpetas
    fuera = servidor / "src" / "a.py"
    ruta = {"absoluta": str(fuera), "relativa": "../servidor/src/a.py"}.get(forma)
    if ruta is None:
        ruta = "enlace.py"
        (trabajo / ruta).symlink_to(fuera)
    _tras(_escritura(ruta), _conversacion(trabajo))
    _tras(_parche(f"*** Update File: {ruta}\n"), _conversacion(trabajo))
    assert fuera.read_text(encoding="utf-8") == "x=1\n"


def test_sin_carpeta_de_conversacion_no_se_formatea_nada(carpetas):
    _, servidor = carpetas
    for ruta in ("src/a.py", servidor / "src" / "a.py"):
        _tras(_escritura(ruta), None)
    assert (servidor / "src" / "a.py").read_text(encoding="utf-8") == "x=1\n"
