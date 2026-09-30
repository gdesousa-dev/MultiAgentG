"""CLI formato: check y escritura en repo temporal."""

from multiagentg.presentation import cli


def test_formato_check_avisa_sin_escribir(capsys, tmp_path):
    ruta = tmp_path / "a.py"
    ruta.write_text("x=1\n", encoding="utf-8")
    rc = cli.main(["formato", "--check", str(ruta)])
    assert rc == 1
    assert "pendiente de formato" in capsys.readouterr().out
    assert ruta.read_text(encoding="utf-8") == "x=1\n"


def test_formato_check_de_lo_ya_formateado_es_ok(capsys, tmp_path):
    ruta = tmp_path / "a.py"
    ruta.write_text("x = 1\n", encoding="utf-8")
    assert cli.main(["formato", "--check", str(ruta)]) == 0
    assert capsys.readouterr().out.startswith("ok:")


def test_formato_escribe(capsys, tmp_path):
    ruta = tmp_path / "a.py"
    ruta.write_text("x=1\n", encoding="utf-8")
    assert cli.main(["formato", str(ruta)]) == 0
    assert ruta.read_text(encoding="utf-8") == "x = 1\n"


def test_formato_ruta_fantasma_es_1(capsys, tmp_path):
    assert cli.main(["formato", str(tmp_path / "nope.py")]) == 1
