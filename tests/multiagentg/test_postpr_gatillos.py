"""Gatillos del loop post-PR: qué esquinas activa cada diff."""

from multiagentg.domain import postpr


def test_cambio_de_lock_activa_config_y_trazabilidad():
    activas = postpr.esquinas_activas(["uv.lock"])
    assert "5-config-deps" in activas
    assert "8-docs-trazabilidad" in activas


def test_pr_solo_docs_deja_ligero():
    activas = postpr.esquinas_activas(["docs/LEEME.md", "tests/multiagentg/test_x.py"])
    assert activas == ["1-alcance", "2-foto-base", "9-tareas-gobernanza"]


def test_migracion_activa_contratos():
    activas = postpr.esquinas_activas(["migrations/0003_auth.sql"])
    assert "7-contratos-migraciones" in activas


def test_full_fuerza_las_diez():
    assert len(postpr.esquinas_activas(["docs/a.md"], full=True)) == 10


def test_solo_limita_a_lo_pedido():
    activas = postpr.esquinas_activas(["src/a.py"], solo=("6-seguridad",))
    assert activas == ["6-seguridad"]
