"""Bóveda local: maestra + secretos cifrados, clave jamás en disco."""

import pytest

from multiagentg.infrastructure.boveda import boveda


def test_crear_desbloquear_y_ronda(tmp_path):
    boveda.crear_maestra(tmp_path, "secreto-largo-123")
    clave = boveda.desbloquear(tmp_path, "secreto-largo-123")
    boveda.guardar(tmp_path, clave, "MAG_BRAIN_X_API_KEY", "sk-x")
    assert boveda.leer(tmp_path, clave, "MAG_BRAIN_X_API_KEY") == "sk-x"
    assert boveda.nombres(tmp_path, clave) == ["MAG_BRAIN_X_API_KEY"]


def test_clave_mala_no_abre(tmp_path):
    boveda.crear_maestra(tmp_path, "secreto-largo-123")
    with pytest.raises(boveda.BovedaError):
        boveda.desbloquear(tmp_path, "otra-cosa")


def test_doble_crear_no_pisa(tmp_path):
    boveda.crear_maestra(tmp_path, "secreto-largo-123")
    with pytest.raises(boveda.BovedaError):
        boveda.crear_maestra(tmp_path, "otra")


def test_rotar_clave_mantiene_secretos(tmp_path):
    boveda.crear_maestra(tmp_path, "secreto-largo-123")
    clave = boveda.desbloquear(tmp_path, "secreto-largo-123")
    boveda.guardar(tmp_path, clave, "K", "v")
    nueva = boveda.rotar_clave(tmp_path, "secreto-largo-123", "nueva-larga-456")
    assert boveda.leer(tmp_path, nueva, "K") == "v"
    with pytest.raises(boveda.BovedaError):
        boveda.desbloquear(tmp_path, "secreto-largo-123")


def test_ficheros_no_muestran_nada(tmp_path):
    boveda.crear_maestra(tmp_path, "secreto-largo-123")
    clave = boveda.desbloquear(tmp_path, "secreto-largo-123")
    boveda.guardar(tmp_path, clave, "K", "super-secreto")
    todo = "".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in tmp_path.rglob("*")
        if p.is_file()
    )
    assert "super-secreto" not in todo and "secreto-largo" not in todo
