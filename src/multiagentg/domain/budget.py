"""The monthly budget: what a level may spend, and when the month turns over (B-34).

A budget is money, and money in this product only exists where a price was
declared: a brain profile declares its price per million tokens
(`brains.toml`, `domain.brain.Price`) and a search provider declares the price of
one query (`[websearch] cost_per_query`). This module holds the CAPS —three
numbers a user writes, one per level— and the calendar they run on, and nothing
else: it does not read a file, it does not count a call and it does not know what
a provider charges. Reading is `infrastructure.agent_server.presupuesto`, and
counting is the one accounting (`infrastructure.agent_server.uso_v1.UsoV1`).

What each level means, with the identity the product already has:

- `workspace`: the workspace the product is working in —the directory
  `mag server` was started with, or the state folder when there is none;
- `user`: the user of the product. The server listens on loopback with one
  bearer token, so there is exactly one user per machine and the cap is that
  user's; if the product ever has more, this identity is the one to change;
- `agent`: the declared agent in force (`agent.definition` of `prefs.toml`,
  P-125). With none declared the money is attributed to `no-agent`, so a cap
  still bounds what an undeclared agent spends instead of protecting nothing.

A cap means nothing when it is absent: that is the off switch, and it is the
reason no key carries a default. A declared `0` is not "nothing" and is not
tolerated: it is a closure —the first call of the month is refused, because
`UsoV1` compares the money already spent against the cap and zero money is
already at zero.

The month is UTC. The spend of one month does not carry into the next: on the
first day of the month, 00:00:00 UTC, every level starts again at zero, and a
refusal says how many seconds are left until that moment (`Retry-After`, the
same header the rate limiter answers with).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from multiagentg.domain.secretos import hallazgos

#: The level of the workspace the product works in.
WORKSPACE = "workspace"
#: The level of the user of this product.
USER = "user"
#: The level of the declared agent in force.
AGENT = "agent"

#: The three levels, in the order they are answered.
LEVELS = (WORKSPACE, USER, AGENT)

#: What the money of an undeclared agent is attributed to.
AGENT_NONE = "no-agent"

#: The keys a `[presupuesto]` table accepts, one per level. A key means "no cap"
#: only when it is ABSENT: that is why none carries a default here.
KEYS = {
    WORKSPACE: "monthly_workspace",
    USER: "monthly_user",
    AGENT: "monthly_agent",
}


class BudgetError(ValueError):
    """A budget that is not a non-negative number, or that carries a credential."""


@dataclass(frozen=True, slots=True)
class Scope:
    """The three identities the money of one call is attributed to.

    They are strings because they are keys, not objects: the workspace is a
    path, the user is the user of this product and the agent is the declared
    agent in force. An empty field means "nothing to attribute to", and the
    accounting then leaves that level out instead of guessing an identity.

    `held_agent` is the agent the user selected when a project puts another in
    force: the money is its too and its cap applies as well, the stricter of the
    two cutting.
    """

    workspace: str = ""
    user: str = ""
    agent: str = ""
    held_agent: str = ""

    def identities(self, level: str) -> tuple[str, ...]:
        """Every identity the money and the cap of `level` apply to."""
        held = self.held_agent if level == AGENT else ""
        return tuple(name for name in (self.identity(level), held) if name)

    def identity(self, level: str) -> str:
        """The identity of `level`, or '' when that level has none."""
        if level == WORKSPACE:
            return self.workspace
        if level == USER:
            return self.user
        if level == AGENT:
            return self.agent
        raise BudgetError(f"nivel de presupuesto desconocido: {level!r}")


@dataclass(frozen=True, slots=True)
class Budget:
    """The monthly caps of the three levels, or None where none is declared.

    There is no "no budget" flag: three absent keys are the off switch, and
    that is the state the product ships in —nothing blocks until somebody
    writes a number.
    """

    monthly_workspace: float | None = None
    monthly_user: float | None = None
    monthly_agent: float | None = None

    @classmethod
    def off(cls) -> "Budget":
        """A budget with no cap at all: nothing is ever refused."""
        return cls()

    def cap_of(self, level: str) -> float | None:
        """The cap of one level, or None when it declares none."""
        return getattr(self, KEYS[level])

    def declared(self) -> tuple[tuple[str, float], ...]:
        """The levels that DO declare a cap, with it, in `LEVELS` order."""
        declarados: list[tuple[str, float]] = []
        for level in LEVELS:
            cap = self.cap_of(level)
            if cap is not None:
                declarados.append((level, cap))
        return tuple(declarados)

    def payload(self) -> dict[str, object]:
        """The budget as it reads back: one entry per level, None for no cap."""
        return {KEYS[level]: self.cap_of(level) for level in LEVELS}

    @classmethod
    def from_dict(cls, data: Any) -> "Budget":
        """The budget a table declares, with no cap where a key is absent.

        A missing key takes no cap and an unknown key is ignored, as the other
        readers of `prefs.toml` behave. A malformed value is an error naming
        the key and its reason: a cap is a number the user wrote, so a wrong
        one is refused instead of silently keeping half of a budget. A value
        carrying a credential is refused too —a cap never holds one— with the
        kinds seen, never the secret itself.
        """
        if data is None:
            return cls.off()
        if not isinstance(data, Mapping):
            raise BudgetError("presupuesto debe ser una tabla")
        return cls(**{KEYS[level]: _cap(data, KEYS[level]) for level in LEVELS})


def _cap(data: Mapping, key: str) -> float | None:
    if key not in data or data[key] is None:
        return None
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise BudgetError(f"presupuesto.{key} debe ser un número")
    if value < 0:
        raise BudgetError(f"presupuesto.{key} no puede ser negativo")
    if hallazgos(str(value)):
        raise BudgetError(
            f"presupuesto.{key} lleva una credencial ({', '.join(hallazgos(str(value)))})"
        )
    return float(value)


def month_key(now: datetime) -> str:
    """The month `now` belongs to, in UTC, as `YYYY-MM`.

    The month is UTC so that a machine in another time zone does not reset its
    budget in the middle of a call: the key is the bucket the money goes into,
    and a different key means a budget that started over.
    """
    return _utc(now).strftime("%Y-%m")


def seconds_until_reset(now: datetime) -> float:
    """The seconds from `now` to the first day of the next month, 00:00:00 UTC.

    That is how long a refused call has to wait, and it is what the 429 answers
    in `Retry-After` —the same header the rate limiter answers with, computed
    the same way.
    """
    ahora = _utc(now)
    if ahora.month == 12:
        siguiente = datetime(ahora.year + 1, 1, 1, tzinfo=UTC)
    else:
        siguiente = datetime(ahora.year, ahora.month + 1, 1, tzinfo=UTC)
    return (siguiente - ahora).total_seconds()


def _utc(now: datetime) -> datetime:
    """`now` in UTC: a naive datetime is read as UTC, none is invented."""
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)
