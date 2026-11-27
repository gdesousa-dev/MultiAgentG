"""A reference: one thing outside the conversation that a conversation points at (P-127).

Nothing tied a conversation to a file, a URL or a document outside the
workspace: the conversation held its messages and its events, and the only way
to say "look at this too" was to paste the path or the address into a message,
where the next restart lost it and the gate never saw it. A reference is that
link made a first-class citizen: it belongs to the conversation, it survives a
restart, and using it goes through the same gate that governs everything else
the agent does.

Where it lives: in the conversation's own folder, next to the files the
vendored agent server already writes there (`meta.json`, `base_state.json`,
`events/`), in one `references.json`. That folder is the store that already
exists —one conversation, one folder, one id— so there is no second store here
and no second identifier of a conversation.

What a reference is, and what it is not:

- it is data. Adding one reads nothing, fetches nothing and writes nothing but
  its own file: the reference grants no permission. Reading the file or the
  page it names is an action of the agent, and the execution gate decides it
  —with the workspace the gate reads— as it decides the rest;
- it can have a name, and that is how a local directory or a git repository is
  reached: BY NAME (`docs`, `plantilla-web`), without pasting its whole path.
  The name is not an identifier —`id` is— and it grants nothing either: using
  what it names is the same gate decision as any other action, and a path
  outside the project asks or is denied by rule before anything is read;
- it never carries a credential. A URL with the credentials inside, or a path
  that holds them, is refused with the reason `domain.secretos` gives (P-121),
  the one rule the memories and the MCP writes already use;
- a URL is refused when the destination gate refuses it:
  `brain_health.destinos.motivo_de_bloqueo_web`, the same function the agent's
  `webfetch` applies when it reads the page (P-117). A reference the gate would
  never let the agent read is not stored.

This module is the model: what a reference IS, what its record looks like, and
the checks that need nothing but the text of the target. It touches no disk, no
network, no processes and no clock. The store on disk, the workspace and the
routes are `infrastructure/agent_server/references.py`.
"""

import re
from dataclasses import dataclass
from typing import Any

from multiagentg.domain.secretos import hallazgos

#: The version of the record. One of another version is read as empty, not
#: guessed at.
VERSION = 1
#: The name of the record, inside the conversation's own folder.
FILE_NAME = "references.json"
#: A page on the web. The agent reads it with `webfetch`, through the same gate.
URL = "url"
#: A file or a folder of this machine. The agent reads it with its own tools.
PATH = "path"
#: What a reference can point at.
KINDS = (URL, PATH)
#: The longest a target can be: past this it is a mistake, not an address or a
#: path.
MAX_TARGET = 2000
#: The longest a note can be.
MAX_NOTE = 200
#: The longest a name can be.
MAX_NOMBRE = 64

#: An id of one reference of one conversation: short, ordered, no randomness.
_ID = re.compile(r"^ref-[0-9]{1,9}$")
#: A scheme with its separator. `C:/Users/u` is a Windows path, not a scheme.
_ESQUEMA = re.compile(r"^[a-z][a-z0-9+.\-]*://", re.IGNORECASE)
#: What a name is: how the conversation calls a reference, so a local directory
#: or a git repository is reached BY NAME instead of by pasting its whole path.
#: Lowercase from the start (it is stored as given and compared lowercased),
#: no separators at the edges: a name that a shell would have to quote or that a
#: screen cannot show is not a name.
_NOMBRE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class InvalidReference(ValueError):
    """Why this cannot be a reference of a conversation."""


@dataclass(frozen=True, slots=True)
class Reference:
    """One thing a conversation points at, and where a path resolved to."""

    id: str
    kind: str
    target: str
    note: str = ""
    created_at: str = ""
    #: How the conversation calls this reference, so a local directory or a
    #: git repository is reached BY NAME. Empty when it has no name; it is not
    #: an identifier (that is `id`) and it grants nothing: naming a reference
    #: is not a permission to read it, which is the gate's decision.
    name: str = ""
    #: The path of a file reference resolved against the workspace. Empty for a
    #: URL, and empty when the conversation declares no workspace.
    path: str = ""
    #: True when the resolved path leaves the workspace. That is not a refusal:
    #: the use of the reference is an action, and the gate decides it.
    outside: bool = False

    def payload(self) -> dict[str, Any]:
        """The reference as the route answers it and as the record holds it."""
        return {
            "id": self.id,
            "kind": self.kind,
            "target": self.target,
            "note": self.note,
            "created_at": self.created_at,
            "name": self.name,
            "path": self.path,
            "outside": self.outside,
        }


def kind_of(target: str) -> str:
    """URL when `target` names a scheme with its separator, a path otherwise."""
    return URL if _ESQUEMA.match(target) else PATH


def refuse_secrets(target: str) -> None:
    """Refuse a target that carries a credential, with the kinds that were seen.

    The rule is `domain.secretos`' own (P-121) —the one the memories and the MCP
    writes obey— so there is one rule in the product and not two. The reason
    names what was seen and never repeats the credential back.
    """
    seen = hallazgos(target)
    if seen:
        raise InvalidReference(
            "a reference cannot carry a credential: " + ", ".join(seen)
        )


