"""El permitir siempre de la bandeja, sin el vendor (P-119).

Lo recordado se guarda donde los permisos ya viven y se consulta por la huella
que la bandeja ya calcula: aquí se prueba ese camino completo —pedir, aprobar
recordando, pasar sin volver a preguntar, preguntar de nuevo con otros
argumentos, verlo en la bandeja y olvidarlo— sobre la bandeja de verdad con un
directorio de estado de menta, y también las rutas HTTP que la pantalla usa,
montadas sobre una app pelada para no necesitar el vendor.
"""

import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from multiagentg.application.hooks import huella_de_operacion
from multiagentg.infrastructure.agent_server import gate_ejecucion, mag_api
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    CADUCIDAD_S,
    Confirmaciones,
    autorizar_comando,
)
from multiagentg.infrastructure.agent_server.gate_mensajes import revisar_pre_mensaje

TOKEN = "t" * 32
CABECERAS = {"Authorization": f"Bearer {TOKEN}", "host": "127.0.0.1"}
COMANDO = "touch x"
CWD = "/tmp"
OTRO_CWD = "/otro"
VIGENCIA_S = mag_api.VIGENCIA_RECORDADA_S


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def bandeja(**kwargs) -> Confirmaciones:
    return Confirmaciones(**kwargs)


def huella_de(comando: str = COMANDO, cwd: str = CWD) -> str:
    return huella_de_operacion("bash", {"comando": comando, "cwd": cwd})


def pedir(
    confirmaciones: Confirmaciones, comando: str = COMANDO, cwd: str = CWD
) -> str:
    """El id de la confirmación que el comando pide (lanza 409 si no se puede)."""
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as error:
        autorizar_comando(comando, cwd, confirmaciones)
    assert error.value.status_code == 409
    return error.value.detalle["confirmacion"]


def app_con_bandeja() -> FastAPI:
    app = FastAPI()
    gate_ejecucion._registrar_rutas(app, TOKEN)
    return app


@pytest.fixture
def bandeja_viva(monkeypatch):
    """La bandeja del módulo, nueva por test: las rutas hablan con ella.

    Un registro compartido dejaría las aprobaciones de un test puestas en el
    siguiente (una aprobación de un solo uso todavía sin gastar, por ejemplo).
    """
    propias = Confirmaciones()
    monkeypatch.setattr(gate_ejecucion, "CONFIRMACIONES", propias)
    return propias


# Pedir, aprobar recordando y pasar sin preguntar.


def test_aprobada_recordada_la_misma_peticion_pasa_sin_preguntar(estado):
    confirmaciones = bandeja()
    clave = pedir(confirmaciones)
    assert confirmaciones.aprobar(clave, recordar=True) is True
    autorizar_comando(COMANDO, CWD, confirmaciones)


def test_una_peticion_con_otros_argumentos_vuelve_a_preguntar(estado):
    confirmaciones = bandeja()
    clave = pedir(confirmaciones)
    confirmaciones.aprobar(clave, recordar=True)
    otra = pedir(confirmaciones, COMANDO, OTRO_CWD)
    assert otra != clave
    autorizar_comando(COMANDO, CWD, confirmaciones)


def test_aprobada_sin_recordar_sigue_siendo_de_un_solo_uso(estado):
    confirmaciones = bandeja()
    clave = pedir(confirmaciones)
    assert confirmaciones.aprobar(clave) is True
    autorizar_comando(COMANDO, CWD, confirmaciones)
    pedir(confirmaciones)


def test_lo_recordado_sobrevive_a_una_bandeja_nueva(estado):
    confirmaciones = bandeja()
    clave = pedir(confirmaciones)
    confirmaciones.aprobar(clave, recordar=True)
    autorizar_comando(COMANDO, CWD, bandeja())


def test_una_entrada_caducada_no_deja_pasar(estado):
    (estado / "permisos.toml").write_text(
        f'[[recordadas]]\nhuella = "{huella_de()}"\noperacion = "{COMANDO}"\n'
        f'origen = "bash"\ncontexto = "{CWD}"\ncaduca = 1.0\n',
        encoding="utf-8",
    )
    confirmaciones = bandeja()
    assert confirmaciones.recordadas() == []
    assert confirmaciones.consumir(COMANDO, CWD, huella_de()) is False
    pedir(confirmaciones)


def test_un_permisos_corrupto_no_recuerda_nada_en_silencio(estado):
    (estado / "permisos.toml").write_text("esto no es [toml", encoding="utf-8")
    confirmaciones = bandeja()
    assert confirmaciones.recordadas() == []
    assert confirmaciones.consumir(COMANDO, CWD, huella_de()) is False
    # The gate cannot read its rules: nothing is asked and nothing runs.
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as error:
        autorizar_comando(COMANDO, CWD, confirmaciones)
    assert error.value.status_code == 403


