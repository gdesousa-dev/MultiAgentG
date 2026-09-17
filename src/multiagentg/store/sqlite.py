"""SQLite persistence for MultiAgentG.

Implements the CodeStore protocol with revision, epoch, version, cursor
from the first commit (as required by slice 1).

Key differences vs legacy's runtime/code_sessions_sqlite.py:
- No harness: Literal["codex"] constraint
- Adds version, epoch columns from day one
- Adds provider_health table for failover (slice 4 prep) and model_rankings
- Simpler, but preserves ordering guarantees and conflict detection
"""

import asyncio
import json
import sqlite3
import time
import uuid
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

import anyio.to_thread

from multiagentg.core.models import (
    CodeConflictError,
    CodeItem,
    CodeItemPage,
    CodeNotFoundError,
    CodePage,
    CodePrompt,
    CodeRun,
    CodeSession,
    Record,
    now_ms,
)

_JSON_FIELDS = frozenset({"raw", "form", "error_details", "native_permission_defaults"})


def _values(record: Record) -> dict[str, object]:
    values = record.model_dump()
    for key in values.keys() & _JSON_FIELDS:
        if values[key] is not None:
            values[key] = json.dumps(values[key], sort_keys=True, separators=(",", ":"))
    if isinstance(record, CodeSession):
        values.update(
            title_search=record.title.casefold(), cwd_search=record.cwd.casefold()
        )
    return values


def _record(model: type[Record], row: sqlite3.Row) -> Record:
    values = {key: row[key] for key in model.model_fields if key in row.keys()}
    for key in list(values.keys()):
        if key in _JSON_FIELDS and values[key] is not None:
            values[key] = json.loads(values[key])
    return model.model_validate(values)


def _insert(connection: sqlite3.Connection, table: str, record: Record) -> None:
    values = _values(record)
    # Filter to columns that exist in table
    cols = [c for c in values if c in _table_columns(connection, table)]
    filtered = {k: values[k] for k in cols}
    connection.execute(
        f"INSERT INTO {table} ({','.join(filtered)}) VALUES ({','.join('?' for _ in filtered)})",
        tuple(filtered.values()),
    )


def _table_columns(connection: sqlite3.Connection, table: str) -> set[str]:
    cur = connection.execute(f"PRAGMA table_info({table})")
    return {row[1] for row in cur.fetchall()}


def _update(
    connection: sqlite3.Connection,
    table: str,
    values: dict[str, object],
    where: str,
    parameters: tuple[object, ...],
) -> None:
    result = connection.execute(
        f"UPDATE {table} SET {','.join(f'{key} = ?' for key in values)} WHERE {where}",
        (*values.values(), *parameters),
    )
    if result.rowcount != 1:
        raise CodeConflictError("This session changed. Refresh and try again.")


def _session(connection: sqlite3.Connection, session_id: str) -> CodeSession:
    row = connection.execute(
        "SELECT * FROM code_sessions WHERE id = ?", (session_id,)
    ).fetchone()
    if row is None:
        raise CodeNotFoundError("Code session not found.")
    return _record(CodeSession, row)  # type: ignore


