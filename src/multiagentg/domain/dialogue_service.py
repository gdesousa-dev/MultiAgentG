"""What a client can ask about its dialogues, and what it gets to see.

Clients come and go. A `Snapshot` is all that one needs to draw a dialogue, and its
`StreamPoint` says from where to follow the changes.
"""

from collections.abc import AsyncIterator, Sequence
from typing import NamedTuple, Protocol

from multiagentg.domain.dialogue import (
    Dialogue,
    DialogueMark,
    DialoguePage,
    EntryMark,
    Question,
    Transcript,
    Turn,
    Value,
)
from multiagentg.domain.driving import Catalog
from multiagentg.domain.json_types import JsonObject


class StreamPoint(Value):
    """From where a client that returns goes on.

    `epoch` and `cursor` are the store's; `version` is the dialogue's.
    """

    epoch: str
    cursor: int
    version: int


class Snapshot(Value):
    """A dialogue as it is now.

    `open_questions` and `open_reviews` are the ids of the entries that still wait.
    """

    dialogue: Dialogue
    transcript: Transcript
    current: Turn | None
    questions: tuple[Question, ...]
    point: StreamPoint
    open_questions: tuple[str, ...] = ()
    open_reviews: tuple[str, ...] = ()


class Feed(NamedTuple):
    """The state now, and the changes that follow it."""

    first: JsonObject
    changes: AsyncIterator[JsonObject]


class DialogueQueries(Protocol):
    """What a client can look at."""

    @property
    def epoch(self) -> str: ...

    @property
    def cursor(self) -> int: ...

    def storage(self) -> JsonObject:
        """The state of the store."""
        ...

    def obstacle(self) -> str | None:
        """Why no agent can be used, for a person, or `None` if one can."""
        ...

    def catalog(self) -> Catalog: ...

    async def browse(
        self, search: str = "", *, after: DialogueMark | None = None, limit: int = 25
    ) -> DialoguePage: ...

    async def show(
        self,
        dialogue_id: str,
        *,
        before: EntryMark | None = None,
        also: Sequence[str] = (),
    ) -> Snapshot:
        """One page of the dialogue; `also` names entries wanted from outside it."""
        ...

    async def follow(self) -> Feed: ...


class DialogueCommands(Protocol):
    """What a client can do.

    The client makes the ids, so repeating a request after a lost reply is safe.
    """

    async def start(self, dialogue_id: str, folder: str) -> Dialogue: ...

    async def choose(
        self, dialogue_id: str, changes: JsonObject, *, revision: int
    ) -> Dialogue: ...

    async def send(
        self,
        dialogue_id: str,
        text: str,
        *,
        operation_id: str,
        revision: int,
        epoch: str,
    ) -> Turn: ...

    async def stop(self, dialogue_id: str, *, operation_id: str) -> Turn: ...

    async def answer(
        self, dialogue_id: str, entry_id: str, answer: JsonObject, *, answer_id: str
    ) -> Question: ...

    async def remove(self, dialogue_id: str, *, revision: int) -> Dialogue | None:
        """The dialogue while its removal is not finished, `None` once it is gone."""
        ...
