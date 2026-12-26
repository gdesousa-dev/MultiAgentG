"""The code store: what is on disk, and what each operation leaves behind.

A database written by an installed version has to open in the next one, so the tables
are compared one by one with what is written here.
"""

import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path

import pytest
import pytest_asyncio

from multiagentg.domain.models import (
    CodeConflictError,
    CodeItem,
    CodeNotFoundError,
    CodePrompt,
    CodeRun,
    CodeSession,
)
from multiagentg.infrastructure.store import SqliteStore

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


def _session(**fields) -> CodeSession:
    return CodeSession.model_validate({"cwd": "/w", "model": "m", **fields})


def _run(session: CodeSession, **fields) -> CodeRun:
    return CodeRun.model_validate(
        {"session_id": session.id, "text": "t", "model": "m", **fields}
    )


def _item(run: CodeRun, sequence: int, **fields) -> CodeItem:
    base = {"session_id": run.session_id, "run_id": run.id, "kind": "user"}
    return CodeItem.model_validate({**base, "sequence": sequence, **fields})


async def _admitted(store: SqliteStore, **fields) -> tuple[CodeSession, CodeRun]:
    session = await store.create(_session(**fields))
    run = _run(session)
    return await store.admit_run(session, run, _item(run, 1), session.revision)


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


async def test_how_a_session_is_written(store, path: Path):
    session = _session(
        title="ÁRBOL Straße",
        cwd="C:/Taller",
        auto_title=False,
        native_permission_defaults={"b": [1, None], "a": "ñ"},
    )
    await store.create(session)
    (row,) = _rows(
        path,
        "SELECT title_search, cwd_search, auto_title, native_permission_defaults,"
        " status, revision FROM code_sessions WHERE id = ?",
        session.id,
    )
    assert row == (
        "árbol strasse",
        "c:/taller",
        0,
        json.dumps({"a": "ñ", "b": [1, None]}, separators=(",", ":")),
        "ready",
        1,
    )
    assert await store.get_session(session.id) == session


async def test_epoch_and_cursor_survive_a_restart(path: Path):
    first, second = SqliteStore(str(path)), SqliteStore(path)
    await first.start()
    assert first.cursor == 0
    await _admitted(first)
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
    session = await store.create(_session())
    assert await store.get_session(session.id) == session
    await store.close()
    assert list(tmp_path.iterdir()) == []


# -------------------------------------------------------------------- sessions
async def test_a_missing_session_is_not_found(store):
    with pytest.raises(CodeNotFoundError):
        await store.get_session("nope")
    with pytest.raises(CodeNotFoundError):
        await store.update_settings(_session(), 1)
    assert await store.is_deleted("nope") is False
    assert await store.latest_run("nope") is None
    assert await store.get_run("nope", "nope") is None
    assert await store.runs("nope") == await store.prompts("nope") == ()
    assert await store.items("nope", None, None) == ()


async def test_a_failed_write_leaves_the_store_usable(store):
    session = await store.create(_session())
    with pytest.raises(sqlite3.IntegrityError):
        await store.create(session)
    assert (await store.list_sessions(None, 10)).sessions == (session,)


async def test_sessions_are_listed_newest_first_by_pages(store):
    made = [
        await store.create(_session(id=name, updated_at=moment))
        for name, moment in [("a", 5), ("b", 9), ("c", 5), ("d", 1)]
    ]
    a, b, c, d = made
    page = await store.list_sessions(None, 2)
    assert (page.sessions, page.next_cursor) == ((b, c), (5, "c"))
    page = await store.list_sessions(page.next_cursor, 2)
    assert (page.sessions, page.next_cursor) == ((a, d), None)


async def test_a_search_looks_in_title_and_folder_ignoring_case(store):
    titled = await store.create(_session(title="ÁRBOL", updated_at=2))
    placed = await store.create(_session(cwd="/x/Árboles", updated_at=1))
    await store.create(_session())
    page = await store.list_sessions(None, 10, "árbol")
    assert page.sessions == (titled, placed)


async def test_a_search_is_paged_with_its_cursor(store):
    newest, middle, oldest = [
        await store.create(_session(title=f"match {moment}", updated_at=moment))
        for moment in (3, 2, 1)
    ]
    await store.create(_session(title="other", updated_at=2))
    pages, cursor = [], None
    for _ in range(3):
        page = await store.list_sessions(cursor, 1, "match")
        pages.append(page.sessions)
        cursor = page.next_cursor
    assert pages == [(newest,), (middle,), (oldest,)]
    assert cursor is None


