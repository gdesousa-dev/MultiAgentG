"""Pool .env: parseo, preview enmascarado y fusión."""

from multiagentg.infrastructure import env_pool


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
