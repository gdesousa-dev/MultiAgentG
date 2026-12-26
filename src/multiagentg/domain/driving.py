"""How an agent program is driven, and what it reports.

An `AgentDriver` stands for one program and opens links to it. A link runs turns on one
thread and tells its listener what happens, one `Report` at a time.
"""

from collections.abc import Awaitable, Callable
from typing import Protocol, TypeAlias

from pydantic import Field

from multiagentg.domain.dialogue import (
    AccessLevel,
    Content,
    Failure,
    Inquiry,
    Origin,
    TurnState,
    Value,
)
from multiagentg.domain.json_types import JsonObject


class TurnStarted(Value):
    """The turn of the report began."""


class TurnEnded(Value):
    """The turn of the report ended."""

    state: TurnState = TurnState.COMPLETED
    failure: Failure = Field(default_factory=Failure)


class Wrote(Value):
    """An item appeared or changed.

    `client_id` is the client's id of the text that caused it.
    """

    content: Content
    origin: Origin
    client_id: str | None = None


class Asked(Value):
    """The agent waits for the person."""

    inquiry: Inquiry


class Settled(Value):
    """That question no longer waits."""

    request_id: str | int


class Faulted(Value):
    """Something failed; the agent may try again by itself."""

    failure: Failure
    will_retry: bool = False


class Noted(Value):
    """Information only."""

    text: str


class ContextUsed(Value):
    """How much of its context the agent has in use, if it knows."""

    tokens: int | None = Field(ge=0)


class LinkClosed(Value):
    """Nothing more will come on this link."""

    failure: Failure = Field(default_factory=Failure)


Body: TypeAlias = (
    TurnStarted
    | TurnEnded
    | Wrote
    | Asked
    | Settled
    | Faulted
    | Noted
    | ContextUsed
    | LinkClosed
)


class Report(Value):
    """One thing an agent tells: `body` says which, `raw` is the message as received."""

    link: str
    thread: str | None
    body: Body
    turn: str | None = None
    raw: JsonObject = Field(default_factory=dict)


Listener: TypeAlias = Callable[[Report], Awaitable[None]]
"""Takes the reports. Each call is awaited before the next, so they keep their order."""


class PastTurn(Value):
    """A turn as the agent remembers it."""

    id: str
    items: tuple[Wrote, ...] = ()
    state: TurnState = TurnState.COMPLETED
    failure: Failure = Field(default_factory=Failure)


class ThreadHistory(Value):
    """A thread as the agent remembers it."""

    id: str
    turns: tuple[PastTurn, ...] = ()
    grants: JsonObject | None = None


class ModelOffer(Value):
    """A model that can be chosen: `label` is for people, `name` for the provider."""

    id: str
    label: str
    provider: str
    name: str
    efforts: tuple[str, ...] = ()
    usual_effort: str | None = None
    context_limit: int | None = Field(default=None, gt=0)


class Catalog(Value):
    """The models of a driver; `preferred` is the id of one of them."""

    offers: tuple[ModelOffer, ...]
    preferred: str


class Setup(Value):
    """A choice the driver has accepted.

    Two with the same `link_key` can share a link.
    """

    model: str
    effort: str | None
    access: AccessLevel
    link_key: str


class TurnOrder(Value):
    """What a link needs to begin a turn."""

    text: str
    setup: Setup
    client_id: str
    grants: JsonObject


class ThreadArchive(Protocol):
    """Old threads of an agent, without running anything.

    A thread that is gone is `ThreadMissing`.
    """

    async def read(self, thread: str) -> ThreadHistory: ...

    async def forget(self, thread: str) -> None: ...

    async def close(self) -> None: ...


class AgentLink(ThreadArchive, Protocol):
    """An archive that also runs turns, on one thread at a time."""

    @property
    def id(self) -> str:
        """The `link` of its reports."""
        ...

    @property
    def thread(self) -> str | None: ...

    def serves(self, setup: Setup) -> bool:
        """Whether this link can run with that setup."""
        ...

    async def enter(self, thread: str | None = None) -> ThreadHistory:
        """Resume that thread, or begin one."""
        ...

    async def begin(self, order: TurnOrder) -> str:
        """Start a turn; the answer is the agent's id of it."""
        ...

    async def interrupt(self, turn: str) -> None: ...

    def encode_answer(self, request_id: str | int, answer: JsonObject) -> JsonObject:
        """What the agent expects, from what the person answered.

        Apart from `reply` so that an answer is checked before its question is claimed
        in the store, and sent only after.
        """
        ...

    async def reply(self, request_id: str | int, response: JsonObject) -> None: ...


class AgentDriver(Protocol):
    """One agent program."""

    def obstacle(self) -> str | None:
        """Why it cannot be used, for a person, or `None` if it can."""
        ...

    def catalog(self) -> Catalog: ...

    async def settle(
        self, model: str, effort: str | None, access: AccessLevel
    ) -> Setup: ...

    async def connect(
        self, folder: str, setup: Setup, listener: Listener
    ) -> AgentLink: ...

    async def open_archive(self, folder: str, listener: Listener) -> ThreadArchive: ...
