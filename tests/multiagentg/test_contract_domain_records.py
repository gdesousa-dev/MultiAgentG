"""The names, fields and defaults of the domain records, and the ports' methods."""

import dataclasses
import inspect
from typing import get_args

import pytest
from pydantic import BaseModel, ValidationError

from multiagentg.domain import harness, models
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.store import SqliteStore

GENERATED = object()  # an id or a time, different on each record
REQUIRED = object()

RECORDS: dict[str, dict[str, object]] = {
    "CodeSession": {
        "id": GENERATED,
        "cwd": REQUIRED,
        "model": REQUIRED,
        "reasoning_effort": None,
        "mode": "ask",
        "harness_type": None,
        "title": "New code session",
        "auto_title": True,
        "native_thread_id": None,
        "native_permission_defaults": None,
        "native_may_have_input": False,
        "context_used_tokens": None,
        "revision": 1,
        "version": 1,
        "epoch": GENERATED,
        "status": "ready",
        "error": None,
        "created_at": GENERATED,
        "updated_at": GENERATED,
    },
    "CodeRun": {
        "id": GENERATED,
        "session_id": REQUIRED,
        "text": REQUIRED,
        "model": REQUIRED,
        "reasoning_effort": None,
        "mode": "ask",
        "ordinal": 0,
        "status": "preparing",
        "submission_started": False,
        "native_turn_id": None,
        "stop_requested": False,
        "error": None,
        "error_details": {},
        "created_at": GENERATED,
        "finished_at": None,
    },
    "CodeItem": {
        "id": GENERATED,
        "session_id": REQUIRED,
        "sequence": REQUIRED,
        "run_id": REQUIRED,
        "native_turn_id": None,
        "native_item_id": None,
        "kind": REQUIRED,
        "title": "",
        "text": "",
        "detail": "",
        "complete": False,
        "raw": {},
    },
    "CodePrompt": {
        "id": GENERATED,
        "session_id": REQUIRED,
        "generation": REQUIRED,
        "request_id": REQUIRED,
        "native_turn_id": None,
        "native_item_id": None,
        "kind": REQUIRED,
        "form": REQUIRED,
        "raw": REQUIRED,
        "status": "pending",
        "response_id": None,
        "error": None,
    },
    "CodeModel": {
        "id": REQUIRED,
        "display_name": REQUIRED,
        "provider_id": REQUIRED,
        "model_name": REQUIRED,
        "reasoning_efforts": (),
        "default_reasoning_effort": None,
        "context_window_tokens": None,
    },
}

# In positional order.
VALUES: dict[str, dict[str, object]] = {
    "CodeDetail": {
        "session": REQUIRED,
        "run": REQUIRED,
        "items": REQUIRED,
        "prompts": REQUIRED,
        "epoch": REQUIRED,
        "version": REQUIRED,
        "cursor": REQUIRED,
        "next_before": None,
        "runs": (),
        "active_prompt_ids": (),
        "active_review_ids": (),
    },
    "CodeItemPage": {"items": REQUIRED, "runs": REQUIRED, "next_before": None},
    "CodeCatalog": {"default_model": REQUIRED, "models": REQUIRED},
    "CodePage": {"sessions": REQUIRED, "next_cursor": None},
    "ItemUpdate": {
        "turn_id": REQUIRED,
        "item_id": REQUIRED,
        "kind": REQUIRED,
        "text": "",
        "title": "",
        "detail": "",
        "raw": {},
        "complete": False,
        "client_id": None,
    },
    "PromptRequest": {
        "request_id": REQUIRED,
        "kind": REQUIRED,
        "form": REQUIRED,
        "raw": REQUIRED,
        "turn_id": None,
        "item_id": None,
    },
    "HarnessEvent": {
        "generation": REQUIRED,
        "thread_id": REQUIRED,
        "kind": REQUIRED,
        "turn_id": None,
        "context_used_tokens": None,
        "item": None,
        "prompt": None,
        "request_id": None,
        "status": "completed",
        "message": None,
        "will_retry": False,
        "error_details": {},
        "raw": {},
    },
    "NativeTurn": {
        "id": REQUIRED,
        "items": (),
        "status": "completed",
        "error": None,
        "error_details": {},
    },
    "NativeThread": {"id": REQUIRED, "turns": (), "permission_defaults": None},
}


