"""A skill's inline `!`cmd`` keeps its shell, and the gate decides it (PC-08).

The owner's decision of 2026-11-07 (spec 003 r2) forbids replacing
``shell=True`` mechanically: nothing is substituted until the measurement says
what the shell is really needed for. The measurement is in
`docs/specs/003-product-parity/spec.md`; these tests are its two halves, so that
neither half can be broken later without a red gate:

- the shell stays, because a skill may compose commands (this module runs the
  vendored `execute.py` unmodified, from its file, and a pipeline and a
  redirection still produce their output);
- the gate decides each of those commands, because `gate_superficies` wraps
  `_execute_inline_command` before the vendor ever builds the process.

Nothing here touches `vendor/`: the file is read, not written, which is why the
loading pattern follows `test_vendor_entorno.py` (two stub modules, no full SDK
import). The end-to-end proof with a live server is `test_vendor_superficies.py`.
"""

import importlib.util
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from multiagentg.infrastructure.agent_server import gate_superficies

RAIZ = Path(__file__).resolve().parents[2]
EJECUTA = RAIZ / "vendor" / "openhands" / "sdk" / "skills" / "execute.py"

# A pipeline a skill author would write. Both stages run the interpreter that the
# gates run, so the test needs nothing else on PATH and behaves the same on
# cmd.exe and /bin/sh; the point is that there IS a pipe: without a shell the
# second stage would receive the two command lines as its own arguments.
PRIMERA = "python -c \"print('uno')\""
SEGUNDA = (
    "python -c \"import sys; print(sys.stdin.read().strip().replace('uno', 'dos'))\""
)
TUBERIA = f"{PRIMERA} | {SEGUNDA}"
# A redirection, the other shape no argv list can express.
REDIRECCION = "echo hola > salida.txt"


@pytest.fixture
def modulo(monkeypatch):
    """The vendored `execute.py`, read from its file with its two imports stubbed."""
    monkeypatch.setitem(sys.modules, "openhands", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "openhands.sdk", SimpleNamespace())
    monkeypatch.setitem(
        sys.modules,
        "openhands.sdk.logger",
        SimpleNamespace(get_logger=logging.getLogger),
    )
    spec = importlib.util.spec_from_file_location(
        "_skills_execute_bajo_prueba", EJECUTA
    )
    assert spec is not None and spec.loader is not None
    cargado = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cargado)
    return cargado


@pytest.fixture
def estado(tmp_path, monkeypatch):
    """A state directory of its own, so the decision is not the machine's."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def _modo(estado, permiso):
    (estado / "prefs.toml").write_text(
        f'[agent]\nmode = "build"\npermission = "{permiso}"\n', encoding="utf-8"
    )


def test_un_comando_de_skill_con_tuberia_sigue_dando_su_salida(modulo, tmp_path):
    """The pipeline survives: the second stage reads the first stage's output."""
    texto = modulo.render_content_with_commands(f"!`{TUBERIA}`", tmp_path)
    assert texto == "dos", texto


def test_un_comando_de_skill_con_redireccion_sigue_escribiendo(modulo, tmp_path):
    """The redirection survives: the shell, not argv, creates the file."""
    salida = tmp_path / "salida.txt"
    texto = modulo.render_content_with_commands(f"!`{REDIRECCION}`", tmp_path)
    assert salida.exists(), texto
    assert salida.read_text(encoding="utf-8").strip() == "hola"


def test_una_lanza_y_un_bloque_de_codigo_no_se_ejecutan(modulo, tmp_path):
    """The vendor's own protections: escaped text and fenced blocks stay literal."""
    texto = modulo.render_content_with_commands(
        "\\!`echo escapado`\n```\n!`echo no-se-ejecuta`\n```", tmp_path
    )
    assert texto == "!`echo escapado`\n```\n!`echo no-se-ejecuta`\n```", texto


def test_con_bypass_una_tuberia_de_skill_si_corre(modulo, estado, tmp_path):
    """The gate lets the same pipeline through in bypass, shell included."""
    _modo(estado, "bypass")
    gate_superficies._envolver_skills(modulo)
    texto = modulo.render_content_with_commands(f"!`{TUBERIA}`", tmp_path)
    assert texto == "dos", texto


def test_con_preguntar_un_comando_de_skill_no_se_lanza(modulo, estado, tmp_path):
    """With `preguntar` (the default) the gate stops it and nothing is written."""
    salida = tmp_path / "salida.txt"
    gate_superficies._envolver_skills(modulo)
    texto = modulo.render_content_with_commands(f"!`{REDIRECCION}`", tmp_path)
    assert not salida.exists()
    assert "no ejecutado por la puerta" in texto
    assert "requiere_confirmacion" in texto


def test_una_regla_deny_frena_un_comando_de_skill_tambien_con_bypass(
    modulo, estado, tmp_path
):
    """A deny rule holds even where the gate would not ask: `del` never runs."""
    salida = tmp_path / "salida.txt"
    salida.write_text("hola", encoding="utf-8")
    _modo(estado, "bypass")
    gate_superficies._envolver_skills(modulo)
    texto = modulo.render_content_with_commands(f"!`del {salida}`", tmp_path)
    assert "comando_denegado" in texto
    assert salida.exists()


def test_la_puerta_se_engancha_una_sola_vez(modulo):
    gate_superficies._envolver_skills(modulo)
    primera = modulo._execute_inline_command
    gate_superficies._envolver_skills(modulo)
    assert modulo._execute_inline_command is primera
