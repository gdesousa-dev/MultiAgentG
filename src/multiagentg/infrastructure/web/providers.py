"""The web search providers the product can be configured with (B-41).

One registry and one client per provider: `investigar.py` already speaks to
Tavily over HTTPS with the key from the protected store, and `providers_http.py`
speaks the four direct ones (Exa, Firecrawl, Parallel, TinyFish) with the same
key rule; `claude_agent.py` runs the Claude Code of this machine, which has an
account instead of a key. What a provider IS —where it answers, which secret names its key, how many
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

from multiagentg.domain.websearch import MAX_RESULTS, ProviderAnswer, SearchProvider

#: Tavily: the search API the product already speaks, with the endpoint and the
#: secret name `investigar.py` and the search route already use.
TAVILY = SearchProvider(
    name="tavily",
    label="Tavily",
    endpoint="https://api.tavily.com/search",
    secret_name="TAVILY_API_KEY",
    max_results=MAX_RESULTS,
)

#: Exa: its own search endpoint, keyed by `x-api-key`.
EXA = SearchProvider(
    name="exa",
    label="Exa",
    endpoint="https://api.exa.ai/search",
    secret_name="EXA_API_KEY",
    max_results=MAX_RESULTS,
)

#: Firecrawl: its v2 search endpoint, keyed by a Bearer token.
FIRECRAWL = SearchProvider(
    name="firecrawl",
    label="Firecrawl",
    endpoint="https://api.firecrawl.dev/v2/search",
    secret_name="FIRECRAWL_API_KEY",
    max_results=MAX_RESULTS,
)

#: Parallel: its v1 search endpoint, keyed by `x-api-key`.
PARALLEL = SearchProvider(
    name="parallel",
    label="Parallel",
    endpoint="https://api.parallel.ai/v1/search",
    secret_name="PARALLEL_API_KEY",
    max_results=MAX_RESULTS,
)

#: TinyFish: TinySearch, the one provider whose key is optional.
TINYFISH = SearchProvider(
    name="tinyfish",
    label="TinyFish",
    endpoint="https://api.search.tinyfish.ai",
    secret_name="TINYFISH_API_KEY",
    max_results=MAX_RESULTS,
)

#: Claude Agent: the WebSearch of the Claude Code installed on this machine, with
#: the account it is signed in to. It has no address and no search key here, and
#: it is used only when the policy names it: it is nobody's fallback.
CLAUDE_AGENT = SearchProvider(
    name="claude-agent",
    label="Claude Agent",
    endpoint="",
    secret_name="",
    max_results=MAX_RESULTS,
    transport="claude-process",
)

#: Every provider a policy may name, by the name a policy writes. A new provider
#: is a new entry here plus its own client, never a change to the pipeline.
PROVIDERS: dict[str, SearchProvider] = {
    "claude-agent": CLAUDE_AGENT,
    "exa": EXA,
    "firecrawl": FIRECRAWL,
    "parallel": PARALLEL,
    "tavily": TAVILY,
    "tinyfish": TINYFISH,
}


def names() -> tuple[str, ...]:
    """The provider names a policy may name, in one stable order."""
    return tuple(sorted(PROVIDERS))


def provider_of(name: str) -> SearchProvider | None:
    """The provider with this name, or None when the product does not have it."""
    return PROVIDERS.get((name or "").strip().lower())


def has(name: str) -> bool:
    """True when a policy may name this provider."""
    return provider_of(name) is not None


def ask_of(
    provider: SearchProvider,
) -> Callable[[str, str], list[dict[str, str]] | ProviderAnswer]:
    """The call that puts one query to `provider`, with its key.

    It is the client the product already has for that provider —`investigar`
    for Tavily, `providers_http` for the four direct ones, `claude_agent` for the
    local program, each speaking its protocol, its timeout and its answer shape— so the pipeline never learns a
    provider's URL or its JSON. A provider without a client here is not a
    provider the product can use yet.
    """
    if provider.name == "tavily":
        from multiagentg.infrastructure.web.investigar import investigar

        return lambda consulta, clave: investigar(consulta, clave, provider.max_results)
    if provider.name == "claude-agent":
        from multiagentg.infrastructure.web import claude_agent

        return lambda consulta, clave: claude_agent.search(consulta)
    from multiagentg.infrastructure.web import providers_http

    cliente = {
        "exa": providers_http.exa,
        "firecrawl": providers_http.firecrawl,
        "parallel": providers_http.parallel,
        "tinyfish": providers_http.tinyfish,
    }.get(provider.name)
    if cliente is None:
        raise ValueError(f"el proveedor {provider.name!r} no tiene cliente de búsqueda")
    return lambda consulta, clave: cliente(provider, consulta, clave)
