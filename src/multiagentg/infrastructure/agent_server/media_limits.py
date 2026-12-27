"""The caps of `media.image`, where they are read and where they are applied.

The caps are the product's own configuration: the `media` section of
`prefs.toml` of the state folder and of a project's `.mag/prefs.toml` layer
(P-120), read with the reader the gate already uses for every other knob — so a
cap keeps one meaning in the two layers and there is no second configuration
store for the same value.

They are applied where the vendored tree already reads and attaches. No
vendored file is edited and no second reader is written:

- read: `resolve_tool` — the same hook the product already installs for its
  tool tolerance — wraps the executor each tool returns, so the observation an
  image leaves through is capped before it can reach the model. Every tool
  that can answer with an image part is covered without naming it;
- attachments: `EventService.send_message`, the single method every message
  integration ends in (REST, socket, the OpenAI-compatible route and ACP; the
  message hooks of P-043 hang on it for the same reason), is wrapped so the
  image parts of the message are capped before the turn runs.

Both hooks install at mount time, are idempotent and are undone never. A
rejected image is a 400 with its reason on the attachment path, and an error
observation naming the broken cap on the read path. Image payloads the caps do
not govern (a text `data:` URL, an http address) travel untouched, and so does
an image within the caps — byte for byte, with whatever metadata it carried.

The vendored masking of registered secrets stays after the caps (the tool
result masks on `Tool.__call__`, messages on their way out), so a resize
neither skips it nor replaces it. Re-encoding an image drops its metadata
(EXIF, XMP and the textual chunks of a PNG are not rebuilt from pixels), which
the guide states instead of a user discovering it.
"""

import functools
import logging

from multiagentg.domain.media import ImageCaps, ImageCapsError, cap_image

_MARCA = "_mag_topes_de_imagen"
_REGISTRO = logging.getLogger("multiagentg.agent_server")


