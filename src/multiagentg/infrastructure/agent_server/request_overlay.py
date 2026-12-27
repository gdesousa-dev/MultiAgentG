"""What an agent's `request` overlay leaves on disk: who declares it, never its values.

Layer: infrastructure. An overlay may hold a credential, and a conversation is stored
whole: its model, the events that repeat it and the logs of its calls. So the model of
a conversation does not have the values. It has a reference (`OverlayReference`), and
the values are read from the declaration in force each time a call leaves:

- **A reference that does not resolve stops the call.** The agent is gone, disabled, no
  longer for this kind of call, or declared for another brain. Calling without the
  overlay would be calling with something nobody declared.
- **Only this server writes one.** A model that arrives from outside, in a request or in
  a saved profile, loses any reference it brings.
- **What older versions stored is cleaned when the conversation is opened**, its events
  and its children's too. Values that are still those of an agent become a reference to
  it. When no agent has them any more there is nothing to refer to, and that
  conversation needs its model chosen again.
- **An error may repeat what the call carried**, because some providers do. The values
  are covered in it where the call fails, before anybody logs it or stores it.

`vendor/` is not edited: its seams are wrapped when the server mounts (`install`).
"""

import contextlib
import functools
import json
import logging
import os
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, Final

from multiagentg.domain.agent_def import (
    OVERLAY_FIELD,
    AgentDefinition,
    AgentInvocation,
    OverlayReference,
    RequestOverlay,
    can_be_invoked,
    child_identity,
)
from multiagentg.infrastructure.agent_server import callers, guardia, mag_api
from multiagentg.infrastructure.managed_config import ManagedConfigError

#: In the place of a reference, for a model whose headers are the user's own.
OWN: Final = "own"
#: In the place of a reference, for values that were removed and are nobody's.
LOST: Final = "lost"

#: The empty file that says a stored conversation was looked at already.
STAMP: Final = ".request-overlay-clean"

_STATE: Final = "base_state.json"

#: What a file with the fields of an overlay has in it.
_FIELDS: Final = (b"extra_headers", b"extra_body")

#: What says instead of a model's values whose they were, from its headers and body.
_Owner = Callable[[dict, dict], object]

#: The events that may repeat what a provider said.
_ERRORS: Final = frozenset(
    {"ConversationErrorEvent", "AgentErrorEvent", "LLMCompletionLogEvent"}
)

#: Headers the client writes in each call by itself, which win over an overlay.
_OF_THE_CALL: Final = frozenset(
    {callers.TICKET_HEADER.lower(), "x-litellm-session-id", "chatgpt-account-id"}
)
#: The headers of a logged call that are not of any overlay.
_LOGGED: Final = _OF_THE_CALL | {"http-referer", "x-title"}

_LOG = logging.getLogger("multiagentg.agent_server")


class OverlayRefused(ValueError):
    """A call that does not leave, because its overlay cannot be read."""


# --- The reference and its values ------------------------------------------------


def remember(overlay: RequestOverlay) -> None:
    """Have these values covered wherever text is redacted."""
    guardia.registrar_tapados(overlay.texts())


def reference_to(
    defn: AgentDefinition, invocation: str, cwd: str | None
) -> OverlayReference | None:
    """What a model of this agent stores instead of its overlay; None without one."""
    if defn.request.vacio():
        return None
    remember(defn.request)
    kind = AgentInvocation(invocation).value
    return OverlayReference(defn.name, defn.brain, kind, cwd or "")


def resolve(stored: object) -> RequestOverlay:
    """The overlay a stored reference names, as it is declared now."""
    reference = OverlayReference.read(stored)
    if reference is None:
        raise OverlayRefused(
            "the request fields this conversation was opened with are no longer "
            "stored, and no declared agent has them: choose its model again, or "
            "start another conversation"
        )
    who = f"this conversation calls its brain as agent {reference.agent!r}"
    try:
        defn = mag_api.eligible_agent(
            reference.agent, reference.invocation, cwd=reference.cwd or None
        )
    except (mag_api.MagApiError, ManagedConfigError) as exc:
        raise OverlayRefused(f"{who}, which is not available: {exc}") from None
    if defn.brain != reference.brain:
        raise OverlayRefused(
            f"{who}, now declared for the brain {defn.brain!r}: its request fields "
            f"are not sent to {reference.brain!r}"
        )
    remember(defn.request)
    return defn.request