# Lo que la bandeja enseña y cómo se olvida.


def test_la_bandeja_enseña_lo_recordado_con_su_caducidad_y_su_ruta(estado):
    confirmaciones = bandeja()
    confirmaciones.aprobar(pedir(confirmaciones), recordar=True)
    recordadas = confirmaciones.recordadas()
    assert len(recordadas) == 1
    entrada = recordadas[0]
    assert entrada["huella"] == huella_de()
    assert entrada["operacion"] == COMANDO
    assert entrada["origen"] == "bash"
    assert entrada["contexto"] == CWD
    assert 0 < entrada["caduca_en_s"] <= VIGENCIA_S
    assert entrada["olvidar"] == {
        "metodo": "POST",
        "ruta": f"/api/confirmaciones/recordadas/{huella_de()}/olvidar",
    }


def test_olvidar_devuelve_el_comportamiento_de_antes(estado):
    confirmaciones = bandeja()
    confirmaciones.aprobar(pedir(confirmaciones), recordar=True)
    autorizar_comando(COMANDO, CWD, confirmaciones)
    assert confirmaciones.olvidar_recordada(huella_de()) is True
    assert confirmaciones.recordadas() == []
    assert confirmaciones.olvidar_recordada(huella_de()) is False
    pedir(confirmaciones)


def test_olvidar_no_deja_estado_fantasma_en_el_disco(estado):
    confirmaciones = bandeja()
    confirmaciones.aprobar(pedir(confirmaciones), recordar=True)
    confirmaciones.olvidar_recordada(huella_de())
    assert mag_api.leer_recordadas() == []
    assert Path(estado / "permisos.toml").is_file()


# Las rutas que la pantalla usa.


