"""The allow-always of the tray, end to end on the real bash route (P-119).

The tray asks, the same screen approves it and can ask for it to be remembered,
and the remembered approval lets the identical request through without asking
again —while a different one keeps asking. Here the app is mounted in a separate
process (the suite runs without `vendor/` on the path) and the whole cycle runs
over real HTTP: the 409 of the bash route, the approval with `{"recordar":
true}`, what `GET /api/confirmaciones` shows, where it is stored and what
happens when it is forgotten.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

SONDA = r"""
import json
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import agent_server as a

datos = Path(sys.argv[1])
trabajo = datos / "trabajo"
trabajo.mkdir(parents=True)
TOKEN = "t" * 32
SESION = {"X-Session-API-Key": TOKEN}
BEARER = {"Authorization": "Bearer " + TOKEN, "host": "127.0.0.1"}
salida = {}

app = a.create_app(
    auth_token=TOKEN,
    conversations_path=datos / "conversations",
    workspace_path=datos / "workspace",
)


def ejecutar(c, comando):
    r = c.post(
        "/api/bash/execute_bash_command",
        headers=SESION,
        json={"command": comando, "cwd": str(trabajo), "timeout": 30},
    )
    try:
        cuerpo = r.json()
    except ValueError:
        cuerpo = {}
    return r.status_code, cuerpo.get("detail", {})


def aprobar(c, clave, cuerpo=None):
    return c.post(f"/api/confirmaciones/{clave}", headers=BEARER, json=cuerpo or {})


def limpiar(nombre):
    (trabajo / nombre).unlink(missing_ok=True)


with TestClient(
    app,
    base_url="http://127.0.0.1",
    client=("127.0.0.1", 50000),
    raise_server_exceptions=False,
) as c:
    # 1. La ruta bash pide la confirmación: 409, sin ejecutar nada.
    estado, detalle = ejecutar(c, "echo hola > uno.txt")
    salida["pedir_estado"] = estado
    clave = detalle.get("confirmacion", "")
    salida["pedir_huella"] = detalle.get("huella", "")
    salida["pedir_fichero"] = (trabajo / "uno.txt").exists()

    # 2. Aprobarla desde la bandeja pidiendo que se recuerde.
    respuesta = aprobar(c, clave, {"recordar": True})
    salida["aprobar_estado"] = respuesta.status_code
    salida["aprobar_cuerpo"] = respuesta.json()

    # 3. La segunda petición idéntica corre sin preguntar.
    estado, _ = ejecutar(c, "echo hola > uno.txt")
    salida["segunda_estado"] = estado
    salida["segunda_fichero"] = (trabajo / "uno.txt").exists()
    limpiar("uno.txt")

    # 4. Una con argumentos distintos vuelve a preguntar, con otro id.
    estado, otros = ejecutar(c, "echo hola > dos.txt")
    salida["distintos_estado"] = estado
    salida["distintos_id_nuevo"] = otros.get("confirmacion", "") != clave
    salida["distintos_fichero"] = (trabajo / "dos.txt").exists()
    limpiar("dos.txt")

    # 5. Lo recordado se ve en la misma pantalla, con su caducidad y su ruta.
    bandeja = c.get("/api/confirmaciones", headers=BEARER).json()
    salida["recordadas"] = bandeja.get("recordadas")
    salida["pendientes_huella"] = [p["huella"] for p in bandeja.get("pendientes", [])]

    # 6. Y queda donde los permisos viven, sin mezclarse con las reglas.
    permisos = Path(os.environ["MULTIAGENTG_HOME"]) / "permisos.toml"
    salida["permisos_en_disco"] = (
        permisos.read_text(encoding="utf-8") if permisos.is_file() else ""
    )
    reglas = c.get("/api/permisos", headers=BEARER).json()["reglas"]
    salida["reglas"] = reglas
    salida["reglas_tienen_recordadas"] = any(
        "recordadas" in regla or "huella" in regla for regla in reglas
    )

    # 7. Olvidarla devuelve el comportamiento de antes.
    olvido = c.post(
        f"/api/confirmaciones/recordadas/{salida['pedir_huella']}/olvidar",
        headers=BEARER,
    )
    salida["olvidar_estado"] = olvido.status_code
    estado, otra = ejecutar(c, "echo hola > uno.txt")
    salida["tras_olvidar_estado"] = estado
    salida["tras_olvidar_id_nuevo"] = otra.get("confirmacion", "") != clave
    salida["tras_olvidar_recordadas"] = (
        c.get("/api/confirmaciones", headers=BEARER).json().get("recordadas")
    )

    # 8. Validación estricta: huella mal formada y huella desconocida.
    mal = c.post(
        "/api/confirmaciones/recordadas/no-es-una-huella/olvidar", headers=BEARER
    )
    salida["huella_mal_estado"] = mal.status_code
    salida["huella_mal_motivo"] = mal.json().get("detail", "")
    desconocida = c.post(
        f"/api/confirmaciones/recordadas/{'c' * 32}/olvidar", headers=BEARER
    )
    salida["huella_desconocida_estado"] = desconocida.status_code
    salida["huella_desconocida_motivo"] = desconocida.json().get("detail", "")

    # 9. Aprobar sin pedirlo no recuerda: sigue siendo de un solo uso.
    simple = aprobar(c, otra["confirmacion"])
    salida["simple_estado"] = simple.status_code
    salida["simple_recordada"] = simple.json().get("recordada")
    estado, _ = ejecutar(c, "echo hola > uno.txt")
    salida["simple_segunda_estado"] = estado
    limpiar("uno.txt")
    estado, ultima = ejecutar(c, "echo hola > uno.txt")
    salida["simple_tercera_estado"] = estado
    salida["simple_tercera_id_nuevo"] = ultima.get("confirmacion", "") != otra.get(
        "confirmacion", ""
    )
    limpiar("uno.txt")

    # 10. Aprobar una confirmación que no existe sigue siendo un 404.
    salida["desconocida_estado"] = aprobar(c, "inventada", {"recordar": True}).status_code

