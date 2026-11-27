"""Warming: transient keep-alive requests before the provider's cache expires (B-16).

Layer: infrastructure. It lives beside the scheduler of
`infrastructure/automatizaciones/` because that is where this product runs its
loops: warming is local by policy and nothing reaches a remote scheduling
service.

The problem it solves: a provider -- a local one above all -- charges a cold
start on the first real request after a while without seeing anybody: the model
unloads, the connection closes, the provider's cache expires. A minimal request
sent just before that expiry finds the provider warm, so the first real request
does not pay that start.

What is reused instead of opening a parallel path:

- the transport is the one of always (`infrastructure/brain_profiles/
  litellm_transport.py`), the same `LLMTransport` port `/v1` uses: a warming
  request is a call like any other, with the same profile and the same model,
  and its output is capped at one token because its content needs no more;
- the accounting is the one of always (`infrastructure/agent_server/uso_v1.py`):
  every warming is recorded with `UsoV1.contar`, so its cost shows up in
  `/api/uso/v1` beside the cost of every other call. A warming that did not
  show up there would be invisible money. The class itself is not imported
  here --`agent_server` imports this package, and R5 forbids the cycle-- so
  what it must do is declared in the `Contabilidad` port below and the instance
  arrives from the application state;
- the profile's key is resolved with the same resolver `/v1` uses
  (`infrastructure/agent_server/mag_api.resolver_clave_con_boveda`), published
  by the route registration on `app.state.resolver_clave_de_perfil`: same
  environment-then-vault path, one path only;
- the loop hangs off the lifecycle of the automation service (`servicio.py`),
  beside the scheduler, the dispatcher and the watchdog.

Off by default, and by security rather than preference: without
`MAG_AUTOMATIZACIONES_CALENTAMIENTO` explicitly on, no warmer is created and no
request can go out. Not with the accounting absent either: a warming without
accounting is invisible money, so it is not armed at all.

What is warmed and when:

- only the profiles that received a real call recently (the configured
  duration): a profile nobody uses is never warmed, and one that stopped being
  used stops being warmed;
- inside that window, the keep-alive goes out `lead_s` before `interval_s`
  elapses since the last contact (real or warming), reads the same counters
  that `/v1` accounting keeps, and every warming refreshes the window.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from fastapi import FastAPI

from multiagentg.application.brain_routing.transport import (
    LLMTransport,
    TransportFailure,
    Usage,
)
from multiagentg.domain.brain import BrainProfile, Price, price_of
from multiagentg.infrastructure.automatizaciones.config import WarmingConfig
from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore

log = logging.getLogger("multiagentg.automatizaciones")

#: How often the warmer reviews the profiles. Reviewing is cheap (it reads the
#: accounting counters), so a second is enough granularity for a window that is
#: measured in minutes.
STEP_S = 1.0


class Contabilidad(Protocol):
    """What the warmer needs of the `/v1` accounting (P-115): its counters.

    The real `UsoV1` lives in `infrastructure.agent_server`, which imports this
    package to mount the service: importing it back would close a cycle that
    R5 rejects. So the port is declared here, structurally, and the instance
    arrives from the application state, as the accounting of every other caller
    already does. The real class fulfills it without knowing this one exists.
    """

    def resumen(self) -> dict[str, dict[str, object]]: ...

    def contar(
        self,
        perfil: str,
        modelo: str,
        uso: Usage | None = None,
        precio: Price | None = None,
    ) -> None: ...


@dataclass
class _State:
    """What the warmer knows about a profile between passes.

    `seen` and `own` exist to tell a real call from a warming one: both add to
    the same per-profile counter of `/v1`, and only a real call re-arms the
    profile. The invariant is `seen + own ==` the counter the last pass read.
    """

    seen: int = 0
    own: int = 0
    armed_until: float = 0.0
    last: float = 0.0
    next_attempt: float = 0.0


class Warmer:
    """Warms the profiles in use, before their cache expires.

    Dependencies arrive by constructor: a transport (the `LLMTransport` port), the
    `/v1` accounting through the `Contabilidad` port, a loader of profiles and a
    key resolver. Nothing here talks to the network directly: every request goes
    through the transport and is recorded in the accounting, like any other
    call.
    """

    def __init__(
        self,
        *,
        config: WarmingConfig,
        transport: LLMTransport,
        usage: Contabilidad,
        load_profiles: Callable[[], BrainProfileStore],
        resolve_key: Callable[[BrainProfile], str | None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._transport = transport
        self._usage = usage
        self._load_profiles = load_profiles
        self._resolve_key = resolve_key
        self._clock = clock
        self._states: dict[str, _State] = {}

    async def vigilar(self, parada: asyncio.Event, *, paso_s: float = STEP_S) -> None:
        """The loop: one pass, then wait for the next one or for the stop.

        A pass that fails is logged and the loop goes on: warming is not worth
        taking the server down for.
        """
        while not parada.is_set():
            try:
                await self.pasar()
            except Exception:
                log.exception("el calentamiento falló en esta pasada")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(parada.wait(), timeout=paso_s)

    async def pasar(self) -> None:
        """One pass: arms the profiles with real calls and warms those due."""
        if not self._config.enabled:
            return
        store = self._load_profiles()
        resumen = self._usage.resumen()
        ahora = self._clock()
        for nombre, perfil in store.profiles.items():
            await self._por_perfil(nombre, perfil, resumen, ahora)

    async def _por_perfil(
        self,
        nombre: str,
        perfil: BrainProfile,
        resumen: dict[str, dict[str, object]],
        ahora: float,
    ) -> None:
        estado = self._states.setdefault(nombre, _State())
        fila = resumen.get(nombre)
        contadas = fila.get("llamadas") if fila else None
        vistas = contadas if isinstance(contadas, int) else 0
        if vistas - estado.seen - estado.own > 0:
            # A real call: it is the last contact --the cache expires from it--
            # and the profile is warmed for as long as the duration from it. A
            # provider that answered needs no failure backoff either.
            estado.armed_until = ahora + self._config.duration_s
            estado.last = ahora
            estado.next_attempt = 0.0
        estado.seen = vistas - estado.own
        if (
            ahora >= estado.armed_until
            or ahora < estado.next_attempt
            or ahora < estado.last + self._config.interval_s - self._config.lead_s
        ):
            return
        await self._calentar(nombre, perfil, estado, ahora)

    async def _calentar(
        self, nombre: str, perfil: BrainProfile, estado: _State, ahora: float
    ) -> None:
        clave = self._clave_de(perfil)
        if perfil.api_key_env and not clave:
            # Without a key there is no request to send: none is invented.
            log.debug(
                "calentamiento de %s sin clave (%s): no se manda nada",
                nombre,
                perfil.api_key_env,
            )
            return
        mensajes = [{"role": "user", "content": self._config.prompt}]
        try:
            # The same call as any other through the same port, with its output
            # capped at one token: the content of a warming needs no more.
            respuesta = await asyncio.to_thread(
                self._transport.complete,
                replace(perfil, max_tokens=1),
                mensajes,
                clave,
            )
        except TransportFailure as e:
            # Not counted, as with any call the provider did not answer: a
            # failed attempt is retried once per window, not every pass.
            log.warning("calentamiento de %s falló (%s)", nombre, e.kind)
            estado.next_attempt = ahora + self._config.interval_s
            return
        except Exception:
            log.exception("calentamiento de %s falló sin ser de transporte", nombre)
            estado.next_attempt = ahora + self._config.interval_s
            return
        # Answered: counted like any other call, with what the provider said
        # and the price the profile declares for that model.
        self._usage.contar(
            nombre, perfil.model, respuesta.usage, price_of(perfil, perfil.model)
        )
        estado.own += 1
        estado.last = ahora
        log.info("calentado %s/%s", nombre, perfil.model)

    @property
    def config(self) -> WarmingConfig:
        """The configuration in force, for whoever wants to read it."""
        return self._config

    def _clave_de(self, perfil: BrainProfile) -> str | None:
        """The profile's key, or None if it cannot be resolved (never raised)."""
        try:
            return self._resolve_key(perfil)
        except Exception:
            log.exception("no se pudo resolver la clave de %s", perfil.name)
            return None


def del_estado(app: FastAPI) -> Warmer | None:
    """This server's warmer, or None if it is off or it cannot account.

    With no `MAG_AUTOMATIZACIONES_CALENTAMIENTO` switched on there is no warmer
    and no request can be made. With the switch on but the `/v1` accounting or
    its key resolver missing from the application state there is no warmer
    either: warming without accounting would be invisible money, and a key
    resolved by any other path would be a second one to the vault. A malformed
    value raises here, at startup, as with every other bound: it is seen, not
    corrected.
    """
    config = WarmingConfig.desde_entorno()
    if not config.enabled:
        return None
    uso = getattr(app.state, "uso_v1", None)
    resolvedor = getattr(app.state, "resolver_clave_de_perfil", None)
    if uso is None or resolvedor is None:
        log.warning(
            "calentamiento encendido sin la contabilidad de /v1 o sin su "
            "resolvedor de claves: no se calienta nada, sería dinero invisible"
        )
        return None
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )
    from multiagentg.infrastructure.brain_profiles.profiles import (
        load_brain_profiles,
    )

    return Warmer(
        config=config,
        transport=LiteLLMTransport(),
        usage=uso,
        load_profiles=load_brain_profiles,
        resolve_key=resolvedor,
    )