def test_las_rutas_aprueban_recordando_y_lo_olvidan(estado, bandeja_viva):
    with TestClient(
        app_con_bandeja(),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as cliente:
        with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as error:
            autorizar_comando(COMANDO, CWD, gate_ejecucion.CONFIRMACIONES)
        clave = error.value.detalle["confirmacion"]
        respuesta = cliente.post(
            f"/api/confirmaciones/{clave}", headers=CABECERAS, json={"recordar": True}
        )
        assert respuesta.status_code == 200
        assert respuesta.json() == {
            "aprobada": True,
            "recordada": True,
            "caduca_en_s": int(CADUCIDAD_S),
        }
        bandeja = cliente.get("/api/confirmaciones", headers=CABECERAS).json()
        assert [f["huella"] for f in bandeja["recordadas"]] == [huella_de()]
        # La petición idéntica pasa (gasta la aprobación de un uso) y la
        # recordada sigue atrás de ella: hasta que se olvida no se acaba.
        autorizar_comando(COMANDO, CWD, gate_ejecucion.CONFIRMACIONES)
        olvido = cliente.post(
            f"/api/confirmaciones/recordadas/{huella_de()}/olvidar", headers=CABECERAS
        )
        assert olvido.status_code == 200
        assert olvido.json() == {"olvidada": True}
        assert (
            cliente.get("/api/confirmaciones", headers=CABECERAS).json()["recordadas"]
            == []
        )
        # Y la operación vuelve a preguntar, con un id nuevo.
        with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as otra:
            autorizar_comando(COMANDO, CWD, gate_ejecucion.CONFIRMACIONES)
        assert otra.value.detalle["confirmacion"] != clave


def test_aprobar_sin_cuerpo_no_recuerda(estado, bandeja_viva):
    with TestClient(
        app_con_bandeja(),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as cliente:
        clave = pedir(gate_ejecucion.CONFIRMACIONES)
        respuesta = cliente.post(f"/api/confirmaciones/{clave}", headers=CABECERAS)
        assert respuesta.status_code == 200
        assert respuesta.json()["recordada"] is False
        assert (
            cliente.get("/api/confirmaciones", headers=CABECERAS).json()["recordadas"]
            == []
        )


def test_olvidar_una_huella_desconocida_o_mal_formada_se_rechaza(estado, bandeja_viva):
    with TestClient(
        app_con_bandeja(),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as cliente:
        desconocida = cliente.post(
            f"/api/confirmaciones/recordadas/{'c' * 32}/olvidar", headers=CABECERAS
        )
        assert desconocida.status_code == 400
        assert "no hay ninguna aprobación recordada" in desconocida.json()["detail"]
        malformada = cliente.post(
            "/api/confirmaciones/recordadas/no-es-una-huella/olvidar", headers=CABECERAS
        )
        assert malformada.status_code == 400
        assert "huella mal formada" in malformada.json()["detail"]


def test_aprobar_una_confirmacion_desconocida_sigue_siendo_404(estado, bandeja_viva):
    with TestClient(
        app_con_bandeja(),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as cliente:
        respuesta = cliente.post(
            "/api/confirmaciones/inventada", headers=CABECERAS, json={"recordar": True}
        )
        assert respuesta.status_code == 404


def test_si_no_se_puede_guardar_no_se_aprueba_a_medias(estado, bandeja_viva):
    with TestClient(
        app_con_bandeja(),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as cliente:
        clave = pedir(gate_ejecucion.CONFIRMACIONES)
        # The file breaks while the confirmation is pending.
        (estado / "permisos.toml").write_text("esto no es [toml", encoding="utf-8")
        respuesta = cliente.post(
            f"/api/confirmaciones/{clave}", headers=CABECERAS, json={"recordar": True}
        )
        assert respuesta.status_code == 400
        assert "corrupto" in respuesta.json()["detail"]
        # La confirmación sigue pendiente: se puede aprobar sin recordar.
        simple = cliente.post(f"/api/confirmaciones/{clave}", headers=CABECERAS)
        assert simple.status_code == 200
        assert simple.json()["recordada"] is False


# El gancho de mensaje: la misma maquinaria, con la huella de la operación.


def test_el_mensaje_recordado_pasa_una_vez_y_ninguna_otra(estado):
    (estado / "hooks.toml").write_text('pre_message = "ask"\n', encoding="utf-8")
    confirmaciones = bandeja()
    mensaje = SimpleNamespace(content="hola")
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as error:
        revisar_pre_mensaje(mensaje, "conv-1", confirmaciones)
    clave = error.value.detalle["confirmacion"]
    assert confirmaciones.aprobar(clave, recordar=True) is True
    revisar_pre_mensaje(mensaje, "conv-1", confirmaciones)
    # Con otros argumentos la huella es otra: hace falta otra.
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada):
        revisar_pre_mensaje(SimpleNamespace(content="adios"), "conv-1", confirmaciones)
    # Y en otra conversación también.
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada):
        revisar_pre_mensaje(mensaje, "conv-2", confirmaciones)
    assert [f["contexto"] for f in confirmaciones.recordadas()] == ["conv-1"]


# La bandeja habla con el almacén por el puerto, y solo por él.


class _Memoria:
    def __init__(self):
        self.datos: dict[str, dict] = {}
        self.olvidadas: list[str] = []

    def recordadas(self):
        ahora = time.time()
        return [
            fila for fila in self.datos.values() if float(fila.get("caduca", 0)) > ahora
        ]

    def recordar(self, entrada):
        self.datos[str(entrada["huella"])] = dict(entrada)
        return dict(entrada)

    def olvidar(self, huella):
        self.olvidadas.append(huella)
        return self.datos.pop(huella, None) is not None


def test_aprobar_recordando_guarda_lo_que_la_bandeja_ya_tenia(estado):
    memoria = _Memoria()
    confirmaciones = bandeja(memoria=memoria)
    clave = pedir(confirmaciones)
    confirmaciones.aprobar(clave, recordar=True)
    guardada = memoria.datos[huella_de()]
    assert guardada["huella"] == huella_de()
    assert guardada["operacion"] == COMANDO
    assert guardada["origen"] == "bash"
    assert guardada["contexto"] == CWD


def test_lo_recordado_se_consulta_sin_gastarse(estado):
    memoria = _Memoria()
    memoria.datos[huella_de()] = {
        "huella": huella_de(),
        "operacion": COMANDO,
        "origen": "bash",
        "contexto": CWD,
        "caduca": time.time() + 10_000.0,
    }
    confirmaciones = bandeja(memoria=memoria)
    assert confirmaciones.consumir(COMANDO, CWD, huella_de()) is True
    assert confirmaciones.consumir(COMANDO, CWD, huella_de()) is True
    assert huella_de() in memoria.datos
    assert memoria.olvidadas == []


def test_sin_huella_no_hay_nada_que_recordar(estado):
    memoria = _Memoria()
    confirmaciones = bandeja(memoria=memoria)
    clave = confirmaciones.pedir(COMANDO, CWD)
    assert confirmaciones.aprobar(clave, recordar=True) is True
    assert memoria.datos == {}
    assert confirmaciones.consumir(COMANDO, CWD) is True
