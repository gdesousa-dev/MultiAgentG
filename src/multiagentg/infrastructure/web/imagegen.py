"""The image generation pipeline: off, provider, edit references, save path,
background completion and what one image costs (B-29).

One pipeline for every image generation, in the order the decisions have to
happen: nothing goes out before the policy says the surface is on, before the
provider it names exists, before the address it would reach is one the product
allows (P-117), before the prompt, the edit references and the save path are
whole, and every answered generation is counted with the price its policy
declares —or with none, when nobody declared one.

Nothing here is a second copy of something that already exists:

- **the provider's client** is a port (`Emitter`), exactly as `search.py` asks
  a search provider through the `ask` port: this module knows no provider's
  protocol. The closed list of providers ships EMPTY —the product has no
  approved image service— and a name that list does not have is an error
  listing the valid ones, never a silent fallback to another service;
- **the destination rule** is `brain_health.destinos.motivo_de_bloqueo_web`,
  the one the agent's `webfetch` tool already applies (P-117), so a generation
  and a page read cannot disagree about which addresses are the web;
- **the key** is read from the environment by the provider's `secret_name`,
  the same place `mag server` leaves the keys of the protected store
  (`infrastructure/clave_secretos.py`): a key never travels in `prefs.toml`,
  no answer of this pipeline carries one, and nothing here logs it;
- **the accounting** is a port (`Ledger`) that lands in
  `agent_server.uso_v1.UsoV1.contar_consulta`: one call counted like any other,
  with the money a price declared or with none.

The save path is not decoration: the image is written to the file the caller
declared, with its parent directory created when it does not exist, and the
answer names the path that received it. A generation that is off, unknown,
blocked or malformed writes nothing and counts nothing.

A generation is long, so it can run in the background: the work continues in a
thread and the answer comes back with a job key and the state "running". The
job registry is memory, not a store —a job that outlives the process has
already left its file and its notification— and collecting a job with its key
returns the same answer a foreground generation returns, once the work is done.
When the caller attaches a conversation, the completion notice goes out as an
environment message, the same channel the vendored conversation uses for the
feedback it injects mid-turn.
"""

import contextlib
import mimetypes
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from multiagentg.domain.imagegen import ImageGenPolicy, ImageProvider
from multiagentg.domain.private_destinations import NOTHING, PrivateDestinations
from multiagentg.infrastructure.brain_health import destinos

#: The NAME the tool is registered under in the vendor's registry, the one the
#: model calls it by and the one a rule of `permisos.toml` names it with.
TOOL_NAME = "image_gen"

#: The bytes a provider answers with, and what they are.
ImageResult = tuple[bytes, str]

#: What one generation asks of a provider: the prompt, the edit references as
#: (content, media type) pairs —the images the generation EDITS, not only the
#: ones it starts from— and the key.
Emitter = Callable[[str, tuple[ImageResult, ...], str], ImageResult]

#: The accounting a generation lands in: the provider that answered it and its
#: money. Which NAME the call is counted under —`image_gen`, beside the profiles
#: of `/v1`— is the caller's, because that is where the accounting lives.
Ledger = Callable[[str, float | None], None]

#: What starts a background job: the body of the work, in another thread.
Lanzar = Callable[[Callable[[], None]], None]

#: Where the completion notice of a background job goes: one text, in the
#: conversation's event stream, when the caller attached a conversation.
Avisar = Callable[[str], None]


class ImageGenOff(ValueError):
    """The image generation surface is off: nobody was asked for anything."""


class UnknownImageProvider(ValueError):
    """The policy names a provider this product does not have."""


class ImageBlocked(ValueError):
    """The provider's address is one the product does not go out to (P-117)."""


@dataclass(frozen=True, slots=True)
class ImageAnswer:
    """What one answered generation is: its provider, its file and its price.

    `cost` is what the policy declared for ONE image, or `None` when it declared
    no price —a generation is counted either way, and a number that nobody wrote
    is never shown as if it had been measured. `counted` says the answer reached
    the accounting, which is the only way a caller learns that its cost is
    visible. `state` is "done" for a finished generation and "running" for one
    still working in the background; `job` is the key a running one is collected
    with, and "" for a foreground one.
    """

    provider: str
    prompt: str
    path: str
    cost: float | None = None
    counted: bool = False
    state: str = "done"
    job: str = ""
    media_type: str = ""
    error: str = ""

    def payload(self) -> dict[str, object]:
        """The answer as the tool answers it: file, provider, price and state."""
        return {
            "ruta": self.path,
            "proveedor": self.provider,
            "coste": self.cost,
            "contado": self.counted,
            "estado": self.state,
            "trabajo": self.job,
            "error": self.error,
        }


#: Every provider a policy may name, by the name a policy writes. The list is
#: EMPTY on purpose: the product has no approved image service, so there is
#: nothing to name yet, and adding one is adding an entry here plus the client
#: that speaks to it, never a change to the pipeline.
PROVIDERS: dict[str, ImageProvider] = {}


def names() -> tuple[str, ...]:
    """The provider names a policy may name, in one stable order."""
    return tuple(sorted(PROVIDERS))