def carried(call: dict[str, Any]) -> dict[str, Any]:
    """The arguments of a call as they leave, with the overlay they refer to."""
    body = call.get("extra_body")
    if not isinstance(body, dict) or OVERLAY_FIELD not in body:
        return call
    stored = body[OVERLAY_FIELD]
    sent = {name: value for name, value in body.items() if name != OVERLAY_FIELD}
    headers = dict(call.get("extra_headers") or {})
    if stored != OWN:
        overlay = resolve(stored)
        # A call with a ticket goes to our own `/v1`, which adds the overlay itself.
        names = {name.lower() for name in headers}
        if callers.TICKET_HEADER.lower() not in names:
            sent |= overlay.cuerpo()
            headers = _over(headers, overlay.cabeceras())
    rest = {k: v for k, v in call.items() if k not in ("extra_body", "extra_headers")}
    if sent:
        rest["extra_body"] = sent
    if headers:
        rest["extra_headers"] = headers
    return rest


def _over(headers: dict[str, str], overlay: dict[str, str]) -> dict[str, str]:
    """These headers with the overlay's, which replace the ones of the same name."""
    fixed = {name.lower() for name in headers} & _OF_THE_CALL
    added = {name: v for name, v in overlay.items() if name.lower() not in fixed}
    replaced = {name.lower() for name in added}
    kept = {name: v for name, v in headers.items() if name.lower() not in replaced}
    return {**kept, **added}


def cover_error(error: BaseException | None) -> None:
    """Take the values in use from the text of an error, and of the ones behind it."""
    pending: list[Any] = [error]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        current.args = tuple(
            guardia._tapar(part) if isinstance(part, str) else part
            for part in current.args
        )
        # The text of the errors of the providers' libraries is in this attribute.
        message = getattr(current, "message", None)
        if isinstance(message, str):
            with contextlib.suppress(AttributeError):
                current.message = guardia._tapar(message)
        pending += [current.__cause__, current.__context__]


# --- The models that arrive from outside ------------------------------------------


def _models_of(agent: Any) -> Iterator[Any]:
    listed = getattr(agent, "get_all_llms", None)
    if listed is not None:
        yield from listed()
    elif getattr(agent, "llm", None) is not None:
        yield agent.llm


def without_reference(llm: Any) -> None:
    """Take from a model the reference it brings: only the server writes one."""
    body = getattr(llm, "litellm_extra_body", None)
    if isinstance(body, dict) and OVERLAY_FIELD in body:
        llm.litellm_extra_body = {k: v for k, v in body.items() if k != OVERLAY_FIELD}


def without_references(agent: Any) -> None:
    for llm in _models_of(agent):
        without_reference(llm)


def _mark_own(llm: Any) -> None:
    """Say that the headers of this model are its user's, so nobody cleans them."""
    body = getattr(llm, "litellm_extra_body", None) or {}
    if getattr(llm, "extra_headers", None) and OVERLAY_FIELD not in body:
        llm.litellm_extra_body = {**body, OVERLAY_FIELD: OWN}


# --- What older versions stored ------------------------------------------------------


