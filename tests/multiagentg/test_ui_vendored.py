"""La interfaz es Agent Canvas (vendida), no una UI estática propia.

La UI propia (HTML + JS plano) se descartó y se adoptó Agent Canvas. Estos tests
fijan esa decisión: si alguien vuelve a meter una interfaz a mano en
`src/multiagentg/ui/static`, esto falla.

No requieren Node ni el build: comprueban la resolución de rutas y que el
generador del vendor está en su sitio. El contrato del servidor cuando no hay
build se comprueba en `test_capas.py`, contra el servidor que producción monta.
"""

from pathlib import Path

from multiagentg.presentation import ui

REPO = Path(__file__).resolve().parents[2]


def test_static_ui_is_gone():
    """Descartada de verdad: ni ficheros ni carpeta static."""
    assert not (
        REPO / "src" / "multiagentg" / "presentation" / "ui" / "static"
    ).exists()
    leftovers = list(
        (REPO / "src" / "multiagentg" / "presentation" / "ui").glob("*.js")
    ) + list((REPO / "src" / "multiagentg" / "presentation" / "ui").glob("*.html"))
    assert leftovers == [], "la UI estática propia debería estar borrada"


def test_ui_dir_points_into_the_vendored_build():
    assert ui.ui_dir() == ui.vendored_dir() / ui.BUILD_SUBDIR
    assert ui.vendored_dir().name == "agent-canvas"


def test_env_override_wins(monkeypatch, tmp_path):
    monkeypatch.setenv(ui.ENV_UI_DIR, str(tmp_path))
    assert ui.vendored_dir() == tmp_path
    assert ui.ui_dir() == tmp_path / "build"


def test_is_built_follows_index_html(monkeypatch, tmp_path):
    monkeypatch.setenv(ui.ENV_UI_DIR, str(tmp_path))
    assert ui.is_built() is False
    (tmp_path / "build").mkdir()
    assert ui.is_built() is False, "un build/ vacío no es un build servible"
    (tmp_path / "build" / "index.html").write_text("<html></html>")
    assert ui.is_built() is True


def test_build_hint_gives_exact_commands():
    hint = ui.build_hint()
    for fragment in ("npm ci", "npm run build", "vendor/agent-canvas"):
        assert fragment in hint


def test_commands_are_documented_in_one_place():
    assert ui.BUILD_COMMANDS[0] == "cd vendor/agent-canvas"
    assert "npm ci" in ui.BUILD_COMMANDS
