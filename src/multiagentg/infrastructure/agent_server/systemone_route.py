"""The local `/v1/systemone` route: our auth, the contract and the one ledger.

Capa: infrastructure (2, with the server mount). It registers the handler on the
same app as `/v1/chat/completions`, authenticates it with the same
`_require_bearer` (`_check_bearer_or_401`: loopback, Bearer, the approval
credential's scope and the permission keys), and never with `autenticar_peticion`
or the vendored server's session fallback.

The order of a request is the one the app already has, and this module adds
nothing before it: the 32 MiB body cap (413), then the middleware that
authenticates before the body (401/403), then this handler. Inside it: JSON and
schema (422), the TypeSafe exchange, the success correspondence (a malformed
success is a 502, never a partial 200), the rendering of the answer, and only
then one line in `UsoV1` with `perfil="systemone"`, the response's model and the
two token counts as they came. A failure is never counted, and there is no
second accumulator.
"""

import asyncio

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from multiagentg.application.brain_routing.transport import Usage
from multiagentg.domain.systemone import (
    ErrorDeEsquema,
    validar_peticion,
    validar_respuesta,
)
from multiagentg.infrastructure import systemone

#: The exact error texts of the contract. Nothing else is ever returned: no
#: upstream body, no exception text, no key.
SIN_CLAVE = "TYPESAFE_API_KEY is not configured"
FALLO_TRANSPORTE = "TypeSafe transport or invalid response"

#: The profile name this route's calls are counted under.
PERFIL = "systemone"


def detalle_upstream(estado: int) -> str:
    """The only text of a preserved upstream error: its status."""
    return f"TypeSafe upstream error (HTTP {estado})"


def registrar_ruta(app, token, uso, exigir_auth) -> None:
    """Register the handler once, with `/v1`'s auth and the one accumulator.

    `exigir_auth` is the very `_require_bearer` of `/v1/chat/completions` and
    `uso` the very `UsoV1` of the app: no second credential path and no second
    accounting is created here.
    """

    @app.post("/v1/systemone")
    async def v1_systemone(request: Request):
        exigir_auth(request)
        peticion = _peticion_valida(await _cuerpo(request))
        respuesta = _respuesta_valida(await _consultar(peticion), peticion["questions"])
        # Rendered before it is counted: an answer that cannot leave costs no line.
        salida = JSONResponse(respuesta)
        uso.contar(
            PERFIL,
            respuesta["model"],
            Usage(
                prompt_tokens=respuesta["usage"]["input_tokens"],
                completion_tokens=respuesta["usage"]["output_tokens"],
            ),
            precio=None,
        )
        return salida


async def _cuerpo(request: Request) -> object:
    """The body as JSON, or the 422 of a body that is not."""
    try:
        return await request.json()
    except (ValueError, RecursionError) as exc:
        raise HTTPException(status_code=422, detail="invalid JSON body") from exc


def _peticion_valida(valor: object) -> dict:
    try:
        return validar_peticion(valor)
    except ErrorDeEsquema as exc:
        raise HTTPException(status_code=422, detail=exc.motivos) from exc


async def _consultar(peticion: dict) -> object:
    """The TypeSafe exchange, off the event loop, with every failure mapped.

    The mapping is the contract: a missing key is a local 500, the preserved
    statuses keep their status (and the 429 its `Retry-After`), and everything
    else is the fixed 502.
    """
    try:
        return await asyncio.to_thread(systemone.enviar, peticion)
    except systemone.SinClave as exc:
        raise HTTPException(status_code=500, detail=SIN_CLAVE) from exc
    except systemone.ErrorUpstream as exc:
        cabeceras = (
            {"Retry-After": exc.retry_after}
            if exc.estado == 429 and exc.retry_after is not None
            else None
        )
        raise HTTPException(
            status_code=exc.estado,
            detail=detalle_upstream(exc.estado),
            headers=cabeceras,
        ) from exc
    except systemone.TransporteFallido as exc:
        raise HTTPException(status_code=502, detail=FALLO_TRANSPORTE) from exc


def _respuesta_valida(respuesta: object, preguntas: dict) -> dict:
    try:
        return validar_respuesta(respuesta, preguntas)
    except ErrorDeEsquema as exc:
        raise HTTPException(status_code=502, detail=FALLO_TRANSPORTE) from exc
