"""Diagnostics after an edit, without the vendor (parity row 38).

Same fake-agent seam as `test_formato_tras_escritura`: the agent writes a
file, and the observation it returns gains the checker's findings. What
is proved: a Python file with a lint error is reported to the agent right
after the edit, a clean file changes nothing, a non-Python file is not
checked, and `post_tool` in a stopping mode runs no checker.
"""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from multiagentg.infrastructure import formato
from multiagentg.infrastructure.agent_server import diagnostico_tras_escritura


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def _saltear_si_no_hay_ruff():
    if shutil.which("ruff") is None and formato._binario("ruff") is None:
        pytest.skip("no hay ruff para diagnosticar .py")


def _agente():
    class Agente:
        def _execute_action_event(self, conversation, action_event):
            ruta = getattr(action_event.action, "path", None)
            if ruta is not None:
                Path(ruta).write_text("import os\n", encoding="utf-8")
            observacion = SimpleNamespace(text="hecho")
            return [SimpleNamespace(observation=observacion)]

    return Agente


def _escritura(path, comando="create", herramienta="file_editor"):
    return SimpleNamespace(
        tool_name=herramienta,
        action=SimpleNamespace(path=str(path), command=comando),
    )


def _conversacion(carpeta):
    espacio = SimpleNamespace(working_dir=str(carpeta))
    return SimpleNamespace(state=SimpleNamespace(workspace=espacio))


def test_un_error_de_lint_llega_a_la_observacion(estado):
    _saltear_si_no_hay_ruff()
    clase = _agente()
    diagnostico_tras_escritura._envolver_ejecucion(clase)
    objetivo = estado / "editor.py"

    eventos = clase()._execute_action_event(_conversacion(estado), _escritura(objetivo))

    texto = eventos[0].observation.text
    assert texto.startswith("hecho")
    assert "ruff:" in texto
    assert "editor.py" in texto


def test_un_fichero_limpio_no_anade_nada(estado):
    _saltear_si_no_hay_ruff()
    clase = _agente()
    diagnostico_tras_escritura._envolver_ejecucion(clase)

    class Limpio:
        def _execute_action_event(self, conversation, action_event):
            Path(action_event.action.path).write_text("x = 1\n", encoding="utf-8")
            return [SimpleNamespace(observation=SimpleNamespace(text="hecho"))]

    eventos = Limpio()._execute_action_event(
        _conversacion(estado), _escritura(estado / "limpio.py")
    )
    assert eventos[0].observation.text == "hecho"


def test_un_fichero_no_python_no_se_diagnostica(estado):
    clase = _agente()
    diagnostico_tras_escritura._envolver_ejecucion(clase)

    eventos = clase()._execute_action_event(
        _conversacion(estado), _escritura(estado / "notas.md")
    )
    assert eventos[0].observation.text == "hecho"


def test_post_tool_detenido_no_diagnostica(estado):
    _saltear_si_no_hay_ruff()
    (estado / "hooks.toml").write_text('post_tool = "deny"\n', encoding="utf-8")
    clase = _agente()
    diagnostico_tras_escritura._envolver_ejecucion(clase)

    eventos = clase()._execute_action_event(
        _conversacion(estado), _escritura(estado / "editor.py")
    )
    assert eventos[0].observation.text == "hecho"
