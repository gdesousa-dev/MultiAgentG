"""La puerta que pregunta antes de tocar (P-004).

C6 talló la escala (`SecurityRisk`) y las políticas (`AlwaysConfirm`,
`NeverConfirm`, `ConfirmRisky`) y dejó sin sitio su tercer criterio de
aceptación: «se conecta con `CodePrompt` del slice 1, pregunta solo si toca». Las
políticas contestaban un `bool` y nadie lo consultaba, así que el `bool` no se
convertía en nada.

Aquí está ese nada, en su tamaño justo: una función que recibe la política, el
riesgo y el comando que se quiere despachar, y devuelve el `CodePrompt` con la
pregunta pendiente —o `None` cuando no hay que preguntar—. No ejecuta, no lee la
respuesta ni toca el transporte: el `status` lo mueve quien recoja la contestación.

Es un módulo **nuestro**, no un corte: en el componente la pregunta la hacía `rich`
en la terminal y eso se quedó fuera del dominio al cerrar C6.
"""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.application.confirmation import PROMPT_KIND, confirmation_prompt
from multiagentg.domain.models import CodePrompt
from multiagentg.domain.risk import (
    AlwaysConfirm,
    ConfirmRisky,
    NeverConfirm,
    SecurityRisk,
)

REPO = Path(__file__).resolve().parents[2]
MODULO = REPO / "src" / "multiagentg" / "application" / "confirmation.py"


def _pregunta(policy, risk, **extra):
    kwargs = {
        "policy": policy,
        "risk": risk,
        "command": "git push origin main",
        "session_id": "ses-1",
        "generation": "7",
        "request_id": "req-1",
    }
    kwargs.update(extra)
    return confirmation_prompt(**kwargs)


def test_pregunta_cuando_el_riesgo_pasa_el_umbral() -> None:
    """`ConfirmRisky(threshold=MEDIUM)` con un `HIGH` montan el prompt, en pendiente."""
    prompt = _pregunta(ConfirmRisky(threshold=SecurityRisk.MEDIUM), SecurityRisk.HIGH)
    assert isinstance(prompt, CodePrompt)
    assert prompt.kind == PROMPT_KIND == "confirm"
    assert prompt.status == "pending"
    assert prompt.session_id == "ses-1"
    assert prompt.generation == "7"
    assert prompt.request_id == "req-1"
    assert prompt.form["command"] == "git push origin main"
    # El valor tal y como lo deletrea la escala del dominio: mayúsculas, porque es
    # el `StrEnum` del componente, no una convención nuestra que la puerta pueda
    # reescribir a su gusto (esto viaja al frontend).
    assert prompt.form["risk"] == "HIGH"
    assert prompt.form["description"] == SecurityRisk.HIGH.description
    assert set(prompt.form["choices"]) == {"approve", "reject"}


def test_no_pregunta_cuando_no_toca() -> None:
    """El criterio literal de P-004: con `LOW` no se crea prompt alguno."""
    assert (
        _pregunta(ConfirmRisky(threshold=SecurityRisk.MEDIUM), SecurityRisk.LOW) is None
    )


def test_el_umbral_incluye_su_propio_nivel() -> None:
    """`threshold=HIGH` con `HIGH` **sí** pregunta: la comparación es reflexiva.

    Lo decidió así el componente (`is_riskier(umbral)`, no `>` a secas) y C6 lo copió
    tal cual: con el umbral en lo máximo, lo máximo también se confirma. Queda
    clavado porque el nombre del método sugiere lo contrario y «optimizarlo» sería
    inventarse una política desde la puerta.
    """
    assert (
        _pregunta(ConfirmRisky(threshold=SecurityRisk.HIGH), SecurityRisk.HIGH)
        is not None
    )


