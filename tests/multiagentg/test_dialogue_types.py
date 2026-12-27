"""The shape of the dialogue types and of their ports.

The stored words and the fields are a contract with databases already installed and with
adapters still to be written, so the tables here spell them out one by one.
"""

import inspect
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import get_args, is_protocol

import pytest
from pydantic import ValidationError

from multiagentg import domain
from multiagentg.domain import dialogue, dialogue_service, driving
from multiagentg.domain.dialogue import (
    AccessLevel,
    AgentState,
    Ask,
    Choices,
    Content,
    Dialogue,
    DialogueConflict,
    DialogueError,
    DialogueMark,
    DialogueMissing,
    DialoguePage,
    DialogueReads,
    DialogueRejected,
    DialogueState,
    DialogueUnavailable,
    DialogueWrites,
    Entry,
    EntryMark,
    Failure,
    Inquiry,
    Origin,
    Progress,
    Question,
    QuestionState,
    Stamp,
    ThreadMissing,
    Transcript,
    Turn,
    TurnState,
    Value,
    clock_ms,
    fresh_id,
)
from multiagentg.domain.dialogue_service import (
    DialogueCommands,
    DialogueQueries,
    Feed,
    Snapshot,
    StreamPoint,
)
from multiagentg.domain.driving import (
    AgentDriver,
    AgentLink,
    Asked,
    Body,
    Catalog,
    ContextUsed,
    Faulted,
    LinkClosed,
    Listener,
    ModelOffer,
    Noted,
    PastTurn,
    Report,
    Settled,
    Setup,
    ThreadArchive,
    ThreadHistory,
    TurnEnded,
    TurnOrder,
    TurnStarted,
    Wrote,
)
from multiagentg.domain.failures import FailureKind
from multiagentg.domain.json_types import JsonObject

REQUIRED = object()
# Different in every object, so the table cannot give the value.
NEW_ID = object()
NOW = object()
NEW_AGENT = object()
NEW_STAMP = object()

Fields = dict[str, tuple[object, object]]

