"""One conversation, out and back in: export and import (P-113).

A conversation of this product is not a chat log someone can move by hand: it
lives in the persistence the vendored agent server writes — one folder per
conversation under `conversations_path`, with `meta.json` (what the catalog
reads), `base_state.json` (the agent and the state it stopped in) and one JSON
file per event under `events/`. Exporting existed only in the browser of the
canvas (a zip of that folder), so a conversation could not be backed up, moved
or read by a script from outside that window.

This module turns that folder into a file and the file back into the folder,
reusing that persistence as it is: no second format and no second store.

- `exportar` reads one conversation's own files and answers a single JSON
  document, redacted. The store of secrets the server keeps next to them
  (`agente/`: profiles, settings, secrets) is never read, and the fields that
  carry credentials — plus any Fernet ciphertext an `OH_SECRET_KEY` left behind
  — come out masked, verified before the document is handed over: an export
  that still carries a secret fails instead of being written.
- `importar` validates what it is given and refuses, with a reason, anything
  that is not this format: the wrong header, an event without an id, an event
  pointing at a parent that is not in the file, metadata the server would not
  be able to load. Only then does it write the folder, and it writes it where a
  fresh server picks the conversation up at its next start.

What does not travel, by design, is any credential: the agent of an imported
conversation comes back with its api key redacted, which is what a conversation
saved without `OH_SECRET_KEY` already had. The history is complete; the
conversation needs its LLM configured again before it can run.

Since P-127 the references of the conversation travel too, and for the same
reason they are not a second store: they live in the conversation's own folder,
in one `references.json` next to `meta.json`, so the export reads them there and
the import writes them back where the product already reads them. A reference
never carries a credential (P-127 refuses one at add time) and the same mask of
everything else covers them here, because they are part of the document before
it is verified. What travels as it was is also the path a reference resolved to
on the machine that exported it: the target is what the gate resolves again,
against the workspace of the machine that imports it, when the reference is
used.

What also does not travel is what is not the conversation: the bash events, the
worktrees and the secrets store are outside this file.
"""

import asyncio
import contextlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from multiagentg.infrastructure.agent_server import request_overlay

#: The name of the document. A file that does not carry it is not an export.
FORMATO = "mag-conversacion"
#: The shape of the document. An older or newer one is refused, not guessed at.
VERSION = 1
#: The mask the vendor itself writes where a secret is not published. The same
#: marker is what leaves here: an import can never carry a key back in.
MARCA = "**********"
#: Field names that hold credentials in the persisted conversation, mirroring
#: `LLM_SECRET_FIELDS` of the vendored SDK plus the `llm_api_key` alias of the
#: settings payload. Kept in sync by hand, and covered by tests: an export
#: whose api_key is not masked fails.
CAMPOS_SECRETOS = frozenset(
    {
        "api_key",
        "aws_access_key_id",
        "aws_secret_access_key",
        "aws_session_token",
        "llm_api_key",
    }
)
#: The first bytes of every Fernet token. With `OH_SECRET_KEY` set (which `mag
#: server` does), an api_key on disk is ciphertext produced with that key: it is
#: recoverable credential material, so it is masked wherever it appears, in
#: whichever field it appears — and wherever it sits inside a value, because a
#: token carried inside a longer string is the same ciphertext.
PREFIJO_FERNET = "gAAAAA"
#: Containers whose every string is a credential by definition: the per-key
#: secret maps of a conversation (`secrets`, `secret_sources`) and the env /
#: header maps an MCP server is configured with. A conversation does not need
#: them to be read and moved, so they leave masked.
CONTENEDORES_SECRETOS = frozenset({"secrets", "secret_sources", "env", "headers"})
#: What the vendor's event tree calls the parent of a root event.
RAIZ_DE_EVENTO = "__root__"

_ID_HEX = re.compile(r"^[0-9a-fA-F]{32}$")
#: The order in which the vendored SDK is loaded, before touching
#: `agent_server.*`, so the tool→security→event→llm→tool cycle never starts.
_ORDEN_DEL_VENDORADO = (
    "openhands.sdk.agent",
    "openhands.sdk.llm",
    "openhands.sdk.tool",
    "openhands.sdk.event",
)
_ID_CON_GUIONES = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
# The vendor names the files of the log with this pattern (5+ digits, then the
# event id), so a file that does not match it is not an event of the log.
_FICHERO_DE_EVENTO = re.compile(
    r"^event-(?P<idx>\d{5,})-(?P<id>[0-9a-fA-F\-]{8,})\.json$"
)
_ID_DE_EVENTO = re.compile(r"^[0-9a-fA-F\-]{8,}$")


