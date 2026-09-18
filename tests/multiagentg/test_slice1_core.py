"""Slice 1 — core data model + contracts + SQLite round-trip.

Acceptance criteria: crear sesión, run e item en SQLite y recuperarlos con
paginación por cursor. Test de round-trip.
"""

import tempfile
from pathlib import Path

import pytest

from multiagentg.domain.failures import FailureKind
from multiagentg.domain.models import CodeItem, CodeRun, CodeSession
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


@pytest.mark.asyncio
async def test_session_has_no_hardcoded_codex_harness():
    # MultiAgentG must not assume a concrete agent
    session = CodeSession(cwd="/tmp", model="test-model")
    # harness_type is optional, not Literal["codex"]
    assert session.harness_type is None
    # Should allow any harness type
    s2 = CodeSession(cwd="/tmp", model="test-model", harness_type="custom-executor")
    assert s2.harness_type == "custom-executor"
    # Must have revision, version, epoch from first commit
    assert session.revision == 1
    assert session.version == 1
    assert session.epoch
    assert len(session.epoch) > 0


@pytest.mark.asyncio
async def test_sqlite_round_trip_session_run_item():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "test.db"
        store = SqliteStore(db_path)
        await store.start()

        # Create session
        session = CodeSession(
            cwd="/tmp", model="claude-sonnet-4-5", title="Test session"
        )
        created = await store.create(session)
        assert created.id == session.id
        assert created.revision == 1
        assert created.version == 1
        assert created.epoch

        # Get session back
        fetched = await store.get_session(session.id)
        assert fetched.id == session.id
        assert fetched.cwd == "/tmp"
        assert fetched.title == "Test session"

        # Admit run + item (first turn)
        run = CodeRun(
            session_id=session.id,
            text="hola mundo",
            model="claude-sonnet-4-5",
        )
        item = CodeItem(
            session_id=session.id,
            sequence=1,
            run_id=run.id,
            kind="user",
            text="hola mundo",
            complete=True,
        )

        updated_session, admitted_run = await store.admit_run(
            created, run, item, expected_revision=1
        )
        assert updated_session.revision == 2
        assert updated_session.version == 2
        assert admitted_run.ordinal == 1
        assert admitted_run.text == "hola mundo"

        # Items with pagination
        items = await store.items(session.id, before=None, limit=None)
        assert len(items) == 1
        assert items[0].text == "hola mundo"

        # Add more items to test cursor pagination
        # Need to save progress for additional items
        run2 = admitted_run.model_copy(
            update={"status": "running", "submission_started": True}
        )
        item2 = CodeItem(
            session_id=session.id,
            sequence=2,
            run_id=run.id,
            kind="assistant",
            text="respuesta 1",
            complete=True,
        )
        item3 = CodeItem(
            session_id=session.id,
            sequence=3,
            run_id=run.id,
            kind="assistant",
            text="respuesta 2",
            complete=True,
        )

        await store.save_progress(
            updated_session, expected_revision=2, run=run2, items=[item2, item3]
        )

        # Paginated retrieval
        all_items = await store.items(session.id, before=None, limit=None)
        assert len(all_items) == 3

        # Page 1: limit 2 from end
        page1 = await store.item_page(session.id, before=None, limit=2)
        assert len(page1.items) == 2
        assert page1.next_before is not None
        # Should have the last 2 items (seq 2,3) in ascending order
        assert page1.items[0].sequence == 2
        assert page1.items[1].sequence == 3

        # Page 2: before cursor from page1
        page2 = await store.item_page(session.id, before=page1.next_before, limit=2)
        assert len(page2.items) == 1
        assert page2.items[0].sequence == 1

        # List sessions with cursor
        page = await store.list_sessions(cursor=None, limit=10)
        assert len(page.sessions) == 1
        assert page.sessions[0].id == session.id

        # Check epoch/cursor properties
        assert store.epoch
        assert store.cursor >= 1

        await store.close()


@pytest.mark.asyncio
async def test_sqlite_revision_conflict_detection():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "test.db"
        store = SqliteStore(db_path)
        await store.start()

        session = CodeSession(cwd="/tmp", model="test-model")
        created = await store.create(session)

        run = CodeRun(session_id=session.id, text="test", model="test-model")
        item = CodeItem(
            session_id=session.id,
            sequence=1,
            run_id=run.id,
            kind="user",
            text="test",
            complete=True,
        )

        # First admit with correct revision should succeed
        updated, _ = await store.admit_run(created, run, item, expected_revision=1)

        # Second admit with stale revision should fail
        run2 = CodeRun(session_id=session.id, text="test2", model="test-model")
        item2 = CodeItem(
            session_id=session.id,
            sequence=2,
            run_id=run2.id,
            kind="user",
            text="test2",
            complete=True,
        )
        from multiagentg.domain.models import CodeConflictError

        with pytest.raises(CodeConflictError):
            await store.admit_run(created, run2, item2, expected_revision=1)

        # With correct revision should succeed if no active run
        # But there is active run (preparing), so it should fail with busy
        # Let's complete the first run
        completed_run = CodeRun(
            session_id=session.id,
            text="test",
            model="test-model",
            ordinal=1,
            status="completed",
            id=run.id,
        )
        await store.save_progress(updated, expected_revision=2, run=completed_run)

        # Now admit second run with correct revision
        fresh = await store.get_session(session.id)
        run2 = CodeRun(session_id=session.id, text="test2", model="test-model")
        item2 = CodeItem(
            session_id=session.id,
            sequence=2,
            run_id=run2.id,
            kind="user",
            text="test2",
            complete=True,
        )
        _updated2, admitted2 = await store.admit_run(
            fresh, run2, item2, expected_revision=fresh.revision
        )
        assert admitted2.ordinal == 2

        await store.close()


@pytest.mark.asyncio
async def test_harness_protocols_exist():
    # Ensure protocols are importable and have expected methods
    from multiagentg.domain.harness import (
        HarnessConnection,
        HarnessFactory,
        HarnessSelection,
    )

    # Check that they are Protocols (have expected attributes)
    assert hasattr(HarnessConnection, "__protocol_attrs__") or hasattr(
        HarnessConnection, "_is_protocol"
    )
    # Check methods exist in annotations
    assert "create_thread" in HarnessConnection.__annotations__ or hasattr(
        HarnessConnection, "create_thread"
    )
    assert "open" in HarnessSelection.__annotations__ or hasattr(
        HarnessSelection, "open"
    )
    assert "catalog" in HarnessFactory.__annotations__ or hasattr(
        HarnessFactory, "catalog"
    )
