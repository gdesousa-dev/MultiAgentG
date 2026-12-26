"""The code store: sessions, runs, items and prompts in one SQLite file.

The file outlives the program and is shared with other adapters and with other
installed versions, so the tables are only ever created, never reshaped.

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
from pathlib import Path

from multiagentg.domain.harness import CodeStore
from multiagentg.domain.models import (
    ACTIVE_RUN_STATUSES,
    CodeConflictError,
    CodeItem,
    CodeItemPage,
    CodeNotFoundError,
    CodePage,
    CodePrompt,
    CodeRun,
    CodeSession,
    Record,
    new_id,
    now_ms,
)

_MEMORY = ":memory:"
_BUSY_TIMEOUT_SECONDS = 10
_BUSY_PAUSE_SECONDS = 0.05
_BUSY_CODES = frozenset({sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED})

_ACTIVE = ", ".join(f"'{status}'" for status in sorted(ACTIVE_RUN_STATUSES))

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

# What `update_settings` and `admit_run` take from the session they are given.
_SETTINGS = (
    "title",
    "auto_title",
    "model",
    "reasoning_effort",
    "mode",
    "harness_type",
)

# What the harness side of a session moves, saved along with its progress.
_PROGRESS = (
    "native_thread_id",
    "native_permission_defaults",
    "native_may_have_input",
    "context_used_tokens",
    "revision",
    "version",
    "updated_at",
    "status",
    "error",
    "epoch",
)


def _row_of(record: Record) -> dict[str, object]:
    """A record as the values of its columns."""
    row = record.model_dump()
    for name in _JSON_COLUMNS & row.keys():
        if row[name] is not None:
            row[name] = json.dumps(row[name], sort_keys=True, separators=(",", ":"))
    if "request_id" in row:
        row["request_id"] = str(row["request_id"])
    if isinstance(record, CodeSession):
        row["title_search"] = record.title.casefold()
        row["cwd_search"] = record.cwd.casefold()
    return row


def _record_of[R: Record](model: type[R], row: sqlite3.Row) -> R:
    values = {name: row[name] for name in model.model_fields}
    for name in _JSON_COLUMNS & values.keys():
        if values[name] is not None:
            values[name] = json.loads(values[name])
    return model.model_validate(values)


def _select[R: Record](
    db: sqlite3.Connection,
    model: type[R],
    clauses: str,
    parameters: Sequence[object] = (),
) -> tuple[R, ...]:
    """The records of the rows that `clauses` (FROM onwards) picks."""
    columns = ", ".join(f"r.{name}" for name in model.model_fields)
    rows = db.execute(f"SELECT {columns} {clauses}", parameters)
    return tuple(_record_of(model, row) for row in rows)


def _insert(db: sqlite3.Connection, table: str, row: dict[str, object]) -> None:
    columns = ", ".join(row)
    marks = ", ".join(f":{name}" for name in row)
    db.execute(f"INSERT INTO {table}({columns}) VALUES({marks})", row)


def _update(
    db: sqlite3.Connection,
    table: str,
    row: dict[str, object],
    columns: Sequence[str],
    keys: Sequence[str],
) -> int:
    """Writes those columns of the row found by its keys; returns how many matched."""
    changes = ", ".join(f"{name} = :{name}" for name in columns)
    where = " AND ".join(f"{name} = :{name}" for name in keys)
    return db.execute(f"UPDATE {table} SET {changes} WHERE {where}", row).rowcount


def _save(
    db: sqlite3.Connection, table: str, record: Record, identity: frozenset[str]
) -> None:
    """Inserts a row of a session, or updates all of it but what identifies it."""
    row = _row_of(record)
    keys = ("session_id", "id")
    columns = [name for name in row if name not in identity and name not in keys]
    if not _update(db, table, row, columns, keys):
        _insert(db, table, row)


def _session(db: sqlite3.Connection, session_id: str) -> CodeSession:
    found = _select(
        db, CodeSession, "FROM code_sessions r WHERE r.id = ?", (session_id,)
    )
    if not found:
        raise CodeNotFoundError(f"code session not found: {session_id}")
    return found[0]


def _session_at(db: sqlite3.Connection, session_id: str, revision: int) -> CodeSession:
    """The stored session, only while it is still at the revision the caller saw."""
    stored = _session(db, session_id)
    if stored.revision != revision:
        raise CodeConflictError(
            f"code session {session_id} is at revision {stored.revision}, "
            f"not {revision}"
        )
    return stored


def _store_settings(
    db: sqlite3.Connection, asked: CodeSession, expected_revision: int
) -> None:
    stored = _session_at(db, asked.id, expected_revision)
    changed = stored.model_copy(
        update={name: getattr(asked, name) for name in _SETTINGS}
        | {
            "revision": stored.revision + 1,
            "version": stored.version + 1,
            "updated_at": now_ms(),
        }
    )
    columns = (*_SETTINGS, "title_search", "revision", "version", "updated_at")
    _update(db, "code_sessions", _row_of(changed), columns, ("id",))


def _latest_items(
    db: sqlite3.Connection,
    session_id: str,
    before: tuple[int, int] | None,
    limit: int | None,
) -> list[tuple[int, CodeItem]]:
    """The last items before a position, newest first, with their run's ordinal."""
    columns = ", ".join(f"i.{name}" for name in CodeItem.model_fields)
    clauses = ["i.session_id = ?"]
    parameters: list[object] = [session_id]
    if before is not None:
        clauses.append("(u.ordinal, i.sequence) < (?, ?)")
        parameters.extend(before)
    rows = db.execute(
        f"SELECT u.ordinal AS run_ordinal, {columns} FROM code_items i "
        "JOIN code_runs u ON u.session_id = i.session_id AND u.id = i.run_id "
        f"WHERE {' AND '.join(clauses)} "
        "ORDER BY u.ordinal DESC, i.sequence DESC LIMIT ?",
        (*parameters, -1 if limit is None else limit),
    )
    return [(row["run_ordinal"], _record_of(CodeItem, row)) for row in rows]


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


