"""The automations as the canvas manages them: mag's own surface over the service (P-103).

What the canvas already has is the vendored service's own surface (`/api/automation`,
mounted by `infrastructure/automatizaciones/servicio.py`), and what that surface
cannot say is anything the product owns: which of the brains of `brains.toml` an
automation runs with, which of that brain's active models it names, and what the
state directory declares about it. Those are mag's facts, and they live in mag's
files, so the canvas had to read them from the state folder by hand.

This module adds the missing half, and only the missing half:

- `GET /api/automatizaciones` lists what the product declares, with the brains an
  automation may name, read from `brains.toml` (the same registry `mag_api` uses
  for the agents of P-125);
- `POST /api/automatizaciones` creates one **through the service's own routes**,
  by loopback, with the session token — the same way the executor interrupts a
  run's conversation (`ejecutor.py`) — and writes the projection row the state
  directory keeps;
- `PATCH` and `DELETE` edit and delete it the same way.

There is no second engine and no second store here: the automation record, its
trigger, its runs and its caps stay in the service, and the projection in
`automatizaciones.toml` carries the product-side facts (id, name, brain, model),
written with the same helpers every other state file uses.

Two things are refused before anything is written, in one place each:

- a brain that `brains.toml` does not declare, or a model that is not one of that
  brain's active ones, is refused with its reason — the same registry check
  `mag_api._definicion_valida` does for agents (P-125), so an automation cannot
  name a brain that does not answer;
- a draft carrying a credential is refused with the kind of credential
  `domain.secretos.hallazgos` saw, never the credential itself, and nothing of the
  sort is ever written or echoed back.

**Hook point.** The mount calls `registrar_rutas` from
`infrastructure/agent_server/agent_server.py`, in `_registrar_rutas_propias`, next
to the registration of P-113's export/import and P-127's references. It does not
hang by itself: `tests/multiagentg/test_vendor_automatizaciones.py` walks that
cable on the app the product mounts, so a deleted call is not silent.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path

from multiagentg.domain.brain import modelos_activos
from multiagentg.domain.secretos import hallazgos

#: Prefix of the routes this module hangs. It is ours, never the service's: the
#: service keeps `/api/automation` and its own contract.
PREFIJO = "/api/automatizaciones"
#: The state file with the projection: the product-side facts of each automation.
NOMBRE = "automatizaciones.toml"
#: How many rows the projection keeps. The service caps the active ones itself
#: (`config.Topes.automatizaciones_activas`); this is the file, not the engine.
MAXIMO = 500
#: The fields a projection row declares, in the order they are written.
CAMPOS = ("id", "name", "brain", "model")


class SuperficieError(ValueError):
    """A draft the product refuses, with the reason the canvas shows."""


def _texto(valor, campo: str, *, maximo: int = 200) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise SuperficieError(f"{campo} debe ser texto no vacío")
    texto = valor.strip()
    if len(texto) > maximo:
        raise SuperficieError(f"{campo} pasa de {maximo} caracteres")
    return texto


def _rechazar_secretos(valor: str, donde: str) -> None:
    """A credential in a draft is refused by its kind, never by its content."""
    vistos = hallazgos(valor)
    if vistos:
        raise SuperficieError(
            f"{donde} lleva algo que parece {vistos[0]}: las credenciales van al "
            "almacén protegido, nunca a una automatización ni a su fichero"
        )


def cerebros_de_estado(carpeta: Path) -> list[dict[str, object]]:
    """The brains `brains.toml` declares, with the models each one may run.

    Read from the registry the product already has
    (`infrastructure/brain_profiles/profiles.py`), the same one `mag_api` consults
    for the agents of P-125: a brain that does not answer is not offered, and the
    model list is the profile's active one (`domain.brain.modelos_activos`), which
    is what the agent actually runs with.
    """
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
    )

    try:
        almacen = load_brain_profiles(carpeta)
    except BrainProfilesError:
        return []
    salida: list[dict[str, object]] = []
    for nombre, perfil in sorted(almacen.profiles.items()):
        salida.append(
            {
                "name": nombre,
                "modelos": list(modelos_activos(perfil)),
                "kind": getattr(perfil, "kind", None),
            }
        )
    return salida


def _modelos_de(cerebro: dict[str, object]) -> list[str]:
    """The models a declared brain may run with, as text."""
    crudos = cerebro.get("modelos")
    return [m for m in crudos if isinstance(m, str)] if isinstance(crudos, list) else []


def _cerebro_valido(fila, cerebros: list[dict[str, object]]) -> tuple[str, str]:
    """The (brain, model) a row names, checked against the declared registry."""
    disponibles = {c["name"]: c for c in cerebros if isinstance(c["name"], str)}
    cerebro = _texto(fila.get("brain", ""), "brain", maximo=64)
    if cerebro not in disponibles:
        raise SuperficieError(
            f"el cerebro {cerebro!r} no está declarado en brains.toml"
        )
    modelo = fila.get("model") or ""
    if modelo:
        modelo = _texto(modelo, "model", maximo=64)
        activos = _modelos_de(disponibles[cerebro])
        if modelo not in activos:
            raise SuperficieError(
                f"el modelo {modelo!r} no es un modelo activo del cerebro {cerebro!r}"
            )
    return cerebro, str(modelo)


def fila_valida(fila, cerebros: list[dict[str, object]]) -> dict[str, str]:
    """A raw table of the projection, validated and reduced to what it declares."""
    if not isinstance(fila, dict):
        raise SuperficieError("cada automatización debe ser tabla")
    cerebro, modelo = _cerebro_valido(fila, cerebros)
    return {
        "id": _texto(fila.get("id", ""), "id", maximo=64),
        "name": _texto(fila.get("name", ""), "name", maximo=200),
        "brain": cerebro,
        "model": modelo,
    }


def leer(carpeta: Path, leer_toml: Callable) -> list[dict[str, str]]:
    """The projection rows, each validated; a malformed file says why."""
    doc = leer_toml(carpeta / NOMBRE, {})
    crudas = doc.get("automatizaciones", None)
    if crudas is None:
        return []
    if not isinstance(crudas, list | tuple):
        raise SuperficieError("automatizaciones debe ser una lista de tablas")
    return [fila_valida(fila, cerebros_de_estado(carpeta)) for fila in crudas]


def escribir(
    filas: list[dict[str, str]],
    carpeta: Path,
    leer_toml: Callable,
    guardar_toml: Callable,
) -> list[dict[str, str]]:
    """Write the projection with the same helpers every other state file uses.

    `leer_toml` and `guardar_toml` are `mag_api`'s own, given by the mount: this
    package hangs from `agent_server`, so importing it back would close a cycle
    between components (R5 of `mag capas`). The document is rewritten whole, so a
    row cannot survive without its brain.
    """
    import tomlkit

    if len(filas) > MAXIMO:
        raise SuperficieError(
            f"el fichero llevaría {len(filas)} automatizaciones y el tope es {MAXIMO}"
        )
    doc = leer_toml(carpeta / NOMBRE, {})
    lista = tomlkit.aot()
    for fila in filas:
        tabla = tomlkit.table()
        for campo in CAMPOS:
            if fila.get(campo):
                tabla[campo] = fila[campo]
        lista.append(tabla)
    doc["automatizaciones"] = lista
    guardar_toml(carpeta / NOMBRE, doc)
    return leer(carpeta, leer_toml)


def _servicio(request) -> str:
    """The service's own URL, or a refusal when it is not mounted.

    The address is on `app.state`, written by the service when it starts
    (`servicio.py`): it is the same server, on the same port, with the same token
    —there is no sidecar here.
    """
    from fastapi import HTTPException

    url = getattr(request.app.state, "automatizaciones_url", None)
    if not isinstance(url, str) or not url:
        raise HTTPException(
            status_code=503,
            detail="El servicio de automatizaciones no está montado en este servidor",
        )
    return url


def _llamar(request, url: str, token: str, metodo: str, ruta: str, cuerpo=None):
    """One call to the service's own routes, by loopback, with its own token.

    The product talks to itself the way the executor does (`ejecutor.py`): the
    service is the engine, and this is its public contract. No second store and
    no second validation: whatever the service refuses is refused here too, with
    its reason.
    """
    import httpx

    parametros: dict = {"timeout": 30.0}
    if cuerpo is not None:
        parametros["json"] = cuerpo
    with httpx.Client(
        base_url=url,
        headers={"X-Session-API-Key": token, "Accept": "application/json"},
    ) as cliente:
        respuesta = cliente.request(metodo, ruta, **parametros)
    if respuesta.status_code >= 400:
        detalle = ""
        try:
            detalle = str(respuesta.json().get("detail", ""))[:300]
        except ValueError:
            detalle = respuesta.text[:300]
        raise SuperficieError(
            f"el servicio de automatizaciones respondió {respuesta.status_code}"
            + (f": {detalle}" if detalle else "")
        )
    if respuesta.status_code == 204 or not respuesta.content:
        return {}
    return respuesta.json()


def _fila_de(filas: list[dict[str, str]], identificador: str) -> dict[str, str]:
    fila = next((f for f in filas if f["id"] == identificador), None)
    if fila is None:
        raise SuperficieError(
            f"la automatización {identificador!r} no está declarada en {NOMBRE}"
        )
    return fila


def estado(request, token: str, carpeta: Path, leer_toml: Callable) -> dict:
    """What the canvas reads before drawing anything: on, brains and rows."""
    desde = _servicio(request)
    capacidades = _llamar(
        request, desde, token, "GET", "/api/automation/v1/capabilities"
    )
    return {
        "on": True,
        "cerebros": cerebros_de_estado(carpeta),
        "automatizaciones": leer(carpeta, leer_toml),
        "capacidades": capacidades,
    }


def crear(
    request,
    token: str,
    carpeta: Path,
    leer_toml: Callable,
    guardar_toml: Callable,
    cuerpo: object,
) -> dict:
    """Create an automation through the service, and declare what mag knows of it."""
    desde = _servicio(request)
    if not isinstance(cuerpo, dict):
        raise SuperficieError("body debe ser objeto")
    cerebros = cerebros_de_estado(carpeta)
    nombre = _texto(cuerpo.get("name", ""), "name", maximo=200)
    prompt = _texto(cuerpo.get("prompt", ""), "prompt", maximo=20000)
    programa = _texto(cuerpo.get("programa", ""), "programa", maximo=64)
    zona = _texto(cuerpo.get("zona") or "UTC", "zona", maximo=64)
    cerebro, modelo = _cerebro_valido(cuerpo, cerebros)
    _rechazar_secretos(prompt, "el prompt")
    _rechazar_secretos(programa, "el programa")
    filas = leer(carpeta, leer_toml)
    if any(f["name"] == nombre for f in filas):
        raise SuperficieError(f"ya hay una automatización llamada {nombre!r}")
    peticion: dict[str, object] = {
        "name": nombre,
        "prompt": prompt,
        "trigger": {"type": "cron", "schedule": programa, "timezone": zona},
    }
    if modelo:
        peticion["model"] = modelo
    creada = _llamar(
        request, desde, token, "POST", "/api/automation/v1/preset/prompt", peticion
    )
    identificador = str(creada.get("id", ""))
    if not identificador:
        raise SuperficieError("el servicio no devolvió el id de la automatización")
    filas.append(
        {"id": identificador, "name": nombre, "brain": cerebro, "model": modelo}
    )
    escribir(filas, carpeta, leer_toml, guardar_toml)
    return {"automatizacion": _fila_de(filas, identificador)}


def editar(
    request,
    token: str,
    carpeta: Path,
    leer_toml: Callable,
    guardar_toml: Callable,
    identificador: str,
    cuerpo: object,
) -> dict:
    """Edit what the canvas may edit: name, prompt, programme and brain."""
    desde = _servicio(request)
    if not isinstance(cuerpo, dict):
        raise SuperficieError("body debe ser objeto")
    cerebros = cerebros_de_estado(carpeta)
    filas = leer(carpeta, leer_toml)
    _fila_de(filas, identificador)
    parche: dict[str, object] = {}
    proyeccion: dict[str, str] = {}
    if "name" in cuerpo:
        proyeccion["name"] = _texto(cuerpo["name"], "name", maximo=200)
        parche["name"] = proyeccion["name"]
    if "prompt" in cuerpo:
        prompt = _texto(cuerpo["prompt"], "prompt", maximo=20000)
        _rechazar_secretos(prompt, "el prompt")
        parche["prompt"] = prompt
    if "programa" in cuerpo or "zona" in cuerpo:
        registro = _llamar(
            request, desde, token, "GET", f"/api/automation/v1/{identificador}"
        )
        trigger = registro.get("trigger") or {}
        programa = _texto(
            cuerpo.get("programa") or trigger.get("schedule", ""),
            "programa",
            maximo=64,
        )
        zona = _texto(
            cuerpo.get("zona") or trigger.get("timezone") or "UTC", "zona", maximo=64
        )
        _rechazar_secretos(programa, "el programa")
        parche["trigger"] = {"type": "cron", "schedule": programa, "timezone": zona}
    if "brain" in cuerpo or "model" in cuerpo:
        candidato = dict(_fila_de(filas, identificador))
        candidato.update(
            {k: v for k, v in cuerpo.items() if k in ("brain", "model") and v}
        )
        cerebro, modelo = _cerebro_valido(candidato, cerebros)
        proyeccion["brain"] = cerebro
        proyeccion["model"] = modelo
        if modelo:
            parche["model"] = modelo
    if not parche:
        raise SuperficieError("nada que cambiar")
    _llamar(
        request, desde, token, "PATCH", f"/api/automation/v1/{identificador}", parche
    )
    for fila in filas:
        if fila["id"] == identificador:
            fila.update({k: v for k, v in proyeccion.items() if v})
            break
    escribir(filas, carpeta, leer_toml, guardar_toml)
    return {"automatizacion": _fila_de(filas, identificador)}


def borrar(
    request,
    token: str,
    carpeta: Path,
    leer_toml: Callable,
    guardar_toml: Callable,
    identificador: str,
) -> dict:
    """Delete it in the service and drop its row: nothing is left half-declared."""
    desde = _servicio(request)
    filas = leer(carpeta, leer_toml)
    _fila_de(filas, identificador)
    _llamar(request, desde, token, "DELETE", f"/api/automation/v1/{identificador}")
    escribir(
        [f for f in filas if f["id"] != identificador],
        carpeta,
        leer_toml,
        guardar_toml,
    )
    return {"borrada": identificador}


def registrar_rutas(
    app,
    token: str,
    autenticar: Callable[..., None],
    *,
    carpeta: Callable[[], Path],
    leer_toml: Callable,
    guardar_toml: Callable,
) -> None:
    """`GET|POST /api/automatizaciones`, `PATCH|DELETE /api/automatizaciones/{id}`.

    `autenticar` is the credential check of the product —`autenticar_peticion`
    of `agent_server.gate_ejecucion` (the session key or our Bearer, plus
    loopback), called as `autenticar(request, token)` and refusing by raising—
    given by the mount: this package hangs from `agent_server`, so importing it
    back would close a cycle between components (R5 of `mag capas`).
    `carpeta` answers the state directory, and the two TOML helpers are
    `mag_api`'s own, for the same reason: one format and one validation for every
    state file, and no parallel path to the same facts.

    The routes are registered after our own, so the middleware that checks Bearer
    before the body does not reject the session key the service's clients use.
    """
    from fastapi import HTTPException, Request

    def _autorizar(peticion: Request) -> None:
        autenticar(peticion, token)

    def _o_400(funcion, *args):
        try:
            return funcion(*args)
        except SuperficieError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.get(PREFIJO)
    async def automatizaciones_get(request: Request):
        _autorizar(request)
        return await asyncio.to_thread(
            _o_400, estado, request, token, carpeta(), leer_toml
        )

    @app.post(PREFIJO)
    async def automatizaciones_post(request: Request, body: dict):
        _autorizar(request)
        return await asyncio.to_thread(
            _o_400, crear, request, token, carpeta(), leer_toml, guardar_toml, body
        )

    @app.patch(PREFIJO + "/{identificador}")
    async def automatizaciones_patch(identificador: str, request: Request, body: dict):
        _autorizar(request)
        return await asyncio.to_thread(
            _o_400,
            editar,
            request,
            token,
            carpeta(),
            leer_toml,
            guardar_toml,
            identificador,
            body,
        )

    @app.delete(PREFIJO + "/{identificador}")
    async def automatizaciones_delete(identificador: str, request: Request):
        _autorizar(request)
        return await asyncio.to_thread(
            _o_400,
            borrar,
            request,
            token,
            carpeta(),
            leer_toml,
            guardar_toml,
            identificador,
        )