SHAPES: dict[type[Value], Fields] = {
    Failure: {"details": (JsonObject, {}), "message": (str | None, None)},
    Origin: {"item": (str | None, None), "turn": (str | None, None)},
    Content: {
        "kind": (str, REQUIRED),
        "title": (str, ""),
        "text": (str, ""),
        "detail": (str, ""),
        "finished": (bool, False),
        "raw": (JsonObject, {}),
    },
    Inquiry: {
        "request_id": (str | int, REQUIRED),
        "kind": (str, REQUIRED),
        "form": (JsonObject, REQUIRED),
        "raw": (JsonObject, REQUIRED),
        "origin": (Origin, Origin()),
    },
    Choices: {
        "title": (str, "Untitled"),
        "title_is_automatic": (bool, True),
        "driver": (str | None, None),
        "model": (str, REQUIRED),
        "effort": (str | None, None),
        "access": (AccessLevel, AccessLevel.ASK),
    },
    AgentState: {
        "state": (DialogueState, DialogueState.READY),
        "thread": (str | None, None),
        "grants": (JsonObject | None, None),
        "may_have_input": (bool, False),
        "context_tokens": (int | None, None),
        "error": (str | None, None),
        "epoch": (str, NEW_ID),
    },
    Stamp: {
        "revision": (int, 1),
        "version": (int, 1),
        "created_at": (int, NOW),
        "changed_at": (int, NOW),
    },
    Dialogue: {
        "id": (str, NEW_ID),
        "folder": (str, REQUIRED),
        "choices": (Choices, REQUIRED),
        "agent": (AgentState, NEW_AGENT),
        "stamp": (Stamp, NEW_STAMP),
    },
    Ask: {
        "text": (str, REQUIRED),
        "model": (str, REQUIRED),
        "access": (AccessLevel, AccessLevel.ASK),
    },
    Progress: {
        "state": (TurnState, TurnState.PREPARING),
        "submitted": (bool, False),
        "stop_requested": (bool, False),
        "effort": (str | None, None),
        "agent_turn": (str | None, None),
        "failure": (Failure, Failure()),
        "finished_at": (int | None, None),
    },
    Turn: {
        "dialogue_id": (str, REQUIRED),
        "id": (str, NEW_ID),
        "number": (int, 0),
        "ask": (Ask, REQUIRED),
        "progress": (Progress, Progress()),
        "created_at": (int, NOW),
    },
    Entry: {
        "dialogue_id": (str, REQUIRED),
        "turn_id": (str, REQUIRED),
        "id": (str, NEW_ID),
        "position": (int, REQUIRED),
        "content": (Content, REQUIRED),
        "origin": (Origin, Origin()),
    },
    Question: {
        "dialogue_id": (str, REQUIRED),
        "entry_id": (str, REQUIRED),
        "link": (str, REQUIRED),
        "inquiry": (Inquiry, REQUIRED),
        "state": (QuestionState, QuestionState.PENDING),
        "answer_id": (str | None, None),
        "error": (str | None, None),
    },
    DialoguePage: {
        "dialogues": (tuple[Dialogue, ...], REQUIRED),
        "older": (DialogueMark | None, None),
    },
    Transcript: {
        "entries": (tuple[Entry, ...], REQUIRED),
        "turns": (tuple[Turn, ...], REQUIRED),
        "older": (EntryMark | None, None),
    },
    TurnStarted: {},
    TurnEnded: {
        "state": (TurnState, TurnState.COMPLETED),
        "failure": (Failure, Failure()),
    },
    Wrote: {
        "content": (Content, REQUIRED),
        "origin": (Origin, REQUIRED),
        "client_id": (str | None, None),
    },
    Asked: {"inquiry": (Inquiry, REQUIRED)},
    Settled: {"request_id": (str | int, REQUIRED)},
    Faulted: {"failure": (Failure, REQUIRED), "will_retry": (bool, False)},
    Noted: {"text": (str, REQUIRED)},
    ContextUsed: {"tokens": (int | None, REQUIRED)},
    LinkClosed: {"failure": (Failure, Failure())},
    Report: {
        "link": (str, REQUIRED),
        "thread": (str | None, REQUIRED),
        "body": (Body, REQUIRED),
        "turn": (str | None, None),
        "raw": (JsonObject, {}),
    },
    PastTurn: {
        "id": (str, REQUIRED),
        "items": (tuple[Wrote, ...], ()),
        "state": (TurnState, TurnState.COMPLETED),
        "failure": (Failure, Failure()),
    },
    ThreadHistory: {
        "id": (str, REQUIRED),
        "turns": (tuple[PastTurn, ...], ()),
        "grants": (JsonObject | None, None),
    },
    ModelOffer: {
        "id": (str, REQUIRED),
        "label": (str, REQUIRED),
        "provider": (str, REQUIRED),
        "name": (str, REQUIRED),
        "efforts": (tuple[str, ...], ()),
        "usual_effort": (str | None, None),
        "context_limit": (int | None, None),
    },
    Catalog: {
        "offers": (tuple[ModelOffer, ...], REQUIRED),
        "preferred": (str, REQUIRED),
    },
    Setup: {
        "model": (str, REQUIRED),
        "effort": (str | None, REQUIRED),
        "access": (AccessLevel, REQUIRED),
        "link_key": (str, REQUIRED),
    },
    TurnOrder: {
        "text": (str, REQUIRED),
        "setup": (Setup, REQUIRED),
        "client_id": (str, REQUIRED),
        "grants": (JsonObject, REQUIRED),
    },
    StreamPoint: {
        "epoch": (str, REQUIRED),
        "cursor": (int, REQUIRED),
        "version": (int, REQUIRED),
    },
    Snapshot: {
        "dialogue": (Dialogue, REQUIRED),
        "transcript": (Transcript, REQUIRED),
        "current": (Turn | None, REQUIRED),
        "questions": (tuple[Question, ...], REQUIRED),
        "point": (StreamPoint, REQUIRED),
        "open_questions": (tuple[str, ...], ()),
        "open_reviews": (tuple[str, ...], ()),
    },
}

PORTS: dict[type, dict[str, str]] = {
    DialogueReads: {
        "epoch": "property -> str",
        "cursor": "property -> int",
        "find": "async (self, dialogue_id)",
        "browse": "async (self, search='', *, after=None, limit)",
        "transcript": "async (self, dialogue_id, *, before=None, limit=None)",
        "turn": "async (self, dialogue_id, turn_id=None)",
        "turns": "async (self, dialogue_id)",
        "questions": "async (self, dialogue_id)",
        "was_removed": "async (self, dialogue_id)",
        "removals_pending": "async (self)",
    },
    DialogueWrites: {
        "add": "async (self, dialogue)",
        "choose": "async (self, dialogue_id, choices, *, revision)",
        "open_turn": "async (self, turn, entry, choices, *, revision)",
        "advance": (
            "async (self, dialogue_id, *, revision, agent=None, turn=None,"
            " entries=(), questions=())"
        ),
        "claim": "async (self, dialogue_id, entry_id, *, answer_id, link)",
        "remove": "async (self, dialogue_id)",
    },
    ThreadArchive: {
        "read": "async (self, thread)",
        "forget": "async (self, thread)",
        "close": "async (self)",
    },
    AgentLink: {
        "id": "property -> str",
        "thread": "property -> str | None",
        "serves": "(self, setup)",
        "enter": "async (self, thread=None)",
        "begin": "async (self, order)",
        "interrupt": "async (self, turn)",
        "encode_answer": "(self, request_id, answer)",
        "reply": "async (self, request_id, response)",
    },
    AgentDriver: {
        "obstacle": "(self)",
        "catalog": "(self)",
        "settle": "async (self, model, effort, access)",
        "connect": "async (self, folder, setup, listener)",
        "open_archive": "async (self, folder, listener)",
    },
    DialogueQueries: {
        "epoch": "property -> str",
        "cursor": "property -> int",
        "storage": "(self)",
        "obstacle": "(self)",
        "catalog": "(self)",
        "browse": "async (self, search='', *, after=None, limit=25)",
        "show": "async (self, dialogue_id, *, before=None, also=())",
        "follow": "async (self)",
    },
    DialogueCommands: {
        "start": "async (self, dialogue_id, folder)",
        "choose": "async (self, dialogue_id, changes, *, revision)",
        "send": "async (self, dialogue_id, text, *, operation_id, revision, epoch)",
        "stop": "async (self, dialogue_id, *, operation_id)",
        "answer": "async (self, dialogue_id, entry_id, answer, *, answer_id)",
        "remove": "async (self, dialogue_id, *, revision)",
    },
}


