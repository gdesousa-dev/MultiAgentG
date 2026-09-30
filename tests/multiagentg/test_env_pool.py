"""Pool .env: parseo, preview enmascarado y fusión."""

import os

from multiagentg.infrastructure import env_pool
from tests.multiagentg.permisos_fichero import solo_del_dueno


def test_lee_ignorando_ruido(tmp_path):
    f = tmp_path / "a.env"
    f.write_text(
        "# comentario\n\nexport A=1\nB='dos'\nMAL SIN IGUAL\nC = tres\n",
        encoding="utf-8",
    )
    assert env_pool.leer_env(f) == [("A", "1"), ("B", "dos"), ("C", "tres")]


def test_preview_no_muestra_valores():
    lineas = env_pool.vista_previa([("K", "secreto-largo")])
    assert lineas == ["K=sec***"]
    assert "secreto-largo" not in lineas[0]


def test_fusionar_sustituye_y_respeta(tmp_path):
    destino = tmp_path / ".env"
    destino.write_text("# mio\nA=viejo\nB=igual\n", encoding="utf-8")
    n = env_pool.fusionar(destino, [("A", "nuevo"), ("C", "extra")])
    assert n == 2
    texto = destino.read_text(encoding="utf-8")
    assert "# mio" in texto and "A=nuevo" in texto and "C=extra" in texto


def test_fichero_ausente_es_vacio(tmp_path):
    assert env_pool.leer_env(tmp_path / "nope.env") == []


def test_fusionar_deja_el_fichero_solo_para_el_dueno(tmp_path):
    # El pool lleva claves de proveedores y, en la instalación, el token de la sesión.
    destino = tmp_path / ".env"
    env_pool.fusionar(destino, [("A", "1")])
    assert solo_del_dueno(destino)
    assert destino.read_text(encoding="utf-8") == "A=1\n"


def test_fusionar_cierra_un_fichero_que_ya_estaba_abierto_a_otros(tmp_path):
    destino = tmp_path / ".env"
    destino.write_text("A=viejo\n", encoding="utf-8")
    os.chmod(destino, 0o644)
    env_pool.fusionar(destino, [("A", "nuevo")])
    assert solo_del_dueno(destino)
    assert destino.read_text(encoding="utf-8") == "A=nuevo\n"


def test_escribir_privado_sustituye_el_contenido_entero(tmp_path):
    ruta = tmp_path / "x.env"
    env_pool.escribir_privado(ruta, "una línea larga muy larga\n")
    env_pool.escribir_privado(ruta, "corta\n")
    assert ruta.read_text(encoding="utf-8") == "corta\n"
    assert solo_del_dueno(ruta)
