"""Dependabot no propone lo que el proyecto fija a propósito."""

from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[2] / ".github" / "dependabot.yml"


def _ignorados():
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    uv = next(u for u in config["updates"] if u["package-ecosystem"] == "uv")
    return {i["dependency-name"]: i.get("update-types") for i in uv["ignore"]}


def test_gramaticas_tree_sitter_quedan_fijadas():
    """La 1.x descarga las gramáticas en runtime; el repomap exige salir sin red."""
    assert _ignorados()["tree-sitter-language-pack"] is None


def test_filelock_no_salta_de_version_mayor():
    assert _ignorados()["filelock"] == ["version-update:semver-major"]


def _ecosistemas():
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return {u["package-ecosystem"]: u for u in config["updates"]}


def test_la_app_de_escritorio_recibe_actualizaciones_de_cargo():
    """P-035: el lock de Rust de la app de escritorio también se vigila."""
    cargo = _ecosistemas()["cargo"]
    assert cargo["directory"] == "/desktop-tauri"
    assert cargo["groups"]["minor-and-patch"]["update-types"] == ["minor", "patch"]


def test_el_lock_del_canvas_no_lo_reescribe_dependabot():
    """El lock del canvas es el original, verificado por hash contra su
    manifiesto (decisión del dueño del 2026-09-30): no hay entrada `npm`."""
    assert "npm" not in _ecosistemas()
