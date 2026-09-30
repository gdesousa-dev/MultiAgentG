"""Entorno shell para hijos: hereda el PATH del usuario (Windows)."""

import os

from multiagentg.infrastructure.shell_env import entorno_hijo


def test_trae_path_siempre():
    env = entorno_hijo({})
    assert "PATH" in env or "Path" in env


def test_extra_pisa_y_base_no_se_pierde():
    env = entorno_hijo({"MAG_X": "1"})
    assert env["MAG_X"] == "1"
    assert "PATH" in env or "Path" in env
    assert os.environ.get("MAG_X") is None