class ErrorDeFormato(ValueError):
    """Why the file is not an export of this product, or not a valid one."""


def id_valido(valor: Any) -> bool:
    """True if `valor` can name a conversation: UUID with or without dashes.

    The canvas names it with dashes, the folder on disk without them; both name
    the same conversation (the same rule `sesion_viva` applies).
    """
    if not isinstance(valor, str):
        return False
    if "-" in valor:
        return _ID_CON_GUIONES.fullmatch(valor) is not None
    return _ID_HEX.fullmatch(valor) is not None


def _carpeta(valor: str) -> str:
    """The folder name of a conversation id: the hex without dashes."""
    return valor.replace("-", "").lower()


def _enmascarado(valor: Any) -> Any:
    """A copy of a secret container with every string in it masked."""
    if isinstance(valor, str):
        return MARCA if valor else valor
    if isinstance(valor, dict):
        return {clave: _enmascarado(hijo) for clave, hijo in valor.items()}
    if isinstance(valor, list):
        return [_enmascarado(hijo) for hijo in valor]
    return valor


def _lleva_token(texto: str) -> bool:
    """True when `texto` carries a Fernet token, wherever it sits.

    The vendor writes the token as the whole value of a field, but a persisted
    payload can also carry one inside a longer string — a JSON blob of a log
    event, a message that quotes a configuration. The prefix anywhere in the
    value is enough: what follows it is the token itself.
    """
    return PREFIJO_FERNET in texto


def _depurar(objeto: Any, ruta: str, violaciones: list[str]) -> None:
    """Mask every secret-bearing string reachable from `objeto`.

    Three shapes are credential material in the persisted conversation: the
    value of a credential field, any string carrying a Fernet token (the
    ciphertext an `OH_SECRET_KEY` turns a credential into, whichever field
    carries it and wherever inside the value it sits), and the contents of a
    secret container. All of them are replaced by `MARCA`.
    Whatever the walk still finds after masking is recorded in `violaciones`.
    """
    if isinstance(objeto, dict):
        for clave, valor in objeto.items():
            hijo = f"{ruta}.{clave}" if ruta else str(clave)
            if clave in CAMPOS_SECRETOS:
                if isinstance(valor, str):
                    if valor not in ("", MARCA):
                        objeto[clave] = MARCA
                elif valor is not None:
                    violaciones.append(f"{hijo} no es texto")
                continue
            if clave in CONTENEDORES_SECRETOS:
                objeto[clave] = _enmascarado(valor)
                continue
            if isinstance(valor, str) and _lleva_token(valor):
                objeto[clave] = MARCA
                continue
            _depurar(valor, hijo, violaciones)
    elif isinstance(objeto, list):
        for indice, valor in enumerate(objeto):
            if isinstance(valor, str) and _lleva_token(valor):
                objeto[indice] = MARCA
                continue
            _depurar(valor, f"{ruta}[{indice}]", violaciones)


def _verificar(objeto: Any, violaciones: list[str], ruta: str) -> None:
    """Walk a masked document and record anything that still carries a secret."""
    if isinstance(objeto, dict):
        for clave, valor in objeto.items():
            hijo = f"{ruta}.{clave}" if ruta else str(clave)
            if clave in CONTENEDORES_SECRETOS:
                if isinstance(valor, (dict, list)) and any(
                    isinstance(texto, str) and texto not in ("", MARCA)
                    for texto in _textos(valor)
                ):
                    violaciones.append(f"{hijo} quedó sin enmascarar")
                continue
            if isinstance(valor, str) and (
                _lleva_token(valor)
                or (clave in CAMPOS_SECRETOS and valor not in ("", MARCA))
            ):
                violaciones.append(f"{hijo} quedó sin enmascarar")
                continue
            _verificar(valor, violaciones, hijo)
    elif isinstance(objeto, list):
        for indice, valor in enumerate(objeto):
            if isinstance(valor, str) and _lleva_token(valor):
                violaciones.append(f"{ruta}[{indice}] quedó sin enmascarar")
                continue
            _verificar(valor, violaciones, f"{ruta}[{indice}]")