def _dialogue(**fields) -> Dialogue:
    return Dialogue(folder="D:/work", choices=Choices(model="m"), **fields)


def _name(type_: type) -> str:
    return type_.__name__


@pytest.mark.parametrize("type_", SHAPES, ids=_name)
def test_fields_order_types_and_defaults(type_: type[Value]):
    before = clock_ms()
    expected = SHAPES[type_]
    assert list(type_.model_fields) == list(expected)
    for name, (annotation, default) in expected.items():
        field = type_.model_fields[name]
        assert field.annotation == annotation, name
        assert field.is_required() == (default is REQUIRED), name
        if default is REQUIRED:
            continue
        given = field.get_default(call_default_factory=True, validated_data={})
        if default is NEW_ID:
            assert len(given) == 32, name
        elif default is NOW:
            assert before <= given <= clock_ms(), name
        elif default is NEW_AGENT:
            assert given == AgentState(epoch=given.epoch)
        elif default is NEW_STAMP:
            assert (given.revision, given.version) == (1, 1)
        else:
            assert given == default, name
            assert type(given) is type(default), name


def test_no_value_is_missing_from_the_table():
    defined = {
        found
        for module in (dialogue, driving, dialogue_service)
        for found in vars(module).values()
        if isinstance(found, type) and issubclass(found, Value)
    }
    assert defined - {Value} == set(SHAPES)


def test_the_facade_publishes_every_type_and_port():
    """All but the functions, the base and the errors, which belong to their module."""
    enums = {AccessLevel, DialogueState, TurnState, QuestionState, FailureKind}
    types = {*SHAPES, *PORTS, *enums, DialogueMark, EntryMark, Feed}
    names = {type_.__name__ for type_ in types} | {"Body", "Listener", "JsonObject"}
    assert set(domain.__all__) == names
    assert len(domain.__all__) == len(names)
    assert all(hasattr(domain, name) for name in names)


def test_the_named_tuples():
    assert DialogueMark._fields == ("changed_at", "id")
    assert EntryMark._fields == ("turn_number", "position")
    assert Feed._fields == ("first", "changes")
    assert Feed.__annotations__["changes"] == AsyncIterator[JsonObject]


@pytest.mark.parametrize(
    ("enum", "words"),
    [
        (AccessLevel, "config ask auto_review full_access"),
        (DialogueState, "ready deleting delete_uncertain"),
        (
            TurnState,
            "preparing running stopping completed interrupted failed",
        ),
        (QuestionState, "pending answering resolved expired"),
        (
            FailureKind,
            "invalid_request context_window_exceeded authentication permission"
            " rate_limit quota_exhausted overloaded timeout upstream unavailable",
        ),
    ],
)
def test_the_words_and_their_order(enum, words: str):
    assert [str(member) for member in enum] == words.split()
    assert [member.name for member in enum] == words.upper().split()
    assert all(member == member.value for member in enum)


def test_three_states_occupy_a_dialogue():
    busy = [state for state in TurnState if state.occupies]
    assert busy == [TurnState.PREPARING, TurnState.RUNNING, TurnState.STOPPING]


@pytest.mark.parametrize("type_", SHAPES, ids=_name)
def test_values_are_frozen_and_closed(type_: type[Value]):
    assert issubclass(type_, Value)
    made = type_.model_construct()
    for name in type_.model_fields:
        with pytest.raises(ValidationError, match="frozen"):
            setattr(made, name, None)
    with pytest.raises(ValidationError) as refused:
        type_.model_validate({"unheard_of": 1})
    assert ("unheard_of",) in [error["loc"] for error in refused.value.errors()]


