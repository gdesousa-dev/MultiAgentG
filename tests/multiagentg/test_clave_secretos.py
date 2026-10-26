"""La clave de los secretos del vendor se guarda protegida y se reutiliza (P-030)."""

import stat
import sys

import pytest

from multiagentg.infrastructure import clave_secretos
from multiagentg.infrastructure.clave_secretos import (
    ClaveSecretosError,
    asegurar_en_entorno,
    clave_de_secretos,
    desproteger,
    proteger,
)


def _fichero(estado):
    return estado / clave_secretos.CARPETA / clave_secretos.FICHERO


def test_la_primera_vez_se_crea_y_las_siguientes_se_reutiliza(tmp_path):
    primera = clave_de_secretos(tmp_path)
    segunda = clave_de_secretos(tmp_path)
    assert primera == segunda
    assert len(primera) >= 48
    assert primera.isascii()


def test_cada_estado_tiene_su_clave(tmp_path):
    assert clave_de_secretos(tmp_path / "a") != clave_de_secretos(tmp_path / "b")


def test_la_clave_no_queda_en_claro_en_disco(tmp_path):
    clave = clave_de_secretos(tmp_path)
    assert clave.encode("ascii") not in _fichero(tmp_path).read_bytes()


def test_proteger_y_desproteger_son_inversas():
    secreto = b"un secreto \xc3\xa1 con acentos \x00 y un nulo"
    guardado = proteger(secreto)
    assert guardado != secreto
    assert desproteger(guardado) == secreto


def test_la_proteccion_del_fichero_es_la_de_cada_plataforma(tmp_path):
    clave_de_secretos(tmp_path)
    if sys.platform == "win32":
        # DPAPI: un blob que no es suyo no se abre y el error lo explica.
        _fichero(tmp_path).write_bytes(b"esto no es un blob de DPAPI")
        with pytest.raises(ClaveSecretosError, match="no se puede abrir"):
            clave_de_secretos(tmp_path)
    else:
        # Sin DPAPI el fichero es solo del usuario y la función lo reconoce.
        assert stat.S_IMODE(_fichero(tmp_path).stat().st_mode) == 0o600
        with pytest.raises(ClaveSecretosError, match="solo existe en Windows"):
            clave_secretos._dpapi(b"x", proteger=True)


def test_un_fichero_ilegible_dice_que_hacer(tmp_path):
    ruta = _fichero(tmp_path)
    ruta.parent.mkdir()
    ruta.write_bytes(b"\xff\xfe no es base 64 ni un blob")
    with pytest.raises(ClaveSecretosError) as error:
        clave_de_secretos(tmp_path)
    assert "borrarlo crea una clave nueva" in str(error.value)


def test_asegurar_en_entorno_pone_la_clave_si_falta(tmp_path):
    entorno: dict[str, str] = {}
    assert asegurar_en_entorno(tmp_path, entorno) is True
    assert entorno[clave_secretos.VARIABLE] == clave_de_secretos(tmp_path)


def test_asegurar_en_entorno_respeta_la_clave_elegida(tmp_path):
    entorno = {clave_secretos.VARIABLE: "la-de-quien-lanza-el-servidor"}
    assert asegurar_en_entorno(tmp_path, entorno) is False
    assert entorno[clave_secretos.VARIABLE] == "la-de-quien-lanza-el-servidor"
    assert not (tmp_path / clave_secretos.CARPETA).exists()


def test_una_clave_vacia_cuenta_como_ausente(tmp_path):
    entorno = {clave_secretos.VARIABLE: ""}
    assert asegurar_en_entorno(tmp_path, entorno) is True
    assert entorno[clave_secretos.VARIABLE]


def test_no_deja_ficheros_temporales(tmp_path):
    clave_de_secretos(tmp_path)
    assert sorted(p.name for p in (tmp_path / clave_secretos.CARPETA).iterdir()) == [
        clave_secretos.FICHERO
    ]


# --- Claves de proveedor (P-030): la del instalador ya no va a `.env` ni a `setx`.