_SCHEMA = """
CREATE TABLE IF NOT EXISTS code_sessions(
    id TEXT PRIMARY KEY NOT NULL,
    cwd TEXT NOT NULL,
    model TEXT NOT NULL,
    reasoning_effort TEXT,
    harness_type TEXT,
    mode TEXT NOT NULL,
    title TEXT NOT NULL,
    title_search TEXT NOT NULL,
    cwd_search TEXT NOT NULL,
    auto_title INTEGER NOT NULL CHECK(auto_title IN (0,1)),
    native_thread_id TEXT,
    native_permission_defaults TEXT,
    native_may_have_input INTEGER NOT NULL CHECK(native_may_have_input IN (0,1)),
    revision INTEGER NOT NULL CHECK(revision > 0),
    version INTEGER NOT NULL CHECK(version > 0),
    epoch TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('ready','deleting','delete_uncertain')),
    error TEXT,
    context_used_tokens INTEGER,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS code_sessions_recent ON code_sessions(updated_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS code_runs(
    session_id TEXT NOT NULL REFERENCES code_sessions(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK(ordinal > 0),
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    reasoning_effort TEXT,
    mode TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('preparing','running','stopping','completed','interrupted','failed')),
    submission_started INTEGER NOT NULL CHECK(submission_started IN (0,1)),
    native_turn_id TEXT,
    stop_requested INTEGER NOT NULL CHECK(stop_requested IN (0,1)),
    error TEXT,
    error_details TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    finished_at INTEGER,
    PRIMARY KEY(session_id,id),
    UNIQUE(session_id,ordinal),
    UNIQUE(session_id,native_turn_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS code_one_active_run ON code_runs(session_id)
    WHERE status IN ('preparing','running','stopping');

CREATE TABLE IF NOT EXISTS code_items(
    session_id TEXT NOT NULL REFERENCES code_sessions(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    sequence INTEGER NOT NULL CHECK(sequence > 0),
    native_turn_id TEXT,
    native_item_id TEXT,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    detail TEXT NOT NULL,
    complete INTEGER NOT NULL CHECK(complete IN (0,1)),
    raw TEXT NOT NULL,
    PRIMARY KEY(session_id,id),
    FOREIGN KEY(session_id,run_id) REFERENCES code_runs(session_id,id) ON DELETE CASCADE,
    UNIQUE(session_id,sequence),
    UNIQUE(session_id,native_turn_id,native_item_id)
);
CREATE INDEX IF NOT EXISTS code_items_run ON code_items(session_id,run_id,sequence);

CREATE TABLE IF NOT EXISTS code_prompts(
    session_id TEXT NOT NULL REFERENCES code_sessions(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    generation TEXT NOT NULL,
    request_id TEXT NOT NULL,
    native_turn_id TEXT,
    native_item_id TEXT,
    kind TEXT NOT NULL,
    form TEXT NOT NULL,
    raw TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','answering','resolved','expired')),
    response_id TEXT,
    error TEXT,
    PRIMARY KEY(session_id,id),
    UNIQUE(session_id,generation,request_id),
    UNIQUE(session_id,response_id),
    FOREIGN KEY(session_id,id) REFERENCES code_items(session_id,id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS code_deleted(id TEXT PRIMARY KEY NOT NULL);

CREATE TABLE IF NOT EXISTS provider_health(
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('ok','cooling','exhausted','auth_dead')),
    reset_at INTEGER,
    fails INTEGER DEFAULT 0,
    last_error TEXT,
    last_seen_at INTEGER,
    PRIMARY KEY(provider_id, model_id)
);

CREATE TABLE IF NOT EXISTS model_rankings(
    model_ref TEXT PRIMARY KEY NOT NULL,
    band TEXT NOT NULL CHECK(band IN ('S','A','B','C','unmeasured')),
    score REAL,
    context_window INTEGER,
    supports_tools INTEGER,
    measured_at INTEGER,
    source TEXT NOT NULL,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS metadata(
    key TEXT PRIMARY KEY NOT NULL,
    value TEXT NOT NULL
);
"""