@pytest.mark.parametrize(
    ("query", "found"), [("%", "100%"), ("_", "a_b"), ("0%", "100%"), ("a_b", "a_b")]
)
async def test_a_search_takes_wildcard_signs_as_text(store, query: str, found: str):
    for title in ("100%", "100x", "a_b", "axb"):
        await store.create(_session(title=title))
    page = await store.list_sessions(None, 10, query)
    assert [session.title for session in page.sessions] == [found]


async def test_settings_change_only_the_settings(store):
    session = await store.create(_session(updated_at=1))
    asked = session.model_copy(
        update={
            "title": "New",
            "auto_title": False,
            "model": "other",
            "reasoning_effort": "high",
            "mode": "full_access",
            "harness_type": "h",
            # not settings
            "cwd": "/elsewhere",
            "status": "deleting",
            "native_thread_id": "n",
            "epoch": "e",
        }
    )
    updated = await store.update_settings(asked, 1)
    assert updated == session.model_copy(
        update={
            "title": "New",
            "auto_title": False,
            "model": "other",
            "reasoning_effort": "high",
            "mode": "full_access",
            "harness_type": "h",
            "revision": 2,
            "version": 2,
            "updated_at": updated.updated_at,
        }
    )
    assert updated.updated_at > 1
    assert (await store.list_sessions(None, 9, "new")).sessions == (updated,)
    with pytest.raises(CodeConflictError):
        await store.update_settings(asked, 1)
    assert await store.get_session(session.id) == updated


async def test_deleting_takes_everything_and_is_remembered(store, path: Path):
    session, _ = await _admitted(store)
    await store.delete(session.id)
    await store.delete(session.id)
    assert await store.is_deleted(session.id) is True
    assert await store.pending_deletions() == ()
    for table in ("code_sessions", "code_runs", "code_items"):
        assert _rows(path, f"SELECT * FROM {table}") == []
    assert _rows(path, "SELECT id FROM code_deleted") == [(session.id,)]


async def test_a_session_still_here_with_its_mark_is_pending(store, path: Path):
    session = await store.create(_session())
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("INSERT INTO code_deleted(id) VALUES(?)", (session.id,))
        connection.commit()
    assert await store.pending_deletions() == (session,)


# ------------------------------------------------------------------------ runs
async def test_admitting_a_run_numbers_it_and_moves_the_session(store):
    session = await store.create(_session(updated_at=1))
    run = _run(session, ordinal=7)
    item = _item(run, 1, raw={"k": [1]})
    asked = session.model_copy(update={"title": "T", "epoch": "ignored"})
    moved, admitted = await store.admit_run(asked, run, item, 1)
    assert admitted == run.model_copy(update={"ordinal": 1})
    assert (moved.revision, moved.version, moved.title) == (2, 2, "T")
    assert moved.epoch == session.epoch and moved.updated_at > 1
    assert await store.get_session(session.id) == moved
    assert await store.get_run(session.id, run.id) == admitted
    assert await store.latest_run(session.id) == admitted
    assert await store.items(session.id, None, None) == (item,)


async def test_one_active_run_at_a_time(store):
    session, run = await _admitted(store)
    second = _run(session)
    cursor = store.cursor
    with pytest.raises(CodeConflictError):
        await store.admit_run(session, second, _item(second, 2), 2)
    assert (await store.get_session(session.id), store.cursor) == (session, cursor)
    done = run.model_copy(update={"status": "completed", "finished_at": 9})
    await store.save_progress(session, 2, run=done)
    _, admitted = await store.admit_run(session, second, _item(second, 2), 2)
    assert admitted.ordinal == 2
    assert await store.runs(session.id) == (done, admitted)
    assert await store.latest_run(session.id) == admitted


async def test_items_page_backwards_across_runs(store):
    session, run = await _admitted(store)
    done = run.model_copy(update={"status": "completed"})
    more = [_item(run, 2), _item(run, 3)]
    await store.save_progress(session, 2, run=done, items=more)
    second = _run(session)
    session, admitted = await store.admit_run(session, second, _item(second, 4), 2)

    everything = await store.item_page(session.id, None, None)
    assert [i.sequence for i in everything.items] == [1, 2, 3, 4]
    assert (everything.runs, everything.next_before) == ((done, admitted), None)

    page = await store.item_page(session.id, None, 2)
    assert [i.sequence for i in page.items] == [3, 4]
    assert (page.runs, page.next_before) == ((done, admitted), (1, 3))
    page = await store.item_page(session.id, page.next_before, 2)
    assert [i.sequence for i in page.items] == [1, 2]
    assert (page.runs, page.next_before) == ((done,), None)

    assert [i.sequence for i in await store.items(session.id, (2, 4), 2)] == [2, 3]
    assert [i.sequence for i in await store.items(session.id, None, 1)] == [4]


