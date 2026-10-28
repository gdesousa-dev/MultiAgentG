"""El listado de ficheros de la API no sale del almacén.

`/admin/api/files` se llevaba la carpeta del cuerpo de la petición y la servía
tal cual: un `folder` absoluto o con `..` listaba cualquier árbol de la máquina
(y sin carpeta caía en el directorio del proceso, la raíz del repositorio). El
resto de las rutas heredadas ya se ceñían a `cfg.data_dir` (F-06, ver
`test_ui_vendored.py`); esta era la que se quedaba fuera.

Las pruebas van contra el servidor de verdad (FastAPI + TestClient), con su
almacén en un directorio temporal.
"""

from pathlib import Path

import pytest


def _cliente_y_cabeceras(tmp_path: Path):
    """El servidor con su almacén en `tmp_path`, y las cabeceras para entrar."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from multiagentg.infrastructure.api.server import ServerConfig, create_app

    token = "t" * 32
    app = create_app(
        ServerConfig(host="127.0.0.1", port=8083, auth_token=token, data_dir=tmp_path)
    )
    if app is None:  # pragma: no cover - sin fastapi no hay app
        pytest.skip("sin fastapi")
    cliente = TestClient(app, client=("127.0.0.1", 50000))
    cabeceras = {"Authorization": f"Bearer {token}", "host": "127.0.0.1"}
    return cliente, cabeceras


def test_una_carpeta_de_dentro_del_almacen_se_lista(tmp_path: Path):
    cliente, cabeceras = _cliente_y_cabeceras(tmp_path)
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "pieza.txt").write_text("entera\n", encoding="utf-8")

    respuesta = cliente.post(
        "/admin/api/files", json={"folder": "sub"}, headers=cabeceras
    )

    assert respuesta.status_code == 200
    assert [f["name"] for f in respuesta.json()["files"]] == ["pieza.txt"]
    assert respuesta.json()["files"][0]["type"] == "file"


def test_sin_carpeta_se_lista_el_almacen_no_el_directorio_del_proceso(
    tmp_path: Path,
):
    """La carpeta por defecto es el almacén: nunca el cwd del servidor."""
    cliente, cabeceras = _cliente_y_cabeceras(tmp_path)

    respuesta = cliente.post("/admin/api/files", json={}, headers=cabeceras)

    assert respuesta.status_code == 200
    assert respuesta.json()["files"] == []


def test_una_carpeta_que_no_existe_dentro_del_almacen_no_es_un_error(
    tmp_path: Path,
):
    cliente, cabeceras = _cliente_y_cabeceras(tmp_path)

    respuesta = cliente.post(
        "/admin/api/files", json={"folder": "no-existe"}, headers=cabeceras
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["files"] == []


def test_una_carpeta_absoluta_fuera_del_almacen_se_rehúsa(tmp_path: Path):
    cliente, cabeceras = _cliente_y_cabeceras(tmp_path)

    respuesta = cliente.post(
        "/admin/api/files",
        json={"folder": str(tmp_path.parent)},
        headers=cabeceras,
    )

    assert respuesta.status_code == 403
    assert respuesta.json()["detail"] == "path fuera del directorio de datos"


def test_un_recorrido_hacia_arriba_se_rehúsa(tmp_path: Path):
    cliente, cabeceras = _cliente_y_cabeceras(tmp_path)
    escapada = tmp_path.parent / "escapada.txt"

    respuesta = cliente.post(
        "/admin/api/files", json={"folder": "../"}, headers=cabeceras
    )

    assert respuesta.status_code == 403
    assert not escapada.exists(), "el listado no debe nombrar lo de fuera"


def test_una_ruta_dentro_del_almacen_con_puntos_se_sirve(tmp_path: Path):
    """Confinar no rompe la ruta normal: `sub/../sub` sigue siendo del almacén."""
    cliente, cabeceras = _cliente_y_cabeceras(tmp_path)
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "pieza.txt").write_text("entera\n", encoding="utf-8")

    respuesta = cliente.post(
        "/admin/api/files", json={"folder": "sub/../sub"}, headers=cabeceras
    )

    assert respuesta.status_code == 200
    assert [f["name"] for f in respuesta.json()["files"]] == ["pieza.txt"]