@pytest.mark.parametrize(
    ("type_", "fields"),
    [
        (Choices, {"model": "m", "access": "everything"}),
        (AgentState, {"state": "asleep"}),
        (Progress, {"state": "paused"}),
        (AgentState, {"context_tokens": -1}),
        (ContextUsed, {"tokens": -1}),
        (Stamp, {"revision": 0}),
        (Stamp, {"version": 0}),
        (
            ModelOffer,
            {"id": "a", "label": "A", "provider": "p", "name": "a", "context_limit": 0},
        ),
    ],
)
def test_impossible_values_are_refused(type_: type[Value], fields: dict):
    with pytest.raises(ValidationError) as refused:
        type_.model_validate(fields)
    assert refused.value.error_count() == 1
    assert refused.value.errors()[0]["loc"] == (list(fields)[-1],)


def test_the_limits_themselves_are_accepted():
    assert AgentState(context_tokens=0).context_tokens == 0
    assert ContextUsed(tokens=0).tokens == 0
    assert ContextUsed(tokens=None).tokens is None


def test_two_dialogues_share_nothing():
    before = clock_ms()
    first, second = _dialogue(), _dialogue()
    assert first.id != second.id
    assert first.agent.epoch != second.agent.epoch
    assert before <= first.stamp.created_at <= second.stamp.changed_at <= clock_ms()
    assert Failure().details is not Failure().details
    assert Content(kind="user").raw is not Content(kind="user").raw
    assert Progress().failure.details is not Progress().failure.details
    reports = [Report(link="l", thread=None, body=TurnStarted()) for _ in range(2)]
    assert reports[0].raw is not reports[1].raw


def test_ids_and_the_clock():
    made = fresh_id()
    assert len(made) == 32
    assert set(made) <= set("0123456789abcdef")
    # Milliseconds since 1970: 13 digits until the year 2286.
    assert len(str(clock_ms())) == 13


def test_the_family_of_the_errors():
    assert DialogueError.__bases__ == (Exception,)
    for child in (
        DialogueConflict,
        DialogueMissing,
        DialogueRejected,
        DialogueUnavailable,
    ):
        assert child.__bases__ == (DialogueError,)
    assert ThreadMissing.__bases__ == (DialogueMissing,)


@pytest.mark.parametrize(
    "body",
    [
        TurnStarted(),
        TurnEnded(),
        Wrote(content=Content(kind="assistant"), origin=Origin(item="i", turn="t")),
        Asked(inquiry=Inquiry(request_id=7, kind="review", form={}, raw={})),
        Settled(request_id=7),
        Faulted(failure=Failure(message="no")),
        Noted(text="hello"),
        ContextUsed(tokens=5),
        LinkClosed(),
    ],
    ids=lambda body: type(body).__name__,
)
def test_a_report_keeps_the_type_of_its_body(body):
    report = Report(link="l", thread=None, body=body)
    assert type(report.body) is type(body)
    assert report.body == body
    assert type(body) in get_args(Body)
    assert len(get_args(Body)) == 9


def test_a_request_id_keeps_its_type():
    assert type(Settled(request_id=7).request_id) is int
    assert type(Settled(request_id="7").request_id) is str


def test_the_listener_is_awaited_with_a_report():
    assert Listener == Callable[[Report], Awaitable[None]]


def _written(port: type) -> dict[str, str]:
    """The public members in the body of a port, in the notation of `PORTS`."""
    found = {}
    for name, member in vars(port).items():
        if name.startswith("_"):
            continue
        if isinstance(member, property):
            assert member.fget is not None
            answer = inspect.signature(member.fget).return_annotation
            shown = answer.__name__ if isinstance(answer, type) else str(answer)
            found[name] = f"property -> {shown}"
            continue
        signature = inspect.signature(member)
        bare = signature.replace(
            parameters=[
                parameter.replace(annotation=inspect.Parameter.empty)
                for parameter in signature.parameters.values()
            ],
            return_annotation=inspect.Signature.empty,
        )
        prefix = "async " if inspect.iscoroutinefunction(member) else ""
        found[name] = f"{prefix}{bare}"
    return found


@pytest.mark.parametrize("port", PORTS, ids=_name)
def test_the_ports(port: type):
    assert _written(port) == PORTS[port]
    assert is_protocol(port)


def test_a_link_is_also_an_archive():
    assert ThreadArchive in AgentLink.__mro__


def test_the_three_modules_import_in_one_direction():
    """What is kept knows nothing of the agent, nor the agent of the clients."""
    kept, agent, clients = (
        {
            line.split()[1].rpartition(".")[2]
            for line in inspect.getsource(module).splitlines()
            if line.startswith("from multiagentg.")
        }
        for module in (dialogue, driving, dialogue_service)
    )
    assert kept == {"json_types"}
    assert agent == {"dialogue", "json_types"}
    assert clients == {"dialogue", "driving", "json_types"}