def _textos(objeto: Any) -> list[str]:
    """Every string inside a container, for the verification walk."""
    if isinstance(objeto, str):
        return [objeto]
    if isinstance(objeto, dict):
        return [texto for valor in objeto.values() for texto in _textos(valor)]
    if isinstance(objeto, list):
        return [texto for valor in objeto for texto in _textos(valor)]
    return []


def _sin_secretos(documento: dict[str, Any]) -> None:
    """Mask what carries a credential and refuse a document that still has one.

    The mask runs first, so an export of a conversation whose key is on disk
    (redacted by the vendor, or Fernet ciphertext) leaves with the marker. The
    verification runs after, independently: if a future payload shape carries a
    credential the mask does not know, the export fails instead of being
    written, which is the rule —a file with a key is never produced.
    """
    violaciones: list[str] = []
    _depurar(documento, "", violaciones)
    restos: list[str] = []
    _verificar(documento, restos, "")
    if violaciones or restos:
        motivos = "; ".join(sorted(set(violaciones + restos))[:3])
        raise ErrorDeFormato(
            "la conversación trae material de credenciales que no puede "
            f"viajar: {motivos}"
        )


def exportar(conversaciones: Path, conversation_id: str) -> dict[str, Any]:
    """The export document of one conversation of `conversaciones`.

    Reads only what the server wrote for it: `meta.json`, `base_state.json`, the
    files of `events/` and, since P-127, the record of the references
    (`references.json`, in that same folder). The store of secrets next to them
    is not read, so nothing of it can travel. Raises `ErrorDeFormato` if the
    conversation is not there, or if the document would still carry a secret
    after redaction.
    """
    if not id_valido(conversation_id):
        raise ErrorDeFormato(f"{conversation_id!r} no es un id de conversación")
    carpeta = Path(conversaciones) / _carpeta(conversation_id)
    meta = carpeta / "meta.json"
    if not meta.is_file():
        raise ErrorDeFormato(
            f"no hay ninguna conversación {_carpeta(conversation_id)} en "
            f"{Path(conversaciones)}"
        )
    documento: dict[str, Any] = {
        "formato": FORMATO,
        "version": VERSION,
        "id": _carpeta(conversation_id),
        "exportado": datetime.now(UTC).isoformat(),
        "meta": json.loads(meta.read_text(encoding="utf-8")),
        "estado": None,
        "eventos": [],
        "referencias": None,
    }
    estado = carpeta / "base_state.json"
    if estado.is_file():
        documento["estado"] = json.loads(estado.read_text(encoding="utf-8"))
    documento["eventos"] = _leer_eventos(carpeta / "events")
    documento["referencias"] = _leer_referencias(carpeta)
    # One that an older version stored, and nobody has opened since, still has the
    # values of its agent's `request` overlay: they are not of the fields below.
    request_overlay.clean_document(documento["estado"], documento["eventos"])
    _sin_secretos(documento)
    return documento


def _leer_referencias(carpeta: Path) -> list[Any] | None:
    """The references of one conversation, as the record they already have.

    The record is `references.json` (P-127), one more file of the conversation's
    own folder: it is read the way the product reads it, with
    `domain.references.references_of`, so a record that is not this version's —
    or is not readable at all— reads as no references and nothing is invented
    here. `None` means the conversation has none, which on import writes no
    record: a folder that did not have the file does not gain an empty one.
    """
    from multiagentg.domain.references import FILE_NAME, references_of

    ruta = Path(carpeta) / FILE_NAME
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8-sig"))
    except OSError, ValueError:
        return None
    referencias = references_of(datos)
    return [referencia.payload() for referencia in referencias] or None


def _referencias_de(validado: dict[str, Any]) -> tuple:
    """The references a validated document carries, as the objects they are.

    The payloads are read with the rule the store reads them back
    (`domain.references.from_payload`), so the record that is written is the one
    the product reads and not a copy of it. `validar` already refused a payload
    that is not one; reading them here too costs nothing and a drop would
    otherwise be silent. A document with no references answers an empty tuple,
    and no record is written for it.
    """
    referencias = validado.get("referencias")
    if not referencias:
        return ()
    from multiagentg.domain.references import from_payload

    leidas: list = []
    for dato in referencias:
        referencia = from_payload(dato)
        if referencia is None:
            raise ErrorDeFormato(
                "una referencia del fichero no tiene la forma de una referencia"
            )
        leidas.append(referencia)
    return tuple(leidas)