def read_limits(cwd: str | None = None) -> ImageCaps:
    """The caps in force for a working directory: the state's, then the
    project's, then the system's.

    A hand-edited file with a value that is not a positive whole number is not
    a reason to refuse to read images: the defaults stay in force and the log
    names the wrong key. Writing goes through `mag_api`'s own validation, so
    this is only the read side of a rule the product already has.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    bloque = mag_api.leer_prefs(cwd).get("media", {}).get("image", {})
    try:
        return ImageCaps.from_dict(bloque)
    except ImageCapsError as exc:
        _REGISTRO.warning(
            "media.image invalid (%s): defaults and system values in force", exc
        )
        return mag_api.de_reserva(
            "media",
            lambda media: ImageCaps.from_dict(media.get("image", {})),
            ImageCapsError,
        )


def cap_content(content: list, cwd: str) -> tuple[list | None, list[str]]:
    """The content with its images capped, or (None, []) where nothing applied.

    The list returned when something applied holds the same objects wherever a
    cap changed nothing, the image part with the URL the caps produced, and a
    text part naming the broken limits in place of a rejected image. The
    reasons come back separated, so the attachment path can refuse its message
    with them and the read path can mark its observation as an error.
    """
    if not any(_is_image(item) for item in content):
        return None, []
    caps = read_limits(cwd)
    nueva: list = []
    cambiado = False
    motivos: list[str] = []
    for item in content:
        if not _is_image(item):
            nueva.append(item)
            continue
        urls: list[str] = []
        rechazos: list[str] = []
        for url in item.image_urls:
            ajuste = cap_image(url, caps)
            if ajuste.rejected:
                rechazos.append(ajuste.reason)
                continue
            if ajuste.changed:
                cambiado = True
            urls.append(ajuste.url)
        if rechazos:
            cambiado = True
            motivos.extend(rechazos)
            nueva.append(_nota("Imagen no enviada: " + "; ".join(rechazos)))
        elif cambiado and urls != list(item.image_urls):
            nueva.append(item.model_copy(update={"image_urls": urls}))
        else:
            nueva.append(item)
    if not cambiado:
        return None, []
    return nueva, motivos


def cap_observation(observation, cwd: str):
    """The observation, with its images capped, when it carried any.

    A tool observation is immutable in the vendored tree, so a capped one is a
    copy: unchanged observations travel as they are, which keeps the caching
    and diff state a tool keeps in its own attributes.
    """
    content = getattr(observation, "content", None)
    if not content:
        return observation
    nueva, motivos = cap_content(list(content), cwd)
    if nueva is None:
        return observation
    return observation.model_copy(
        update={
            "content": nueva,
            "is_error": bool(motivos) or observation.is_error,
        }
    )


def cap_message(message, cwd: str) -> list[str]:
    """The image parts of a message capped in place, or the reasons to refuse it.

    An image within the caps keeps its URL and a resized one has the URL the
    caps produced; a rejected image is dropped from the message and its reason
    comes back, so the caller refuses the message instead of sending it with a
    hole inside. A message with no image part never fails and is not touched.
    """
    content = getattr(message, "content", None)
    if content is None:
        return []
    nueva, motivos = cap_content(list(content), cwd)
    if nueva is None:
        return []
    if motivos:
        return motivos
    if nueva != list(content):
        # The model keeps the message object it was given: the caps are the
        # answer inside it, not a second copy travelling next to it.
        message.content = nueva
    return []


def install_media_limits() -> None:
    """Apply the caps on the two vendored points, idempotently.

    The wrapper of the read path goes BEFORE the one for the tool tolerance:
    that one's introspection looks at what it wrapped, so the caps stay
    innermost and neither hook changes what the other one sees.
    """
    from openhands.sdk.agent import base

    if not getattr(base.resolve_tool, _MARCA, False):
        base.resolve_tool = _reads_with_caps(base.resolve_tool)
    import importlib

    _messages_with_caps(importlib.import_module("openhands.agent_server.event_service"))


def _reads_with_caps(original):
    """`resolve_tool` with the observation of every executor capped."""

    @functools.wraps(original)
    def resolve_tool(tool_spec, conv_state):
        herramientas = original(tool_spec, conv_state)
        return [_with_caps(tool, _cwd_of_state(conv_state)) for tool in herramientas]

    setattr(resolve_tool, _MARCA, True)
    return resolve_tool


def _with_caps(herramienta, cwd: str):
    """The same tool, with the images of its executor capped.

    A tool with no executor (a client tool, a registration placeholder) comes
    back as it arrived: it has no observation to cap and setting None here
    would only break it later.
    """
    ejecutor = getattr(herramienta, "executor", None)
    if ejecutor is None:
        return herramienta
    return herramienta.set_executor(_CappedExecutor(ejecutor, cwd))


class _CappedExecutor:
    """One tool executor, capped at the working directory of its conversation.

    The caps are read per call, with the conversation's working directory when
    the agent passes one, so a cap changed while the conversation lived applies
    to the next read — the same freshness the gate has for every other knob.

    `close` is delegated and not invented: the vendored conversation closes the
    executor of every tool on shutdown, and an executor without one (a file
    editor) must keep closing nothing while one with a terminal behind it (the
    shell tool) keeps closing it. So is `interrupt`, which is how stopping a
    conversation reaches the command its terminal is running.
    """

    def __init__(self, original, cwd: str) -> None:
        self._original = original
        self._cwd = cwd

    def __call__(self, action, conversation=None):
        observacion = self._original(action, conversation)
        espacio = self._cwd
        if conversation is not None:
            viva = _cwd_of_state(getattr(conversation, "state", None))
            if viva:
                espacio = viva
        return cap_observation(observacion, espacio)

    def close(self) -> None:
        cerrar = getattr(self._original, "close", None)
        if callable(cerrar):
            cerrar()

    def interrupt(self) -> None:
        interrumpir = getattr(self._original, "interrupt", None)
        if callable(interrumpir):
            interrumpir()


def _messages_with_caps(modulo) -> None:
    """`EventService.send_message` with the images of its message capped."""
    from multiagentg.infrastructure.agent_server.gate_ejecucion import (
        EjecucionNoAutorizada,
    )

    original = modulo.EventService.send_message
    if getattr(original, _MARCA, False):
        return

    @functools.wraps(original)
    async def send_message(self, message, run=False, _from_goal_loop=False):
        cwd = _cwd_of_state(getattr(self, "stored", None))
        rechazos = cap_message(message, cwd)
        if rechazos:
            raise EjecucionNoAutorizada(
                400,
                {
                    "error": "imagen_rechazada",
                    "motivo": "; ".join(rechazos),
                    "topes": _limits_as_text(read_limits(cwd)),
                    "cambiar": "media.image de prefs.toml (o .mag/prefs.toml)",
                },
            )
        return await original(self, message, run, _from_goal_loop)

    setattr(send_message, _MARCA, True)
    modulo.EventService.send_message = send_message


def _cwd_of_state(estado) -> str:
    espacio = getattr(estado, "workspace", None)
    return str(getattr(espacio, "working_dir", "") or "")


def _limits_as_text(caps: ImageCaps) -> dict:
    return {
        "auto_resize": caps.auto_resize,
        "max_width": caps.max_width,
        "max_height": caps.max_height,
        "max_base64_bytes": caps.max_base64_bytes,
    }


def _nota(text: str):
    from openhands.sdk.llm import TextContent

    return TextContent(text=text)


def _is_image(item) -> bool:
    from openhands.sdk.llm import ImageContent

    return isinstance(item, ImageContent)