def _tables(value: Any) -> Iterator[dict[str, Any]]:
    """Every JSON object inside `value`, itself included."""
    if isinstance(value, dict):
        yield value
        for inner in value.values():
            yield from _tables(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _tables(inner)


def _clean_model(table: dict[str, Any], owner: _Owner, removed: set[str]) -> bool:
    """Take the values from one stored model; `owner` says what stays instead.

    An overlay was always written as both fields, so a body without headers next to
    it is the user's configuration of the model and is not touched.
    """
    if "model" not in table or not isinstance(table.get("extra_headers"), dict):
        return False
    headers, body = table["extra_headers"], table.get("litellm_extra_body") or {}
    if OVERLAY_FIELD in body or not (headers or body):
        return False
    removed.update(_strings([headers, body]))
    del table["extra_headers"]
    table["litellm_extra_body"] = {OVERLAY_FIELD: owner(headers, body)}
    return True


def _clean_models(value: Any, owner: _Owner, removed: set[str]) -> bool:
    """Clean every model inside `value`; whether there was any to clean."""
    cleaned = [t for t in _tables(value) if _clean_model(t, owner, removed)]
    return bool(cleaned)


def _clean_log(event: dict[str, Any], removed: set[str]) -> bool:
    """Take the values from the log of one call, which is JSON inside JSON."""
    try:
        log = json.loads(event["log_data"])
    except KeyError, TypeError, ValueError:
        return False
    changed = False
    for table in _tables(log):
        bodies = [n for n in ("extra_body", "litellm_extra_body") if table.get(n)]
        if any(OVERLAY_FIELD in table[name] for name in bodies):
            continue
        headers = table.get("extra_headers")
        named = headers if isinstance(headers, dict) else {}
        taken = {n: v for n, v in named.items() if n.lower() not in _LOGGED}
        if not bodies and not taken:
            continue
        changed = True
        removed.update(_strings([taken, *(table.pop(name) for name in bodies)]))
        table["extra_headers"] = {n: v for n, v in named.items() if n not in taken}
    if changed:
        event["log_data"] = json.dumps(log)
    return changed


def _clean_event(event: Any, removed: set[str]) -> bool:
    if not isinstance(event, dict):
        return False
    if event.get("kind") == "LLMCompletionLogEvent":
        return _clean_log(event, removed)
    if event.get("kind") != "ConversationStateUpdateEvent":
        return False
    return _clean_models(event.get("value"), lambda *_: LOST, removed)


def _clean_state(state: dict[str, Any], removed: set[str]) -> bool:
    def owner(headers: dict, body: dict) -> object:
        return _reference_to(state, headers, body)

    return _clean_models(state, owner, removed)


def _reference_to(state: dict[str, Any], headers: dict, body: dict) -> object:
    """A reference to the agent that declares exactly these values, or `LOST`.

    Equal values were already going where this model calls. Anything less than equal
    would be guessing whose they were.
    """
    cwd = (state.get("workspace") or {}).get("working_dir")
    try:
        child = child_identity(state.get("tags"))
        declared = mag_api.leer_agentes(None, cwd)
    except mag_api.MagApiError, ManagedConfigError, ValueError:
        return LOST
    kind = AgentInvocation.PRIMARY if child is None else AgentInvocation.SUBAGENT
    for defn in declared.values():
        if child is not None and defn.name != child.agent_id:
            continue
        same = defn.request.cabeceras() == headers and defn.request.cuerpo() == body
        if same and not defn.disabled and can_be_invoked(defn.mode, kind):
            reference = reference_to(defn, kind, cwd)
            return LOST if reference is None else reference.stored()
    return LOST


def _strings(value: Any) -> Iterator[str]:
    """Every string inside `value`, without the names of its fields."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list):
        for inner in value.values() if isinstance(value, dict) else value:
            yield from _strings(inner)


def _says_an_error(event: Any) -> bool:
    """Whether an event may have the text of a provider's error."""
    if not isinstance(event, dict):
        return False
    if event.get("kind") == "ObservationEvent":
        return event.get("tool_name") in ("subagent", "task")
    return event.get("kind") in _ERRORS


def _without(value: Any, removed: list[str]) -> Any:
    """`value` with these texts covered in every string of it."""
    if isinstance(value, str):
        for text in removed:
            value = value.replace(text, guardia.TAPADO)
        return value
    if isinstance(value, dict):
        return {name: _without(inner, removed) for name, inner in value.items()}
    if isinstance(value, list):
        return [_without(inner, removed) for inner in value]
    return value


def _worth_covering(removed: set[str]) -> list[str]:
    """The longest first, and none that is an ordinary word."""
    texts = [text for text in removed if len(text) >= guardia.TAPADO_MINIMO]
    return sorted(texts, key=len, reverse=True)


def clean_document(state: dict[str, Any] | None, events: list[Any]) -> None:
    """Clean, in place, a conversation that was read whole to export or import it."""
    removed: set[str] = set()
    for event in events:
        _clean_event(event, removed)
    if state is not None:
        _clean_state(state, removed)
    texts = _worth_covering(removed)
    events[:] = [_without(e, texts) if _says_an_error(e) else e for e in events]


def forget_references(state: dict[str, Any] | None) -> None:
    """Leave a conversation of another installation without its references."""
    for table in _tables(state):
        if isinstance(table.get(OVERLAY_FIELD), dict):
            table[OVERLAY_FIELD] = LOST


def clean_folder(folder: Path) -> None:
    """Clean a stored conversation and its subagents' once.

    The errors are looked at when every value is known, and the states go last, so one
    that is cut short starts again with the values still there to look for. What cannot
    be written stops the conversation from opening: it would go on with them on disk.
    """
    if (folder / STAMP).exists() or not (folder / _STATE).is_file():
        return
    folders = [path.parent for path in sorted(folder.rglob(_STATE))]
    removed: set[str] = set()
    states: dict[Path, Any] = {}
    whole = True
    for one in folders:
        state = _json_of(one / _STATE)
        if isinstance(state, dict) and _clean_state(state, removed):
            states[one / _STATE] = state
        for path in _events_of(one):
            if _has(path, _FIELDS):
                event = _json_of(path)
                whole = whole and event is not None
                if _clean_event(event, removed):
                    _replace(path, event)
    texts = _worth_covering(removed)
    written = [form for text in texts for form in _as_json(text)]
    for path in [path for one in folders if texts for path in _events_of(one)]:
        event = _json_of(path) if _has(path, written) else None
        if _says_an_error(event):
            _replace(path, _without(event, texts))
    for path, state in states.items():
        _replace(path, state)
    if whole:
        for one in folders:
            (one / STAMP).touch()


def _events_of(folder: Path) -> list[Path]:
    return sorted((folder / "events").glob("event-*.json"))


def _as_json(text: str) -> set[bytes]:
    """The two ways a text is written inside a JSON file."""
    return {json.dumps(text, ensure_ascii=a)[1:-1].encode() for a in (True, False)}


def _has(path: Path, texts: Iterable[bytes]) -> bool:
    raw = path.read_bytes()
    return any(text in raw for text in texts)


def _json_of(path: Path) -> Any:
    try:
        return json.loads(path.read_bytes())
    except ValueError:
        _LOG.warning("%s is not JSON: it is left as it is", path)
        return None


def _replace(path: Path, content: object) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(content), encoding="utf-8")
    os.replace(temporary, path)


