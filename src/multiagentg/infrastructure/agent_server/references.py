"""The references of one conversation: the store, the gates it reuses and its
routes (P-127).

The model is `domain/references.py` —what a reference is and what its record
looks like. This module is the rest, and everything it needs already exists:

- **the store** is the conversation's own folder, `<conversations>/<hex>/`, the
  one the vendored agent server writes its `meta.json`, `base_state.json` and
  `events/` into. The record is one more file in it, `references.json`, written
  the way `sesion_viva` writes its own (a temporary file and `os.replace`, so a
  half-written record is no record at all). The id and the folder name of a
  conversation are the ones `exportacion` already applies to that folder: one
  conversation, one folder, one id, and no second identifier here. Being one
  more file of that folder, the record also travels with the conversation when
  it is exported and comes back when it is imported. The record also carries
  the NAME a conversation calls a reference by —a named local directory or git
  repository is reached by that name—, and a path target is stored with `~` and
  `$HOME` already expanded, because the stored path is the one the gate decides
  on.
- **the destination gate** for a URL is `brain_health.destinos.motivo_de_bloqueo_web`
  (P-055, P-117), the same function the agent's `webfetch` applies when it
  reads the page, plus the schemes that reader accepts
  (`brain_health.sonda.ESQUEMAS_PERMITIDOS`). There is one destination check in
  the product; this is it, called when the reference is added instead of when
  it is read.
- **the workspace** is the one the gate reads: `gate_ejecucion` takes the
  conversation's `workspace.working_dir` (`_directorio_de_trabajo`, off the live
  state), and on disk that same field is in the conversation's `meta.json`,
  which exists from the moment the conversation does. A path is resolved
  against it and the record says whether it leaves it.

What no route does here is read a file or fetch a page. The reference is inert
data: using it is an action of the agent, and the execution gate decides that
action —with the same workspace, the same destination check and the same
credential rule— as it decides every other one. A route that read the content
itself would be a second, ungated way to reach whatever the reference names,
which is exactly what this product does not have.

Layer: infrastructure. It mounts over the vendored server and imports the
vendor only where the routes need its auth helper.
"""

import contextlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from multiagentg.application.gate_rutas import Variables, forma_canonica
from multiagentg.domain.references import (
    FILE_NAME,
    InvalidReference,
    Reference,
    document,
    kind_of,
    next_id,
    references_of,
    referencia_por_nombre,
    refuse_secrets,
    valid_nombre,
    valid_note,
    valid_target,
)
from multiagentg.domain.references import (
    URL as KIND_URL,
)
from multiagentg.infrastructure.agent_server import web_destinations
from multiagentg.infrastructure.agent_server.exportacion import _carpeta, id_valido
from multiagentg.infrastructure.brain_health import destinos, sonda

#: The name of the file the vendored server writes for a conversation it has.
META = "meta.json"


class NoSuchConversation(LookupError):
    """That conversation is not in this server's persistence."""


def folder_of(conversations: Any, conversation_id: Any) -> Path:
    """The folder of one conversation, or `NoSuchConversation` with why not.

    The id and the folder name are the vendored server's own rules, the ones
    `exportacion` already applies to read and write that folder (`id_valido`
    and the hex name, `exportacion._carpeta`): a UUID with or without dashes
    names a conversation, anything else names none.
    """
    if not isinstance(conversation_id, str) or not id_valido(conversation_id):
        raise NoSuchConversation(f"{conversation_id!r} is not a conversation id")
    if conversations is None:
        raise NoSuchConversation(
            "this server does not know where its conversations live"
        )
    folder = Path(conversations) / _carpeta(conversation_id)
    if not (folder / META).is_file():
        raise NoSuchConversation(
            f"there is no conversation {folder.name} in {Path(conversations)}"
        )
    return folder


