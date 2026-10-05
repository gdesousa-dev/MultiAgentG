"""El servicio de automatizaciones montado en `mag server` de verdad (P-103).

Un servidor real (uvicorn, loopback, puerto libre) en un proceso aparte con el
servidor vendido: la suite no pone `vendor/` en la ruta y el SDK tarda en
importarse, así que el escenario se corre una vez y cada test mira una parte de
lo observado (`automat_sonda.py`).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
SONDA = Path(__file__).with_name("automat_sonda.py")


def _correr(carpeta: Path, escenario: str) -> dict:
    entorno = dict(os.environ)
    previo = entorno.get("PYTHONPATH")
    ruta = [str(RAIZ / "src"), str(RAIZ / "vendor")] + ([previo] if previo else [])
    entorno["PYTHONPATH"] = os.pathsep.join(ruta)
    entorno["HOME"] = str(carpeta / "home")
    entorno["USERPROFILE"] = str(carpeta / "home")
    entorno["MULTIAGENTG_HOME"] = str(carpeta / "estado")
    entorno["NO_PROXY"] = "127.0.0.1,localhost"
    entorno["PYTHONUTF8"] = "1"
    entorno.pop("OH_PERSISTENCE_DIR", None)
    (carpeta / "home").mkdir(parents=True, exist_ok=True)
    (carpeta / "estado").mkdir(parents=True, exist_ok=True)
    resultado = subprocess.run(
        [sys.executable, str(SONDA), str(carpeta / "datos"), escenario],
        cwd=carpeta,
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=420,
    )
    lineas = [
        linea
        for linea in resultado.stdout.splitlines()
        if linea.startswith("RESULTADO ")
    ]
    assert lineas, resultado.stdout[-3000:] + resultado.stderr[-3000:]
    return json.loads(lineas[-1].removeprefix("RESULTADO "))


@pytest.fixture(scope="module")
def completo(tmp_path_factory):
    return _correr(tmp_path_factory.mktemp("completo"), "completo")


def test_sin_token_o_con_uno_malo_no_se_entra(completo):
    assert completo["sin_token"] == 401
    assert completo["token_malo"] == 401
    # Una cookie de sesión de otro servicio no sirve: solo el token del servidor.
    assert completo["cookie_sola"] == 401


def test_con_el_token_de_sesion_se_entra_por_cualquiera_de_sus_dos_cabeceras(completo):
    assert completo["con_token"] == 200
    assert completo["con_bearer"] == 200


def test_un_origen_ajeno_no_pasa_aunque_lleve_el_token(completo):
    assert completo["origen_ajeno"] == 403


def test_la_lista_empieza_vacia_y_las_capacidades_son_solo_de_horario(completo):
    assert completo["lista_vacia"] == {"automations": [], "total": 0}
    cap = completo["capacidades"]
    assert cap["ready"] is True
    assert cap["triggerKinds"] == ["cron"]
    assert cap["eventSources"] == []
    assert "webhookDelivery" not in cap["features"]
    assert "kvStore" not in cap["features"]


def test_webhooks_git_claves_valores_y_paquetes_propios_no_estan_montados(completo):
    # 404, o 422 donde la ruta casa con `/v1/{id}` del servicio y el id no es un
    # UUID: en ningún caso llega al código de esas funciones.
    assert set(completo["rutas_inertes"].values()) <= {404, 422}
    assert completo["rutas_inertes"]["/v1/git-sync/status"] == 404
    assert completo["post_evento"] == 404


def test_la_base_sqlite_y_sus_migraciones_viven_en_la_carpeta_de_estado(completo):
    assert completo["version_de_migracion"] == "031"
    assert {"automations", "automation_runs", "tarball_uploads"} <= set(
        completo["tablas"]
    )
    assert "automatizaciones.db" in completo["carpeta_de_estado"]
    assert {"almacen", "espacio", "registros"} <= set(completo["carpeta_de_estado"])


def test_se_crea_una_automatizacion_de_horario_y_el_tope_de_activas_se_cumple(completo):
    assert completo["crear"] == 201
    assert completo["segunda"] == 409
    assert completo["cron_corto"] in (400, 409, 422)


def test_ejecutar_a_mano_termina_en_su_carpeta_aislada_y_deja_historial(completo):
    assert completo["corrida"]["estado"] == "COMPLETED", completo["corrida"]
    e = completo["entorno_corrida"]
    assert e["url"] == f"http://127.0.0.1:{e['puerto']}"
    assert e["callback"].startswith(f"http://127.0.0.1:{e['puerto']}/api/automation/")
    assert e["workspace"] == e["carpeta"]
    # El guion y los datos, sin el guion de instalación del servicio.
    assert completo["ficheros_de_corrida"] == [
        "finish_tool_hook.py",
        "main.py",
        "prompt.txt",
    ]


def test_la_corrida_no_hereda_nada_de_la_configuracion_del_usuario(completo):
    claves = completo["entorno_corrida"]["claves"]
    assert not [c for c in claves if c.startswith("AUTOMATION_") and c not in PROPIAS]
    assert completo["entorno_corrida"]["sin_posthog"] is True


PROPIAS = {
    "AUTOMATION_CALLBACK_API_KEY",
    "AUTOMATION_CALLBACK_URL",
    "AUTOMATION_PHASE_URL",
    "AUTOMATION_RUN_ID",
    "AUTOMATION_USER_ID",
    "AUTOMATION_ORG_ID",
    "AUTOMATION_API_URL",
    "AUTOMATION_EVENT_PAYLOAD",
}


def test_no_sale_ninguna_peticion_a_terceros(completo):
    """Ni conexión ni consulta de nombres a nada que no sea el propio equipo.

    Con la analítica, la API de la nube, los secretos de webhooks, la sincronización
    con git, el almacén de claves y valores y Slack configurados en el entorno, y con
    el consentimiento de telemetría concedido.
    """
    assert completo["consentimiento"] == 200
    assert completo["salidas_de_red"] == []


def test_al_parar_el_servidor_se_paran_los_bucles(completo):
    assert completo["parado"] is True
    assert completo["listo_tras_parar"] is False


def test_si_la_base_no_se_puede_abrir_el_servidor_sigue_y_las_rutas_dicen_por_que(
    tmp_path,
):
    r = _correr(tmp_path, "base_rota")
    assert r["automatizaciones"] == 503
    assert "no está disponible" in r["motivo"]
    assert r["servidor"] == 200
    assert r["agente"] == 200


def test_sin_configuracion_no_hay_rutas_de_automatizaciones(tmp_path):
    assert _correr(tmp_path, "sin_servicio")["estado"] == 404
