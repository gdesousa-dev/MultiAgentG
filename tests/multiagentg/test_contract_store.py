"""The dialogue store: what is on disk, and what each operation leaves behind.

A database written by an installed version has to open in the next one, so the tables
are compared one by one with what is written here.
"""

import asyncio
import inspect
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path

import pytest
import pytest_asyncio

from multiagentg.domain.dialogue import (
    AccessLevel,
    AgentState,
    Ask,
    Choices,
    Content,
    Dialogue,
    DialogueConflict,
    DialogueMark,
    DialogueMissing,
    DialogueReads,
    DialogueState,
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
    Turn,
    TurnState,
    clock_ms,
)
from multiagentg.infrastructure.store import SqliteStore
from multiagentg.infrastructure.store import sqlite as sqlite_module

pytestmark = pytest.mark.asyncio

# table: "column TYPE", with `!` when it refuses NULL, `#` when it is in the key.
TABLES = {
    "code_sessions": "id TEXT!# cwd TEXT! model TEXT! reasoning_effort TEXT "
    "harness_type TEXT mode TEXT! title TEXT! title_search TEXT! cwd_search TEXT! "
    "auto_title INTEGER! native_thread_id TEXT native_permission_defaults TEXT "
    "native_may_have_input INTEGER! revision INTEGER! version INTEGER! epoch TEXT! "
    "status TEXT! error TEXT context_used_tokens INTEGER created_at INTEGER! "
    "updated_at INTEGER!",
    "code_runs": "session_id TEXT!# id TEXT!# ordinal INTEGER! text TEXT! model TEXT! "
    "reasoning_effort TEXT mode TEXT! status TEXT! submission_started INTEGER! "
    "native_turn_id TEXT stop_requested INTEGER! error TEXT error_details TEXT! "
    "created_at INTEGER! finished_at INTEGER",
    "code_items": "session_id TEXT!# id TEXT!# run_id TEXT! sequence INTEGER! "
    "native_turn_id TEXT native_item_id TEXT kind TEXT! title TEXT! text TEXT! "
    "detail TEXT! complete INTEGER! raw TEXT!",
    "code_prompts": "session_id TEXT!# id TEXT!# generation TEXT! request_id TEXT! "
    "native_turn_id TEXT native_item_id TEXT kind TEXT! form TEXT! raw TEXT! "
    "status TEXT! response_id TEXT error TEXT",
    "code_deleted": "id TEXT!#",
    "provider_health": "provider_id TEXT!# model_id TEXT!# state TEXT! "
    "reset_at INTEGER fails INTEGER last_error TEXT last_seen_at INTEGER",
    "model_rankings": "model_ref TEXT!# band TEXT! score REAL context_window INTEGER "
    "supports_tools INTEGER measured_at INTEGER source TEXT! notes TEXT",
    "metadata": "key TEXT!# value TEXT!",
}

UNIQUE = {
    "code_runs": {
        ("session_id", "id"),
        ("session_id", "ordinal"),
        ("session_id", "native_turn_id"),
        ("session_id",),  # partial: one active run per session
    },
    "code_items": {
        ("session_id", "id"),
        ("session_id", "sequence"),
        ("session_id", "native_turn_id", "native_item_id"),
    },
    "code_prompts": {
        ("session_id", "id"),
        ("session_id", "generation", "request_id"),
        ("session_id", "response_id"),
    },
}

# table: {(own columns, other table, its columns)}; every one deletes in cascade.
FOREIGN = {
    "code_runs": {(("session_id",), "code_sessions", ("id",))},
    "code_items": {
        (("session_id",), "code_sessions", ("id",)),
        (("session_id", "run_id"), "code_runs", ("session_id", "id")),
    },
    "code_prompts": {
        (("session_id",), "code_sessions", ("id",)),
        (("session_id", "id"), "code_items", ("session_id", "id")),
    },
}


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "mag.db"


@pytest_asyncio.fixture
async def store(path: Path) -> AsyncIterator[SqliteStore]:
    opened = SqliteStore(path)
    await opened.start()
    yield opened
    await opened.close()


def _rows(path: Path, sql: str, *parameters: object) -> list[tuple]:
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(sql, parameters).fetchall()


def _dialogue(*, moment: int | None = None, **choices) -> Dialogue:
    """A dialogue in `/w`, last changed at `moment`."""
    made = Dialogue(
        folder="/w", choices=Choices.model_validate({"model": "m"} | choices)
    )
    if moment is None:
        return made
    return made.model_copy(update={"stamp": Stamp(created_at=1, changed_at=moment)})


