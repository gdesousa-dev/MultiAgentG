"""Bóveda local: maestra + secretos cifrados, clave jamás en disco."""

import os
import subprocess
import sys
from pathlib import Path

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


def test_fallo_de_lectura_no_pisa_los_secretos(tmp_path, monkeypatch):
    """Un error de E/S transitorio no se toma por «bóveda vacía»."""
    boveda.crear_maestra(tmp_path, "secreto-largo-123")
    clave = boveda.desbloquear(tmp_path, "secreto-largo-123")
    boveda.guardar(tmp_path, clave, "A", "1")
    leer_real = Path.read_bytes

    def bloqueado(self):
        if self.name == "secretos.enc":
            raise PermissionError("bloqueado por otro proceso")
        return leer_real(self)

    monkeypatch.setattr(Path, "read_bytes", bloqueado)
    with pytest.raises(boveda.BovedaError):
        boveda.guardar(tmp_path, clave, "B", "2")
    monkeypatch.setattr(Path, "read_bytes", leer_real)
    assert boveda.leer(tmp_path, clave, "A") == "1"


def test_escritura_atomica_conserva_el_original_si_falla(tmp_path, monkeypatch):
    boveda.crear_maestra(tmp_path, "secreto-largo-123")
    clave = boveda.desbloquear(tmp_path, "secreto-largo-123")
    boveda.guardar(tmp_path, clave, "A", "1")
    antes = (tmp_path / "secretos.enc").read_bytes()

    def falla(origen, destino):
        raise OSError("disco lleno")

    monkeypatch.setattr(os, "replace", falla)
    with pytest.raises(OSError, match="disco lleno"):
        boveda.guardar(tmp_path, clave, "B", "2")
    monkeypatch.undo()
    assert (tmp_path / "secretos.enc").read_bytes() == antes
    assert sorted(p.name for p in tmp_path.iterdir()) == ["boveda.toml", "secretos.enc"]


def test_maestra_incorrecta_se_rechaza_tambien_con_optimizacion(tmp_path):
    """`python -O` elimina los assert: la comprobación no puede depender de uno."""
    codigo = (
        "import sys\n"
        "from multiagentg.infrastructure.boveda import boveda\n"
        "boveda.crear_maestra(sys.argv[1], 'correcta-12345')\n"
        "try:\n"
        "    boveda.desbloquear(sys.argv[1], 'incorrecta-999')\n"
        "except boveda.BovedaError:\n"
        "    sys.exit(0)\n"
        "sys.exit(3)\n"
    )
    salido = subprocess.run(
        [sys.executable, "-O", "-c", codigo, str(tmp_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=120,
    )
    assert salido.returncode == 0, salido.stderr