def _leer_eventos(carpeta: Path) -> list[Any]:
    """The files of `events/` in the order of the log, not of their names.

    The index is in the name, padded to five digits: past 99999 events a
    lexicographic sort would put `event-100000` before `event-99999`.
    """
    entradas: list[tuple[int, Path]] = []
    if carpeta.is_dir():
        for fichero in carpeta.iterdir():
            coincidencia = _FICHERO_DE_EVENTO.match(fichero.name)
            if coincidencia is None:
                continue
            entradas.append((int(coincidencia.group("idx")), fichero))
    return [
        json.loads(ruta.read_text(encoding="utf-8")) for _, ruta in sorted(entradas)
    ]


def validar(documento: Any) -> dict[str, Any]:
    """Validate a parsed document; answer it or raise `ErrorDeFormato`.

    The structural checks are ours and always run. With the vendored server
    importable, the payloads are also validated with its own models, which is
    what decides whether a fresh server will load what is being imported: a
    file that looks right but is not a conversation of this server is refused
    here instead of being written to be dropped later.
    """
    if not isinstance(documento, dict):
        raise ErrorDeFormato("el fichero no es un objeto JSON")
    formato = documento.get("formato")
    if formato != FORMATO:
        raise ErrorDeFormato(
            f"no es una exportación de conversación de mag: se esperaba "
            f"formato {FORMATO!r} y el fichero trae {formato!r}"
        )
    version = documento.get("version")
    if version != VERSION:
        raise ErrorDeFormato(
            f"versión de formato no soportada: {version!r} "
            f"(esta build lee la {VERSION})"
        )
    valor = documento.get("id")
    if not id_valido(valor):
        raise ErrorDeFormato(f"el id de la conversación no es un UUID: {valor!r}")
    meta = documento.get("meta")
    if not isinstance(meta, dict):
        raise ErrorDeFormato("le falta meta: los metadatos de la conversación")
    if not isinstance(meta.get("id"), str):
        raise ErrorDeFormato("meta no trae el id de la conversación")
    estado = documento.get("estado")
    if estado is not None and not isinstance(estado, dict):
        raise ErrorDeFormato("estado no es un objeto JSON")
    eventos = documento.get("eventos")
    if not isinstance(eventos, list) or not eventos:
        raise ErrorDeFormato("la conversación no trae eventos que importar")
    vistos: set[str] = set()
    for posicion, evento in enumerate(eventos):
        if not isinstance(evento, dict):
            raise ErrorDeFormato(f"el evento {posicion} no es un objeto JSON")
        identificador = evento.get("id")
        if (
            not isinstance(identificador, str)
            or _ID_DE_EVENTO.fullmatch(identificador) is None
        ):
            raise ErrorDeFormato(f"el evento {posicion} no trae un id válido")
        if not isinstance(evento.get("kind"), str) or not evento["kind"]:
            raise ErrorDeFormato(f"el evento {identificador} no trae su kind")
        if identificador in vistos:
            raise ErrorDeFormato(f"id de evento repetido: {identificador}")
        vistos.add(identificador)
        padre = evento.get("parent_id")
        if (
            isinstance(padre, str)
            and padre not in ("", RAIZ_DE_EVENTO)
            and padre not in vistos
        ):
            raise ErrorDeFormato(
                f"el evento {identificador} apunta a un padre que no está en "
                f"el fichero: {padre}"
            )
    referencias = documento.get("referencias")
    if referencias is not None:
        from multiagentg.domain.references import from_payload

        if not isinstance(referencias, list):
            raise ErrorDeFormato("referencias no es una lista")
        # The shape of each one is the one P-127's store reads back: a payload
        # that is not one is refused here, not dropped, so an import never
        # delivers a half record silently.
        for posicion, referencia in enumerate(referencias):
            if from_payload(referencia) is None:
                raise ErrorDeFormato(
                    f"la referencia {posicion} no tiene la forma de una referencia"
                )
    _validar_con_el_vendido(documento)
    return documento


