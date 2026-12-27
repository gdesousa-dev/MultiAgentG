"""The web search pipeline: off, provider, destination, and what a query costs (B-41).

One pipeline for every web search, in the order the decisions have to happen:
nothing goes out before the policy says the search is on, before the provider it
names exists, before the address it would reach is one the product allows
(P-117), and every answered query is counted with the price its policy declares.

Nothing here is a second copy of something that already exists:

- **the provider's client** is `infrastructure/web/investigar.py`, untouched: the
  pipeline asks a provider through the `ask` port and does not know any
  provider's protocol;
- **the destination rule** is `brain_health.destinos.motivo_de_bloqueo_web`, the
  one the agent's `webfetch` tool already applies (P-117), so a search cannot
  reach an address that reading a page could not;
- **the key** is read from the environment by the provider's `secret_name`, which
  is where `mag server` leaves the keys of the protected store
  (`infrastructure/clave_secretos.py`): a key never travels in `prefs.toml`, and
  no answer of this pipeline carries one;
- **the accounting** is `agent_server.uso_v1.UsoV1`, through the `ledger` port:
  one call counted like any other, with the money a price declared or with none.

The off switch is checked FIRST and it is not a rate limit of zero and not a
provider that fails: with the search off, no request is built, no socket is
opened and nobody is charged —the reason says which knob to turn back on.
"""

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from multiagentg.domain.private_destinations import NOTHING, PrivateDestinations
from multiagentg.domain.websearch import (
    ProviderAnswer,
    SearchProvider,
    WebsearchPolicy,
)
from multiagentg.infrastructure.brain_health import destinos
from multiagentg.infrastructure.web.providers import names, provider_of

#: What one query to a provider is: the query text and the key, and the results,
#: with the provider's summary of them when it writes one.
Sender = Callable[[str, str], list[dict[str, str]] | ProviderAnswer]

#: The rate limiter of the route: called before the query goes out, and it
#: raises when the quota is spent (so a refused query never reaches a provider).
Limiter = Callable[[], None]

#: The accounting a query lands in: the provider that answered it and its money.
#: Which NAME the call is counted under —`websearch`, beside the profiles of
#: `/v1`— is the caller's, because that is where the accounting lives.
Ledger = Callable[[str, float | None], None]


class SearchOff(ValueError):
    """Web search is off: nobody was asked for anything."""


class UnknownProvider(ValueError):
    """The policy names a provider this product does not have."""


class SearchBlocked(ValueError):
    """The provider's address is one the product does not go out to (P-117)."""


@dataclass(frozen=True, slots=True)
class SearchAnswer:
    """What one answered query is: its provider, its results and its price.

    `cost` is what the policy declared for ONE query, or `None` when it declared
    no price —a query is counted either way, and a number that nobody wrote is
    never shown as if it had been measured. `counted` says the answer reached the
    accounting, which is the only way a caller learns that its cost is visible.
    `summary` is the provider's own text about the whole answer, `None` for a
    provider that only answers links.
    """

    provider: str
    query: str
    results: list[dict[str, str]] = field(default_factory=list)
    cost: float | None = None
    counted: bool = False
    summary: str | None = None

    def payload(self) -> dict[str, object]:
        """The answer as an API body answers it: results, provider and price.

        A provider that writes a summary has it first, before its links; one that
        does not has no such key, so its body is the one it always was.
        """
        cuerpo: dict[str, object] = {}
        if self.summary is not None:
            cuerpo["resumen"] = self.summary
        cuerpo["resultados"] = list(self.results)
        cuerpo["proveedor"] = self.provider
        cuerpo["coste"] = self.cost
        return cuerpo


def reason_if_off(policy: WebsearchPolicy) -> str:
    """Why a query is not searched, or '' when the search is on.

    The reason names the knob, so the user who gets it knows what to turn back
    on instead of guessing which of the four stopped the search.
    """
    if policy.enabled:
        return ""
    return "la búsqueda web está apagada (websearch.enabled = false)"


def provider_for(policy: WebsearchPolicy) -> SearchProvider:
    """The provider the policy names, or `UnknownProvider` with the valid names."""
    provider = provider_of(policy.provider)
    if provider is None:
        raise UnknownProvider(
            f"el proveedor de búsqueda {policy.provider!r} no existe: "
            f"usa uno de {', '.join(names())}"
        )
    return provider


def destination_reason(
    provider: SearchProvider, allowed: PrivateDestinations = NOTHING
) -> str:
    """Why this provider's address is not gone out to, or '' if it is (P-117).

    The rule is the one `webfetch` already applies, so a search and a page read
    cannot disagree about which addresses are the web. A provider that is a
    process of this machine has no address here to ask about.
    """
    if provider.transport != "https":
        return ""
    return destinos.motivo_de_bloqueo_web(provider.endpoint, allowed)


def key_of(provider: SearchProvider, environ: Mapping[str, str] | None = None) -> str:
    """The key of this provider, from the environment or '' if there is none.

    `mag server` loads the keys of the protected store into the environment at
    startup (`infrastructure/clave_secretos.cargar_claves`), so this is the same
    place the search route has always read the key from —and the only one: no
    key is written to disk by this pipeline and none is returned by it. A
    provider that is a process signs in with its own account and has no key here.
    """
    if provider.transport != "https":
        return ""
    entorno = os.environ if environ is None else environ
    return str(entorno.get(provider.secret_name, "") or "")


def run(
    query: str,
    policy: WebsearchPolicy,
    *,
    ask: Sender,
    provider: SearchProvider | None = None,
    limiter: Limiter | None = None,
    ledger: Ledger | None = None,
    allowed: PrivateDestinations = NOTHING,
    environ: Mapping[str, str] | None = None,
) -> SearchAnswer:
    """One query under `policy`: results, and its cost if a price is declared.

    `ask` puts the query to the provider (the port `investigar` answers for
    Tavily), and `provider` is the one the caller already resolved for it —the
    same one the policy names, resolved once. `limiter` is called before the
    query goes out and raises when the rate is spent, so a refused query never
    reaches the provider. `ledger` receives one counted call per answered query.

    The order is the decision's order: off, provider, destination, rate, query,
    cost. A query that is off, unknown, blocked or over the rate does not leave
    and is not counted —what nobody was charged for is not in the accounting.
    """
    consulta = (query or "").strip()
    off = reason_if_off(policy)
    if off:
        raise SearchOff(off)
    if provider is None:
        provider = provider_for(policy)
    motivo = destination_reason(provider, allowed)
    if motivo:
        raise SearchBlocked(f"{provider.label}: {motivo}")
    if limiter is not None:
        limiter()
    if not consulta:
        raise ValueError("consulta vacía")
    answer = ask(consulta, key_of(provider, environ))
    if not isinstance(answer, ProviderAnswer):
        answer = ProviderAnswer(results=answer)
    cost = policy.cost_per_query
    counted = False
    if ledger is not None:
        ledger(provider.name, cost)
        counted = True
    return SearchAnswer(
        provider=provider.name,
        query=consulta,
        results=list(answer.results),
        cost=cost,
        counted=counted,
        summary=answer.summary,
    )
