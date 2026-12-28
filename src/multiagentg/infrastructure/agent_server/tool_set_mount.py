"""What a conversation of this process is offered, and who can answer it.

Layer: infrastructure. It imports no SDK at its top, so the headless run and the
ACP server can read it before the vendored tree is on the path.
"""

import os
import shutil
import threading
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from multiagentg.domain import tool_set
from multiagentg.domain.tool_set import TAG
from multiagentg.infrastructure.agent_server.websearch_route import (
    politica_de_busqueda,
)
from multiagentg.infrastructure.automatizaciones import politica
from multiagentg.infrastructure.web.providers import PROVIDERS
from multiagentg.infrastructure.web.search import key_of

_unanswerable: set[str] = set()
_lock = threading.Lock()


def register_unanswerable(folder: str | os.PathLike[str]) -> None:
    """Conversations in this folder have nobody to answer a question (ACP)."""
    with _lock:
        _unanswerable.add(politica.normalizar_ruta(Path(folder)))


def has_answerer(cwd: str | None) -> bool:
    """False where no person can answer: an unattended run or an ACP session."""
    if not cwd:
        return True
    with _lock:
        if politica.normalizar_ruta(Path(cwd)) in _unanswerable:
            return False
    return not politica.es_espacio_de_corrida(cwd)


class NoToolLeft(ValueError):
    """What narrows the set leaves no tool of it."""


def _search_can_answer(cwd: str | None) -> bool:
    """Enabled, and with a provider that can be asked.

    The provider that needs no key is never the default one and a project cannot
    name it, so naming it is the user's choice.
    """
    policy = politica_de_busqueda(cwd)
    provider = PROVIDERS.get(policy.provider)
    if not policy.enabled or provider is None:
        return False
    if provider.transport == "claude-process":
        return shutil.which("claude") is not None
    return provider.name == "tinyfish" or bool(key_of(provider))


def offered_here(cwd: str | None, *, attended: bool) -> tuple[str, ...]:
    """The default set, for this folder on this machine."""
    return tool_set.offered(
        attended=attended,
        search=_search_can_answer(cwd),
        node=shutil.which("node") is not None,
    )


def tools_for_conversation(
    requested: Sequence[str],
    cwd: str | None,
    tags: Mapping[str, str] | None,
    declared: Collection[str],
    *,
    explicit: bool = False,
) -> list[str]:
    """The tools a new conversation is built with.

    `requested` is what its creator asked for, `declared` the `tools` of the agent
    in force and `explicit` says the list came from a profile that wrote it. An
    automation run keeps what it asked for unless its entry chose a set.
    """
    chosen = (tags or {}).get(TAG)
    attended = has_answerer(cwd)
    names = list(requested)
    if not explicit and (chosen is not None or attended):
        names = tool_set.complete(names, offered_here(cwd, attended=attended))
    if declared:
        names = tool_set.narrow(names, declared)
    if chosen is not None:
        names = tool_set.narrow(names, chosen.split(","))
    # A declaration may leave tools nothing here narrows, such as delegation; a
    # flag chooses among the default set, so it has to leave one of those.
    emptied = bool(declared) and not names
    if chosen is not None:
        emptied = not tool_set.NARROWABLE.intersection(names)
    if emptied:
        raise NoToolLeft(
            "the agent's declared tools and the chosen ones leave no tool to work with"
        )
    return names