def _session(**fields) -> models.CodeSession:
    return models.CodeSession(cwd="/w", model="m", **fields)


# -------------------------------------------------------------------- failures
def test_the_failure_kinds_are_stable_words():
    assert [(kind.name, kind.value) for kind in FailureKind] == [
        (value.upper(), value)
        for value in (
            "invalid_request",
            "context_window_exceeded",
            "authentication",
            "permission",
            "rate_limit",
            "quota_exhausted",
            "overloaded",
            "timeout",
            "upstream",
            "unavailable",
        )
    ]
    assert str(FailureKind.TIMEOUT) == "timeout"


# --------------------------------------------------------------------- records
@pytest.mark.parametrize("name", RECORDS)
def test_a_record_has_these_fields_and_defaults(name: str):
    model: type[BaseModel] = getattr(models, name)
    expected = RECORDS[name]
    assert set(model.model_fields) == set(expected)
    for field, default in expected.items():
        info = model.model_fields[field]
        assert info.is_required() is (default is REQUIRED), field
        if default is not REQUIRED and default is not GENERATED:
            assert info.get_default(call_default_factory=True) == default, field


@pytest.mark.parametrize("name", VALUES)
def test_a_value_has_these_fields_and_defaults(name: str):
    cls = getattr(models, name)
    fields = dataclasses.fields(cls)
    assert [field.name for field in fields] == list(VALUES[name])
    for field in fields:
        default = field.default
        if field.default_factory is not dataclasses.MISSING:
            default = field.default_factory()
        if default is dataclasses.MISSING:
            default = REQUIRED
        assert default == VALUES[name][field.name], field.name
    assert cls.__dataclass_params__.frozen is True
    assert not hasattr(cls(*([None] * len(fields))), "__dict__")


def test_a_record_is_frozen_and_refuses_unknown_fields():
    session = _session()
    for field in ("title", "revision"):
        with pytest.raises(ValidationError, match="frozen"):
            setattr(session, field, getattr(session, field))
    with pytest.raises(ValidationError, match="extra"):
        _session(colour="red")


@pytest.mark.parametrize(
    "fields",
    [
        {"mode": "other"},
        {"status": "other"},
        {"context_used_tokens": -1},
        {"cwd": None},
    ],
)
def test_a_session_refuses_what_is_out_of_its_domain(fields: dict[str, object]):
    with pytest.raises(ValidationError):
        models.CodeSession.model_validate({"cwd": "/w", "model": "m", **fields})


def test_a_model_window_is_positive():
    fields = {"id": "i", "display_name": "d", "provider_id": "p", "model_name": "m"}
    assert models.CodeModel(**fields, context_window_tokens=1)
    with pytest.raises(ValidationError):
        models.CodeModel(**fields, context_window_tokens=0)


def test_ids_and_times_are_generated():
    before = models.now_ms()
    one, two = _session(), _session()
    assert len({one.id, two.id, one.epoch, two.epoch}) == 4
    for value in (one.id, one.epoch, models.new_id()):
        assert len(value) == 32 and int(value, 16) >= 0
    assert before <= one.created_at <= one.updated_at <= models.now_ms()
    assert before > 1_700_000_000_000


def test_the_states_a_run_can_be_in():
    assert set(get_args(models.RunStatus)) == {
        "preparing",
        "running",
        "stopping",
        "completed",
        "interrupted",
        "failed",
    }
    assert sorted(models.ACTIVE_RUN_STATUSES) == ["preparing", "running", "stopping"]
    assert set(get_args(models.CodeMode)) == {
        "config",
        "ask",
        "auto_review",
        "full_access",
    }


