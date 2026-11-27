"""The runtime settings are the product's own configuration (B-42).

The knobs of the polish set live in `prefs.toml` —the state folder and the
project's `.mag` layer (P-120)—, read by the same reader the gate and the caps
of `media.image` use. These tests are that side: what the defaults are, what a
patch accepts, what the layer overrides, what each reader answers and what the
update policy does with the check.

The policy of each value is `test_ajustes_dominio.py`; where each knob is
applied is `test_ajustes_aplicados.py`. Here nothing is spawned, no vendored
file is imported and no request leaves the machine.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import multiagentg
from multiagentg.domain.settings import OutputCaps
from multiagentg.infrastructure.agent_server import mag_api, runtime_settings
from multiagentg.infrastructure.agent_server.agent_server import create_app

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}


def _cliente(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))


def _estado(monkeypatch, tmp_path, texto: str = "") -> Path:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    if texto:
        tmp_path.joinpath("prefs.toml").write_text(texto, encoding="utf-8")
    return tmp_path


def _proyecto(tmp_path: Path, capa: str, nombre: str = "proyecto") -> Path:
    carpeta = tmp_path / nombre
    (carpeta / ".mag").mkdir(parents=True, exist_ok=True)
    (carpeta / ".mag" / "prefs.toml").write_text(capa, encoding="utf-8")
    return carpeta


# --- the defaults of the six knobs ------------------------------------------


def test_los_defectos_viajan_en_las_prefs(monkeypatch, tmp_path):
    cliente = _cliente(monkeypatch, tmp_path)
    prefs = cliente.get("/api/prefs", headers=HEADERS).json()
    assert prefs["terminal"] == {"shell": ""}
    assert prefs["updates"] == {"mode": "notify"}
    assert prefs["watcher"] == {"ignore": []}
    assert prefs["tool_output"] == {"max_lines": 0, "max_bytes": 0}
    assert prefs["idle"] == {"unload_after": 0}
    assert prefs["appearance"]["theme"] == "dark"
    # El mapa de atajos sigue siendo el de siempre, con sus dos acciones.
    assert prefs["shortcuts"] == {
        "command_menu": "ctrl+k",
        "toggle_theme": "ctrl+shift+l",
    }


def test_los_defectos_no_cambian_el_comportamiento_de_hoy(monkeypatch, tmp_path):
    """Un knob a cero es el comportamiento de hoy: nada se capa ni se descarga."""
    _estado(monkeypatch, tmp_path)
    assert runtime_settings.leer_topes_de_salida() == OutputCaps()
    assert runtime_settings.leer_topes_de_salida().capped is False
    assert runtime_settings.leer_descarga_inactiva().enabled is False
    assert runtime_settings.leer_shell().shell == ""
    assert runtime_settings.leer_politica_update().consulta is True
    assert runtime_settings.leer_ignore_del_observador().cubre("src/x.py") is False


# --- writing and reading through the product -------------------------------


@pytest.mark.parametrize(
    "seccion",
    [
        {"terminal": {"shell": "/bin/zsh"}},
        {"updates": {"mode": "disable"}},
        {"watcher": {"ignore": [".git/", "dist/**"]}},
        {"tool_output": {"max_lines": 50, "max_bytes": 4096}},
        {"idle": {"unload_after": 900}},
        {"appearance": {"theme": "auto"}},
        {"shortcuts": {"command_menu": "ctrl+j"}},
    ],
)
def test_una_patch_de_cada_seccion_guarda_y_se_lee(monkeypatch, tmp_path, seccion):
    cliente = _cliente(monkeypatch, tmp_path)
    guarda = cliente.put("/api/prefs", headers=HEADERS, json=seccion)
    assert guarda.status_code == 200
    nombre, valores = next(iter(seccion.items()))
    guardado = cliente.get("/api/prefs", headers=HEADERS).json()[nombre]
    for clave, valor in valores.items():
        assert guardado[clave] == valor


@pytest.mark.parametrize(
    "carga",
    [
        {"terminal": {"shell": 5}},
        {"updates": {"mode": "auto"}},
        {"watcher": {"ignore": "node_modules"}},
        {"watcher": {"ignore": ["", ".git/"]}},
        {"tool_output": {"max_lines": -1}},
        {"tool_output": {"max_bytes": 2.5}},
        {"idle": {"unload_after": "mucho"}},
        {"appearance": {"theme": "neon"}},
        {"shortcuts": {"command_menu": "k"}},
        {"shortcuts": {"toggle_theme": "ctrl+ctrl+k"}},
        {"shortcuts": {"command_menu": "ctrl+"}},
    ],
)
def test_un_valor_fuera_del_contrato_es_400(monkeypatch, tmp_path, carga):
    cliente = _cliente(monkeypatch, tmp_path)
    respuesta = cliente.put("/api/prefs", headers=HEADERS, json=carga)
    assert respuesta.status_code == 400


def test_el_mapa_de_atajos_declara_sus_acciones():
    """B-31 lee el mapa: la lista de acciones es del producto, no de la interfaz."""
    assert tuple(mag_api.PREFS_DEFECTO["shortcuts"]) == mag_api.ACCIONES_TECLA
    assert mag_api.MODIFICADORES_TECLA == ("ctrl", "shift", "alt", "meta")


# --- the project layer (P-120) ----------------------------------------------


def test_la_capa_del_proyecto_manda_en_la_clave_que_declara(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path, "[tool_output]\nmax_lines = 10\n")
    proyecto = _proyecto(
        tmp_path, "[tool_output]\nmax_lines = 3\n[idle]\nunload_after = 30\n"
    )

    topes = runtime_settings.leer_topes_de_salida(str(proyecto))

    assert topes == OutputCaps(max_lines=3)
    assert runtime_settings.leer_descarga_inactiva(str(proyecto)).unload_after == 30
    # Lo que el proyecto no nombra se queda con el del estado.
    assert runtime_settings.leer_topes_de_salida().max_lines == 10
    assert runtime_settings.leer_descarga_inactiva().enabled is False


def test_una_clave_desconocida_de_la_capa_se_rechaza(monkeypatch, tmp_path):
    _estado(monkeypatch, tmp_path)
    proyecto = _proyecto(tmp_path, "[terminal]\ninvento = 1\n")

    with pytest.raises(mag_api.MagApiError, match=r"clave desconocida: terminal"):
        mag_api.leer_prefs(str(proyecto))


def test_un_fichero_a_mano_con_un_tope_ilegible_deja_los_defectos(
    monkeypatch, tmp_path
):
    _estado(monkeypatch, tmp_path, "[tool_output]\nmax_lines = 'muchos'\n")

    assert runtime_settings.leer_topes_de_salida() == OutputCaps()


# --- the update policy ------------------------------------------------------


def test_una_politica_desactivada_no_mira_la_red(monkeypatch, tmp_path):
    cliente = _cliente(monkeypatch, tmp_path)
    cliente.put("/api/prefs", headers=HEADERS, json={"updates": {"mode": "disable"}})

    def no_debe_llamarse(*args, **kwargs):
        raise AssertionError("con updates.mode = disable no se consulta la red")

    monkeypatch.setattr(
        "multiagentg.infrastructure.actualizar.comprobar", no_debe_llamarse
    )
    body = cliente.get("/api/actualizaciones", headers=HEADERS)

    assert body.status_code == 200
    assert body.json() == {
        "local": multiagentg.__version__,
        "remota": None,
        "hay_nueva": False,
        "estado": "desactivado",
        "motivo": "updates.mode = disable in the configuration",
    }


def test_con_la_politica_por_defecto_la_comprobacion_es_la_de_siempre(
    monkeypatch, tmp_path
):
    cliente = _cliente(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "multiagentg.infrastructure.actualizar.comprobar",
        lambda *a, **k: {
            "local": "6.0.0",
            "remota": "7.0.0",
            "hay_nueva": True,
            "estado": "ok",
        },
    )

    body = cliente.get("/api/actualizaciones", headers=HEADERS)

    assert body.status_code == 200
    assert body.json() == {
        "local": "6.0.0",
        "remota": "7.0.0",
        "hay_nueva": True,
        "estado": "ok",
    }