def workspace_of(folder: Path) -> str | None:
    """The workspace of the conversation, from the `meta.json` it already has.

    `gate_ejecucion` reads this same field off the live conversation state
    (`_directorio_de_trabajo`, `state.workspace.working_dir`); on disk the state
    the server writes declares the same one, and `meta.json` is there from the
    moment the conversation exists. There is no second definition of the
    workspace: this is that one, read from the file that carries it.
    """
    try:
        data = json.loads((Path(folder) / META).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    if not isinstance(data, dict):
        return None
    workspace = data.get("workspace")
    if not isinstance(workspace, dict):
        return None
    working_dir = workspace.get("working_dir")
    return working_dir if isinstance(working_dir, str) and working_dir else None


def _scheme_of(target: str) -> str:
    """The scheme of a URL target, lowercased; empty when there is none."""
    scheme, separator, _ = target.partition("://")
    return scheme.lower() if separator else ""


def _refuse_web_target(target: str) -> None:
    """Refuse a URL the agent's web reader could not read, with its reason.

    Both halves are the ones that reader already applies (`web.fetch.read`):
    the schemes it accepts (`brain_health.sonda.ESQUEMAS_PERMITIDOS`) and the
    destination gate (`brain_health.destinos.motivo_de_bloqueo_web`, P-117).
    What is not a public address is refused here with the very reason the gate
    gives, so a reference the agent could never read is not stored.
    """
    scheme = _scheme_of(target)
    if scheme not in sonda.ESQUEMAS_PERMITIDOS:
        raise InvalidReference(
            f"unsupported scheme (only http or https): {scheme or 'no scheme'}"
        )
    motivo = destinos.motivo_de_bloqueo_web(target, web_destinations.of_the_user())
    if motivo:
        raise InvalidReference(motivo)


def _variables_de_expansion() -> Variables:
    """The pair the gate expands paths with, for `~` and `$HOME`.

    It is not a second definition of the home: it is the one the gate itself
    builds (`gate_ejecucion._rutas_y_variables`), read the same way, so a
    reference named `~/docs` resolves to the same path the gate will compare
    against its `external_directory` rules.
    """
    try:
        hogar = str(Path.home())
    except RuntimeError:
        hogar = ""
    if not hogar:
        return ()
    return (("HOME", hogar), ("USERPROFILE", hogar))


def _resolve_path(target: str, workspace: str | None) -> tuple[str, bool]:
    """The path resolved against the workspace, and whether it leaves it.

    The resolution is the gate's own: a relative path means what the workspace
    says it means, and the resolved path is the one an action on it names. `~`
    and the variables are expanded with the gate's expansion
    (`application.gate_rutas.forma_canonica`, the one the permission rules and
    the protected paths already use), because the record's path IS the path the
    gate decides on; without a workspace the path stays as it was given: the
    gate will resolve it when there is something to decide.
    """
    expandida = forma_canonica(target, _variables_de_expansion(), None)
    if not workspace:
        return "", False
    path = Path(expandida or target)
    if not path.is_absolute():
        path = Path(workspace) / path
    resolved = Path(os.path.realpath(path))
    root = Path(os.path.realpath(workspace))
    return str(resolved), not resolved.is_relative_to(root)


class References:
    """The references of one conversation, in the folder it already has.

    One instance per request: every read comes from disk, so what a POST wrote
    is what the next GET answers, and a server restarted in the middle answers
    from the same file. The write is atomic, like `sesion_viva`'s: a
    half-written file is no record, and one that cannot be written fails the
    request instead of pretending the reference is there.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.ruta = self.folder / FILE_NAME
        #: The workspace of the gate, read from the conversation's own
        #: `meta.json` —the same field `gate_ejecucion` reads off the live
        #: state—, so a path is always resolved against it and never against
        #: something a caller remembered to pass.
        self.espacio = workspace_of(self.folder)
        self._referencias = references_of(self._read())

    # --- The record on disk --------------------------------------------------

    def _read(self) -> Any:
        try:
            text = self.ruta.read_text(encoding="utf-8-sig")
        except OSError:
            return None
        try:
            return json.loads(text)
        except ValueError:
            return None

    def _write(self) -> None:
        temporary = self.ruta.with_name(f"{self.ruta.name}.{os.getpid()}.tmp")
        with contextlib.suppress(OSError):
            temporary.unlink()
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(
            json.dumps(document(self._referencias), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, self.ruta)

    # --- What the conversation points at -------------------------------------

    def list(self) -> tuple[Reference, ...]:
        """Every reference of this conversation, in the order they were added."""
        return self._referencias

    def add(self, target: Any, note: Any = None, name: Any = None) -> Reference:
        """Validate and store one reference; answer the one that was stored.

        Validated with the rules that already exist and with none of its own:
        no credential (`domain.secretos`, P-121), the destination gate for a
        URL (`brain_health.destinos`), the workspace of the gate for a path
        (`gate_ejecucion._directorio_de_trabajo`, read from `meta.json`) and,
        when the reference is named, that the name is one and is not already
        taken in this conversation —one name, one reference, or a name would
        not name anything—. The name grants nothing: using what it names is
        the gate's decision, as with every reference. A refused target leaves
        the record untouched.
        """
        text = valid_target(target)
        refuse_secrets(text)
        nombre = valid_nombre(name)
        if nombre and referencia_por_nombre(self._referencias, nombre) is not None:
            raise InvalidReference(
                f"the name {nombre!r} is already a reference of this conversation"
            )
        path = ""
        outside = False
        if kind_of(text) == KIND_URL:
            _refuse_web_target(text)
        else:
            path, outside = _resolve_path(text, self.espacio)
        reference = Reference(
            id=next_id(self._referencias),
            kind=kind_of(text),
            target=text,
            note=valid_note(note),
            created_at=datetime.now(UTC).isoformat(),
            name=nombre,
            path=path,
            outside=outside,
        )
        self._referencias = (*self._referencias, reference)
        self._write()
        return reference

    def remove(self, identifier: Any) -> None:
        """Remove one reference by id; `InvalidReference` if it is not there."""
        if not isinstance(identifier, str) or not identifier:
            raise InvalidReference("the id of a reference is not text")
        rest = tuple(
            reference for reference in self._referencias if reference.id != identifier
        )
        if len(rest) == len(self._referencias):
            raise InvalidReference(
                f"there is no reference {identifier} in this conversation"
            )
        self._referencias = rest
        self._write()


def registrar_rutas(app, token: str, conversations_path: Path | None) -> None:
    """The routes of P-127, over the persistence the server already writes.

    `GET /api/conversations/{id}/references` answers the references of one
    conversation, `POST /api/conversations/{id}/references` adds one and answers
    the one stored, `GET /api/conversations/{id}/references/by-name/{name}`
    answers the reference that conversation calls by that name —the path a named
    directory or git repository resolved to— and
    `DELETE /api/conversations/{id}/references/{ref}` removes one by id. None of
    them reads what the reference names: the agent does that with its own tools,
    and the gate decides —with the `external_directory` family for what falls
    outside the project.

    Their credentials are the ones of the conversation surface (the session key
    or our Bearer, plus loopback), not the Bearer-only ones of `/v1`: they hang
    from `/api/conversations/`, which is where the clients of that surface
    already talk. They are registered after our own routes, so the middleware
    that checks Bearer before the body does not reject the session key, and the
    body is read raw: its schema is three fields —`target`, `note` and the
    optional `name`—, and a request without a credential is answered with a
    refusal and not with a schema.

    **Hook point.** The mount calls this from
    `infrastructure/agent_server/agent_server.py`, in
    `_registrar_rutas_propias`, next to the registration of P-113's
    export/import, with the same `conversations_path` that one takes: neither
    hangs by itself, and a server without a `conversations_path` registers
    neither. `tests/multiagentg/test_vendor_references.py` walks that cable on
    the app the product mounts, so a deleted call is not silent.
    """
    if conversations_path is None:
        return

    from fastapi import HTTPException, Request

    from multiagentg.infrastructure.agent_server.gate_ejecucion import (
        autenticar_peticion,
    )

    @app.get("/api/conversations/{conversation_id}/references")
    async def get_references(conversation_id: str, request: Request):
        autenticar_peticion(request, token)
        try:
            folder = folder_of(conversations_path, conversation_id)
        except NoSuchConversation as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        stored = References(folder)
        return {
            "conversation": folder.name,
            "references": [reference.payload() for reference in stored.list()],
        }

    @app.post("/api/conversations/{conversation_id}/references", status_code=201)
    async def post_reference(conversation_id: str, request: Request):
        autenticar_peticion(request, token)
        try:
            body = await request.json()
        except ValueError as e:
            raise HTTPException(
                status_code=400, detail="the body is not valid JSON"
            ) from e
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="the body is not a JSON object")
        try:
            folder = folder_of(conversations_path, conversation_id)
            reference = References(folder).add(
                body.get("target"), body.get("note"), body.get("name")
            )
        except NoSuchConversation as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except InvalidReference as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return reference.payload()

    @app.get("/api/conversations/{conversation_id}/references/by-name/{name}")
    async def get_reference_by_name(conversation_id: str, name: str, request: Request):
        """The reference a conversation calls by that name, or 404.

        It answers the record —id, name, kind, target and the path a path
        target resolved to, with `~` and `$HOME` already expanded— and reads
        nothing of what it names: a named directory or git repository is
        reached BY NAME, and reading it is the agent's action, which the gate
        decides like every other one.
        """
        autenticar_peticion(request, token)
        try:
            folder = folder_of(conversations_path, conversation_id)
            hallada = referencia_por_nombre(References(folder).list(), name)
        except NoSuchConversation as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        if hallada is None:
            raise HTTPException(
                status_code=404,
                detail=f"there is no reference named {name!r} in this conversation",
            )
        return hallada.payload()

    @app.delete("/api/conversations/{conversation_id}/references/{reference_id}")
    async def delete_reference(
        conversation_id: str, reference_id: str, request: Request
    ):
        autenticar_peticion(request, token)
        try:
            folder = folder_of(conversations_path, conversation_id)
            References(folder).remove(reference_id)
        except NoSuchConversation as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except InvalidReference as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return {"removed": reference_id}
