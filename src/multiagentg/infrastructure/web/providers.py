"""The web search providers the product can be configured with (B-41).

One registry and one client per provider: `investigar.py` already speaks to
Tavily over HTTPS with the key from the protected store, and it is not rewritten
here. What a provider IS —where it answers, which secret names its key, how many
results a query returns— is `domain.websearch.SearchProvider`, pure data, and
this module is the closed list of them: a policy names one by name and this is
the only place that says what that name means.

A provider this list does not have is an error with its reason, never a silent
fallback to another one: the user asked for a provider and getting a different
one would be an answer about a service nobody chose.

Adding a provider is adding an entry (and the client that speaks to it), not a
second search path: the pipeline in `infrastructure/web/search.py` does not know
any provider's name.
"""

from collections.abc import Callable

from multiagentg.domain.websearch import MAX_RESULTS, SearchProvider

#: Tavily: the search API the product already speaks, with the endpoint and the
#: secret name `investigar.py` and the search route already use.
TAVILY = SearchProvider(
    name="tavily",
    label="Tavily",
    endpoint="https://api.tavily.com/search",
    secret_name="TAVILY_API_KEY",
    max_results=MAX_RESULTS,
)

#: Every provider a policy may name, by the name a policy writes. A new provider
#: is a new entry here plus its own client, never a change to the pipeline.
PROVIDERS: dict[str, SearchProvider] = {"tavily": TAVILY}


def names() -> tuple[str, ...]:
    """The provider names a policy may name, in one stable order."""
    return tuple(sorted(PROVIDERS))


def provider_of(name: str) -> SearchProvider | None:
    """The provider with this name, or None when the product does not have it."""
    return PROVIDERS.get((name or "").strip().lower())


def has(name: str) -> bool:
    """True when a policy may name this provider."""
    return provider_of(name) is not None


def ask_of(provider: SearchProvider) -> Callable[[str, str], list[dict[str, str]]]:
    """The call that puts one query to `provider`, with its key.

    It is the client the product already has for that provider —`investigar`
    for Tavily, which speaks its protocol, its timeout and its answer shape— so
    the pipeline never learns a provider's URL or its JSON. A provider without a
    client here is not a provider the product can use yet.
    """
    if provider.name == "tavily":
        from multiagentg.infrastructure.web.investigar import investigar

        return lambda consulta, clave: investigar(consulta, clave, provider.max_results)
    raise ValueError(f"el proveedor {provider.name!r} no tiene cliente de búsqueda")