def _turn(dialogue: Dialogue, **fields) -> Turn:
    ask = Ask(text="t", model="m")
    return Turn.model_validate({"dialogue_id": dialogue.id, "ask": ask, **fields})


def _entry(turn: Turn, position: int, text: str = "", **fields) -> Entry:
    base = {"dialogue_id": turn.dialogue_id, "turn_id": turn.id, "position": position}
    return Entry.model_validate(
        {**base, "content": Content(kind="user", text=text), **fields}
    )


def _question(entry: Entry, **fields) -> Question:
    inquiry = Inquiry(request_id="r", kind="approval", form={"z": 1, "a": 2}, raw={})
    base = {"dialogue_id": entry.dialogue_id, "entry_id": entry.id, "link": "g"}
    return Question.model_validate({**base, "inquiry": inquiry, **fields})


def _at(turn: Turn, state: TurnState, **fields) -> Turn:
    progress = turn.progress.model_copy(update={"state": state, **fields})
    return turn.model_copy(update={"progress": progress})


async def _opened(store: SqliteStore) -> tuple[Dialogue, Turn]:
    dialogue = await store.add(_dialogue())
    turn = _turn(dialogue)
    return await store.open_turn(turn, _entry(turn, 1), dialogue.choices, revision=1)


# --------------------------------------------------------------------- on disk
async def test_the_tables_are_the_ones_installed_databases_have(store, path: Path):
    names = {
        row[0]
        for row in _rows(path, "SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert names == set(TABLES)
    for table, expected in TABLES.items():
        columns = [
            f"{name} {kind}{'!' if notnull else ''}{'#' if key else ''}"
            for _, name, kind, notnull, _, key in _rows(
                path, f"PRAGMA table_info({table})"
            )
        ]
        assert set(columns) == {
            f"{a} {b}"
            for a, b in zip(expected.split()[::2], expected.split()[1::2], strict=True)
        }, table


async def test_the_keys_between_tables(store, path: Path):
    for table, expected in UNIQUE.items():
        found = {
            tuple(r[2] for r in _rows(path, f"PRAGMA index_info('{row[1]}')"))
            for row in _rows(path, f"PRAGMA index_list({table})")
            if row[2]
        }
        assert found == expected, table
    for table, expected in FOREIGN.items():
        keys: dict[int, list[tuple]] = {}
        for row in _rows(path, f"PRAGMA foreign_key_list({table})"):
            keys.setdefault(row[0], []).append(row)
        found = {
            (tuple(r[3] for r in rows), rows[0][2], tuple(r[4] for r in rows))
            for rows in keys.values()
        }
        assert found == expected, table
        assert {r[6] for rows in keys.values() for r in rows} == {"CASCADE"}


@pytest.mark.parametrize(
    ("table", "values"),
    [
        ("provider_health", {"provider_id": "p", "model_id": "m", "state": "other"}),
        ("model_rankings", {"model_ref": "r", "band": "D", "source": "bench"}),
    ],
)
async def test_the_shared_tables_refuse_other_words(store, path, table, values):
    with (
        closing(sqlite3.connect(path)) as connection,
        pytest.raises(sqlite3.IntegrityError),
    ):
        connection.execute(
            f"INSERT INTO {table}({','.join(values)}) VALUES(?,?,?)",
            tuple(values.values()),
        )


async def test_the_shared_tables_take_the_words_in_use(store, path: Path):
    with closing(sqlite3.connect(path)) as connection:
        for state in ("ok", "cooling", "exhausted", "auth_dead"):
            connection.execute(
                "INSERT INTO provider_health(provider_id, model_id, state) VALUES(?,?,?)",
                ("p", state, state),
            )
        for band in ("S", "A", "B", "C", "unmeasured"):
            connection.execute(
                "INSERT INTO model_rankings(model_ref, band, source) VALUES(?,?,'bench')",
                (band, band),
            )
        fails = connection.execute("SELECT DISTINCT fails FROM provider_health")
        assert fails.fetchall() == [(0,)]


async def test_the_file_is_in_wal_mode(store, path: Path):
    assert _rows(path, "PRAGMA journal_mode") == [("wal",)]


async def test_how_a_dialogue_is_written(store, path: Path):
    dialogue = Dialogue(
        folder="C:/Taller",
        choices=Choices(title="ÁRBOL Straße", title_is_automatic=False, model="m"),
        agent=AgentState(grants={"b": [1, None], "a": "ñ"}),
    )
    await store.add(dialogue)
    (row,) = _rows(
        path,
        "SELECT title_search, cwd_search, auto_title, native_permission_defaults,"
        " status, revision FROM code_sessions WHERE id = ?",
        dialogue.id,
    )
    assert row == (
        "árbol strasse",
        "c:/taller",
        0,
        json.dumps({"a": "ñ", "b": [1, None]}, separators=(",", ":")),
        "ready",
        1,
    )
    assert await store.find(dialogue.id) == dialogue


# One row of each kind with every column filled and one with every optional column
# NULL, as an installed version leaves them. No two values are equal, so a pair of
# columns read or written the wrong way round is seen; the flags, which can only be 0
# or 1, differ within their pair.
FULL_ROWS: dict[str, dict[str, object]] = {
    "code_sessions": {
        "id": "d1",
        "cwd": "C:/Obra",
        "cwd_search": "c:/obra",
        "title": "Título",
        "title_search": "título",
        "auto_title": 0,
        "harness_type": "driver-1",
        "model": "model-1",
        "reasoning_effort": "effort-1",
        "mode": "full_access",
        "status": "delete_uncertain",
        "native_thread_id": "thread-1",
        "native_permission_defaults": '{"a":[1],"b":"\\u00f1"}',
        "native_may_have_input": 1,
        "context_used_tokens": 101,
        "error": "error-1",
        "epoch": "epoch-1",
        "revision": 102,
        "version": 103,
        "created_at": 104,
        "updated_at": 105,
    },
    "code_runs": {
        "session_id": "d1",
        "id": "t1",
        "ordinal": 201,
        "text": "text-2",
        "model": "model-2",
        "mode": "auto_review",
        "reasoning_effort": "effort-2",
        "status": "failed",
        "submission_started": 1,
        "stop_requested": 0,
        "native_turn_id": "agent-turn-2",
        "error": "error-2",
        "error_details": '{"why":2}',
        "created_at": 202,
        "finished_at": 203,
    },
    "code_items": {
        "session_id": "d1",
        "id": "e1",
        "run_id": "t1",
        "sequence": 301,
        "native_turn_id": "agent-turn-3",
        "native_item_id": "agent-item-3",
        "kind": "kind-3",
        "title": "title-3",
        "text": "text-3",
        "detail": "detail-3",
        "complete": 1,
        "raw": '{"raw":3}',
    },
    "code_prompts": {
        "session_id": "d1",
        "id": "e1",
        "generation": "link-4",
        "request_id": "404",
        "native_turn_id": "agent-turn-4",
        "native_item_id": "agent-item-4",
        "kind": "kind-4",
        "form": '{"form":4}',
        "raw": '{"raw":4}',
        "status": "answering",
        "response_id": "answer-4",
        "error": "error-4",
    },
}
# What changes in the second row: its keys, and NULL in all that may be.
BARE_ROWS: dict[str, dict[str, object]] = {
    "code_sessions": FULL_ROWS["code_sessions"]
    | {"id": "d2", "auto_title": 1, "native_may_have_input": 0}
    | dict.fromkeys(
        (
            "harness_type",
            "reasoning_effort",
            "native_thread_id",
            "native_permission_defaults",
            "context_used_tokens",
            "error",
        )
    ),
    "code_runs": FULL_ROWS["code_runs"]
    | {"session_id": "d2", "id": "t2", "submission_started": 0, "stop_requested": 1}
    | {"error_details": "{}"}
    | dict.fromkeys(("reasoning_effort", "native_turn_id", "error", "finished_at")),
    "code_items": FULL_ROWS["code_items"]
    | {"session_id": "d2", "id": "e2", "run_id": "t2", "complete": 0}
    | dict.fromkeys(("native_turn_id", "native_item_id")),
    "code_prompts": FULL_ROWS["code_prompts"]
    | {"session_id": "d2", "id": "e2"}
    | dict.fromkeys(("native_turn_id", "native_item_id", "response_id", "error")),
}

FULL_VALUES = (
    Dialogue(
        id="d1",
        folder="C:/Obra",
        choices=Choices(
            title="Título",
            title_is_automatic=False,
            driver="driver-1",
            model="model-1",
            effort="effort-1",
            access=AccessLevel.FULL_ACCESS,
        ),
        agent=AgentState(
            state=DialogueState.DELETE_UNCERTAIN,
            thread="thread-1",
            grants={"b": "ñ", "a": [1]},
            may_have_input=True,
            context_tokens=101,
            error="error-1",
            epoch="epoch-1",
        ),
        stamp=Stamp(revision=102, version=103, created_at=104, changed_at=105),
    ),
    Turn(
        dialogue_id="d1",
        id="t1",
        number=201,
        ask=Ask(text="text-2", model="model-2", access=AccessLevel.AUTO_REVIEW),
        progress=Progress(
            state=TurnState.FAILED,
            submitted=True,
            stop_requested=False,
            effort="effort-2",
            agent_turn="agent-turn-2",
            failure=Failure(details={"why": 2}, message="error-2"),
            finished_at=203,
        ),
        created_at=202,
    ),
    Entry(
        dialogue_id="d1",
        turn_id="t1",
        id="e1",
        position=301,
        content=Content(
            kind="kind-3",
            title="title-3",
            text="text-3",
            detail="detail-3",
            finished=True,
            raw={"raw": 3},
        ),
        origin=Origin(item="agent-item-3", turn="agent-turn-3"),
    ),
    Question(
        dialogue_id="d1",
        entry_id="e1",
        link="link-4",
        inquiry=Inquiry(
            request_id="404",
            kind="kind-4",
            form={"form": 4},
            raw={"raw": 4},
            origin=Origin(item="agent-item-4", turn="agent-turn-4"),
        ),
        state=QuestionState.ANSWERING,
        answer_id="answer-4",
        error="error-4",
    ),
)
BARE_VALUES = (
    Dialogue(
        id="d2",
        folder="C:/Obra",
        choices=Choices(
            title="Título", model="model-1", access=AccessLevel.FULL_ACCESS
        ),
        agent=AgentState(state=DialogueState.DELETE_UNCERTAIN, epoch="epoch-1"),
        stamp=Stamp(revision=102, version=103, created_at=104, changed_at=105),
    ),
    Turn(
        dialogue_id="d2",
        id="t2",
        number=201,
        ask=Ask(text="text-2", model="model-2", access=AccessLevel.AUTO_REVIEW),
        progress=Progress(state=TurnState.FAILED, stop_requested=True),
        created_at=202,
    ),
    Entry(
        dialogue_id="d2",
        turn_id="t2",
        id="e2",
        position=301,
        content=Content(
            kind="kind-3",
            title="title-3",
            text="text-3",
            detail="detail-3",
            raw={"raw": 3},
        ),
    ),
    Question(
        dialogue_id="d2",
        entry_id="e2",
        link="link-4",
        inquiry=Inquiry(
            request_id="404", kind="kind-4", form={"form": 4}, raw={"raw": 4}
        ),
        state=QuestionState.ANSWERING,
    ),
)
STORED = pytest.mark.parametrize(
    ("rows", "values"),
    [(FULL_ROWS, FULL_VALUES), (BARE_ROWS, BARE_VALUES)],
    ids=["full", "bare"],
)


@STORED
async def test_a_file_of_an_installed_version_is_read(path: Path, rows, values):
    """The file is made here, column by column, without any help from the store."""
    dialogue, turn, entry, question = values
    with closing(sqlite3.connect(path)) as connection:
        for table, columns in TABLES.items():
            words = columns.split()
            pairs = list(zip(words[::2], words[1::2], strict=True))
            fields = [
                f"{name} {kind.rstrip('!#')}{' NOT NULL' if '!' in kind else ''}"
                for name, kind in pairs
            ]
            keys = ", ".join(name for name, kind in pairs if "#" in kind)
            connection.execute(
                f"CREATE TABLE {table}({', '.join(fields)}, PRIMARY KEY({keys}))"
            )
        connection.execute("INSERT INTO metadata VALUES('epoch', 'theirs')")
        connection.execute("INSERT INTO metadata VALUES('cursor', '41')")
        for table, row in rows.items():
            assert set(row) == set(TABLES[table].split()[::2]), table
            connection.execute(
                f"INSERT INTO {table}({', '.join(row)}) "
                f"VALUES({', '.join('?' * len(row))})",
                tuple(row.values()),
            )
        connection.commit()

    store = SqliteStore(path)
    await store.start()
    assert (store.epoch, store.cursor) == ("theirs", 41)
    assert await store.find(dialogue.id) == dialogue
    assert await store.turns(dialogue.id) == (turn,)
    assert (await store.transcript(dialogue.id)).entries == (entry,)
    assert await store.questions(dialogue.id) == (question,)
    await store.close()


@STORED
async def test_the_store_writes_the_rows_an_installed_version_reads(
    store, path: Path, rows, values
):
    dialogue, turn, entry, question = values
    await store.add(dialogue)
    await store.advance(
        dialogue.id, revision=102, turn=turn, entries=[entry], questions=[question]
    )
    for table, row in rows.items():
        written = _rows(path, f"SELECT {', '.join(row)} FROM {table}")
        assert written == [tuple(row.values())], table


async def test_epoch_and_cursor_survive_a_restart(path: Path):
    first, second = SqliteStore(str(path)), SqliteStore(path)
    await first.start()
    assert first.cursor == 0
    await _opened(first)
    state = (first.epoch, first.cursor)
    assert state[1] == 1
    assert dict(_rows(path, "SELECT key, value FROM metadata")) == {
        "epoch": first.epoch,
        "cursor": "1",
    }
    await first.close()
    await second.start()
    assert (second.epoch, second.cursor) == state
    await second.close()
    await second.close()


async def test_a_store_in_memory_leaves_no_file(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = SqliteStore()
    await store.start()
    dialogue = await store.add(_dialogue())
    assert await store.find(dialogue.id) == dialogue
    await store.close()
    assert list(tmp_path.iterdir()) == []


async def test_the_store_fulfils_both_ports(store: SqliteStore):
    reads: DialogueReads = store
    writes: DialogueWrites = store
    for port in (DialogueReads, DialogueWrites):
        for name, member in vars(port).items():
            if name.startswith("_"):
                continue
            own = vars(SqliteStore)[name]
            if isinstance(member, property):
                assert isinstance(own, property), name
                continue
            assert inspect.signature(own) == inspect.signature(member), name
            assert inspect.iscoroutinefunction(own), name
    assert reads is writes


# ------------------------------------------------------------------- dialogues
async def test_a_missing_dialogue_is_not_found(store):
    with pytest.raises(DialogueMissing):
        await store.find("nope")
    with pytest.raises(DialogueMissing):
        await store.choose("nope", Choices(model="m"), revision=1)
    with pytest.raises(DialogueMissing):
        await store.advance("nope", revision=1)
    turn = _turn(_dialogue())
    with pytest.raises(DialogueMissing):
        await store.open_turn(turn, _entry(turn, 1), Choices(model="m"), revision=1)
    assert await store.was_removed("nope") is False
    assert await store.turn("nope") is None
    assert await store.turn("nope", "nope") is None
    assert await store.turns("nope") == await store.questions("nope") == ()
    transcript = await store.transcript("nope")
    assert (transcript.entries, transcript.turns, transcript.older) == ((), (), None)


async def test_a_failed_write_leaves_the_store_usable(store):
    dialogue = await store.add(_dialogue())
    with pytest.raises(sqlite3.IntegrityError):
        await store.add(dialogue)
    assert (await store.browse(limit=10)).dialogues == (dialogue,)


async def test_dialogues_are_listed_newest_first_by_pages(store):
    made = [
        await store.add(_dialogue(moment=moment).model_copy(update={"id": name}))
        for name, moment in [("a", 5), ("b", 9), ("c", 5), ("d", 1)]
    ]
    a, b, c, d = made
    page = await store.browse(limit=2)
    assert (page.dialogues, page.older) == ((b, c), DialogueMark(5, "c"))
    page = await store.browse(after=page.older, limit=2)
    assert (page.dialogues, page.older) == ((a, d), None)


async def test_a_search_looks_in_title_and_folder_ignoring_case(store):
    titled = await store.add(_dialogue(title="ÁRBOL", moment=2))
    placed = _dialogue(moment=1).model_copy(update={"folder": "/x/Árboles"})
    await store.add(placed)
    await store.add(_dialogue())
    page = await store.browse("árbol", limit=10)
    assert page.dialogues == (titled, placed)


async def test_a_search_is_paged_with_its_mark(store):
    newest, middle, oldest = [
        await store.add(_dialogue(title=f"match {moment}", moment=moment))
        for moment in (3, 2, 1)
    ]
    await store.add(_dialogue(title="other", moment=2))
    pages, mark = [], None
    for _ in range(3):
        page = await store.browse("match", after=mark, limit=1)
        pages.append(page.dialogues)
        mark = page.older
    assert pages == [(newest,), (middle,), (oldest,)]
    assert mark is None


@pytest.mark.parametrize(
    ("search", "found"), [("%", "100%"), ("_", "a_b"), ("0%", "100%"), ("a_b", "a_b")]
)
async def test_a_search_takes_wildcard_signs_as_text(store, search: str, found: str):
    for title in ("100%", "100x", "a_b", "axb"):
        await store.add(_dialogue(title=title))
    page = await store.browse(search, limit=10)
    assert [dialogue.choices.title for dialogue in page.dialogues] == [found]


async def test_choosing_changes_only_the_choices(store):
    dialogue = await store.add(_dialogue(moment=1))
    choices = Choices(
        title="New",
        title_is_automatic=False,
        driver="h",
        model="other",
        effort="high",
        access=AccessLevel.FULL_ACCESS,
    )
    cursor, before = store.cursor, clock_ms()
    changed = await store.choose(dialogue.id, choices, revision=1)
    assert before <= changed.stamp.changed_at <= clock_ms()
    assert changed == dialogue.model_copy(
        update={
            "choices": choices,
            "stamp": Stamp(
                revision=2,
                version=2,
                created_at=1,
                changed_at=changed.stamp.changed_at,
            ),
        }
    )
    assert store.cursor == cursor
    assert (await store.browse("new", limit=9)).dialogues == (changed,)
    with pytest.raises(DialogueConflict):
        await store.choose(dialogue.id, choices, revision=1)
    assert await store.find(dialogue.id) == changed


async def test_removing_takes_everything_and_is_remembered(store, path: Path):
    dialogue, _ = await _opened(store)
    await store.remove(dialogue.id)
    await store.remove(dialogue.id)
    assert await store.was_removed(dialogue.id) is True
    assert await store.removals_pending() == ()
    for table in ("code_sessions", "code_runs", "code_items"):
        assert _rows(path, f"SELECT * FROM {table}") == []
    assert _rows(path, "SELECT id FROM code_deleted") == [(dialogue.id,)]


async def test_a_dialogue_still_here_with_its_mark_is_pending(store, path: Path):
    dialogue = await store.add(_dialogue())
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("INSERT INTO code_deleted(id) VALUES(?)", (dialogue.id,))
        connection.commit()
    assert await store.removals_pending() == (dialogue,)


# ----------------------------------------------------------- turns and entries
async def test_opening_a_turn_numbers_it_and_moves_the_dialogue(store):
    dialogue = await store.add(_dialogue(moment=1))
    turn = _turn(dialogue, number=7)
    entry = _entry(turn, 1, "hello")
    choices = Choices(title="T", model="other")
    cursor = store.cursor
    moved, opened = await store.open_turn(turn, entry, choices, revision=1)
    assert opened == turn.model_copy(update={"number": 1})
    assert (moved.stamp.revision, moved.stamp.version) == (2, 2)
    assert (moved.choices, moved.agent) == (choices, dialogue.agent)
    assert moved.stamp.changed_at > 1
    assert store.cursor == cursor + 1
    assert await store.find(dialogue.id) == moved
    assert await store.turn(dialogue.id, turn.id) == opened
    assert await store.turn(dialogue.id) == opened
    assert (await store.transcript(dialogue.id)).entries == (entry,)


async def test_one_turn_at_a_time(store):
    dialogue, turn = await _opened(store)
    second = _turn(dialogue)
    asked = (second, _entry(second, 2), dialogue.choices)
    cursor = store.cursor
    for state in (TurnState.PREPARING, TurnState.RUNNING, TurnState.STOPPING):
        await store.advance(dialogue.id, revision=2, turn=_at(turn, state))
        cursor += 1
        with pytest.raises(DialogueConflict):
            await store.open_turn(*asked, revision=2)
    assert (await store.find(dialogue.id), store.cursor) == (dialogue, cursor)
    done = _at(turn, TurnState.COMPLETED, finished_at=9)
    await store.advance(dialogue.id, revision=2, turn=done)
    with pytest.raises(DialogueConflict):
        await store.open_turn(*asked, revision=1)
    _, opened = await store.open_turn(*asked, revision=2)
    assert opened.number == 2
    assert await store.turns(dialogue.id) == (done, opened)
    assert await store.turn(dialogue.id) == opened
    assert await store.turn(dialogue.id, turn.id) == done


async def test_a_transcript_pages_backwards_across_turns(store):
    dialogue, turn = await _opened(store)
    done = _at(turn, TurnState.COMPLETED)
    more = [_entry(turn, 2), _entry(turn, 3)]
    await store.advance(dialogue.id, revision=2, turn=done, entries=more)
    second = _turn(dialogue)
    _, opened = await store.open_turn(
        second, _entry(second, 4), dialogue.choices, revision=2
    )

    def positions(transcript) -> list[int]:
        return [entry.position for entry in transcript.entries]

    everything = await store.transcript(dialogue.id)
    assert positions(everything) == [1, 2, 3, 4]
    assert (everything.turns, everything.older) == ((done, opened), None)

    page = await store.transcript(dialogue.id, limit=2)
    assert positions(page) == [3, 4]
    assert (page.turns, page.older) == ((done, opened), EntryMark(1, 3))
    page = await store.transcript(dialogue.id, before=page.older, limit=2)
    assert positions(page) == [1, 2]
    assert (page.turns, page.older) == ((done,), None)

    page = await store.transcript(dialogue.id, before=EntryMark(2, 4), limit=2)
    assert positions(page) == [2, 3]
    assert positions(await store.transcript(dialogue.id, limit=1)) == [4]


# ------------------------------------------------------------------- advancing
async def test_advancing_replaces_the_agent_state_and_stamps_it(store):
    """The store alone counts: the caller cannot choose the numbers or the time."""
    dialogue, _ = await _opened(store)
    agent = AgentState(
        state=DialogueState.DELETE_UNCERTAIN,
        thread="n",
        grants={"a": 1},
        may_have_input=True,
        context_tokens=5,
        error="why",
        epoch="e",
    )
    cursor, before = store.cursor, clock_ms()
    advanced = await store.advance(dialogue.id, revision=2, agent=agent)
    assert store.cursor == cursor + 1
    assert (advanced.agent, advanced.choices) == (agent, dialogue.choices)
    assert (advanced.stamp.revision, advanced.stamp.version) == (3, 3)
    assert before <= advanced.stamp.changed_at <= clock_ms()
    assert await store.find(dialogue.id) == advanced
    with pytest.raises(DialogueConflict):
        await store.advance(dialogue.id, revision=2, agent=agent)
    again = await store.advance(
        dialogue.id, revision=advanced.stamp.revision, agent=agent
    )
    assert again.stamp.revision == 4


async def test_advancing_without_an_agent_state_leaves_the_dialogue(store):
    dialogue, turn = await _opened(store)
    cursor = store.cursor
    assert await store.advance(dialogue.id, revision=2) == dialogue
    entries = [_entry(turn, 2)]
    assert await store.advance(dialogue.id, revision=2, entries=entries) == dialogue
    assert await store.find(dialogue.id) == dialogue
    assert store.cursor == cursor + 2


async def test_advancing_inserts_or_updates_but_keeps_identity(store):
    dialogue, turn = await _opened(store)
    (entry,) = (await store.transcript(dialogue.id)).entries
    failure = Failure(details={"x": 1}, message="e")
    failed = _at(turn, TurnState.FAILED, failure=failure, effort="low", submitted=True)
    asked_turn = failed.model_copy(
        update={
            "ask": Ask(text="ignored", model="ignored", access=AccessLevel.CONFIG),
            "number": 9,
            "created_at": 1,
        }
    )
    grown = entry.model_copy(
        update={
            "content": Content(kind="user", text="longer", finished=True),
            "origin": Origin(item="i", turn="t"),
        }
    )
    asked_entry = grown.model_copy(update={"position": 5, "turn_id": "ignored"})
    added = _entry(turn, 2)
    await store.advance(
        dialogue.id, revision=2, turn=asked_turn, entries=[asked_entry, added]
    )
    assert await store.turn(dialogue.id) == failed
    assert (await store.transcript(dialogue.id)).entries == (grown, added)


async def test_a_failed_advance_writes_nothing(store):
    dialogue, turn = await _opened(store)
    before, cursor = await store.transcript(dialogue.id), store.cursor
    taken = _entry(turn, 1)  # its position is taken
    with pytest.raises(sqlite3.IntegrityError):
        await store.advance(
            dialogue.id,
            revision=2,
            agent=AgentState(error="lost"),
            turn=_at(turn, TurnState.COMPLETED),
            entries=[_entry(turn, 2), taken],
        )
    assert await store.transcript(dialogue.id) == before
    assert await store.turn(dialogue.id) == turn
    assert (await store.find(dialogue.id), store.cursor) == (dialogue, cursor)


# ------------------------------------------------------------------- questions
async def test_a_question_is_claimed_once(store):
    dialogue, turn = await _opened(store)
    entry = _entry(turn, 2)
    question = _question(entry)
    await store.advance(dialogue.id, revision=2, entries=[entry], questions=[question])
    assert await store.questions(dialogue.id) == (question,)

    with pytest.raises(DialogueMissing):
        await store.claim(dialogue.id, "nope", answer_id="one", link="g")
    with pytest.raises(DialogueConflict):
        await store.claim(dialogue.id, entry.id, answer_id="one", link="other")

    claimed = await store.claim(dialogue.id, entry.id, answer_id="one", link="g")
    assert claimed == question.model_copy(
        update={"state": QuestionState.ANSWERING, "answer_id": "one"}
    )
    # The same answer again is the same claim, also from the connection that came
    # after a reconnection; another one is late.
    for link in ("g", "g2"):
        again = await store.claim(dialogue.id, entry.id, answer_id="one", link=link)
        assert again == claimed
    with pytest.raises(DialogueConflict):
        await store.claim(dialogue.id, entry.id, answer_id="two", link="g")

    resolved = claimed.model_copy(update={"state": QuestionState.RESOLVED})
    await store.advance(dialogue.id, revision=2, questions=[resolved])
    assert await store.questions(dialogue.id) == (resolved,)


async def test_a_numeric_request_id_comes_back_as_text(store):
    dialogue, turn = await _opened(store)
    entry = _entry(turn, 2)
    inquiry = Inquiry(request_id=7, kind="k", form={}, raw={})
    question = _question(entry, inquiry=inquiry)
    await store.advance(dialogue.id, revision=2, entries=[entry], questions=[question])
    (stored,) = await store.questions(dialogue.id)
    assert stored.inquiry.request_id == "7"


async def test_a_question_needs_its_entry(store):
    dialogue, turn = await _opened(store)
    with pytest.raises(sqlite3.IntegrityError):
        await store.advance(
            dialogue.id, revision=2, questions=[_question(_entry(turn, 2))]
        )


# ------------------------------------------------- several users of one file
@pytest.fixture
def impatient(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever waits for a lock that is never freed gives up soon."""
    monkeypatch.setattr(sqlite_module, "_BUSY_TIMEOUT_SECONDS", 0.2)


@pytest.mark.usefixtures("impatient")
async def test_a_complete_file_opens_while_another_process_writes(path: Path):
    first = SqliteStore(path)
    await first.start()
    await first.close()
    with closing(sqlite3.connect(path, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        other.execute("INSERT INTO code_deleted(id) VALUES('x')")
        second = SqliteStore(path)
        await second.start()
        assert (second.epoch, second.cursor) == (first.epoch, first.cursor)
        await second.close()
        other.execute("ROLLBACK")


@pytest.mark.parametrize(
    "damage",
    [
        "DROP INDEX code_items_run",
        "DROP TABLE model_rankings",
        "DELETE FROM metadata WHERE key = 'cursor'",
    ],
)
async def test_what_a_file_lacks_is_added_when_it_opens(path: Path, damage: str):
    first = SqliteStore(path)
    await first.start()
    await first.close()
    names = "SELECT name FROM sqlite_master ORDER BY name"
    complete = _rows(path, names)
    with closing(sqlite3.connect(path)) as other:
        other.execute(damage)
        other.commit()
    second = SqliteStore(path)
    await second.start()
    assert (second.epoch, second.cursor) == (first.epoch, 0)
    await second.close()
    assert _rows(path, names) == complete


async def test_a_first_start_waits_for_whoever_holds_the_file(path: Path):
    other = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    other.execute("PRAGMA journal_mode = DELETE")
    other.execute("CREATE TABLE theirs(id)")
    other.execute("BEGIN")
    other.execute("SELECT * FROM theirs").fetchall()
    free = asyncio.get_running_loop().call_later(0.3, other.execute, "COMMIT")
    store = SqliteStore(path)
    try:
        await store.start()
        assert store.epoch
        await store.close()
    finally:
        free.cancel()
        other.close()


async def test_first_starts_at_once_share_one_epoch(tmp_path: Path):
    for number in range(8):
        stores = [SqliteStore(tmp_path / f"{number}.db") for _ in range(4)]
        await asyncio.gather(*(store.start() for store in stores))
        assert len({store.epoch for store in stores}) == 1
        await asyncio.gather(*(store.close() for store in stores))


async def test_a_second_start_waits_until_the_store_is_open(path: Path):
    store = SqliteStore(path)
    first = asyncio.create_task(store.start())
    await asyncio.sleep(0)
    await store.start()
    assert store.epoch
    assert (await store.browse(limit=1)).dialogues == ()
    await first
    await store.close()


async def test_a_failed_start_fails_for_everybody_and_can_be_repeated(path: Path):
    path.write_bytes(b"this is not a database, " * 50)
    store = SqliteStore(path)
    results = await asyncio.gather(store.start(), store.start(), return_exceptions=True)
    assert [type(result) for result in results] == [sqlite3.DatabaseError] * 2
    path.unlink()
    await store.start()
    assert store.epoch
    await store.close()


async def test_two_stores_on_one_file_open_one_turn(path: Path, store: SqliteStore):
    """Ten requests from two processes: reading and writing are one transaction."""
    dialogue = await store.add(_dialogue())
    other = SqliteStore(path)
    await other.start()
    attempts = []
    for number in range(10):
        turn = _turn(dialogue)
        user = store if number % 2 else other
        attempts.append(
            user.open_turn(turn, _entry(turn, 1), dialogue.choices, revision=1)
        )
    results = await asyncio.gather(*attempts, return_exceptions=True)
    await other.close()
    refused = [result for result in results if isinstance(result, BaseException)]
    assert [type(error) for error in refused] == [DialogueConflict] * 9
    assert len(await store.turns(dialogue.id)) == 1
