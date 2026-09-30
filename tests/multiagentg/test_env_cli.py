"""CLI env: preview sin tocar, apply fusiona, export vuelca."""

from multiagentg.presentation import cli
from tests.multiagentg.permisos_fichero import solo_del_dueno


def test_import_preview_no_escribe(capsys, tmp_path):
    f = tmp_path / "pool.env"
    f.write_text("A=uno\n", encoding="utf-8")
    rc = cli.main(["env", "--state-dir", str(tmp_path), "import", str(f)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "A=uno***" in out and "--apply" in out
    assert not (tmp_path / ".env").exists()


def test_import_apply_fusiona(capsys, tmp_path):
    f = tmp_path / "pool.env"
    f.write_text("A=uno\nB=dos\n", encoding="utf-8")
    rc = cli.main(["env", "--state-dir", str(tmp_path), "import", str(f), "--apply"])
    assert rc == 0
    assert "fusionadas 2" in capsys.readouterr().out
    assert (tmp_path / ".env").read_text(encoding="utf-8") == "A=uno\nB=dos\n"


def test_export_vuelca(capsys, tmp_path):
    (tmp_path / ".env").write_text("A=uno\n", encoding="utf-8")
    fuera = tmp_path / "fuera.env"
    assert cli.main(["env", "--state-dir", str(tmp_path), "export", str(fuera)]) == 0
    assert fuera.read_text(encoding="utf-8") == "A=uno\n"


def test_export_deja_el_volcado_solo_para_el_dueno(tmp_path):
    (tmp_path / ".env").write_text("A=uno\n", encoding="utf-8")
    fuera = tmp_path / "fuera.env"
    assert cli.main(["env", "--state-dir", str(tmp_path), "export", str(fuera)]) == 0
    assert solo_del_dueno(fuera)


def test_import_apply_deja_el_pool_solo_para_el_dueno(tmp_path):
    f = tmp_path / "pool.env"
    f.write_text("A=uno\n", encoding="utf-8")
    args = ["env", "--state-dir", str(tmp_path), "import", str(f), "--apply"]
    assert cli.main(args) == 0
    assert solo_del_dueno(tmp_path / ".env")