def test_the_errors_share_a_base():
    for name in ("Conflict", "NotFound", "Validation", "Unavailable"):
        error = getattr(models, f"Code{name}Error")
        assert issubclass(error, models.CodeError)
    assert issubclass(models.NativeHistoryMissing, models.CodeNotFoundError)
    assert not issubclass(models.CodeConflictError, models.CodeNotFoundError)


# ----------------------------------------------------------------------- ports
# method: its parameters; a name after `*` is keyword-only. A leading "sync " marks
# the methods that are not awaited.
PORTS: dict[str, dict[str, str]] = {
    "HarnessConnection": {
        "sync supports": "selection",
        "create_thread": "",
        "resume_thread": "thread_id",
        "read_thread": "thread_id",
        "start_turn": "text selection client_id permission_defaults",
        "interrupt": "turn_id",
        "sync prepare_answer": "request_id answer",
        "respond": "request_id response",
        "delete_thread": "thread_id",
        "close": "",
    },
    "HarnessSelection": {"open": "cwd sink"},
    "HarnessFactory": {
        "sync availability": "",
        "sync catalog": "",
        "prepare": "model reasoning_effort mode",
        "open_history": "cwd sink",
    },
    "CodeStore": {
        "start": "",
        "close": "",
        "create": "session",
        "get_session": "session_id",
        "list_sessions": "cursor limit query",
        "pending_deletions": "",
        "is_deleted": "session_id",
        "get_run": "session_id run_id",
        "runs": "session_id",
        "latest_run": "session_id",
        "items": "session_id before limit",
        "prompts": "session_id",
        "item_page": "session_id before limit",
        "update_settings": "session expected_revision",
        "admit_run": "session run item expected_revision",
        "claim_prompt": "session_id prompt_id response_id generation",
        "save_progress": "session expected_revision * run items prompts",
        "delete": "session_id",
    },
    "CodeApplicationPort": {
        "sync storage_status": "",
        "sync availability": "",
        "sync catalog": "",
        "create_session": "session_id cwd",
        "list_sessions": "cursor limit query",
        "get_detail": "session_id * before include_item_ids",
        "subscribe": "",
        "update_settings": "session_id revision changes",
        "send": "session_id operation_id revision text * expected_epoch",
        "stop": "session_id operation_id",
        "answer": "session_id prompt_id response_id answer",
        "delete_session": "session_id revision",
    },
}

PROPERTIES = {
    "HarnessConnection": set(),
    "HarnessSelection": {"mode", "model", "reasoning_effort", "configuration_key"},
    "HarnessFactory": set(),
    "CodeStore": set(),
    "CodeApplicationPort": {"epoch", "cursor"},
}


def _parameters(function) -> str:
    names: list[str] = []
    for parameter in list(inspect.signature(function).parameters.values())[1:]:
        if parameter.kind is parameter.KEYWORD_ONLY and "*" not in names:
            names.append("*")
        names.append(parameter.name)
    return " ".join(names)


def _methods(cls: type) -> dict[str, str]:
    return {
        name if inspect.iscoroutinefunction(member) else f"sync {name}": _parameters(
            member
        )
        for name, member in vars(cls).items()
        if inspect.isfunction(member) and not name.startswith("_")
    }


@pytest.mark.parametrize("name", PORTS)
def test_a_port_has_these_methods(name: str):
    port = getattr(harness, name)
    assert _methods(port) == PORTS[name]
    properties = {k for k, v in vars(port).items() if isinstance(v, property)}
    assert properties == PROPERTIES[name]


def test_a_connection_says_its_generation_and_thread():
    annotations = inspect.get_annotations(harness.HarnessConnection)
    assert set(annotations) == {"generation", "thread_id"}


def test_the_sqlite_store_fulfils_its_port():
    store = _methods(SqliteStore)
    assert {name: store.get(name) for name in PORTS["CodeStore"]} == PORTS["CodeStore"]