def provider_of(name: str) -> ImageProvider | None:
    """The provider with this name, or None when the product does not have it."""
    return PROVIDERS.get((name or "").strip().lower())


def provider_for(policy: ImageGenPolicy) -> ImageProvider:
    """The provider the policy names, or `UnknownImageProvider` with the valid names."""
    provider = provider_of(policy.provider)
    if provider is None:
        conocidos = ", ".join(names()) or "ninguno: no hay proveedor aprobado"
        raise UnknownImageProvider(
            f"el proveedor de imagen {policy.provider!r} no existe: "
            f"usa uno de {conocidos}"
        )
    return provider


def ask_of(provider: ImageProvider) -> Emitter:
    """The call that puts one generation to `provider`, with its key.

    A provider without a client here is not a provider the product can use yet:
    the closed list carries the approved ones, and an entry without its client
    says so instead of pretending to speak a protocol it does not know.
    """
    raise ValueError(
        f"el proveedor {provider.name!r} no tiene cliente de generación de imagen"
    )


def reason_if_off(policy: ImageGenPolicy) -> str:
    """Why a generation is not generated, or '' when the surface is on.

    The reason names the knob, so the user who gets it knows what to turn back
    on instead of guessing which of the four stopped the generation. The flag is
    checked FIRST and it is not a rate limit of zero and not a provider that
    fails: with the surface off, no request is built, no socket is opened and
    nobody is charged.
    """
    if policy.enabled:
        return ""
    return "la generación de imágenes está apagada (image_gen.enabled = false)"


def destination_reason(
    provider: ImageProvider, allowed: PrivateDestinations = NOTHING
) -> str:
    """Why this provider's address is not gone out to, or '' if it is (P-117).

    The rule is the one `webfetch` already applies, so a generation and a page
    read cannot disagree about which addresses are the web.
    """
    return destinos.motivo_de_bloqueo_web(provider.endpoint, allowed)


def key_of(provider: ImageProvider, environ: Mapping[str, str] | None = None) -> str:
    """The key of this provider, from the environment or '' if there is none.

    `mag server` loads the keys of the protected store into the environment at
    startup (`infrastructure/clave_secretos.cargar_claves`), so this is the
    same place every other key of the product is read from —and the only one:
    no key is written to disk by this pipeline and none is returned by it.
    """
    entorno = os.environ if environ is None else environ
    return str(entorno.get(provider.secret_name, "") or "")


def run(
    prompt: str,
    output_path: str,
    policy: ImageGenPolicy,
    *,
    ask: Emitter,
    provider: ImageProvider | None = None,
    references: Sequence[str] = (),
    ledger: Ledger | None = None,
    allowed: PrivateDestinations = NOTHING,
    environ: Mapping[str, str] | None = None,
    cwd: str | None = None,
    background: bool = False,
    lanzar: Lanzar | None = None,
    avisar: Avisar | None = None,
) -> ImageAnswer:
    """One generation under `policy`: the file it wrote, and its cost.

    `ask` puts the generation to the provider (the port a client answers for an
    approved one), and `provider` is the one the caller already resolved for it
    —the same one the policy names, resolved once. `references` are the images
    the generation EDITS: files read here and sent whole to the provider.
    `ledger` receives one counted call per answered generation. With
    `background` the work goes to a thread and the answer comes back with its
    job key; `avisar` receives the completion notice when it is attached.

    The order is the decision's order: off, provider, destination, prompt,
    references, save path, generation, cost. A generation that is off, unknown,
    blocked or malformed writes nothing and is not counted —what nobody was
    charged for is not in the accounting.
    """
    off = reason_if_off(policy)
    if off:
        raise ImageGenOff(off)
    resuelto = provider if provider is not None else provider_for(policy)
    motivo = destination_reason(resuelto, allowed)
    if motivo:
        raise ImageBlocked(f"{resuelto.label}: {motivo}")
    texto = (prompt or "").strip()
    if not texto:
        raise ValueError("el prompt no puede estar vacío")
    if len(references) > policy.max_references:
        raise ValueError(
            f"una generación no puede editar más de {policy.max_references} imágenes"
        )
    ruta = _ruta_de_guardado(output_path, cwd)
    referencias = _referencias(references)

    def cuerpo() -> ImageAnswer:
        contenido, tipo = ask(texto, referencias, key_of(resuelto, environ))
        _escribir(ruta, contenido)
        cost = policy.cost_per_image
        counted = False
        if ledger is not None:
            ledger(resuelto.name, cost)
            counted = True
        return ImageAnswer(
            provider=resuelto.name,
            prompt=texto,
            path=str(ruta),
            cost=cost,
            counted=counted,
            state="done",
            job="",
            media_type=tipo,
        )

    if not background:
        return cuerpo()
    clave = _TRABAJOS.anotar(resuelto.name, texto, str(ruta))

    def en_hilo() -> None:
        try:
            respuesta = cuerpo()
        except Exception as exc:  # un fallo del trabajo se guarda, no se pierde
            _TRABAJOS.marcar(clave, error=str(exc))
            _avisar(avisar, f"la generación {clave} falló: {exc}")
            return
        _TRABAJOS.guardar(clave, respuesta)
        _avisar(
            avisar,
            f"la generación {clave} terminó: la imagen quedó en {respuesta.path}",
        )

    if lanzar is None:
        lanzar = _hilo
    lanzar(en_hilo)
    return ImageAnswer(
        provider=resuelto.name,
        prompt=texto,
        path=str(ruta),
        state="running",
        job=clave,
    )