# -------------------------------------------------------------------- progress
async def test_progress_moves_the_native_half_of_the_session(store):
    session, _ = await _admitted(store)
    asked = session.model_copy(
        update={
            "revision": 3,
            "version": 8,
            "native_thread_id": "n",
            "native_permission_defaults": {"a": 1},
            "native_may_have_input": True,
            "context_used_tokens": 5,
            "status": "delete_uncertain",
            "error": "why",
            "epoch": "e",
            "updated_at": 4,
            # settings do not travel here
            "title": "ignored",
            "model": "ignored",
        }
    )
    cursor = store.cursor
    await store.save_progress(asked, 2)
    assert store.cursor == cursor + 1
    assert await store.get_session(session.id) == asked.model_copy(
        update={"title": session.title, "model": session.model}
    )
    with pytest.raises(CodeConflictError):
        await store.save_progress(asked, 2)


async def test_progress_with_the_same_revision_leaves_the_session(store):
    session, _ = await _admitted(store)
    await store.save_progress(session.model_copy(update={"error": "ignored"}), 2)
    assert await store.get_session(session.id) == session


async def test_progress_inserts_or_updates_but_keeps_identity(store):
    session, run = await _admitted(store)
    (item,) = await store.items(session.id, None, None)
    asked_run = run.model_copy(
        update={
            "status": "failed",
            "error": "e",
            "error_details": {"x": 1},
            "text": "ignored",
            "model": "ignored",
            "ordinal": 9,
            "created_at": 1,
        }
    )
    asked_item = item.model_copy(
        update={"text": "longer", "complete": True, "sequence": 5}
    )
    added = _item(run, 2)
    await store.save_progress(session, 2, run=asked_run, items=[asked_item, added])
    assert await store.latest_run(session.id) == run.model_copy(
        update={"status": "failed", "error": "e", "error_details": {"x": 1}}
    )
    assert await store.items(session.id, None, None) == (
        item.model_copy(update={"text": "longer", "complete": True}),
        added,
    )


async def test_a_failed_progress_writes_nothing(store):
    session, run = await _admitted(store)
    before = await store.items(session.id, None, None)
    orphan = _item(run, 1)  # its sequence is taken
    done = run.model_copy(update={"status": "completed"})
    with pytest.raises(sqlite3.IntegrityError):
        await store.save_progress(session, 2, run=done, items=[_item(run, 2), orphan])
    assert await store.items(session.id, None, None) == before
    assert await store.latest_run(session.id) == run


# --------------------------------------------------------------------- prompts
async def test_a_prompt_is_claimed_once(store):
    session, run = await _admitted(store)
    item = _item(run, 2, kind="prompt")
    prompt = CodePrompt(
        id=item.id,
        session_id=session.id,
        generation="g",
        request_id="r",
        kind="approval",
        form={"z": 1, "a": 2},
        raw={},
    )
    await store.save_progress(session, 2, items=[item], prompts=[prompt])
    assert await store.prompts(session.id) == (prompt,)

    for wrong in [("nope", "one", "g"), (prompt.id, "one", "other")]:
        error = CodeNotFoundError if wrong[0] == "nope" else CodeConflictError
        with pytest.raises(error):
            await store.claim_prompt(session.id, *wrong)

    claimed = await store.claim_prompt(session.id, prompt.id, "one", "g")
    assert claimed == prompt.model_copy(
        update={"status": "answering", "response_id": "one"}
    )
    # The same answer again is the same claim; another one is late.
    assert await store.claim_prompt(session.id, prompt.id, "one", "g") == claimed
    with pytest.raises(CodeConflictError):
        await store.claim_prompt(session.id, prompt.id, "two", "g")

    resolved = claimed.model_copy(update={"status": "resolved"})
    await store.save_progress(session, 2, prompts=[resolved])
    assert await store.prompts(session.id) == (resolved,)


async def test_a_prompt_needs_its_item(store):
    session, _ = await _admitted(store)
    prompt = CodePrompt(
        session_id=session.id,
        generation="g",
        request_id="r",
        kind="k",
        form={},
        raw={},
    )
    with pytest.raises(sqlite3.IntegrityError):
        await store.save_progress(session, 2, prompts=[prompt])