def valid_target(target: Any) -> str:
    """The target as text, or `InvalidReference` with why it is not one."""
    if not isinstance(target, str):
        raise InvalidReference("the target of a reference is not text")
    text = target.strip()
    if not text:
        raise InvalidReference("the target of a reference is empty")
    if len(text) > MAX_TARGET:
        raise InvalidReference(
            f"the target is longer than {MAX_TARGET} characters: "
            "it is not an address or a path"
        )
    return text


def valid_note(note: Any) -> str:
    """The note as text; empty when there is none."""
    if note is None:
        return ""
    if not isinstance(note, str):
        raise InvalidReference("the note of a reference is not text")
    text = note.strip()
    if len(text) > MAX_NOTE:
        raise InvalidReference(f"the note is longer than {MAX_NOTE} characters")
    return text


def valid_nombre(name: Any) -> str:
    """The name as the conversation will call it by, or empty when there is none.

    A name is the way a local directory or a git repository is reached BY NAME
    instead of by pasting its whole path (`docs`, `plantilla-web`). It is not an
    identifier —`id` is— and it grants nothing: using what it names is the
    gate's decision, like every other action. It goes lowercase on purpose:
    the comparison is case-insensitive so `Docs` and `docs` are the same name
    and not two references of the same conversation.
    """
    if name is None:
        return ""
    if not isinstance(name, str):
        raise InvalidReference("the name of a reference is not text")
    text = name.strip().lower()
    if not text:
        return ""
    if len(text) > MAX_NOMBRE:
        raise InvalidReference(f"the name is longer than {MAX_NOMBRE} characters")
    if _NOMBRE.fullmatch(text) is None:
        raise InvalidReference(
            "the name is not a name: lowercase letters, digits, '-' and '_', "
            "starting with a letter or a digit"
        )
    return text


def referencia_por_nombre(
    references: tuple[Reference, ...], nombre: Any
) -> Reference | None:
    """The reference with that name in this conversation, or None.

    The comparison is the one `valid_nombre` writes: lowercased, so a name asked
    for in another case finds the same reference. A duplicate name cannot
    exist —adding one refuses it— so at most one comes back.
    """
    if not isinstance(nombre, str):
        return None
    buscado = nombre.strip().lower()
    if not buscado:
        return None
    for reference in references:
        if reference.name == buscado:
            return reference
    return None


def next_id(references: tuple[Reference, ...]) -> str:
    """The id of the next reference: one more than the highest there is.

    Ids are not random on purpose. `ref-1`, `ref-2`… in one conversation, so
    that a screen, a log line or a note can name one without a second
    identifier of anything.
    """
    highest = 0
    for reference in references:
        if _ID.fullmatch(reference.id) is not None:
            highest = max(highest, int(reference.id.removeprefix("ref-")))
    return f"ref-{highest + 1}"


def from_payload(data: Any) -> Reference | None:
    """One reference read from its payload, or None when it is not one.

    A payload without the exact shape is dropped instead of guessed at: the
    record is ours, but a hand-edited one is read as far as it is readable and
    the rest is ignored.
    """
    if not isinstance(data, dict):
        return None
    identifier = data.get("id")
    kind = data.get("kind")
    target = data.get("target")
    if not isinstance(identifier, str) or _ID.fullmatch(identifier) is None:
        return None
    if kind not in KINDS or not isinstance(target, str) or not target:
        return None
    note = data.get("note", "")
    created_at = data.get("created_at", "")
    name = data.get("name", "")
    path = data.get("path", "")
    outside = data.get("outside", False)
    if not isinstance(note, str) or not isinstance(created_at, str):
        return None
    if not isinstance(name, str) or _NOMBRE.fullmatch(name) is None:
        # A record of before names existed, or a hand-edited one with a name
        # that is not one: the reference is kept, the name is not.
        name = ""
    if not isinstance(path, str) or not isinstance(outside, bool):
        return None
    return Reference(
        id=identifier,
        kind=kind,
        target=target,
        note=note,
        created_at=created_at,
        name=name,
        path=path,
        outside=outside,
    )


def document(references: tuple[Reference, ...]) -> dict[str, Any]:
    """The record as it is written: one version and the references of one
    conversation."""
    return {
        "version": VERSION,
        "references": [reference.payload() for reference in references],
    }


def references_of(data: Any) -> tuple[Reference, ...]:
    """The references a record holds; empty when it is not a readable one.

    A record of another version, or one that is not a JSON object, is an empty
    tuple: nothing is guessed at, and the file is rewritten on the next change
    with this version's shape.
    """
    if not isinstance(data, dict) or data.get("version") != VERSION:
        return ()
    payloads = data.get("references")
    if not isinstance(payloads, list):
        return ()
    found = [from_payload(payload) for payload in payloads]
    return tuple(reference for reference in found if reference is not None)