def _validar_con_el_vendido(documento: dict[str, Any]) -> None:
    """Payload validation with the vendored models, when they are importable.

    Without the vendor (the stub branch, a source checkout without it on the
    path) the structural validation above is what stands: the file is still
    refused when it is not of this product.
    """
    modelo_de_eventos = _modelos_del_vendido()
    if modelo_de_eventos is None:
        return
    stored_cls, state_cls, event_cls = modelo_de_eventos
    meta = json.dumps(documento["meta"])
    try:
        stored_cls.model_validate_json(meta)
    except Exception as e:
        raise ErrorDeFormato(
            f"los metadatos no son una conversación que el servidor cargue: "
            f"{_motivo(e)}"
        ) from e
    estado = documento.get("estado")
    if estado is not None:
        try:
            state_cls.model_validate_json(json.dumps(estado))
        except Exception as e:
            raise ErrorDeFormato(
                f"el estado no es uno que el servidor cargue: {_motivo(e)}"
            ) from e
    for evento in documento["eventos"]:
        try:
            event_cls.model_validate_json(json.dumps(evento))
        except Exception as e:
            raise ErrorDeFormato(
                f"el evento {evento.get('id')} no es válido: {_motivo(e)}"
            ) from e


def _modelos_del_vendido() -> tuple[Any, Any, Any] | None:
    """The models that decide what the server loads, or None without vendor.

    The import order is the one the whole product uses (sdk.agent → llm → tool
    → event before agent_server.*), to avoid the tool→security→event cycle.
    They are imported through `importlib` because only their side effect —the
    SDK being loaded, in order, before `agent_server`— matters here, and a
    linter would rightly flag them as unused names.
    """
    import importlib

    try:
        for modulo in _ORDEN_DEL_VENDORADO:
            importlib.import_module(modulo)
        modelos: Any = importlib.import_module("openhands.agent_server.models")
        estado: Any = importlib.import_module("openhands.sdk.conversation.state")
        evento: Any = importlib.import_module("openhands.sdk.event")
    except Exception:
        return None
    return modelos.StoredConversation, estado.ConversationState, evento.Event


def _motivo(error: Exception) -> str:
    """A validation error as one line: what the file got wrong."""
    errores = getattr(error, "errors", None)
    if callable(errores):
        try:
            primero = errores()[0]
        except Exception:
            primero = None
        if isinstance(primero, dict):
            donde = ".".join(str(parte) for parte in primero.get("loc", ()))
            texto = str(primero.get("msg", ""))
            return f"{donde}: {texto}" if donde else texto
    return str(error)[:200]


