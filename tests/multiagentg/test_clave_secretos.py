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
