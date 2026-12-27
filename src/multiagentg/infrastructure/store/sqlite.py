"""The dialogue store: dialogues, turns, entries and questions in one SQLite file.

The file outlives the program and is shared with other adapters and with other
installed versions, so the tables are only ever created, never reshaped. Their names
and those of their columns are older than the types of `domain.dialogue`: the `_Table`
of each kind says which column holds which field.

All of SQLite happens on a single worker thread that owns the connection: the event
loop never blocks on it, and operations run one after another. Each operation is
one transaction.
"""

import asyncio
import json
import re
import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from operator import attrgetter
from pathlib import Path

from multiagentg.domain.dialogue import (
    AgentState,
    Choices,
    Dialogue,
    DialogueConflict,
    DialogueMark,
    DialogueMissing,
    DialoguePage,
    Entry,
    EntryMark,
    Question,
    QuestionState,
    Transcript,
    Turn,
    TurnState,
    Value,
    clock_ms,
    fresh_id,
)

_MEMORY = ":memory:"
_BUSY_TIMEOUT_SECONDS = 10
_BUSY_PAUSE_SECONDS = 0.05
_BUSY_CODES = frozenset({sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED})

_ACTIVE = ", ".join(f"'{state}'" for state in TurnState if state.occupies)

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS code_sessions(
        id TEXT NOT NULL PRIMARY KEY,
        cwd TEXT NOT NULL,
        model TEXT NOT NULL,
        reasoning_effort TEXT,
        harness_type TEXT,
        mode TEXT NOT NULL,
        title TEXT NOT NULL,
        title_search TEXT NOT NULL,
        cwd_search TEXT NOT NULL,
        auto_title INTEGER NOT NULL CHECK(auto_title IN (0, 1)),
        native_thread_id TEXT,
        native_permission_defaults TEXT,
        native_may_have_input INTEGER NOT NULL
            CHECK(native_may_have_input IN (0, 1)),
        revision INTEGER NOT NULL CHECK(revision > 0),
        version INTEGER NOT NULL CHECK(version > 0),
        epoch TEXT NOT NULL,
        status TEXT NOT NULL
            CHECK(status IN ('ready', 'deleting', 'delete_uncertain')),
        error TEXT,
        context_used_tokens INTEGER,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS code_runs(
        session_id TEXT NOT NULL
            REFERENCES code_sessions(id) ON DELETE CASCADE,
        id TEXT NOT NULL,
        ordinal INTEGER NOT NULL CHECK(ordinal > 0),
        text TEXT NOT NULL,
        model TEXT NOT NULL,
        reasoning_effort TEXT,
        mode TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN
            ({_ACTIVE}, 'completed', 'interrupted', 'failed')),
        submission_started INTEGER NOT NULL CHECK(submission_started IN (0, 1)),
        native_turn_id TEXT,
        stop_requested INTEGER NOT NULL CHECK(stop_requested IN (0, 1)),
        error TEXT,
        error_details TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        finished_at INTEGER,
        PRIMARY KEY(session_id, id),
        UNIQUE(session_id, ordinal),
        UNIQUE(session_id, native_turn_id)
    )""",
    """CREATE TABLE IF NOT EXISTS code_items(
        session_id TEXT NOT NULL
            REFERENCES code_sessions(id) ON DELETE CASCADE,
        id TEXT NOT NULL,
        run_id TEXT NOT NULL,
        sequence INTEGER NOT NULL CHECK(sequence > 0),
        native_turn_id TEXT,
        native_item_id TEXT,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        text TEXT NOT NULL,
        detail TEXT NOT NULL,
        complete INTEGER NOT NULL CHECK(complete IN (0, 1)),
        raw TEXT NOT NULL,
        PRIMARY KEY(session_id, id),
        UNIQUE(session_id, sequence),
        UNIQUE(session_id, native_turn_id, native_item_id),
        FOREIGN KEY(session_id, run_id)
            REFERENCES code_runs(session_id, id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS code_prompts(
        session_id TEXT NOT NULL
            REFERENCES code_sessions(id) ON DELETE CASCADE,
        id TEXT NOT NULL,
        generation TEXT NOT NULL,
        request_id TEXT NOT NULL,
        native_turn_id TEXT,
        native_item_id TEXT,
        kind TEXT NOT NULL,
        form TEXT NOT NULL,
        raw TEXT NOT NULL,
        status TEXT NOT NULL
            CHECK(status IN ('pending', 'answering', 'resolved', 'expired')),
        response_id TEXT,
        error TEXT,
        PRIMARY KEY(session_id, id),
        UNIQUE(session_id, generation, request_id),
        UNIQUE(session_id, response_id),
        FOREIGN KEY(session_id, id)
            REFERENCES code_items(session_id, id) ON DELETE CASCADE
    )""",
    "CREATE TABLE IF NOT EXISTS code_deleted(id TEXT NOT NULL PRIMARY KEY)",
    """CREATE TABLE IF NOT EXISTS provider_health(
        provider_id TEXT NOT NULL,
        model_id TEXT NOT NULL,
        state TEXT NOT NULL
            CHECK(state IN ('ok', 'cooling', 'exhausted', 'auth_dead')),
        reset_at INTEGER,
        fails INTEGER DEFAULT 0,
        last_error TEXT,
        last_seen_at INTEGER,
        PRIMARY KEY(provider_id, model_id)
    )""",
    """CREATE TABLE IF NOT EXISTS model_rankings(
        model_ref TEXT NOT NULL PRIMARY KEY,
        band TEXT NOT NULL CHECK(band IN ('S', 'A', 'B', 'C', 'unmeasured')),
        score REAL,
        context_window INTEGER,
        supports_tools INTEGER,
        measured_at INTEGER,
        source TEXT NOT NULL,
        notes TEXT
    )""",
    "CREATE TABLE IF NOT EXISTS metadata"
    "(key TEXT NOT NULL PRIMARY KEY, value TEXT NOT NULL)",
    f"""CREATE UNIQUE INDEX IF NOT EXISTS code_one_active_run
        ON code_runs(session_id) WHERE status IN ({_ACTIVE})""",
    """CREATE INDEX IF NOT EXISTS code_sessions_recent
        ON code_sessions(updated_at DESC, id DESC)""",
    """CREATE INDEX IF NOT EXISTS code_items_run
        ON code_items(session_id, run_id, sequence)""",
)
#: The tables and indexes that a complete file has.
_SCHEMA_NAMES = frozenset(
    re.findall(r"(?:TABLE|INDEX) IF NOT EXISTS (\w+)", "\n".join(_SCHEMA))
)

# Columns that hold a structure, written as canonical JSON.
_JSON_COLUMNS = frozenset(
    {"raw", "form", "error_details", "native_permission_defaults"}
)

# Columns that repeat a field, case-folded, for the search. They are never read back.
_SEARCH_COLUMNS = frozenset({"title_search", "cwd_search"})


@dataclass(frozen=True)
class _Table[V: Value]:
    """Where a table keeps each field of a value: column -> dotted path."""

    name: str
    type: type[V]
    fields: dict[str, str]

    @property
    def read_columns(self) -> list[str]:
        return [column for column in self.fields if column not in _SEARCH_COLUMNS]

    def under(self, *groups: str) -> list[str]:
        """The columns of those fields and of what is inside them."""
        return [
            column
            for column, path in self.fields.items()
            if path.partition(".")[0] in groups
        ]

    def row(self, value: V) -> dict[str, object]:
        """The value as its columns."""
        row = {column: attrgetter(path)(value) for column, path in self.fields.items()}
        for column in _JSON_COLUMNS & row.keys():
            if row[column] is not None:
                row[column] = json.dumps(
                    row[column], sort_keys=True, separators=(",", ":")
                )
        for column in _SEARCH_COLUMNS & row.keys():
            row[column] = row[column].casefold()
        if "request_id" in row:
            row["request_id"] = str(row["request_id"])
        return row

    def value(self, row: sqlite3.Row) -> V:
        fields: dict[str, object] = {}
        for column in self.read_columns:
            stored = row[column]
            if column in _JSON_COLUMNS and stored is not None:
                stored = json.loads(stored)
            *groups, name = self.fields[column].split(".")
            inside: dict = fields
            for group in groups:
                inside = inside.setdefault(group, {})
            inside[name] = stored
        return self.type.model_validate(fields)


_DIALOGUES = _Table(
    "code_sessions",
    Dialogue,
    {
        "id": "id",
        "cwd": "folder",
        "cwd_search": "folder",
        "title": "choices.title",
        "title_search": "choices.title",
        "auto_title": "choices.title_is_automatic",
        "harness_type": "choices.driver",
        "model": "choices.model",
        "reasoning_effort": "choices.effort",
        "mode": "choices.access",
        "status": "agent.state",
        "native_thread_id": "agent.thread",
        "native_permission_defaults": "agent.grants",
        "native_may_have_input": "agent.may_have_input",
        "context_used_tokens": "agent.context_tokens",
        "error": "agent.error",
        "epoch": "agent.epoch",
        "revision": "stamp.revision",
        "version": "stamp.version",
        "created_at": "stamp.created_at",
        "updated_at": "stamp.changed_at",
    },
)
_TURNS = _Table(
    "code_runs",
    Turn,
    {
        "session_id": "dialogue_id",
        "id": "id",
        "ordinal": "number",
        "text": "ask.text",
        "model": "ask.model",
        "mode": "ask.access",
        "reasoning_effort": "progress.effort",
        "status": "progress.state",
        "submission_started": "progress.submitted",
        "stop_requested": "progress.stop_requested",
        "native_turn_id": "progress.agent_turn",
        "error": "progress.failure.message",
        "error_details": "progress.failure.details",
        "finished_at": "progress.finished_at",
        "created_at": "created_at",
    },
)
_ENTRIES = _Table(
    "code_items",
    Entry,
    {
        "session_id": "dialogue_id",
        "id": "id",
        "run_id": "turn_id",
        "sequence": "position",
        "native_turn_id": "origin.turn",
        "native_item_id": "origin.item",
        "kind": "content.kind",
        "title": "content.title",
        "text": "content.text",
        "detail": "content.detail",
        "complete": "content.finished",
        "raw": "content.raw",
    },
)
_QUESTIONS = _Table(
    "code_prompts",
    Question,
    {
        "session_id": "dialogue_id",
        "id": "entry_id",
        "generation": "link",
        "request_id": "inquiry.request_id",
        "native_turn_id": "inquiry.origin.turn",
        "native_item_id": "inquiry.origin.item",
        "kind": "inquiry.kind",
        "form": "inquiry.form",
        "raw": "inquiry.raw",
        "status": "state",
        "response_id": "answer_id",
        "error": "error",
    },
)


def _select[V: Value](
    db: sqlite3.Connection,
    table: _Table[V],
    clauses: str = "",
    parameters: Sequence[object] = (),
) -> tuple[V, ...]:
    """The values of the rows, called `r`, that `clauses` picks."""
    columns = ", ".join(f"r.{column}" for column in table.read_columns)
    rows = db.execute(f"SELECT {columns} FROM {table.name} r {clauses}", parameters)
    return tuple(table.value(row) for row in rows)


def _insert[V: Value](db: sqlite3.Connection, table: _Table[V], value: V) -> None:
    columns = ", ".join(table.fields)
    marks = ", ".join(f":{column}" for column in table.fields)
    db.execute(f"INSERT INTO {table.name}({columns}) VALUES({marks})", table.row(value))


def _update[V: Value](
    db: sqlite3.Connection, table: _Table[V], value: V, columns: Sequence[str]
) -> bool:
    """Write those columns of the row that is there for the value, if there is one."""
    changes = ", ".join(f"{column} = :{column}" for column in columns)
    keys = ("session_id", "id") if "session_id" in table.fields else ("id",)
    where = " AND ".join(f"{key} = :{key}" for key in keys)
    done = db.execute(
        f"UPDATE {table.name} SET {changes} WHERE {where}", table.row(value)
    )
    return done.rowcount > 0


def _save[V: Value](
    db: sqlite3.Connection, table: _Table[V], value: V, *groups: str
) -> None:
    """Insert the value or, if it is stored, write only those groups of its fields."""
    if not _update(db, table, value, table.under(*groups)):
        _insert(db, table, value)


def _dialogue(db: sqlite3.Connection, dialogue_id: str) -> Dialogue:
    found = _select(db, _DIALOGUES, "WHERE r.id = ?", (dialogue_id,))
    if not found:
        raise DialogueMissing(f"dialogue not found: {dialogue_id}")
    return found[0]


def _dialogue_at(db: sqlite3.Connection, dialogue_id: str, revision: int) -> Dialogue:
    """The stored dialogue, only while it is still at the revision the caller saw."""
    stored = _dialogue(db, dialogue_id)
    if stored.stamp.revision != revision:
        raise DialogueConflict(
            f"dialogue {dialogue_id} is at revision {stored.stamp.revision}, "
            f"not {revision}"
        )
    return stored


def _change(
    db: sqlite3.Connection, stored: Dialogue, group: str, new: Choices | AgentState
) -> None:
    """Replace one group of the dialogue and stamp the change."""
    stamp = stored.stamp.model_copy(
        update={
            "revision": stored.stamp.revision + 1,
            "version": stored.stamp.version + 1,
            "changed_at": clock_ms(),
        }
    )
    changed = stored.model_copy(update={group: new, "stamp": stamp})
    _update(db, _DIALOGUES, changed, _DIALOGUES.under(group, "stamp"))


def _latest_entries(
    db: sqlite3.Connection,
    dialogue_id: str,
    before: EntryMark | None,
    limit: int | None,
) -> list[tuple[EntryMark, Entry]]:
    """The last entries before a mark, newest first, each with its own mark."""
    columns = ", ".join(f"r.{column}" for column in _ENTRIES.read_columns)
    clauses = ["r.session_id = ?"]
    parameters: list[object] = [dialogue_id]
    if before is not None:
        clauses.append("(t.ordinal, r.sequence) < (?, ?)")
        parameters.extend(before)
    rows = db.execute(
        f"SELECT t.ordinal AS turn_number, {columns} FROM code_items r "
        "JOIN code_runs t ON t.session_id = r.session_id AND t.id = r.run_id "
        f"WHERE {' AND '.join(clauses)} "
        "ORDER BY t.ordinal DESC, r.sequence DESC LIMIT ?",
        (*parameters, -1 if limit is None else limit),
    )
    return [
        (EntryMark(row["turn_number"], row["sequence"]), _ENTRIES.value(row))
        for row in rows
    ]


def _use_wal(db: sqlite3.Connection) -> None:
    """Set the WAL journal, waiting for other connections as any write would.

    When two connections change the journal of a new file at once, SQLite refuses one
    of them without waiting for its busy timeout, so the wait is done here.
    """
    deadline = time.monotonic() + _BUSY_TIMEOUT_SECONDS
    while True:
        try:
            # On a file that is in WAL mode already, this only reads.
            db.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as error:
            busy = error.sqlite_errorcode & 0xFF in _BUSY_CODES
            if not busy or time.monotonic() >= deadline:
                raise
        time.sleep(_BUSY_PAUSE_SECONDS)


def _identity(db: sqlite3.Connection) -> dict[str, str] | None:
    """`epoch` and `cursor`, or None when the file lacks something of ours.

    It only reads, so a complete file opens while another process is writing.
    """
    names = {name for (name,) in db.execute("SELECT name FROM sqlite_master")}
    if not names >= _SCHEMA_NAMES:
        return None
    stored = dict(db.execute("SELECT key, value FROM metadata"))
    return stored if {"epoch", "cursor"} <= stored.keys() else None


@contextmanager
def _transaction(db: sqlite3.Connection, behaviour: str) -> Iterator[None]:
    db.execute(f"BEGIN {behaviour}")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


class SqliteStore:
    """`DialogueReads` and `DialogueWrites` over a SQLite file, or over memory."""

    def __init__(self, path: Path | str = _MEMORY) -> None:
        self._path = str(path)
        self._worker: ThreadPoolExecutor | None = None
        self._opening: Future[None] | None = None
        # Opened, used and closed only by the worker.
        self._db: sqlite3.Connection | None = None
        self._epoch = ""
        self._cursor = 0

    @property
    def epoch(self) -> str:
        """Identifies this database for as long as it exists."""
        return self._epoch

    @property
    def cursor(self) -> int:
        """How many changes of turns have been stored."""
        return self._cursor

    # ------------------------------------------------------------------ running

    async def start(self) -> None:
        """Open the file. Whoever calls while it is being opened waits for it too."""
        if self._worker is None or self._opening is None:
            self._worker = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="dialogue-store"
            )
            self._opening = self._worker.submit(self._open)
        worker, opening = self._worker, self._opening
        try:
            # Shielded: a caller that gives up does not take the store from the rest.
            await asyncio.shield(asyncio.wrap_future(opening))
        except Exception:
            if self._worker is worker:
                self._worker = self._opening = None
                worker.shutdown(wait=False)
            raise

    async def close(self) -> None:
        worker, self._worker, self._opening = self._worker, None, None
        if worker is None:
            return
        try:
            await asyncio.get_running_loop().run_in_executor(worker, self._shut)
        finally:
            worker.shutdown(wait=False)

    def _open(self) -> None:
        if self._path != _MEMORY:
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(
            self._path, timeout=_BUSY_TIMEOUT_SECONDS, isolation_level=None
        )
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            _use_wal(db)
            stored = _identity(db)
            if stored is None:
                with _transaction(db, "IMMEDIATE"):
                    for statement in _SCHEMA:
                        db.execute(statement)
                    db.executemany(
                        "INSERT OR IGNORE INTO metadata(key, value) VALUES(?, ?)",
                        (("epoch", fresh_id()), ("cursor", "0")),
                    )
                    stored = dict(db.execute("SELECT key, value FROM metadata"))
            self._epoch = stored["epoch"]
            self._cursor = int(stored["cursor"])
        except BaseException:
            db.close()
            raise
        self._db = db

    def _shut(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    async def _run[T](
        self,
        work: Callable[[sqlite3.Connection], T],
        *,
        writes: bool = False,
        advances: bool = False,
    ) -> T:
        """Runs `work` on the worker as one transaction.

        With `advances`, the cursor goes up by one in that same transaction.
        """
        worker = self._worker
        if worker is None:
            raise RuntimeError("the dialogue store is not started")

        def job() -> T:
            db = self._db
            if db is None:
                raise RuntimeError("the dialogue store is not started")
            cursor = None
            with _transaction(db, "IMMEDIATE" if writes or advances else "DEFERRED"):
                result = work(db)
                if advances:
                    (stored,) = db.execute(
                        "SELECT value FROM metadata WHERE key = 'cursor'"
                    ).fetchone()
                    cursor = int(stored) + 1
                    db.execute(
                        "UPDATE metadata SET value = ? WHERE key = 'cursor'",
                        (str(cursor),),
                    )
            if cursor is not None:
                self._cursor = cursor
            return result

        return await asyncio.get_running_loop().run_in_executor(worker, job)

    # ---------------------------------------------------------------- dialogues

    async def find(self, dialogue_id: str) -> Dialogue:
        return await self._run(lambda db: _dialogue(db, dialogue_id))

    async def browse(
        self, search: str = "", *, after: DialogueMark | None = None, limit: int
    ) -> DialoguePage:
        clauses: list[str] = []
        parameters: list[object] = []
        if after is not None:
            clauses.append("(r.updated_at, r.id) < (?, ?)")
            parameters.extend(after)
        if search:
            # `instr`, not `LIKE`: what is searched for has no wildcards.
            clauses.append(
                "(instr(r.title_search, ?) > 0 OR instr(r.cwd_search, ?) > 0)"
            )
            parameters.extend((search.casefold(),) * 2)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        def work(db: sqlite3.Connection) -> DialoguePage:
            # One more than asked tells whether another page follows.
            found = _select(
                db,
                _DIALOGUES,
                f"{where} ORDER BY r.updated_at DESC, r.id DESC LIMIT ?",
                (*parameters, limit + 1),
            )
            page = found[:limit]
            older = None
            if len(found) > limit and page:
                older = DialogueMark(page[-1].stamp.changed_at, page[-1].id)
            return DialoguePage(dialogues=page, older=older)

        return await self._run(work)

    async def add(self, dialogue: Dialogue) -> Dialogue:
        def work(db: sqlite3.Connection) -> Dialogue:
            _insert(db, _DIALOGUES, dialogue)
            return _dialogue(db, dialogue.id)

        return await self._run(work, writes=True)

    async def choose(
        self, dialogue_id: str, choices: Choices, *, revision: int
    ) -> Dialogue:
        def work(db: sqlite3.Connection) -> Dialogue:
            stored = _dialogue_at(db, dialogue_id, revision)
            _change(db, stored, "choices", choices)
            return _dialogue(db, dialogue_id)

        return await self._run(work, writes=True)

    async def remove(self, dialogue_id: str) -> None:
        def work(db: sqlite3.Connection) -> None:
            db.execute("DELETE FROM code_sessions WHERE id = ?", (dialogue_id,))
            db.execute(
                "INSERT OR IGNORE INTO code_deleted(id) VALUES(?)", (dialogue_id,)
            )

        await self._run(work, writes=True)

    async def was_removed(self, dialogue_id: str) -> bool:
        def work(db: sqlite3.Connection) -> bool:
            found = db.execute(
                "SELECT 1 FROM code_deleted WHERE id = ?", (dialogue_id,)
            )
            return found.fetchone() is not None

        return await self._run(work)

    async def removals_pending(self) -> tuple[Dialogue, ...]:
        return await self._run(
            lambda db: _select(
                db, _DIALOGUES, "JOIN code_deleted d ON d.id = r.id ORDER BY r.id"
            )
        )

    # --------------------------------------------- turns, entries and questions

    async def open_turn(
        self, turn: Turn, entry: Entry, choices: Choices, *, revision: int
    ) -> tuple[Dialogue, Turn]:
        dialogue_id = turn.dialogue_id

        def work(db: sqlite3.Connection) -> tuple[Dialogue, Turn]:
            stored = _dialogue_at(db, dialogue_id, revision)
            busy = db.execute(
                "SELECT 1 FROM code_runs WHERE session_id = ? "
                f"AND status IN ({_ACTIVE})",
                (dialogue_id,),
            ).fetchone()
            if busy is not None:
                raise DialogueConflict(
                    f"dialogue {dialogue_id} is busy with another turn"
                )
            _change(db, stored, "choices", choices)
            (number,) = db.execute(
                "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM code_runs "
                "WHERE session_id = ?",
                (dialogue_id,),
            ).fetchone()
            opened = turn.model_copy(update={"number": number})
            _insert(db, _TURNS, opened)
            _insert(db, _ENTRIES, entry)
            return _dialogue(db, dialogue_id), opened

        return await self._run(work, advances=True)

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
        def work(db: sqlite3.Connection) -> Dialogue:
            stored = _dialogue_at(db, dialogue_id, revision)
            if agent is not None:
                _change(db, stored, "agent", agent)
            # A turn before its entries, an entry before its question: the keys ask it.
            if turn is not None:
                _save(db, _TURNS, turn, "progress")
            for entry in entries:
                _save(db, _ENTRIES, entry, "content", "origin")
            for question in questions:
                changing = ("link", "inquiry", "state", "answer_id", "error")
                _save(db, _QUESTIONS, question, *changing)
            return _dialogue(db, dialogue_id)

        return await self._run(work, advances=True)

    async def claim(
        self, dialogue_id: str, entry_id: str, *, answer_id: str, link: str
    ) -> Question:
        def work(db: sqlite3.Connection) -> Question:
            found = _select(
                db,
                _QUESTIONS,
                "WHERE r.session_id = ? AND r.id = ?",
                (dialogue_id, entry_id),
            )
            if not found:
                raise DialogueMissing(f"question not found: {entry_id}")
            question = found[0]
            if question.answer_id == answer_id:
                # The answer that won, repeated: after a reconnection the caller
                # has another link, and the claim is still its own.
                return question
            if question.state is QuestionState.PENDING and question.link == link:
                claimed = question.model_copy(
                    update={"state": QuestionState.ANSWERING, "answer_id": answer_id}
                )
                _update(db, _QUESTIONS, claimed, ("status", "response_id"))
                return claimed
            raise DialogueConflict(f"question {entry_id} is no longer open")

        return await self._run(work, writes=True)

    async def turn(self, dialogue_id: str, turn_id: str | None = None) -> Turn | None:
        found = await self._run(
            lambda db: _select(
                db,
                _TURNS,
                "WHERE r.session_id = ? AND r.id = COALESCE(?, r.id) "
                "ORDER BY r.ordinal DESC LIMIT 1",
                (dialogue_id, turn_id),
            )
        )
        return found[0] if found else None

    async def turns(self, dialogue_id: str) -> tuple[Turn, ...]:
        return await self._run(
            lambda db: _select(
                db, _TURNS, "WHERE r.session_id = ? ORDER BY r.ordinal", (dialogue_id,)
            )
        )

    async def questions(self, dialogue_id: str) -> tuple[Question, ...]:
        return await self._run(
            lambda db: _select(
                db, _QUESTIONS, "WHERE r.session_id = ? ORDER BY r.id", (dialogue_id,)
            )
        )

    async def transcript(
        self,
        dialogue_id: str,
        *,
        before: EntryMark | None = None,
        limit: int | None = None,
    ) -> Transcript:
        def work(db: sqlite3.Connection) -> Transcript:
            # One more than asked tells whether there are earlier entries.
            found = _latest_entries(
                db, dialogue_id, before, None if limit is None else limit + 1
            )
            page = found if limit is None else found[:limit]
            entries = tuple(entry for _, entry in reversed(page))
            turn_ids = json.dumps(sorted({entry.turn_id for entry in entries}))
            turns = _select(
                db,
                _TURNS,
                "WHERE r.session_id = ? AND r.id IN "
                "(SELECT value FROM json_each(?)) ORDER BY r.ordinal",
                (dialogue_id, turn_ids),
            )
            older = page[-1][0] if len(found) > len(page) and page else None
            return Transcript(entries=entries, turns=turns, older=older)

        return await self._run(work)
