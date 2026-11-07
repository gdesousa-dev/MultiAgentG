"""Qué significa cada modo de `hooks.toml` en cada punto del turno (P-043).

Los cuatro hooks (`pre_tool`, `post_tool`, `pre_message`, `post_message`) con sus
tres modos (`allow`, `deny`, `ask`), y la huella que ata una aprobación a la
operación que se aprobó. La decisión del dueño: `ask` nunca vale en un hook
posterior —la acción ya ocurrió y preguntar no la deshace—, así que allí frena
con su motivo en vez de preguntar; en `pre_message` es un 409 con id de decisión,
no un pase.
"""

import pytest

from multiagentg.application.hooks import (
    HOOKS,
    HOOKS_POSTERIORES,
    MODOS,
    Efecto,
    huella_de_operacion,
    sentido_de_hook,
)

MENSAJES = [{"role": "user", "content": "hola"}]


@pytest.mark.parametrize("hook", HOOKS)
@pytest.mark.parametrize("modo", MODOS)
def test_cada_hook_con_cada_modo_tiene_un_sentido_y_lo_explica(hook, modo):
    """«Tests per hook and mode»: ninguno se queda sin lectura."""
    sentido = sentido_de_hook(hook, modo)
    assert sentido.efecto in Efecto
    assert hook in sentido.motivo
    assert modo in sentido.motivo


@pytest.mark.parametrize("modo", ["deny", "ask"])
@pytest.mark.parametrize("hook", HOOKS_POSTERIORES)
def test_un_hook_posterior_nunca_pregunta_ni_autoriza(hook, modo):
    """Un hook posterior corre cuando la acción YA ocurrió: `ask` frena, no pregunta."""
    sentido = sentido_de_hook(hook, modo)
    assert sentido.efecto is Efecto.DETENER
    assert "confirm" not in sentido.motivo


def test_un_hook_posterior_en_ask_no_pide_confirmacion_con_su_id():
    """Lo que no se puede deshacer no se confirma: ninguna confirmación se pide."""
    sentido = sentido_de_hook("post_message", "ask")
    assert sentido.efecto is not Efecto.CONFIRMAR
    assert sentido.efecto is not Efecto.PERMITIR
    assert sentido.efecto is Efecto.DETENER


def test_un_hook_anterior_en_ask_pide_confirmar():
    """Antes de que ocurra sí se puede preguntar: `ask` es confirmar."""
    for hook in ("pre_tool", "pre_message"):
        assert sentido_de_hook(hook, "ask").efecto is Efecto.CONFIRMAR


def test_un_hook_anterior_en_deny_frena():
    for hook in ("pre_tool", "pre_message"):
        assert sentido_de_hook(hook, "deny").efecto is Efecto.DETENER


def test_allow_deja_pasar_en_los_cuatro_hooks():
    for hook in HOOKS:
        assert sentido_de_hook(hook, "allow").efecto is Efecto.PERMITIR


def test_un_modo_que_no_existe_en_un_hook_posterior_frena():
    """`hooks.toml` con un valor inventado: lo que no se entiende, frena."""
    sentido = sentido_de_hook("post_tool", "quizas")
    assert sentido.efecto is Efecto.DETENER


def test_un_modo_que_no_existe_en_un_hook_anterior_pide_confirmar():
    sentido = sentido_de_hook("pre_message", "quizas")
    assert sentido.efecto is Efecto.CONFIRMAR


# La huella: la aprobación vale para una operación y para ninguna otra.


def test_la_misma_operacion_da_la_misma_huella():
    primera = huella_de_operacion("pre_message", MENSAJES, "local")
    assert huella_de_operacion("pre_message", MENSAJES, "local") == primera


def test_cambiar_los_argumentos_cambia_la_huella():
    """Aprobar una operación no aprueba otra: cambian los argumentos, cambia la huella."""
    otros = [{"role": "user", "content": "hola de nuevo"}]
    assert huella_de_operacion("pre_message", MENSAJES) != huella_de_operacion(
        "pre_message", otros
    )


def test_cambiar_la_herramienta_o_el_contexto_cambia_la_huella():
    assert huella_de_operacion("pre_tool", MENSAJES) != huella_de_operacion(
        "pre_message", MENSAJES
    )
    assert huella_de_operacion("pre_message", MENSAJES, "local") != huella_de_operacion(
        "pre_message", MENSAJES, "remoto"
    )


def test_la_huella_no_depende_del_orden_de_las_claves():
    """El hash es estable: el mismo argumento escrito en otro orden es la misma operación."""
    assert huella_de_operacion("pre_message", {"a": 1, "b": 2}) == huella_de_operacion(
        "pre_message", {"b": 2, "a": 1}
    )


def test_la_huella_es_corta_y_no_es_el_argumento():
    huella = huella_de_operacion("pre_message", MENSAJES)
    assert len(huella) <= 64
    assert "hola" not in huella