class SqliteStore(CodeStore):
    """`CodeStore` over a SQLite file, or over memory."""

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
        """How many changes of runs and their progress have been stored."""
        return self._cursor

    # ------------------------------------------------------------------ running

    async def start(self) -> None:
        """Open the file. Whoever calls while it is being opened waits for it too."""
        if self._worker is None or self._opening is None:
            self._worker = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="code-store"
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
                        (("epoch", new_id()), ("cursor", "0")),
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
            raise RuntimeError("the code store is not started")

        def job() -> T:
            db = self._db
            if db is None:
                raise RuntimeError("the code store is not started")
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

    # ----------------------------------------------------------------- sessions

    async def create(self, session: CodeSession) -> CodeSession:
        def work(db: sqlite3.Connection) -> CodeSession:
            _insert(db, "code_sessions", _row_of(session))
            return _session(db, session.id)

        return await self._run(work, writes=True)

    async def get_session(self, session_id: str) -> CodeSession:
        return await self._run(lambda db: _session(db, session_id))

    async def list_sessions(
        self, cursor: tuple[int, str] | None, limit: int, query: str = ""
    ) -> CodePage:
        clauses: list[str] = []
        parameters: list[object] = []
        if cursor is not None:
            clauses.append("(r.updated_at, r.id) < (?, ?)")
            parameters.extend(cursor)
        if query:
            # `instr`, not `LIKE`: what is searched for has no wildcards.
            clauses.append(
                "(instr(r.title_search, ?) > 0 OR instr(r.cwd_search, ?) > 0)"
            )
            parameters.extend((query.casefold(),) * 2)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        def work(db: sqlite3.Connection) -> CodePage:
            # One more than asked tells whether another page follows.
            found = _select(
                db,
                CodeSession,
                f"FROM code_sessions r {where} "
                "ORDER BY r.updated_at DESC, r.id DESC LIMIT ?",
                (*parameters, limit + 1),
            )
            page = found[:limit]
            if len(found) > limit and page:
                return CodePage(page, (page[-1].updated_at, page[-1].id))
            return CodePage(page)

        return await self._run(work)

    async def update_settings(
        self, session: CodeSession, expected_revision: int
    ) -> CodeSession:
        def work(db: sqlite3.Connection) -> CodeSession:
            _store_settings(db, session, expected_revision)
            return _session(db, session.id)

        return await self._run(work, writes=True)

    async def delete(self, session_id: str) -> None:
        def work(db: sqlite3.Connection) -> None:
            db.execute("DELETE FROM code_sessions WHERE id = ?", (session_id,))
            db.execute(
                "INSERT OR IGNORE INTO code_deleted(id) VALUES(?)", (session_id,)
            )

        await self._run(work, writes=True)

    async def is_deleted(self, session_id: str) -> bool:
        def work(db: sqlite3.Connection) -> bool:
            found = db.execute("SELECT 1 FROM code_deleted WHERE id = ?", (session_id,))
            return found.fetchone() is not None

        return await self._run(work)

    async def pending_deletions(self) -> tuple[CodeSession, ...]:
        return await self._run(
            lambda db: _select(
                db,
                CodeSession,
                "FROM code_sessions r JOIN code_deleted d ON d.id = r.id ORDER BY r.id",
            )
        )

    # ----------------------------------------------------- runs, items, prompts

    async def admit_run(
        self,
        session: CodeSession,
        run: CodeRun,
        item: CodeItem,
        expected_revision: int,
    ) -> tuple[CodeSession, CodeRun]:
        def work(db: sqlite3.Connection) -> tuple[CodeSession, CodeRun]:
            _store_settings(db, session, expected_revision)
            busy = db.execute(
                f"SELECT 1 FROM code_runs WHERE session_id = ? "
                f"AND status IN ({_ACTIVE})",
                (session.id,),
            ).fetchone()
            if busy is not None:
                raise CodeConflictError(
                    f"code session {session.id} already has an active run"
                )
            (ordinal,) = db.execute(
                "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM code_runs "
                "WHERE session_id = ?",
                (session.id,),
            ).fetchone()
            admitted = run.model_copy(update={"ordinal": ordinal})
            _insert(db, "code_runs", _row_of(admitted))
            _insert(db, "code_items", _row_of(item))
            return _session(db, session.id), admitted

        return await self._run(work, advances=True)

    async def save_progress(
        self,
        session: CodeSession,
        expected_revision: int,
        *,
        run: CodeRun | None = None,
        items: Sequence[CodeItem] = (),
        prompts: Sequence[CodePrompt] = (),
    ) -> None:
        def work(db: sqlite3.Connection) -> None:
            _session_at(db, session.id, expected_revision)
            if session.revision != expected_revision:
                _update(db, "code_sessions", _row_of(session), _PROGRESS, ("id",))
            # A run before its items, an item before its prompt: the keys ask it.
            if run is not None:
                _save(
                    db,
                    "code_runs",
                    run,
                    frozenset({"ordinal", "text", "model", "mode", "created_at"}),
                )
            for item in items:
                _save(db, "code_items", item, frozenset({"run_id", "sequence"}))
            for prompt in prompts:
                _save(db, "code_prompts", prompt, frozenset())

        await self._run(work, advances=True)

    async def claim_prompt(
        self, session_id: str, prompt_id: str, response_id: str, generation: str
    ) -> CodePrompt:
        def work(db: sqlite3.Connection) -> CodePrompt:
            found = _select(
                db,
                CodePrompt,
                "FROM code_prompts r WHERE r.session_id = ? AND r.id = ?",
                (session_id, prompt_id),
            )
            if not found:
                raise CodeNotFoundError(f"code prompt not found: {prompt_id}")
            prompt = found[0]
            if prompt.response_id == response_id:
                # The answer that won, repeated: after a reconnection the caller
                # is of another generation, and the claim is still its own.
                return prompt
            if prompt.status == "pending" and prompt.generation == generation:
                claimed = prompt.model_copy(
                    update={"status": "answering", "response_id": response_id}
                )
                _save(db, "code_prompts", claimed, frozenset())
                return claimed
            raise CodeConflictError(f"code prompt {prompt_id} is no longer open")

        return await self._run(work, writes=True)

    async def get_run(self, session_id: str, run_id: str) -> CodeRun | None:
        found = await self._run(
            lambda db: _select(
                db,
                CodeRun,
                "FROM code_runs r WHERE r.session_id = ? AND r.id = ?",
                (session_id, run_id),
            )
        )
        return found[0] if found else None

    async def latest_run(self, session_id: str) -> CodeRun | None:
        found = await self._run(
            lambda db: _select(
                db,
                CodeRun,
                "FROM code_runs r WHERE r.session_id = ? "
                "ORDER BY r.ordinal DESC LIMIT 1",
                (session_id,),
            )
        )
        return found[0] if found else None

    async def runs(self, session_id: str) -> tuple[CodeRun, ...]:
        return await self._run(
            lambda db: _select(
                db,
                CodeRun,
                "FROM code_runs r WHERE r.session_id = ? ORDER BY r.ordinal",
                (session_id,),
            )
        )

    async def prompts(self, session_id: str) -> tuple[CodePrompt, ...]:
        return await self._run(
            lambda db: _select(
                db,
                CodePrompt,
                "FROM code_prompts r WHERE r.session_id = ? ORDER BY r.id",
                (session_id,),
            )
        )

    async def items(
        self, session_id: str, before: tuple[int, int] | None, limit: int | None
    ) -> tuple[CodeItem, ...]:
        found = await self._run(lambda db: _latest_items(db, session_id, before, limit))
        return tuple(item for _, item in reversed(found))

    async def item_page(
        self, session_id: str, before: tuple[int, int] | None, limit: int | None
    ) -> CodeItemPage:
        def work(db: sqlite3.Connection) -> CodeItemPage:
            # One more than asked tells whether there are earlier items.
            found = _latest_items(
                db, session_id, before, None if limit is None else limit + 1
            )
            page = found if limit is None else found[:limit]
            next_before = None
            if len(found) > len(page) and page:
                ordinal, oldest = page[-1]
                next_before = (ordinal, oldest.sequence)
            items = tuple(item for _, item in reversed(page))
            run_ids = json.dumps(sorted({item.run_id for item in items}))
            runs = _select(
                db,
                CodeRun,
                "FROM code_runs r WHERE r.session_id = ? "
                "AND r.id IN (SELECT value FROM json_each(?)) ORDER BY r.ordinal",
                (session_id, run_ids),
            )
            return CodeItemPage(items, runs, next_before)

        return await self._run(work)
