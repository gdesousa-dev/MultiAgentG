"""Reglas en cascada: base primero, luego padres, con tope."""

from multiagentg.infrastructure import reglas


def _git_repo(destino):
    import subprocess

    subprocess.run(["git", "init"], cwd=destino, check=True, capture_output=True)


def test_descubre_base_y_padre(tmp_path):
    _git_repo(tmp_path)
    (tmp_path / "AGENTS.md").write_text("raíz\n", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "AGENTS.md").write_text("sub\n", encoding="utf-8")
    halladas = reglas.descubrir(sub)
    assert [t for _r, t in halladas] == ["sub\n", "raíz\n"]


def test_reglas_mag_y_herencia(tmp_path):
    _git_repo(tmp_path)
    (tmp_path / ".mag" / "reglas").mkdir(parents=True)
    (tmp_path / ".mag" / "reglas" / "b.md").write_text("b\n", encoding="utf-8")
    assert [t for _r, t in reglas.descubrir(tmp_path)] == ["b\n"]
    vacio = tmp_path / "vacio"
    vacio.mkdir()
    assert "b\n" in reglas.contexto(vacio)


def test_contexto_formatea(tmp_path):
    _git_repo(tmp_path)
    (tmp_path / "AGENTS.md").write_text("r\n", encoding="utf-8")
    ctx = reglas.contexto(tmp_path)
    assert ctx.startswith("Reglas del proyecto:") and "r" in ctx