# --- The seams of the vendor -----------------------------------------------------------


def _wrap_calls() -> None:
    """The overlay joins a call after its log is written, in both kinds of call."""
    from openhands.sdk.llm import LLM

    for name in ("_prepare_transport_kwargs", "_build_responses_call_kwargs"):
        original = getattr(LLM, name)

        def wrapper(self, *args, _original=original, **kwargs):
            return carried(_original(self, *args, **kwargs))

        setattr(LLM, name, functools.wraps(original)(wrapper))
    _wrap_errors(LLM)


def _wrap_errors(LLM) -> None:
    call, acall = LLM._transport_call, LLM._atransport_call
    handle, ahandle = LLM._handle_error, LLM._ahandle_error

    @functools.wraps(call)
    def _transport_call(self, **kwargs):
        try:
            return call(self, **kwargs)
        except Exception as exc:
            cover_error(exc)
            raise

    @functools.wraps(acall)
    async def _atransport_call(self, **kwargs):
        try:
            return await acall(self, **kwargs)
        except Exception as exc:
            cover_error(exc)
            raise

    # The other kind of call has no transport of its own, and its errors end here.
    @functools.wraps(handle)
    def _handle_error(self, error, *args, **kwargs):
        cover_error(error)
        return handle(self, error, *args, **kwargs)

    @functools.wraps(ahandle)
    async def _ahandle_error(self, error, *args, **kwargs):
        cover_error(error)
        return await ahandle(self, error, *args, **kwargs)

    LLM._transport_call, LLM._atransport_call = _transport_call, _atransport_call
    LLM._handle_error, LLM._ahandle_error = _handle_error, _ahandle_error


def _wrap_outside_models() -> None:
    from openhands.sdk.conversation.impl.local_conversation import LocalConversation
    from openhands.sdk.llm import LLMProfileStore

    load, switch = LLMProfileStore.load, LocalConversation.switch_llm

    @functools.wraps(load)
    def loaded(self, *args, **kwargs):
        llm = load(self, *args, **kwargs)
        without_reference(llm)
        return llm

    @functools.wraps(switch)
    def switch_llm(self, llm):
        chosen = llm.model_copy()
        without_reference(chosen)
        _mark_own(chosen)
        return switch(self, chosen)

    LLMProfileStore.load = loaded
    LocalConversation.switch_llm = switch_llm


def _wrap_state() -> None:
    from openhands.sdk.conversation.state import ConversationState

    create = ConversationState.__dict__["create"].__func__

    def create_clean(cls, *args, **kwargs):
        folder, agent = kwargs.get("persistence_dir"), kwargs.get("agent")
        if folder and kwargs.get("file_store") is None:
            clean_folder(Path(folder))
        if agent is not None:
            for llm in _models_of(agent):
                _mark_own(llm)
        return create(cls, *args, **kwargs)

    ConversationState.create = classmethod(functools.wraps(create)(create_clean))


def install() -> None:
    """Wrap the seams. The caller does it once per process."""
    _wrap_calls()
    _wrap_outside_models()
    _wrap_state()
