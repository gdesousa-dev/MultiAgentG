"""`media.image` is configuration the product reads: defaults, layer and reader.

The caps of the vendored read and attachment paths are knobs of `prefs.toml` —
the state folder and the project's `.mag` layer (P-120) — so they are written,
validated and read exactly like the rest of the product's configuration. These
tests are the config side: what the defaults are, what a patch accepts, what
the layer overrides and what `read_limits` does with a hand-edited file with a
value that is not a limit.
"""

import pytest
from fastapi.testclient import TestClient

from multiagentg.domain.media import ImageCaps
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.media_limits import read_limits

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}


def _cliente(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))


def test_los_defectos_viajan_en_las_prefs(monkeypatch, tmp_path):
    cliente = _cliente(monkeypatch, tmp_path)
    body = cliente.get("/api/prefs", headers=HEADERS)
    assert body.status_code == 200
    assert body.json()["media"]["image"] == {
        "auto_resize": True,
        "max_width": 2000,
        "max_height": 2000,
        "max_base64_bytes": 5242880,
    }


def test_una_patch_de_media_image_guarda_y_se_lee(monkeypatch, tmp_path):
    cliente = _cliente(monkeypatch, tmp_path)
    parche = {
        "media": {
            "image": {
                "auto_resize": False,
                "max_width": 1200,
                "max_height": 800,
                "max_base64_bytes": 1000,
            }
        }
    }
    guarda = cliente.put("/api/prefs", headers=HEADERS, json=parche)
    assert guarda.status_code == 200
    assert guarda.json()["media"]["image"]["auto_resize"] is False
    assert (
        cliente.get("/api/prefs", headers=HEADERS).json()["media"]["image"]
        == parche["media"]["image"]
    )


@pytest.mark.parametrize(
    "carga",
    [
        {"media": {"image": {"max_width": 0}}},
        {"media": {"image": {"max_height": -3}}},
        {"media": {"image": {"max_base64_bytes": 2.5}}},
        {"media": {"image": {"auto_resize": "si"}}},
        {"media": {"image": {"max_width": True}}},
    ],
)
def test_un_valor_que_no_es_un_tope_es_400(monkeypatch, tmp_path, carga):
    cliente = _cliente(monkeypatch, tmp_path)
    respuesta = cliente.put("/api/prefs", headers=HEADERS, json=carga)
    assert respuesta.status_code == 400


def test_sin_seccion_media_los_topes_son_los_del_producto(monkeypatch, tmp_path):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    assert read_limits() == ImageCaps()
    assert read_limits(None) == ImageCaps()


def test_la_capa_del_proyecto_manda_en_la_clave_que_declara(monkeypatch, tmp_path):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    tmp_path.joinpath("prefs.toml").write_text(
        "[media.image]\nmax_width = 1500\n", encoding="utf-8"
    )
    proyecto = tmp_path / "proyecto"
    proyecto.mkdir()
    (proyecto / ".mag").mkdir()
    (proyecto / ".mag" / "prefs.toml").write_text(
        "[media.image]\nmax_width = 400\nauto_resize = false\n", encoding="utf-8"
    )

    caps = read_limits(str(proyecto))

    assert caps.auto_resize is False
    assert caps.max_width == 400
    assert caps.max_height == 2000
    assert caps.max_base64_bytes == 5 * 1024 * 1024


def test_un_fichero_a_mano_con_un_tope_ilegible_deja_los_defectos(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    tmp_path.joinpath("prefs.toml").write_text(
        "[media.image]\nmax_width = 'muchos'\nmax_height = 600\n", encoding="utf-8"
    )

    caps = read_limits()

    assert caps == ImageCaps()


def test_la_validacion_de_prefs_nombre_los_topes_mal_escritos(monkeypatch, tmp_path):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    tmp_path.joinpath("prefs.toml").write_text(
        "[media.image]\nmax_width = 20.5\n", encoding="utf-8"
    )
    # La validación corre sobre el documento fusionado: con una capa de
    # proyecto, el valor ilegible del estado se rechaza con su nombre.
    proyecto = tmp_path / "proyecto"
    (proyecto / ".mag").mkdir(parents=True)
    (proyecto / ".mag" / "prefs.toml").write_text(
        '[agent]\nmode = "build"\n', encoding="utf-8"
    )
    with pytest.raises(mag_api.MagApiError):
        mag_api.leer_prefs(str(proyecto))
    # El valor ilegible no rompe la lectura: el producto sigue con los defectos.
    assert read_limits() == ImageCaps()
