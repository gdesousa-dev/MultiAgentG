"""A talk between a person and a coding agent, as it is kept.

A `Dialogue` is made of turns, a `Turn` leaves entries, and an `Entry` may carry a
`Question` that waits for the person. The fields are grouped by who writes them: the
person (`Choices`), the agent's side (`AgentState`, `Progress`) or the store (`Stamp`).
"""

import secrets
import time
from collections.abc import Sequence
from enum import StrEnum, auto
from typing import NamedTuple, Protocol

from pydantic import BaseModel, ConfigDict, Field

from multiagentg.domain.json_types import JsonObject


def clock_ms() -> int:
    """The time now, in whole milliseconds since 1970."""
    return time.time_ns() // 1_000_000


def fresh_id() -> str:
    """32 random hexadecimal digits."""
    return secrets.token_hex(16)


class DialogueError(Exception):
    """A request about a dialogue could not be met."""


class DialogueConflict(DialogueError):
    """What was asked no longer fits the stored state."""


class DialogueMissing(DialogueError):
    """There is no such dialogue, turn or question."""


class ThreadMissing(DialogueMissing):
    """The agent no longer has the thread."""


class DialogueRejected(DialogueError):
    """The request makes no sense, whatever is stored."""


class DialogueUnavailable(DialogueError):
    """Something the request needs is not there now."""


# The words of these four enums are stored: they never change.


class AccessLevel(StrEnum):
    """How much the agent may do without asking the person."""

    CONFIG = auto()
    ASK = auto()
    AUTO_REVIEW = auto()
    FULL_ACCESS = auto()


class DialogueState(StrEnum):
    READY = auto()
    DELETING = auto()
    DELETE_UNCERTAIN = auto()


class TurnState(StrEnum):
    PREPARING = auto()
    RUNNING = auto()
    STOPPING = auto()
    COMPLETED = auto()
    INTERRUPTED = auto()
    FAILED = auto()

    @property
    def occupies(self) -> bool:
        """Whether a turn in this state keeps its dialogue busy."""
        return self in (TurnState.PREPARING, TurnState.RUNNING, TurnState.STOPPING)


class QuestionState(StrEnum):
    PENDING = auto()
    ANSWERING = auto()
    RESOLVED = auto()
    EXPIRED = auto()


class Value(BaseModel):
    """Base of every value: it never changes and refuses fields it does not know."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Failure(Value):
    """What went wrong; with both fields empty, nothing did."""

    details: JsonObject = Field(default_factory=dict)
    message: str | None = None


class Origin(Value):
    """Where something comes from, in the agent's own ids."""

    item: str | None = None
    turn: str | None = None


class Content(Value):
    """What an entry says. `kind` is a free word: `user`, `assistant`..."""

    kind: str
    title: str = ""
    text: str = ""
    detail: str = ""
    finished: bool = False
    raw: JsonObject = Field(default_factory=dict)


class Inquiry(Value):
    """Something the agent asks the person; `form` is what to show.

    `request_id` is the agent's id. Read back from the store it is always text.
    """

    request_id: str | int
    kind: str
    form: JsonObject
    raw: JsonObject
    origin: Origin = Field(default_factory=Origin)


class Choices(Value):
    """What the person decides about a dialogue."""

    title: str = "Untitled"
    title_is_automatic: bool = True
    driver: str | None = None
    model: str
    effort: str | None = None
    access: AccessLevel = AccessLevel.ASK


class AgentState(Value):
    """What is known of the agent's side of a dialogue.

    Without `thread` nothing can be resumed after a restart. `may_have_input` says that
    the agent may have received text nobody confirmed. `epoch` is renewed when what the
    clients hold is no longer valid.
    """

    state: DialogueState = DialogueState.READY
    thread: str | None = None
    grants: JsonObject | None = None
    may_have_input: bool = False
    context_tokens: int | None = Field(default=None, ge=0)
    error: str | None = None
    epoch: str = Field(default_factory=fresh_id)


class Stamp(Value):
    """The store's own numbers.

    A writer must have seen the current `revision`; a client compares `version`.
    """

    revision: int = Field(default=1, ge=1)
    version: int = Field(default=1, ge=1)
    created_at: int = Field(default_factory=clock_ms)
    changed_at: int = Field(default_factory=clock_ms)


class Dialogue(Value):
    """A talk with an agent that works in `folder`."""

    id: str = Field(default_factory=fresh_id)
    folder: str
    choices: Choices
    agent: AgentState = Field(default_factory=AgentState)
    stamp: Stamp = Field(default_factory=Stamp)


class Ask(Value):
    """What a turn was asked to do; it never changes."""

    text: str
    model: str
    access: AccessLevel = AccessLevel.ASK