print("RESULTADO " + json.dumps(salida))
"""


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("memorizar")
    home = tmp / "home"
    home.mkdir()
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    entorno["MULTIAGENTG_HOME"] = str(home)
    entorno["HOME"] = str(home)
    entorno["USERPROFILE"] = str(home)
    entorno.pop("OH_PERSISTENCE_DIR", None)
    proceso = subprocess.run(
        [sys.executable, "-c", SONDA, str(tmp / "datos")],
        cwd=tmp,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    lineas = [x for x in proceso.stdout.splitlines() if x.startswith("RESULTADO ")]
    assert lineas, proceso.stdout[-2000:] + proceso.stderr[-2000:]
    return json.loads(lineas[-1][len("RESULTADO ") :])


def test_la_ruta_bash_pide_y_no_ejecuta_nada(resultado):
    assert resultado["pedir_estado"] == 409
    assert resultado["pedir_fichero"] is False
    assert len(resultado["pedir_huella"]) == 32


def test_aprobada_recordando_la_segunda_peticion_identica_corre(resultado):
    assert resultado["aprobar_estado"] == 200
    assert resultado["aprobar_cuerpo"]["aprobada"] is True
    assert resultado["aprobar_cuerpo"]["recordada"] is True
    assert resultado["segunda_estado"] == 200
    assert resultado["segunda_fichero"] is True


def test_una_peticion_con_argumentos_distintos_vuelve_a_preguntar(resultado):
    assert resultado["distintos_estado"] == 409
    assert resultado["distintos_id_nuevo"] is True
    assert resultado["distintos_fichero"] is False


def test_lo_recordado_se_ve_en_la_misma_pantalla(resultado):
    recordadas = resultado["recordadas"]
    assert len(recordadas) == 1
    entrada = recordadas[0]
    assert entrada["huella"] == resultado["pedir_huella"]
    assert entrada["operacion"] == "echo hola > uno.txt"
    assert entrada["origen"] == "bash"
    assert entrada["caduca_en_s"] > 0
    assert entrada["olvidar"]["ruta"].endswith(
        f"/recordadas/{entrada['huella']}/olvidar"
    )
    assert resultado["pedir_huella"] not in resultado["pendientes_huella"]
    assert len(resultado["pendientes_huella"]) == 1


def test_lo_recordado_queda_donde_los_permisos_viven(resultado):
    disco = resultado["permisos_en_disco"]
    assert "recordadas" in disco
    assert resultado["pedir_huella"] in disco
    # La pantalla de permisos sigue enseñando solo reglas: lo recordado no es
    # una regla y no se cuela en ella.
    assert resultado["reglas"]
    assert resultado["reglas_tienen_recordadas"] is False
    assert all(
        set(regla) == {"herramienta", "patron", "veredicto"}
        for regla in resultado["reglas"]
    )


def test_olvidar_devuelve_el_comportamiento_de_antes(resultado):
    assert resultado["olvidar_estado"] == 200
    assert resultado["tras_olvidar_estado"] == 409
    assert resultado["tras_olvidar_id_nuevo"] is True
    assert resultado["tras_olvidar_recordadas"] == []


def test_una_huella_mal_formada_se_rechaza_con_su_motivo(resultado):
    assert resultado["huella_mal_estado"] == 400
    assert "huella mal formada" in resultado["huella_mal_motivo"]


def test_una_huella_desconocida_se_rechaza_con_su_motivo(resultado):
    assert resultado["huella_desconocida_estado"] == 400
    assert (
        "no hay ninguna aprobación recordada" in resultado["huella_desconocida_motivo"]
    )


def test_aprobar_sin_pedirlo_no_recuerda_nada(resultado):
    assert resultado["simple_estado"] == 200
    assert resultado["simple_recordada"] is False
    assert resultado["simple_segunda_estado"] == 200
    assert resultado["simple_tercera_estado"] == 409
    assert resultado["simple_tercera_id_nuevo"] is True


def test_aprobar_una_confirmacion_desconocida_sigue_siendo_404(resultado):
    assert resultado["desconocida_estado"] == 404