def test_una_clave_de_proveedor_se_guarda_protegida_y_se_carga(tmp_path):
    valor = "REDACTED"
    clave_secretos.guardar_clave(tmp_path, "MAG_BRAIN_OPENROUTER_API_KEY", valor)
    ruta = (
        tmp_path
        / clave_secretos.CARPETA
        / "claves"
        / "MAG_BRAIN_OPENROUTER_API_KEY.bin"
    )
    assert valor.encode("ascii") not in ruta.read_bytes()
    entorno: dict[str, str] = {}
    assert clave_secretos.cargar_claves(tmp_path, entorno) == [
        "MAG_BRAIN_OPENROUTER_API_KEY"
    ]
    assert entorno["MAG_BRAIN_OPENROUTER_API_KEY"] == valor


def test_cargar_claves_no_pisa_lo_que_ya_esta_en_el_entorno(tmp_path):
    clave_secretos.guardar_clave(tmp_path, "MAG_BRAIN_A_API_KEY", "del-almacen")
    entorno = {"MAG_BRAIN_A_API_KEY": "del-entorno"}
    assert clave_secretos.cargar_claves(tmp_path, entorno) == []
    assert entorno["MAG_BRAIN_A_API_KEY"] == "del-entorno"


def test_una_clave_que_no_se_abre_no_impide_cargar_las_demas(tmp_path):
    clave_secretos.guardar_clave(tmp_path, "MAG_BRAIN_A_API_KEY", "valor-a")
    clave_secretos.guardar_clave(tmp_path, "MAG_BRAIN_B_API_KEY", "valor-b")
    rota = tmp_path / clave_secretos.CARPETA / "claves" / "MAG_BRAIN_A_API_KEY.bin"
    rota.write_bytes(b"\xff\xfe esto no se abre")
    entorno: dict[str, str] = {}
    assert clave_secretos.cargar_claves(tmp_path, entorno) == ["MAG_BRAIN_B_API_KEY"]
    assert "MAG_BRAIN_A_API_KEY" not in entorno


@pytest.mark.parametrize(
    "nombre",
    [
        "",
        "minuscula",
        "CON ESPACIO",
        r"..\FUERA",
        "../FUERA",
        "A/B",
        "A" * 65,
        "1EMPIEZA",
    ],
)
def test_un_nombre_de_clave_no_valido_se_rechaza(tmp_path, nombre):
    with pytest.raises(ClaveSecretosError, match="nombre"):
        clave_secretos.guardar_clave(tmp_path, nombre, "x")
    assert not (tmp_path / clave_secretos.CARPETA).exists()


def test_una_clave_vacia_no_se_guarda(tmp_path):
    with pytest.raises(ClaveSecretosError, match="vacía"):
        clave_secretos.guardar_clave(tmp_path, "MAG_BRAIN_A_API_KEY", "  \n")


def test_quitar_y_listar_claves(tmp_path):
    clave_secretos.guardar_clave(tmp_path, "MAG_BRAIN_B_API_KEY", "b")
    clave_secretos.guardar_clave(tmp_path, "MAG_BRAIN_A_API_KEY", "a")
    assert clave_secretos.nombres_de_claves(tmp_path) == [
        "MAG_BRAIN_A_API_KEY",
        "MAG_BRAIN_B_API_KEY",
    ]
    assert clave_secretos.quitar_clave(tmp_path, "MAG_BRAIN_A_API_KEY") is True
    assert clave_secretos.quitar_clave(tmp_path, "MAG_BRAIN_A_API_KEY") is False
    assert clave_secretos.nombres_de_claves(tmp_path) == ["MAG_BRAIN_B_API_KEY"]


def test_guardar_una_clave_de_nuevo_la_sustituye(tmp_path):
    clave_secretos.guardar_clave(tmp_path, "MAG_BRAIN_A_API_KEY", "vieja")
    clave_secretos.guardar_clave(tmp_path, "MAG_BRAIN_A_API_KEY", "nueva")
    entorno: dict[str, str] = {}
    clave_secretos.cargar_claves(tmp_path, entorno)
    assert entorno["MAG_BRAIN_A_API_KEY"] == "nueva"


def test_sin_carpeta_de_claves_no_hay_nada_que_cargar(tmp_path):
    assert clave_secretos.nombres_de_claves(tmp_path) == []
    assert clave_secretos.cargar_claves(tmp_path, {}) == []