class SqliteStore:
    """SQLite-backed CodeStore with epoch/version/cursor from first commit."""

    def __init__(self, path: Path | str = ":memory:") -> None:
        self._path = Path(path) if isinstance(path, str) else path
        self._conn: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._epoch = uuid.uuid4().hex
        self._cursor = 0

    async def start(self) -> None:
        def _init() -> sqlite3.Connection:
            conn = sqlite3.connect(str(self._path), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.executescript(_SCHEMA)
            # Ensure metadata epoch/cursor exist
            cur = conn.execute("SELECT value FROM metadata WHERE key='epoch'")
            row = cur.fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO metadata(key,value) VALUES('epoch',?)",
                    (self._epoch,),
                )
                conn.execute(
                    "INSERT INTO metadata(key,value) VALUES('cursor','0')",
                )
                conn.commit()
            else:
                self._epoch = row[0]
                cur2 = conn.execute("SELECT value FROM metadata WHERE key='cursor'")
                r2 = cur2.fetchone()
                if r2:
                    self._cursor = int(r2[0])
            return conn

        self._conn = await anyio.to_thread.run_sync(_init)

    async def close(self) -> None:
        if self._conn:
            await anyio.to_thread.run_sync(self._conn.close)
            self._conn = None

    async def _run(self, fn):
        assert self._conn is not None
        conn = self._conn

        def _wrapped():
            try:
                with closing(conn.cursor()):
                    result = fn(conn)
                conn.commit()
                return result
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise

        async with self._lock:
            return await anyio.to_thread.run_sync(_wrapped)

    async def create(self, session: CodeSession) -> CodeSession:
        def op(conn: sqlite3.Connection) -> CodeSession:
            _insert(conn, "code_sessions", session)
            return _session(conn, session.id)

        return await self._run(op)

    async def get_session(self, session_id: str) -> CodeSession:
        def op(conn: sqlite3.Connection) -> CodeSession:
            return _session(conn, session_id)

        return await self._run(op)

    async def list_sessions(
        self, cursor: tuple[int, str] | None, limit: int, query: str = ""
    ) -> CodePage:
        def op(conn: sqlite3.Connection) -> CodePage:
            q = query.casefold() if query else ""
            if q:
                rows = conn.execute(
                    "SELECT * FROM code_sessions WHERE title_search LIKE ? OR cwd_search LIKE ? ORDER BY updated_at DESC, id DESC LIMIT ?",
                    (f"%{q}%", f"%{q}%", limit + 1),
                ).fetchall()
            else:
                if cursor:
                    ts, sid = cursor
                    rows = conn.execute(
                        "SELECT * FROM code_sessions WHERE (updated_at < ? OR (updated_at = ? AND id < ?)) ORDER BY updated_at DESC, id DESC LIMIT ?",
                        (ts, ts, sid, limit + 1),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM code_sessions ORDER BY updated_at DESC, id DESC LIMIT ?",
                        (limit + 1,),
                    ).fetchall()
            selected = rows[:limit]
            next_cur = None
            if len(rows) > limit and selected:
                last = _record(CodeSession, selected[-1])  # type: ignore
                next_cur = (last.updated_at, last.id)
            return CodePage(
                sessions=tuple(_record(CodeSession, r) for r in selected),  # type: ignore
                next_cursor=next_cur,
            )

        return await self._run(op)

    async def pending_deletions(self) -> tuple[CodeSession, ...]:
        def op(conn: sqlite3.Connection):
            rows = conn.execute(
                "SELECT s.* FROM code_sessions s JOIN code_deleted d ON s.id = d.id"
            ).fetchall()
            return tuple(_record(CodeSession, r) for r in rows)  # type: ignore

        return await self._run(op)

    async def is_deleted(self, session_id: str) -> bool:
        def op(conn: sqlite3.Connection) -> bool:
            row = conn.execute(
                "SELECT 1 FROM code_deleted WHERE id = ?", (session_id,)
            ).fetchone()
            return row is not None

        return await self._run(op)

    async def get_run(self, session_id: str, run_id: str) -> CodeRun | None:
        def op(conn: sqlite3.Connection) -> CodeRun | None:
            row = conn.execute(
                "SELECT * FROM code_runs WHERE session_id = ? AND id = ?",
                (session_id, run_id),
            ).fetchone()
            if row is None:
                return None
            return _record(CodeRun, row)  # type: ignore

        return await self._run(op)

    async def runs(self, session_id: str) -> tuple[CodeRun, ...]:
        def op(conn: sqlite3.Connection):
            rows = conn.execute(
                "SELECT * FROM code_runs WHERE session_id = ? ORDER BY ordinal",
                (session_id,),
            ).fetchall()
            return tuple(_record(CodeRun, r) for r in rows)  # type: ignore

        return await self._run(op)

    async def latest_run(self, session_id: str) -> CodeRun | None:
        def op(conn: sqlite3.Connection) -> CodeRun | None:
            row = conn.execute(
                "SELECT * FROM code_runs WHERE session_id = ? ORDER BY ordinal DESC LIMIT 1",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return _record(CodeRun, row)  # type: ignore

        return await self._run(op)

    async def items(
        self, session_id: str, before: tuple[int, int] | None, limit: int | None
    ) -> tuple[CodeItem, ...]:
        def op(conn: sqlite3.Connection):
            if before:
                ord_before, seq_before = before
                # Items before given (ordinal, sequence)
                query = """
                SELECT i.*, r.ordinal as run_ordinal FROM code_items i
                JOIN code_runs r ON i.session_id = r.session_id AND i.run_id = r.id
                WHERE i.session_id = ? AND (r.ordinal < ? OR (r.ordinal = ? AND i.sequence < ?))
                ORDER BY r.ordinal DESC, i.sequence DESC
                """
                params: list = [session_id, ord_before, ord_before, seq_before]
                if limit:
                    query += " LIMIT ?"
                    params.append(limit)
                rows = conn.execute(query, params).fetchall()
            else:
                query = """
                SELECT i.*, r.ordinal as run_ordinal FROM code_items i
                JOIN code_runs r ON i.session_id = r.session_id AND i.run_id = r.id
                WHERE i.session_id = ?
                ORDER BY r.ordinal DESC, i.sequence DESC
                """
                params = [session_id]
                if limit:
                    query += " LIMIT ?"
                    params.append(limit)
                rows = conn.execute(query, params).fetchall()
            # Return in ascending order for stable pagination
            return tuple(reversed([_record(CodeItem, r) for r in rows]))  # type: ignore

        return await self._run(op)

    async def prompts(self, session_id: str) -> tuple[CodePrompt, ...]:
        def op(conn: sqlite3.Connection):
            rows = conn.execute(
                "SELECT * FROM code_prompts WHERE session_id = ? ORDER BY id",
                (session_id,),
            ).fetchall()
            return tuple(_record(CodePrompt, r) for r in rows)  # type: ignore

        return await self._run(op)

    async def item_page(
        self, session_id: str, before: tuple[int, int] | None, limit: int | None
    ) -> CodeItemPage:
        def op(conn: sqlite3.Connection) -> CodeItemPage:
            # Similar to items but also returns next_before
            if before:
                ord_before, seq_before = before
                query = """
                SELECT i.*, r.ordinal as run_ordinal, r.ordinal, i.sequence FROM code_items i
                JOIN code_runs r ON i.session_id = r.session_id AND i.run_id = r.id
                WHERE i.session_id = ? AND (r.ordinal < ? OR (r.ordinal = ? AND i.sequence < ?))
                ORDER BY r.ordinal DESC, i.sequence DESC
                """
                params: list = [session_id, ord_before, ord_before, seq_before]
            else:
                query = """
                SELECT i.*, r.ordinal as run_ordinal, r.ordinal, i.sequence FROM code_items i
                JOIN code_runs r ON i.session_id = r.session_id AND i.run_id = r.id
                WHERE i.session_id = ?
                ORDER BY r.ordinal DESC, i.sequence DESC
                """
                params = [session_id]
            # Fetch one extra to detect next page
            fetch_limit = (limit + 1) if limit else None
            if fetch_limit:
                query += " LIMIT ?"
                params.append(fetch_limit)
            rows = conn.execute(query, params).fetchall()
            selected = rows[:limit] if limit else rows
            has_more = len(rows) > len(selected) if limit else False
            run_ids = {r["run_id"] for r in selected}
            runs = []
            if run_ids:
                placeholders = ",".join("?" for _ in run_ids)
                run_rows = conn.execute(
                    f"SELECT * FROM code_runs WHERE session_id = ? AND id IN ({placeholders}) ORDER BY ordinal",
                    (session_id, *run_ids),
                ).fetchall()
                runs = [_record(CodeRun, r) for r in run_rows]  # type: ignore

            last = selected[-1] if selected and has_more else None
            next_before = (
                (last["ordinal"], last["sequence"]) if last else None
            )
            items = tuple(reversed([_record(CodeItem, r) for r in selected]))  # type: ignore
            return CodeItemPage(
                items=items,
                runs=tuple(runs),
                next_before=next_before,
            )

        return await self._run(op)

    async def update_settings(
        self, session: CodeSession, expected_revision: int
    ) -> CodeSession:
        def op(conn: sqlite3.Connection) -> CodeSession:
            conn.execute("BEGIN IMMEDIATE")
            current = _session(conn, session.id)
            if current.revision != expected_revision:
                raise CodeConflictError("Session changed, refresh and try again")
            # Only allow settings fields
            new_rev = expected_revision + 1
            updated = session.model_copy(update={"revision": new_rev, "version": current.version + 1, "updated_at": now_ms()})
            vals = _values(updated)
            # Only update settings-relevant columns
            allowed = {
                "title",
                "title_search",
                "auto_title",
                "model",
                "reasoning_effort",
                "mode",
                "harness_type",
                "revision",
                "version",
                "updated_at",
            }
            filtered = {k: v for k, v in vals.items() if k in allowed}
            _update(
                conn,
                "code_sessions",
                filtered,
                "id = ? AND revision = ?",
                (session.id, expected_revision),
            )
            return _session(conn, session.id)

        return await self._run(op)

    async def admit_run(
        self, session: CodeSession, run: CodeRun, item: CodeItem, expected_revision: int
    ) -> tuple[CodeSession, CodeRun]:
        def op(conn: sqlite3.Connection) -> tuple[CodeSession, CodeRun]:
            conn.execute("BEGIN IMMEDIATE")
            current = _session(conn, session.id)
            if current.revision != expected_revision:
                raise CodeConflictError("Session changed")
            # Check no active run
            active = conn.execute(
                "SELECT 1 FROM code_runs WHERE session_id = ? AND status IN ('preparing','running','stopping')",
                (session.id,),
            ).fetchone()
            if active:
                raise CodeConflictError("Session busy")

            # Bump revision/version
            new_rev = expected_revision + 1
            new_version = current.version + 1
            updated_session = session.model_copy(
                update={
                    "revision": new_rev,
                    "version": new_version,
                    "updated_at": now_ms(),
                    "epoch": current.epoch,
                }
            )
            # Update session
            vals = _values(updated_session)
            allowed = {
                "title",
                "title_search",
                "auto_title",
                "model",
                "reasoning_effort",
                "mode",
                "harness_type",
                "revision",
                "version",
                "updated_at",
                "epoch",
            }
            filtered = {k: v for k, v in vals.items() if k in allowed}
            _update(
                conn,
                "code_sessions",
                filtered,
                "id = ? AND revision = ?",
                (session.id, expected_revision),
            )

            # Determine ordinal
            row = conn.execute(
                "SELECT coalesce(max(ordinal),0)+1 FROM code_runs WHERE session_id = ?",
                (session.id,),
            ).fetchone()
            ordinal = row[0]
            admitted = run.model_copy(update={"ordinal": ordinal})

            _insert(conn, "code_runs", admitted)
            _insert(conn, "code_items", item)

            # Bump cursor
            self._cursor += 1
            conn.execute(
                "INSERT OR REPLACE INTO metadata(key,value) VALUES('cursor',?)",
                (str(self._cursor),),
            )

            return _session(conn, session.id), admitted

        return await self._run(op)

    async def claim_prompt(
        self, session_id: str, prompt_id: str, response_id: str, generation: str
    ) -> CodePrompt:
        def op(conn: sqlite3.Connection) -> CodePrompt:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM code_prompts WHERE session_id = ? AND id = ?",
                (session_id, prompt_id),
            ).fetchone()
            if row is None:
                from multiagentg.core.models import CodeNotFoundError as NotFound

                raise NotFound("Prompt not found")
            prompt = _record(CodePrompt, row)  # type: ignore
            if prompt.response_id == response_id:
                return prompt
            if prompt.status != "pending" or prompt.generation != generation:
                raise CodeConflictError("Prompt already answered")
            claimed = prompt.model_copy(
                update={"status": "answering", "response_id": response_id}
            )
            vals = _values(claimed)
            vals.pop("id")
            vals.pop("session_id")
            _update(
                conn,
                "code_prompts",
                vals,
                "session_id = ? AND id = ? AND status = ?",
                (session_id, prompt_id, prompt.status),
            )
            row2 = conn.execute(
                "SELECT * FROM code_prompts WHERE session_id = ? AND id = ?",
                (session_id, prompt_id),
            ).fetchone()
            return _record(CodePrompt, row2)  # type: ignore

        return await self._run(op)

    async def save_progress(
        self,
        session: CodeSession,
        expected_revision: int,
        *,
        run: CodeRun | None = None,
        items: Sequence[CodeItem] = (),
        prompts: Sequence[CodePrompt] = (),
    ) -> None:
        def op(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN IMMEDIATE")
            current = _session(conn, session.id)
            if current.revision != expected_revision:
                raise CodeConflictError("Session changed")
            # Update session if needed
            if session.revision != expected_revision:
                vals = _values(session)
                allowed = {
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
                }
                filtered = {k: v for k, v in vals.items() if k in allowed}
                _update(
                    conn,
                    "code_sessions",
                    filtered,
                    "id = ? AND revision = ?",
                    (session.id, expected_revision),
                )

            if run:
                row = conn.execute(
                    "SELECT * FROM code_runs WHERE session_id = ? AND id = ?",
                    (run.session_id, run.id),
                ).fetchone()
                if row is None:
                    _insert(conn, "code_runs", run)
                else:
                    vals = _values(run)
                    for k in ("id", "session_id", "ordinal", "text", "model", "mode", "created_at"):
                        vals.pop(k, None)
                    _update(
                        conn,
                        "code_runs",
                        vals,
                        "session_id = ? AND id = ?",
                        (run.session_id, run.id),
                    )

            for item in items:
                row = conn.execute(
                    "SELECT * FROM code_items WHERE session_id = ? AND id = ?",
                    (item.session_id, item.id),
                ).fetchone()
                if row is None:
                    _insert(conn, "code_items", item)
                else:
                    vals = _values(item)
                    for k in ("id", "session_id", "run_id", "sequence"):
                        vals.pop(k, None)
                    _update(
                        conn,
                        "code_items",
                        vals,
                        "session_id = ? AND id = ?",
                        (item.session_id, item.id),
                    )

            for prompt in prompts:
                row = conn.execute(
                    "SELECT * FROM code_prompts WHERE session_id = ? AND id = ?",
                    (prompt.session_id, prompt.id),
                ).fetchone()
                if row is None:
                    # Need corresponding item exists
                    _insert(conn, "code_prompts", prompt)
                else:
                    vals = _values(prompt)
                    vals.pop("id", None)
                    vals.pop("session_id", None)
                    _update(
                        conn,
                        "code_prompts",
                        vals,
                        "session_id = ? AND id = ?",
                        (prompt.session_id, prompt.id),
                    )

            self._cursor += 1
            conn.execute(
                "INSERT OR REPLACE INTO metadata(key,value) VALUES('cursor',?)",
                (str(self._cursor),),
            )

        await self._run(op)

    async def delete(self, session_id: str) -> None:
        def op(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT OR IGNORE INTO code_deleted(id) VALUES (?)", (session_id,)
            )
            conn.execute("DELETE FROM code_sessions WHERE id = ?", (session_id,))

        await self._run(op)

    @property
    def epoch(self) -> str:
        return self._epoch

    @property
    def cursor(self) -> int:
        return self._cursor