def importar(conversaciones: Path, documento: Any) -> str:
    """Validate and write `documento` into `conversaciones`; answer its id.

    The conversation keeps its id: a second import of the same file into the
    same state is refused with a reason instead of overwriting what is there.
    What runs is normalized —an imported conversation comes back at rest, so
    nothing of the previous machine tries to continue— and the state points at
    the folder it now lives in. Secrets are not accepted either way: the
    document is written as it came, masked, so a redacted key stays redacted.

    The references (P-127), when the file brings them, are written as the record
    the product already reads, in the conversation's own folder: one file, the
    same one an added reference leaves behind. A file without them writes none.
    """
    validado = validar(documento)
    carpeta = _carpeta(str(validado["id"]))
    destino = Path(conversaciones) / carpeta
    if destino.is_dir():
        raise ErrorDeFormato(
            f"la conversación {carpeta} ya existe en {Path(conversaciones)}: "
            "impórtala en otro directorio de estado"
        )
    _sin_secretos(validado)
    # The agent a model of the file refers to is one of the installation it left. One
    # of the same name here is another, and its credentials are not for that model.
    request_overlay.clean_document(validado.get("estado"), validado["eventos"])
    request_overlay.forget_references(validado.get("estado"))
    # The references are read before anything is written: a payload that is not
    # one is refused here, with the folder still untouched, exactly as the rest
    # of the validation is.
    referencias = _referencias_de(validado)
    destino.mkdir(parents=True)
    (destino / "meta.json").write_text(
        json.dumps(validado["meta"], ensure_ascii=False), encoding="utf-8"
    )
    estado = validado.get("estado")
    if estado is not None:
        estado = dict(estado)
        estado["persistence_dir"] = str(destino)
        # An imported conversation comes back at rest: nothing of the previous
        # machine is running, and a state that claims to be would make the next
        # start treat it as an interrupted run and rewrite it.
        estado["execution_status"] = "idle"
        (destino / "base_state.json").write_text(
            json.dumps(estado, ensure_ascii=False), encoding="utf-8"
        )
    carpeta_de_eventos = destino / "events"
    carpeta_de_eventos.mkdir()
    for indice, evento in enumerate(validado["eventos"]):
        nombre = f"event-{indice:05d}-{evento['id']}.json"
        (carpeta_de_eventos / nombre).write_text(
            json.dumps(evento, ensure_ascii=False), encoding="utf-8"
        )
    # The marker the log keeps next to its files, with the count it now has:
    # the same one the vendor writes after appending this many events.
    (
        carpeta_de_eventos / f".eventlog-len-{len(validado['eventos'])}.marker"
    ).write_text("", encoding="utf-8")
    if referencias:
        from multiagentg.domain.references import FILE_NAME, document

        # The same record the store writes: the payloads as they came, in this
        # version's shape, so the conversation that lands is the one that left.
        (destino / FILE_NAME).write_text(
            json.dumps(
                document(referencias),
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    return carpeta


def leer_fichero(fichero: Path) -> dict[str, Any]:
    """Read a file from disk and validate it. Raises `ErrorDeFormato`."""
    try:
        texto = Path(fichero).read_text(encoding="utf-8-sig")
    except OSError as e:
        raise ErrorDeFormato(f"el fichero no se pudo leer: {e}") from e
    try:
        datos = json.loads(texto)
    except ValueError as e:
        raise ErrorDeFormato(f"el fichero no es JSON válido: {e}") from e
    return validar(datos)


async def _adoptar_en_el_servicio(request, carpeta: str) -> None:
    """Make the running server see the conversation just written.

    The catalog of the vendored service is read once at start, so a folder that
    appears on disk while the server runs is invisible to it until it restarts.
    The files are the import —this only registers them, with the vendor's own
    loader, so `GET /api/conversations/{id}` answers without a restart. It is
    allowed to fail quietly: the next start reads the same folder from disk.
    """
    servicio = getattr(request.app.state, "conversation_service", None)
    if servicio is None:
        return
    from uuid import UUID

    with contextlib.suppress(Exception):
        registros = await asyncio.to_thread(servicio._load_catalog_sync, UUID(carpeta))
        vivos = getattr(servicio, "_event_services", None) or {}
        for identificador, registro in registros.items():
            abierto = vivos.get(identificador)
            if abierto is not None and abierto.is_open():
                continue
            servicio._conversation_records[identificador] = registro


def registrar_rutas(app, token: str, conversations_path: Path | None) -> None:
    """The two routes of P-113, over the persistence the server already writes.

    `GET /api/conversations/{id}/export` answers the document of one
    conversation, masked, as an attachment a script can save.
    `POST /api/conversations/import` answers `{"id": ...}` with the conversation
    written into this server's persistence, or 400 with the reason a file that
    is not of this format was refused.

    Their credentials are the ones of the conversation surface (the session key
    or our Bearer, plus loopback), not the Bearer-only ones of `/v1`: they hang
    from `/api/conversations/`, which is where the clients of that surface
    already talk. They are registered after our own routes, so the middleware
    that checks Bearer before the body does not reject the session key, and the
    body is read raw: with no schema of its own there is nothing to leak to
    whoever has no credential yet.
    """
    if conversations_path is None:
        return
    conversaciones = Path(conversations_path)

    from fastapi import HTTPException, Request
    from fastapi.responses import JSONResponse

    from multiagentg.infrastructure.agent_server.gate_ejecucion import (
        autenticar_peticion,
    )

    @app.get("/api/conversations/{conversation_id}/export")
    async def exportar_conversacion(conversation_id: str, request: Request):
        autenticar_peticion(request, token)
        try:
            documento = exportar(conversaciones, conversation_id)
        except ErrorDeFormato as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        nombre = f"conversacion-{documento['id']}.json"
        return JSONResponse(
            documento,
            headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
        )

    @app.post("/api/conversations/import")
    async def importar_conversacion(request: Request):
        autenticar_peticion(request, token)
        try:
            documento = await request.json()
        except ValueError as e:
            raise HTTPException(
                status_code=400, detail="el cuerpo no es JSON válido"
            ) from e
        try:
            carpeta = importar(conversaciones, documento)
        except ErrorDeFormato as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        await _adoptar_en_el_servicio(request, carpeta)
        eventos = documento.get("eventos") if isinstance(documento, dict) else []
        return {"id": carpeta, "eventos": len(eventos)}
