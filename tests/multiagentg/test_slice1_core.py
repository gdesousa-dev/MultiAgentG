"""Slice 1 — dialogue types and their SQLite round trip.

A dialogue, a turn and its entries go into SQLite and come back by pages.
"""

import tempfile
from pathlib import Path

import pytest

from multiagentg.domain.dialogue import (
    Ask,
    Choices,
    Content,
    Dialogue,
    DialogueConflict,
    Entry,
    Progress,
    Turn,
    TurnState,
)
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.store.sqlite import SqliteStore


@pytest.mark.asyncio
async def test_failure_kind_has_quota_exhausted():
    # Critical: distinguish quota from rate limit
    assert FailureKind.QUOTA_EXHAUSTED == "quota_exhausted"
    assert FailureKind.RATE_LIMIT == "rate_limit"
    assert FailureKind.QUOTA_EXHAUSTED != FailureKind.RATE_LIMIT
    # Ensure all expected kinds exist
    assert FailureKind.CONTEXT_WINDOW_EXCEEDED
    assert FailureKind.AUTHENTICATION
    assert FailureKind.OVERLOADED
    assert FailureKind.UPSTREAM


def _entry(turn: Turn, position: int, kind: str, text: str) -> Entry:
    return Entry(
        dialogue_id=turn.dialogue_id,
        turn_id=turn.id,
        position=position,
        content=Content(kind=kind, text=text, finished=True),
    )


def test_a_dialogue_assumes_no_agent():
    dialogue = Dialogue(folder="/tmp", choices=Choices(model="test-model"))
    assert dialogue.choices.driver is None
    # Any agent program can be named: there is no closed list.
    custom = Choices(model="test-model", driver="custom-executor")
    assert custom.driver == "custom-executor"
    assert (dialogue.stamp.revision, dialogue.stamp.version) == (1, 1)
    assert dialogue.agent.epoch


@pytest.mark.asyncio
async def test_sqlite_round_trip_of_a_dialogue():
    with tempfile.TemporaryDirectory() as tmp:
        store = SqliteStore(Path(tmp) / "test.db")
        await store.start()

        choices = Choices(model="claude-sonnet-4-5", title="Test session")
        dialogue = Dialogue(folder="/tmp", choices=choices)
        created = await store.add(dialogue)
        assert created == dialogue
        fetched = await store.find(dialogue.id)
        assert (fetched.folder, fetched.choices.title) == ("/tmp", "Test session")

        ask = Ask(text="hola mundo", model="claude-sonnet-4-5")
        turn = Turn(dialogue_id=dialogue.id, ask=ask)
        first = _entry(turn, 1, "user", "hola mundo")
        moved, opened = await store.open_turn(turn, first, choices, revision=1)
        assert (moved.stamp.revision, moved.stamp.version) == (2, 2)
        assert (opened.number, opened.ask.text) == (1, "hola mundo")

        running = opened.model_copy(
            update={"progress": Progress(state=TurnState.RUNNING, submitted=True)}
        )
        answers = [
            _entry(turn, 2, "assistant", "respuesta 1"),
            _entry(turn, 3, "assistant", "respuesta 2"),
        ]
        await store.advance(dialogue.id, revision=2, turn=running, entries=answers)

        everything = await store.transcript(dialogue.id)
        assert everything.entries == (first, *answers)
        assert everything.turns == (running,)

        last = await store.transcript(dialogue.id, limit=2)
        assert last.entries == tuple(answers)
        assert last.older is not None
        earlier = await store.transcript(dialogue.id, before=last.older, limit=2)
        assert (earlier.entries, earlier.older) == ((first,), None)

        page = await store.browse(limit=10)
        assert [found.id for found in page.dialogues] == [dialogue.id]
        assert store.epoch
        assert store.cursor >= 1
        await store.close()


@pytest.mark.asyncio
async def test_sqlite_revision_conflict_detection():
    with tempfile.TemporaryDirectory() as tmp:
        store = SqliteStore(Path(tmp) / "test.db")
        await store.start()
        choices = Choices(model="test-model")
        dialogue = await store.add(Dialogue(folder="/tmp", choices=choices))

        def next_turn(position: int) -> tuple[Turn, Entry]:
            ask = Ask(text="test", model="test-model")
            turn = Turn(dialogue_id=dialogue.id, ask=ask)
            return turn, _entry(turn, position, "user", "test")

        _, opened = await store.open_turn(*next_turn(1), choices, revision=1)
        # A revision somebody else has left behind.
        with pytest.raises(DialogueConflict):
            await store.open_turn(*next_turn(2), choices, revision=1)
        # The right one, while the first turn still occupies the dialogue.
        with pytest.raises(DialogueConflict):
            await store.open_turn(*next_turn(2), choices, revision=2)

        completed = opened.model_copy(
            update={"progress": Progress(state=TurnState.COMPLETED)}
        )
        fresh = await store.advance(dialogue.id, revision=2, turn=completed)
        _, second = await store.open_turn(
            *next_turn(2), choices, revision=fresh.stamp.revision
        )
        assert second.number == 2
        await store.close()