def recoger(clave: str) -> ImageAnswer | None:
    """The answer of a background job, or None when this key is not one.

    A job still working answers with its state "running"; a finished one
    answers exactly as a foreground generation would, with its file, its price
    and whether it reached the accounting.
    """
    trabajo = _TRABAJOS.uno(clave)
    if trabajo is None:
        return None
    respuesta = trabajo.get("respuesta")
    if isinstance(respuesta, ImageAnswer):
        return respuesta
    return ImageAnswer(
        provider=str(trabajo.get("proveedor", "")),
        prompt=str(trabajo.get("prompt", "")),
        path=str(trabajo.get("ruta", "")),
        state=str(trabajo.get("estado", "")),
        job=clave,
        error=str(trabajo.get("error", "")),
    )


def trabajos() -> dict[str, dict]:
    """The background jobs of this process, as a plain copy."""
    return _TRABAJOS.listar()


def _ruta_de_guardado(output_path: str, cwd: str | None) -> Path:
    """The file a generation writes, resolved against `cwd` when relative.

    One component is not required —a save path may name a directory the caller
    chose, and its parents are created when they do not exist— but an empty one
    is refused: a generation without a file to write to is not a generation.
    """
    texto = (output_path or "").strip()
    if not texto:
        raise ValueError("la ruta de guardado no puede estar vacía")
    ruta = Path(texto)
    if not ruta.is_absolute() and cwd:
        ruta = Path(cwd) / ruta
    return ruta


def _referencias(references: Sequence[str]) -> tuple[ImageResult, ...]:
    """The edit references as (content, media type) pairs, read from disk.

    An image that does not exist is a malformed generation: nothing is asked of
    the provider, nothing is written and nothing is counted, and the reason says
    which file could not be read.
    """
    leidas: list[ImageResult] = []
    for referencia in references:
        texto = (referencia or "").strip()
        if not texto:
            raise ValueError("una referencia de edición no puede estar vacía")
        ruta = Path(texto)
        try:
            contenido = ruta.read_bytes()
        except OSError as exc:
            raise ValueError(f"la referencia {texto!r} no se pudo leer: {exc}") from exc
        tipo, _ = mimetypes.guess_type(ruta.name)
        leidas.append((contenido, tipo or "application/octet-stream"))
    return tuple(leidas)


def _escribir(ruta: Path, contenido: bytes) -> None:
    """The image to its file: the bytes the provider answered, verbatim."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(contenido)


def _hilo(cuerpo: Callable[[], None]) -> None:
    """The default background starter: one daemon thread per job."""
    hilo = threading.Thread(target=cuerpo, daemon=True)
    hilo.start()


def _avisar(avisar: Avisar | None, texto: str) -> None:
    """The completion notice, where the caller said it goes. A notice that
    cannot be delivered is not a reason to lose a finished generation."""
    if avisar is not None:
        with contextlib.suppress(Exception):
            avisar(texto)


class _Trabajos:
    """The background jobs of this process, with their state.

    It is memory, not a store: a job that outlives the process leaves its file
    and its notification behind. The lock is what makes the registration
    readable from the thread that runs the work.
    """

    def __init__(self) -> None:
        self._cerrojo = threading.Lock()
        self._trabajos: dict[str, dict] = {}

    def anotar(self, proveedor: str, prompt: str, ruta: str) -> str:
        clave = uuid4().hex[:12]
        with self._cerrojo:
            self._trabajos[clave] = {
                "proveedor": proveedor,
                "prompt": prompt,
                "ruta": ruta,
                "estado": "running",
                "error": "",
            }
        return clave

    def marcar(self, clave: str, error: str) -> None:
        with self._cerrojo:
            trabajo = self._trabajos.get(clave)
            if trabajo is not None:
                trabajo["estado"] = "error"
                trabajo["error"] = error

    def guardar(self, clave: str, respuesta: ImageAnswer) -> None:
        with self._cerrojo:
            trabajo = self._trabajos.get(clave)
            if trabajo is not None:
                trabajo["estado"] = "done"
                trabajo["respuesta"] = respuesta

    def uno(self, clave: str) -> dict | None:
        with self._cerrojo:
            trabajo = self._trabajos.get((clave or "").strip())
            return dict(trabajo) if trabajo is not None else None

    def listar(self) -> dict[str, dict]:
        with self._cerrojo:
            return {
                clave: {k: v for k, v in trabajo.items() if k != "respuesta"}
                for clave, trabajo in self._trabajos.items()
            }


_TRABAJOS = _Trabajos()