def test_umbral_y_politica_mandan_la_misma_cosita() -> None:
    """La puerta no decide: reenvía. Si la política dice 5 veces que sí, 5 prompts.

    Es lo que hace segura la consulta dentro de un bucle: se puede preguntar
    cuantas veces haga falta sin que preguntar cambie el estado de nada.
    """
    policy = AlwaysConfirm()
    primeros = [_pregunta(policy, SecurityRisk.LOW) for _ in range(5)]
    assert all(isinstance(p, CodePrompt) for p in primeros)
    assert len({p.id for p in primeros}) == 5, "cada pregunta es un registro nuevo"
    assert policy.model_dump() == AlwaysConfirm().model_dump()


def test_nunca_preguntar_sigue_sin_preguntar_aun_con_lo_mas_peligroso() -> None:
    """`NeverConfirm` con `HIGH`: `None`. La puerta no añade criterio propio."""
    assert _pregunta(NeverConfirm(), SecurityRisk.HIGH) is None


def test_unknown_es_consultado_como_lo_conservador() -> None:
    """El riesgo sin clasificar se comporta como C6 lo decidió, no como aquí invente.

    `ConfirmRisky` tiene `confirm_unknown=True` por defecto: la puerta lo respeta
    y pregunta, con el valor `unknown` escrito en el formulario para que quien
    conteste sepa que está decidiendo a ciegas.
    """
    prompt = _pregunta(ConfirmRisky(threshold=SecurityRisk.HIGH), SecurityRisk.UNKNOWN)
    assert prompt is not None and prompt.form["risk"] == "UNKNOWN"
    callada = ConfirmRisky(threshold=SecurityRisk.HIGH, confirm_unknown=False)
    assert _pregunta(callada, SecurityRisk.UNKNOWN) is None


def test_los_campos_obligatorios_viajan_intactos() -> None:
    """`request_id` puede ser cadena o entero: el modelo del slice 1 lo permite."""
    for rid in ("req-9", 9):
        prompt = _pregunta(AlwaysConfirm(), SecurityRisk.MEDIUM, request_id=rid)
        assert prompt.request_id == rid
    # Un campo que no existe en `CodePrompt` no se cuela: el modelo es `forbid`.
    # La clave va en un `dict` para que `ty` no la vea como argumento estático —es
    # un error *querido* por el test, y el checker de CI revisa también `tests/`:
    # dejarle un `unknown-argument` en rojo sería engañar al banco de pruebas.
    extras = {"detalle": "no existe"}
    with pytest.raises(TypeError):
        confirmation_prompt(
            policy=AlwaysConfirm(),
            risk=SecurityRisk.LOW,
            command="x",
            session_id="s",
            generation="1",
            request_id="r",
            **extras,
        )


# ---------------------------------------------------------------- el corte


def test_la_puerta_vive_en_aplicacion_y_solo_mira_al_dominio() -> None:
    """R3: aplicación importa dominio, y aquí ni siquiera eso pasa de dos paquetes.

    Se comprueba por AST, no por convención: si mañana alguien mete
    `import subprocess` para «ejecutar lo aprobado», la capa se rompe en silencio y
    el registro de capas no lo ve (mira imports de `src/`, no el cuerpo).
    """
    arbol = ast.parse(MODULO.read_text(encoding="utf-8"))
    importados: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            importados.update(alias.name for alias in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            importados.add(nodo.module)
    assert importados <= {"multiagentg.domain.models", "multiagentg.domain.risk"}, (
        importados
    )
    assert not any(
        "application" in m or "infrastructure" in m or "presentation" in m
        for m in importados
    )


def test_el_registro_de_capas_lo_acepta() -> None:
    """La prueba de fuego: `mag capas --check` sigue diciendo que R1..R6 se cumplen."""
    resultado = subprocess.run(
        [sys.executable, "-m", "multiagentg.presentation.cli", "capas", "--check"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(REPO),
        env={"PYTHONPATH": str(REPO / "src"), "PATH": "/usr/bin:/bin"},
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "R1..R6" in resultado.stdout
