"""The system's rules next to an agent's definition hold for every spelling of a path.

The definition here allows everything in `bypass`, so whatever stops an action is
the system's list, and it has to stop it however the file is named.
"""

from pathlib import Path

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
    decidir_herramienta,
)
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import Regla

CONTEXT = ContextoDePuerta(
    permiso=PermissionMode.BYPASS,
    reglas=(Regla("edit", "*", "allow"), Regla("read", "*", "allow")),
    reglas_del_sistema=(
        Regla("edit", "locked.txt", "deny"),
        Regla("read", "sealed.txt", "deny"),
        Regla("edit", "./keep/*", "ask"),
    ),
)


@pytest.mark.parametrize(
    ("tool", "path", "expected"),
    [
        ("edit", "./locked.txt", Accion.DENEGAR),
        ("edit", "sub/../locked.txt", Accion.DENEGAR),
        ("edit", ".\\locked.txt", Accion.DENEGAR),
        ("edit", "locked.txt.", Accion.DENEGAR),
        ("edit", "locked.txt ", Accion.DENEGAR),
        ("edit", "locked.txt::$DATA", Accion.DENEGAR),
        ("read", "sealed.txt.", Accion.DENEGAR),
        ("edit", "sub/../keep/a", Accion.CONFIRMAR),
        ("edit", "keep\\a", Accion.CONFIRMAR),
        ("edit", "free.txt", Accion.PERMITIR),
    ],
)
def test_a_file_tool(tool: str, path: str, expected: Accion, tmp_path: Path) -> None:
    decision = decidir_herramienta(
        solo_lectura=tool == "read",
        riesgo=SecurityRisk.MEDIUM,
        contexto=CONTEXT,
        recurso=(tool, path),
        cwd=str(tmp_path),
    )

    assert decision.accion is expected, decision.motivo


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("echo x > ./locked.txt", Accion.DENEGAR),
        ("cat sub/../sealed.txt", Accion.DENEGAR),
        ("rm sub/../keep/a", Accion.CONFIRMAR),
        ("cat free.txt", Accion.PERMITIR),
    ],
)
def test_a_command(command: str, expected: Accion, tmp_path: Path) -> None:
    decision = decidir_comando(command, CONTEXT, str(tmp_path))

    assert decision.accion is expected, decision.motivo
