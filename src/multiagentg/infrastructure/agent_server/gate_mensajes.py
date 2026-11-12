"""Los hooks de mensaje en las conversaciones del servidor vendido (P-043).

Los mensajes de un usuario llegan a una conversación por un único sitio:
`EventService.send_message`. Lo llaman la ruta REST de eventos
(`/api/conversations/{id}/events`), el socket de la interfaz, el de sesión, la
ruta OpenAI-compatible `/v1` del vendor, el arranque de la conversación y
también las ACP: da igual la integración, todas acaban en ese método. Por eso el
enganche cuelga de ahí y no de cada ruta, y por eso la política es la misma para
todas.

Qué se corta, y cuándo:

- `pre_message` antes de que el mensaje salga hacia el agente. `deny` → 403,
  `ask` → 409 con el id de su confirmación (la misma maquinaria y la misma
  caducidad de cinco minutos que la ruta bash) y nada se ejecuta antes de que la
  aprueben. Aprobada la operación, el mismo mensaje pasa una vez; con otros
  argumentos hace falta otra.
- `post_message` cuando la respuesta ya se recibió. La acción ya ocurrió, así
  que no se pregunta ni se autoriza nada: `deny` y `ask` detienen la entrega con
  su motivo (403), que es lo único que todavía se puede hacer.

Sin nadie delante no hay a quién preguntar: `ask` frena, nunca deja pasar.
"""

import functools

from multiagentg.application.hooks import (
    Efecto,
    huella_de_operacion,
    sentido_de_hook,
)
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    CONFIRMACIONES,
    ORIGEN_MENSAJE,
    EjecucionNoAutorizada,
    marcar_conversacion_viva,
    modo_de_hook,
)

_MARCA = "_mag_puerta_de_mensajes"


def _argumentos(message) -> str:
    """El texto del mensaje, para la huella de la operación.

    El contenido puede venir en bloques (lo que manda la ruta OpenAI-compatible)
    o en texto suelto (una conversación ACP); lo que se firma es el texto, no la
    forma en que llegó.
    """
    contenido = getattr(message, "content", None)
    if isinstance(contenido, str):
        return contenido
    if isinstance(contenido, list | tuple):
        return "\n".join(
            str(getattr(bloque, "text", bloque) or "") for bloque in contenido
        )
    return str(contenido)


def _contexto(servicio) -> str:
    """La conversación, para que una aprobación no valga en otra."""
    almacenada = getattr(servicio, "stored", None)
    return str(getattr(almacenada, "id", "") or "")


def _espacio(servicio) -> str:
    """El directorio de trabajo de la conversación, si se sabe.

    No cambia la decisión de nada: es lo que la sesión guarda para poder contar
    dónde estaba el usuario (P-118).
    """
    almacenada = getattr(servicio, "stored", None)
    espacio = getattr(almacenada, "workspace", None)
    return str(getattr(espacio, "working_dir", "") or "")


def revisar_pre_mensaje(message, contexto: str = "", confirmaciones=None) -> None:
    """`pre_message` sobre el mensaje: pasar, 403 o 409 sin haberlo enviado."""
    sentido = sentido_de_hook("pre_message", modo_de_hook("pre_message"))
    if sentido.efecto is Efecto.PERMITIR:
        return
    if sentido.efecto is Efecto.DETENER:
        raise EjecucionNoAutorizada(
            403,
            {
                "error": "mensaje_denegado",
                "hook": "pre_message",
                "motivo": sentido.motivo,
            },
        )
    operacion = huella_de_operacion("pre_message", _argumentos(message), contexto)
    confirmaciones = confirmaciones if confirmaciones is not None else CONFIRMACIONES
    if confirmaciones.consumir_operacion(operacion):
        return
    clave = confirmaciones.pedir_operacion(
        operacion,
        origen=ORIGEN_MENSAJE,
        contexto=contexto,
        detalle={"hook": "pre_message", "motivo": sentido.motivo},
    )
    raise EjecucionNoAutorizada(
        409,
        {
            "error": "requiere_confirmacion",
            "hook": "pre_message",
            "confirmacion": clave,
            "origen": ORIGEN_MENSAJE,
            "huella": operacion,
            "motivo": sentido.motivo,
            "confirmar": {"metodo": "POST", "ruta": f"/api/confirmaciones/{clave}"},
        },
    )


def revisar_post_mensaje() -> None:
    """`post_message` cuando la respuesta ya llegó: entregarla o detenerla.

    Detener no deshace nada: el mensaje salió y la respuesta se generó. Es lo
    único que queda por hacer, y lleva su motivo.
    """
    sentido = sentido_de_hook("post_message", modo_de_hook("post_message"))
    if sentido.efecto is Efecto.DETENER:
        raise EjecucionNoAutorizada(
            403,
            {
                "error": "respuesta_detenida",
                "hook": "post_message",
                "motivo": sentido.motivo,
            },
        )


def _envolver_mensajes(modulo) -> None:
    """`EventService.send_message` pasa por los hooks de mensaje (idempotente)."""
    original = modulo.EventService.send_message
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    async def send_message(self, message, run=False, _from_goal_loop=False):
        conversacion, espacio = _contexto(self), _espacio(self)
        revisar_pre_mensaje(message, conversacion)
        resultado = await original(self, message, run, _from_goal_loop)
        # El mensaje entró: esta es la conversación en la que está el usuario
        # (P-118). Se marca después, no antes, para que una que la puerta
        # rechazó no se convierta en la sesión.
        marcar_conversacion_viva(conversacion, espacio)
        if run:
            # Con `run` el turno se ejecuta: la respuesta ya se recibió y
            # `post_message` puede detener su entrega. Sin él solo se añade el
            # mensaje, y no hay respuesta que revisar.
            revisar_post_mensaje()
        return resultado

    setattr(send_message, _MARCA, True)
    modulo.EventService.send_message = send_message


def instalar_gate_mensajes() -> None:
    """Engancha los hooks de mensaje en el servidor vendido.

    Se llama una vez desde `instalar_gate_ejecucion`, con el vendor ya
    importado. Es idempotente.
    """
    import importlib

    _envolver_mensajes(importlib.import_module("openhands.agent_server.event_service"))
