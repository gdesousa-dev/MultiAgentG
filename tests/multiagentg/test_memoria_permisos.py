"""Las aprobaciones recordadas viven donde los permisos (P-119).

Desde P-119 `permisos.toml` guarda, además de las reglas, las aprobaciones que
el usuario pidió recordar: atadas a la huella de la operación que la bandeja ya
calcula, con su caducidad. No son reglas —`leer_permisos` sigue devolviendo solo
reglas, y la pantalla de permisos no cambia—, así que se guardan bajo su propia
clave y se validan con la misma exigencia: una huella mal formada o una entrada
corrupta se rechaza con su motivo en vez de recordarse a medias.
"""

import time
from pathlib import Path

import pytest

from multiagentg.infrastructure.agent_server import mag_api

HUELLA = "a" * 32
OTRA = "b" * 32
VIGENCIA_S = 3600.0


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def leer_huellas():
    return [fila["huella"] for fila in mag_api.leer_recordadas()]


def test_sin_registro_no_hay_nada_que_olvidar(estado):
    assert mag_api.leer_recordadas() == []
    assert mag_api.olvidar_recordada(HUELLA) is False


def test_guardar_y_leer_una_aprobacion_recordada(estado):
    guardada = mag_api.recordar_operacion(
        HUELLA, "echo hola", "bash", "/tmp", VIGENCIA_S
    )
    assert guardada["huella"] == HUELLA
    assert guardada["operacion"] == "echo hola"
    assert guardada["origen"] == "bash"
    assert guardada["contexto"] == "/tmp"
    leidas = mag_api.leer_recordadas()
    assert leer_huellas() == [HUELLA]
    assert float(leidas[0]["caduca"]) > time.time()
    assert float(leidas[0]["caduca"]) <= time.time() + mag_api.VIGENCIA_RECORDADA_S


def test_las_recordadas_no_son_reglas_y_sobreviven_a_guardar_reglas(estado):
    mag_api.recordar_operacion(HUELLA, "echo hola", "bash", "/tmp", VIGENCIA_S)
    reglas = mag_api.leer_permisos()
    assert reglas
    assert all(set(regla) == {"herramienta", "patron", "veredicto"} for regla in reglas)
    mag_api.guardar_permisos(
        [{"herramienta": "bash", "patron": "make *", "veredicto": "deny"}]
    )
    assert leer_huellas() == [HUELLA]
    assert mag_api.leer_permisos() == [
        {"herramienta": "bash", "patron": "make *", "veredicto": "deny"}
    ]


def test_la_misma_huella_se_renueva_sin_duplicarse(estado):
    mag_api.recordar_operacion(HUELLA, "echo hola", "bash", "/tmp", VIGENCIA_S)
    mag_api.recordar_operacion(HUELLA, "echo adios", "bash", "/tmp", VIGENCIA_S)
    leidas = mag_api.leer_recordadas()
    assert len(leidas) == 1
    assert leidas[0]["operacion"] == "echo adios"


def test_olvidar_quita_esa_y_deja_las_demas(estado):
    mag_api.recordar_operacion(HUELLA, "echo hola", "bash", "/tmp", VIGENCIA_S)
    mag_api.recordar_operacion(OTRA, "echo adios", "bash", "/tmp", VIGENCIA_S)
    assert mag_api.olvidar_recordada(HUELLA) is True
    assert leer_huellas() == [OTRA]
    assert mag_api.olvidar_recordada(HUELLA) is False


def test_el_tope_de_recordadas_olvida_las_mas_antiguas(estado):
    for indice in range(mag_api.MAXIMO_RECORDADAS + 2):
        mag_api.recordar_operacion(
            f"{indice:032x}", f"eco {indice}", "bash", "/tmp", VIGENCIA_S
        )
    assert len(mag_api.leer_recordadas()) == mag_api.MAXIMO_RECORDADAS
    assert f"{0:032x}" not in leer_huellas()
    assert f"{mag_api.MAXIMO_RECORDADAS + 1:032x}" in leer_huellas()


@pytest.mark.parametrize(
    "mal",
    ["", "abc", "A" * 32, "a" * 31, "a" * 33, "g" * 32, "a" * 32 + "b"],
)
def test_una_huella_mal_formada_se_rechaza_con_su_motivo(estado, mal):
    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.recordar_operacion(mal, "echo hola", "bash", "/tmp", VIGENCIA_S)
    assert "huella mal formada" in str(error.value)
    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.olvidar_recordada(mal)
    assert "huella mal formada" in str(error.value)
    assert mag_api.leer_recordadas() == []


def test_una_vigencia_que_no_lo_es_se_rechaza(estado):
    with pytest.raises(mag_api.MagApiError):
        mag_api.recordar_operacion(HUELLA, "echo hola", "bash", "/tmp", 0)


def test_una_aprobacion_sin_operacion_se_rechaza(estado):
    with pytest.raises(mag_api.MagApiError):
        mag_api.recordar_operacion(HUELLA, "", "bash", "/tmp", VIGENCIA_S)


def test_un_permisos_corrupto_no_recuerda_nada_en_silencio(estado):
    (estado / "permisos.toml").write_text("esto no es [toml", encoding="utf-8")
    with pytest.raises(mag_api.MagApiError):
        mag_api.leer_recordadas()


def test_una_entrada_con_huella_mal_formada_se_rechaza(estado):
    (estado / "permisos.toml").write_text(
        '[[recordadas]]\nhuella = "zz"\noperacion = "x"\ncaduca = 1.0\n',
        encoding="utf-8",
    )
    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.leer_recordadas()
    assert "huella mal formada" in str(error.value)


def test_una_entrada_con_caducidad_ilegible_se_rechaza(estado):
    (estado / "permisos.toml").write_text(
        f'[[recordadas]]\nhuella = "{HUELLA}"\noperacion = "x"\ncaduca = "nunca"\n',
        encoding="utf-8",
    )
    with pytest.raises(mag_api.MagApiError) as error:
        mag_api.leer_recordadas()
    assert "caducidad no válida" in str(error.value)


def test_una_entrada_caducada_sigue_en_disco_quien_manda_es_la_bandeja(estado):
    (estado / "permisos.toml").write_text(
        f'[[recordadas]]\nhuella = "{HUELLA}"\noperacion = "x"\n'
        f'origen = "bash"\ncontexto = "/tmp"\ncaduca = 1.0\n',
        encoding="utf-8",
    )
    leidas = mag_api.leer_recordadas()
    assert leer_huellas() == [HUELLA]
    assert float(leidas[0]["caduca"]) < time.time()
    assert Path(estado / "permisos.toml").is_file()
