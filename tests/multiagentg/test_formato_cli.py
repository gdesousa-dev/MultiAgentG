"""CLI formato: check y escritura en repo temporal."""

from multiagentg.presentation import cli


def test_formato_check_sobre_py(capsys, tmp_path):
    (tmp_path / "a.py").write_text("x=1\n", encoding="utf-8")
    rc = cli.main(["formato", "--check", str(tmp_path / "a.py")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "cambiado" in out or "ok" in out


def test_formato_escribe(capsys, tmp_path):
    ruta = tmp_path / "a.py"
    ruta.write_text("x=1\n", encoding="utf-8")
    assert cli.main(["formato", str(ruta)]) == 0
    assert ruta.read_text(encoding="utf-8") == "x = 1\n"


def test_formato_ruta_fantasma_es_1(capsys, tmp_path):
    assert cli.main(["formato", str(tmp_path / "nope.py")]) == 1
