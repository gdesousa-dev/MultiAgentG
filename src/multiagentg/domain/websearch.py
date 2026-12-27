"""The web search policy: which provider answers, how fast, on or off, at what price (B-41).

A web search is an action the product performs in the user's name and pays for:
it goes out to a third party, it can be turned off, and it costs something every
time it happens. Those are four decisions — provider, rate, off switch, price —
and until now none of them existed: the search route spoke to one provider with
one key and no switch at all.

`WebsearchPolicy` is those four knobs, as pure data, with the defaults the
product already applies. It decides nothing and touches nothing: `from_dict`
reads what a document declares, `payload` answers what a document would say,
and every other module — the registry of providers, the rate limiter, the
accounting — reads this model instead of reading `prefs.toml` on its own, so a
knob keeps one meaning in every place that applies it (the same reason
`media.image` has its own model, `domain.media`).

Money is declared, never inferred. `cost_per_query` is what the user writes for
one query of the chosen provider, and `None` —the default— means "no price
declared": a query is then counted without money, exactly as a brain profile
that declares no price counts its tokens and says so. This repo holds no price
table and a provider's name says nothing about what it charges today, so a
number nobody wrote is not written here either.

The provider's own name is not the policy's: a policy names a provider, and
`infrastructure.web.providers` says what that name answers, where, and which
secret carries its key. A name this product does not have is an error with its
reason, not a silent fallback to another provider.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, get_args

#: Searches per window by default: the number the search route already applies.
MAX_PER_MINUTE = 10

#: Results one query returns by default, and the ceiling of one.
MAX_RESULTS = 5

#: How a query reaches its provider: a request to its address, or a Claude Code
#: process of this machine, which has no address and no search key of its own.
Transport = Literal["https", "claude-process"]
TRANSPORTS: tuple[str, ...] = get_args(Transport)


class WebsearchPolicyError(ValueError):
    """A policy that is not a provider name, a count or a number."""


@dataclass(frozen=True, slots=True)
class SearchProvider:
    """One provider of web searches: where it answers and which secret is its key.

    `endpoint` is the address the query goes to, validated like every other
    outgoing destination of the product (`brain_health.destinos`, P-055, P-117).
    `secret_name` is the name of the credential in the protected store and in the
    environment: a key is never written in `prefs.toml`, and this is the only
    place the product learns which name to look for.

    `transport` is how the query gets there. A `claude-process` provider is a
    local program with its own account: it declares neither an address nor a
    secret, so nobody can check an invented endpoint or ask for a key that does
    not exist. Every other provider declares both.
    """

    name: str
    label: str
    endpoint: str
    secret_name: str
    max_results: int = MAX_RESULTS
    transport: Transport = "https"

    def __post_init__(self) -> None:
        if self.transport not in TRANSPORTS:
            raise ValueError(
                f"unknown search transport {self.transport!r}: "
                f"use one of {', '.join(TRANSPORTS)}"
            )
        if self.transport == "https":
            if not self.endpoint or not self.secret_name:
                raise ValueError("an https search provider needs endpoint and secret")
        elif self.endpoint or self.secret_name:
            raise ValueError("a process search provider has no endpoint and no secret")


@dataclass(frozen=True, slots=True)
class ProviderAnswer:
    """What a provider answers when it says more than a list of links.

    `summary` is the provider's own text about the whole answer, or `None` when
    it gave none. A provider that only has links answers the plain list.
    """

    results: list[dict[str, str]] = field(default_factory=list)
    summary: str | None = None


@dataclass(frozen=True, slots=True)
class WebsearchPolicy:
    """The four knobs of `websearch`, with the defaults the product already had.

    `enabled` is the off switch: with it false nothing is asked of anyone.
    `provider` names the provider a query goes to. `max_per_minute` is how many
    queries may go out inside one minute —the rate the limiter already applies
    today, now a number the user writes. `cost_per_query` is what ONE query of
    that provider costs, or `None` when nobody declared a price.
    """

    enabled: bool = True
    provider: str = "tavily"
    max_per_minute: int = MAX_PER_MINUTE
    cost_per_query: float | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "WebsearchPolicy":
        """The policy a document declares, with the defaults where it says nothing.

        A missing key takes the default and an unknown key is ignored, as the
        other readers of `prefs.toml` behave. A malformed value is an error that
        names the key and the reason, so a hand-edited file is refused with which
        line is wrong instead of silently keeping half of it.
        """
        if data is None:
            return cls()
        if not isinstance(data, Mapping):
            raise WebsearchPolicyError("websearch debe ser una tabla")
        return cls(
            enabled=_flag(data),
            provider=_name(data),
            max_per_minute=_count(data),
            cost_per_query=_price(data),
        )

    def payload(self) -> dict[str, object]:
        """The policy as it reads back: one entry per knob, `None` for no price."""
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "max_per_minute": self.max_per_minute,
            "cost_per_query": self.cost_per_query,
        }


def _flag(data: Mapping, key: str = "enabled") -> bool:
    value = data.get(key, True)
    if not isinstance(value, bool):
        raise WebsearchPolicyError(f"websearch.{key} debe ser true o false")
    return value


def _name(data: Mapping, key: str = "provider") -> str:
    value = data.get(key, "tavily")
    if not isinstance(value, str) or not value.strip():
        raise WebsearchPolicyError(f"websearch.{key} debe ser un nombre de proveedor")
    return value.strip().lower()


def _count(data: Mapping, key: str = "max_per_minute") -> int:
    value = data.get(key, MAX_PER_MINUTE)
    if isinstance(value, bool) or not isinstance(value, int):
        raise WebsearchPolicyError(f"websearch.{key} debe ser un número entero")
    if value < 1:
        raise WebsearchPolicyError(f"websearch.{key} debe ser positivo")
    return value


def _price(data: Mapping, key: str = "cost_per_query") -> float | None:
    if key not in data or data[key] is None:
        return None
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise WebsearchPolicyError(f"websearch.{key} debe ser un número")
    if value < 0:
        raise WebsearchPolicyError(f"websearch.{key} no puede ser negativo")
    return float(value)