class Progress(Value):
    """How far a turn has got.

    `submitted` says that the text left for the agent. It is apart from `state` because
    a retry that did not know it could run a command twice.
    """

    state: TurnState = TurnState.PREPARING
    submitted: bool = False
    stop_requested: bool = False
    effort: str | None = None
    agent_turn: str | None = None
    failure: Failure = Field(default_factory=Failure)
    finished_at: int | None = None


class Turn(Value):
    """One request of the person and its outcome; the store gives `number`, from 1."""

    dialogue_id: str
    id: str = Field(default_factory=fresh_id)
    number: int = 0
    ask: Ask
    progress: Progress = Field(default_factory=Progress)
    created_at: int = Field(default_factory=clock_ms)


class Entry(Value):
    """One piece of the talk; `position` is unique in its dialogue and starts at 1."""

    dialogue_id: str
    turn_id: str
    id: str = Field(default_factory=fresh_id)
    position: int
    content: Content
    origin: Origin = Field(default_factory=Origin)


class Question(Value):
    """An inquiry shown by an entry, whose id is also the question's.

    `link` is the connection that asked: no other one can claim it while it is pending.
    """

    dialogue_id: str
    entry_id: str
    link: str
    inquiry: Inquiry
    state: QuestionState = QuestionState.PENDING
    answer_id: str | None = None
    error: str | None = None


class DialogueMark(NamedTuple):
    """The last dialogue already seen, for the page that follows it."""

    changed_at: int
    id: str


class EntryMark(NamedTuple):
    """The oldest entry already seen, for the page before it."""

    turn_number: int
    position: int


class DialoguePage(Value):
    """Dialogues from new to old; without `older` there are no more."""

    dialogues: tuple[Dialogue, ...]
    older: DialogueMark | None = None


class Transcript(Value):
    """Entries, oldest first, with their turns by number."""

    entries: tuple[Entry, ...]
    turns: tuple[Turn, ...]
    older: EntryMark | None = None


class DialogueReads(Protocol):
    """What can be asked of the store."""

    @property
    def epoch(self) -> str:
        """Identifies the database."""
        ...

    @property
    def cursor(self) -> int:
        """How many changes of turns the store has kept."""
        ...

    async def find(self, dialogue_id: str) -> Dialogue:
        """The dialogue, or `DialogueMissing`."""
        ...

    async def browse(
        self, search: str = "", *, after: DialogueMark | None = None, limit: int
    ) -> DialoguePage: ...

    async def transcript(
        self,
        dialogue_id: str,
        *,
        before: EntryMark | None = None,
        limit: int | None = None,
    ) -> Transcript:
        """The last `limit` entries before the mark, or all of them."""
        ...

    async def turn(self, dialogue_id: str, turn_id: str | None = None) -> Turn | None:
        """That turn or, without an id, the one with the greatest number."""
        ...

    async def turns(self, dialogue_id: str) -> tuple[Turn, ...]:
        """By number."""
        ...

    async def questions(self, dialogue_id: str) -> tuple[Question, ...]:
        """By the id of their entry."""
        ...

    async def was_removed(self, dialogue_id: str) -> bool: ...

    async def removals_pending(self) -> tuple[Dialogue, ...]:
        """The dialogues marked as removed that are still stored."""
        ...


class DialogueWrites(Protocol):
    """What can be changed in the store.

    `revision` is the one the caller saw. If another is stored the answer is
    `DialogueConflict`, and without the dialogue, `DialogueMissing`.
    """

    async def add(self, dialogue: Dialogue) -> Dialogue:
        """Store it as it is given."""
        ...

    async def choose(
        self, dialogue_id: str, choices: Choices, *, revision: int
    ) -> Dialogue: ...

    async def open_turn(
        self, turn: Turn, entry: Entry, choices: Choices, *, revision: int
    ) -> tuple[Dialogue, Turn]:
        """Store the choices, the turn with the next number, and its first entry.

        `DialogueConflict` while another turn occupies the dialogue.
        """
        ...

    async def advance(
        self,
        dialogue_id: str,
        *,
        revision: int,
        agent: AgentState | None = None,
        turn: Turn | None = None,
        entries: Sequence[Entry] = (),
        questions: Sequence[Question] = (),
    ) -> Dialogue:
        """Store what is given; without `agent` the dialogue itself does not change.

        New rows are inserted. Of a stored turn only `progress` changes; of an entry,
        all but its turn and position; of a question, all but its identity.
        """
        ...

    async def claim(
        self, dialogue_id: str, entry_id: str, *, answer_id: str, link: str
    ) -> Question:
        """Take a pending question of that link, so that only one answer is sent.

        Claiming again with the same `answer_id` gives the same question, also from the
        link that came after a reconnection. Any other case is `DialogueConflict`, and
        without the question, `DialogueMissing`.
        """
        ...

    async def remove(self, dialogue_id: str) -> None:
        """Remove all that is the dialogue's own and remember its id; repeatable."""
        ...
