"""Un Bearer que no es ASCII es un 401 normal, no un error interno (P-058).

`secrets.compare_digest` lanza `TypeError` con un `str` no ASCII. La comprobación
propia lo convertía en un 401 con el texto de la excepción en `detail`
(`comparing strings with non-ASCII characters is not supported`), y la ruta del
servidor heredado, que solo atrapa `SecurityError`, respondía 500. Un cliente
puede mandar cualquier byte en la cabecera: starlette la decodifica como latin-1
y el `str` resultante no es ASCII.
"""

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.api.security import (
    SecurityError,
    check_request_security,
    require_bearer_auth,
)
from multiagentg.infrastructure.api.server import ServerConfig
from multiagentg.infrastructure.api.server import create_app as crear_app_heredada

# Bytes en bruto: httpx solo codifica en ASCII las cabeceras que se le pasan como
# str, y un cliente real puede mandar cualquier cosa.
BEARER_NO_ASCII = "Bearer ñandú".encode()
CABECERAS = {"Authorization": BEARER_NO_ASCII, "host": "127.0.0.1"}
MENSAJE_DE_PYTHON = "non-ASCII"


def _cliente(app):
    return TestClient(app, client=("127.0.0.1", 50000))


def test_un_bearer_no_ascii_es_401_y_no_un_error_de_python():
    with pytest.raises(SecurityError) as exc:
        require_bearer_auth("Bearer ñandú", "t")
    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid token"


def test_un_token_esperado_no_ascii_se_compara_bien():
    require_bearer_auth("Bearer ñandú", "ñandú")
    with pytest.raises(SecurityError) as exc:
        require_bearer_auth("Bearer ñandu", "ñandú")
    assert exc.value.status_code == 401


def test_un_sustituto_suelto_tampoco_rompe_la_comparacion():
    with pytest.raises(SecurityError) as exc:
        require_bearer_auth("Bearer \udcff", "t")
    assert exc.value.status_code == 401


def test_la_comprobacion_combinada_da_401_con_un_bearer_no_ascii():
    with pytest.raises(SecurityError) as exc:
        check_request_security("127.0.0.1", "127.0.0.1:8082", None, "Bearer ñandú", "t")
    assert exc.value.status_code == 401


@pytest.mark.parametrize(
    "ruta", ["/v1/models", "/api/brains", "/api/prefs", "/api/boveda"]
)
def test_las_rutas_propias_responden_401_sin_el_texto_de_la_excepcion(
    ruta, tmp_path, monkeypatch
):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    respuesta = _cliente(create_app(auth_token="t")).get(ruta, headers=CABECERAS)
    assert respuesta.status_code == 401
    assert respuesta.json() == {"detail": "Invalid token"}
    assert MENSAJE_DE_PYTHON not in respuesta.text


def test_un_bearer_correcto_sigue_entrando(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    app = create_app(auth_token="t")
    cabeceras = {"Authorization": "Bearer t", "host": "127.0.0.1"}
    assert _cliente(app).get("/api/prefs", headers=cabeceras).status_code == 200


def test_el_servidor_heredado_responde_401_y_no_500(tmp_path):
    app = crear_app_heredada(ServerConfig(auth_token="t", data_dir=tmp_path))
    respuesta = _cliente(app).get("/admin/api/code/bootstrap", headers=CABECERAS)
    assert respuesta.status_code == 401
    assert MENSAJE_DE_PYTHON not in respuesta.text
