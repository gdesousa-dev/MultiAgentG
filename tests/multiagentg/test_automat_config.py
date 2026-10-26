"""Los topes y la configuración del servicio de automatizaciones (P-103, P-053)."""

import pytest

from multiagentg.infrastructure.automatizaciones import (
    ConfigAutomatizaciones,
    ConfiguracionInvalida,
    Topes,
    activado,
)
from multiagentg.infrastructure.automatizaciones.config import es_id_de_corrida


def test_los_topes_por_defecto_son_prudentes():
    t = Topes()
    assert t.duracion_defecto_s == 600
    assert t.duracion_maxima_s == 1800
    assert t.corridas_a_la_vez == 2
    assert t.automatizaciones_activas == 20
    assert t.fallos_seguidos == 3


def test_el_entorno_cambia_un_tope():
    t = Topes.desde_entorno(
        {
            "MAG_AUTOMATIZACIONES_CORRIDAS_A_LA_VEZ": "1",
            "MAG_AUTOMATIZACIONES_DURACION_MAX_S": "900",
            "MAG_AUTOMATIZACIONES_VENTANA_DE_FALLOS_H": "0.5",
        }
    )
    assert (t.corridas_a_la_vez, t.duracion_maxima_s) == (1, 900)
    assert t.ventana_de_fallos_h == 0.5
    assert t.automatizaciones_activas == 20


@pytest.mark.parametrize(
    "variable,valor",
    [
        ("CORRIDAS_A_LA_VEZ", "0"),
        ("CORRIDAS_A_LA_VEZ", "999"),
        ("DURACION_MAX_S", "5"),
        ("AUTOMATIZACIONES_ACTIVAS", "-1"),
        ("FALLOS_SEGUIDOS", "0"),
        ("CORRIDAS_A_LA_VEZ", "dos"),
        ("VENTANA_DE_FALLOS_H", "mucho"),
    ],
)
def test_un_tope_fuera_de_rango_o_que_no_es_un_numero_es_un_error(variable, valor):
    with pytest.raises(ConfiguracionInvalida):
        Topes.desde_entorno({"MAG_AUTOMATIZACIONES_" + variable: valor})


def test_la_duracion_por_defecto_no_pasa_de_la_maxima():
    with pytest.raises(ConfiguracionInvalida, match="duracion_defecto_s"):
        Topes(duracion_defecto_s=900, duracion_maxima_s=600)


@pytest.mark.parametrize("valor", ["0", "false", "No", "OFF"])
def test_el_interruptor_apaga_el_servicio(valor):
    assert activado({"MAG_AUTOMATIZACIONES": valor}) is False


def test_por_defecto_el_servicio_esta_activado():
    assert activado({}) is True
    assert activado({"MAG_AUTOMATIZACIONES": "1"}) is True


def test_la_configuracion_se_deriva_del_puerto_y_el_token_reales(tmp_path):
    c = ConfigAutomatizaciones(carpeta=tmp_path, puerto=51234, token="t" * 32)
    assert c.url == "http://127.0.0.1:51234"
    assert c.base_de_datos.parent == tmp_path
    assert c.raiz_de_corridas == tmp_path / "espacio" / "automation-runs"


def test_el_token_no_aparece_en_el_repr(tmp_path):
    c = ConfigAutomatizaciones(carpeta=tmp_path, puerto=1234, token="secreto-xyz")
    assert "secreto-xyz" not in repr(c)


@pytest.mark.parametrize("token", ["", "   "])
def test_sin_token_no_hay_servicio(tmp_path, token):
    with pytest.raises(ConfiguracionInvalida):
        ConfigAutomatizaciones(carpeta=tmp_path, puerto=1234, token=token)


def test_solo_se_monta_en_loopback(tmp_path):
    with pytest.raises(ConfiguracionInvalida):
        ConfigAutomatizaciones(carpeta=tmp_path, puerto=1234, token="t", host="0.0.0.0")


@pytest.mark.parametrize("puerto", [0, 70000])
def test_un_puerto_fuera_de_rango_es_un_error(tmp_path, puerto):
    with pytest.raises(ConfiguracionInvalida):
        ConfigAutomatizaciones(carpeta=tmp_path, puerto=puerto, token="t")


def test_el_nombre_de_la_carpeta_de_una_corrida_es_un_uuid():
    assert es_id_de_corrida("9ac045f4-f7ec-4fab-be8c-345ca5d5e0ef")
    for malo in ["../x", "a/b", "..", "", "xyz", "9ac045f4\\..\\x"]:
        assert not es_id_de_corrida(malo)
