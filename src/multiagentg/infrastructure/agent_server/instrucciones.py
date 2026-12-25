"""The project's instructions beside `AGENTS.md`, with globs and URLs (B-30).

`infrastructure/reglas.py` reads, from the working directory up to the git top,
`AGENTS.md` and the `*.md` of `.mag/reglas/`. That reader stays as it is: this one
adds the two shapes it cannot express —a glob that names several files and an
address to read an instruction FROM— and nothing else. It is not a second rules
reader: it extends the same header, so an instruction ends up in the prompt
exactly as the `Reglas del proyecto:` block of `reglas.contexto` does.

The declaration is `<cwd>/.mag/instrucciones.toml`, in the project layer that
already exists (P-120): next to `.mag/reglas/`, `.mag/prefs.toml`,
`.mag/permisos.toml` and `.mag/hooks.toml`, so a project's configuration is one
folder and no second notion of project appears.

    [[instrucciones]]
    forma    = "glob"
    objetivo = "docs/guides/*.md"

    [[instrucciones]]
    forma  = "url"
    objetivo = "https://raw.githubusercontent.com/dueno/repo/main/GUIDELINES.md"
    nota   = "guidelines of the dependency"

What this module does NOT do:

- it does not fetch a URL that the destination gate refuses, neither the declared
  one nor any it redirects to. A URL is a destination, and the ONE rule for that
  is `brain_health.destinos.motivo_de_bloqueo_web`
  (`infrastructure/agent_server/references.py` applies the very same one to a
  reference, and `infrastructure/web/fetch.py` to the agent's `webfetch`): a
  link-local address and loopback are refused here too, so the instruction layer
  has no more reach than the agent has. No second copy of that rule;
- it does not accept a credential: `domain.secretos.hallazgos` (P-121), the rule the
  memories and the MCP writes obey, and it is applied before anything is read;
- it does not render, patch or otherwise touch the text it reads: it reads it and
  returns it, and the caller prepends it to the prompt.

Layer: infrastructure. It touches disk and, for a URL, the network —only after the
destination gate has accepted the address— so it lives here and not in the domain.
"""

import fnmatch
import ipaddress
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from multiagentg.domain.instrucciones import (
    FICHERO,
    GLOB,
    URL,
    Instruccion,
    InstruccionInvalida,
    declaraciones,
)
from multiagentg.domain.secretos import hallazgos
from multiagentg.infrastructure.brain_health import sonda
from multiagentg.infrastructure.web import guarded

#: How much a single file read for an instruction may be. The header goes into the
#: prompt, so one instruction cannot carry a whole repository.
TOPE_FICHERO = 256 * 1024
#: How long a read of a URL may take, in seconds. An instruction must not park the
#: start of a conversation.
TIMEOUT_S = 20
#: How many bytes of an answer are read: the same idea as the file cap.
TOPE_RESPUESTA = 2 * 1024 * 1024

#: The schemes an instruction address may use. The agent's `webfetch` (P-117) reads
#: only http(s) and this is no exception: no scheme the destination gate cannot
#: reason about.
ESQUEMAS = ("http", "https")


class InstruccionesError(ValueError):
    """Why the project's instructions cannot be read."""


def ruta_declarada(cwd: str | Path | None) -> Path | None:
    """`<cwd>/.mag/instrucciones.toml`, or None when there is no working directory."""
    if not cwd:
        return None
    return Path(cwd) / ".mag" / FICHERO


def declaradas(cwd: str | Path | None) -> tuple[Instruccion, ...]:
    """The instructions `<cwd>/.mag/instrucciones.toml` declares.

    A missing file is no instructions, not an error: the first run of a project has
    none. A file that cannot be read, or a table that is not a valid declaration,
    raises with its reason —the caller decides whether that stops the run.
    """
    ruta = ruta_declarada(cwd)
    if ruta is None or not ruta.is_file():
        return ()
    try:
        texto = ruta.read_text(encoding="utf-8")
    except OSError as e:
        raise InstruccionesError(f"no se puede leer {ruta}: {e}") from None
    return tuple(_declaradas_de(texto, ruta))


def _declaradas_de(texto: str, ruta: Path) -> tuple[Instruccion, ...]:
    try:
        import tomllib

        datos = tomllib.loads(texto)
    except Exception as e:  # tomllib.TOMLDecodeError y sus compañeros
        raise InstruccionesError(f"{ruta} no es TOML válido: {e}") from None
    try:
        return declaraciones(datos.get("instrucciones"))
    except InstruccionInvalida as e:
        raise InstruccionesError(f"{ruta}: {e}") from None


def motivo_de_url(url: str) -> str:
    """Why this address cannot be read, or '' when it can.

    It is the destination gate, applied the same way the agent's `webfetch` and a
    reference apply it (`brain_health.destinos.motivo_de_bloqueo_web`, P-117): the
    host is RESOLVED, not read from the text, so a name that points at this machine
    is refused like the address written out. Plus what an address cannot be: a
    scheme that is not http(s), an address with credentials inside it —the gate
    refuses it anyway, and saying it with its kind is better— and an IPv6 literal
    that is this machine.
    """
    visto = hallazgos(url)
    if visto:
        return "the address carries a credential: " + ", ".join(visto)
    return _motivo_de_destino(url)


def _motivo_de_destino(url: str) -> str:
    """Why no request goes to this address, or '' when one may.

    The half of `motivo_de_url` that also holds for where a redirect points: a
    signed address there is the server's own, not a credential of the user.
    """
    try:
        import urllib.parse

        partes = urllib.parse.urlsplit(url)
    except ValueError:
        return "the address cannot be parsed"
    if partes.scheme not in ESQUEMAS:
        return f"the scheme is not http(s): {partes.scheme!r}"
    anfitrion = partes.hostname or ""
    if anfitrion.startswith("[") and anfitrion.endswith("]"):
        anfitrion = anfitrion[1:-1]
    if not anfitrion:
        return "the address names no host"
    if _es_loopback_textual(anfitrion):
        return (
            "the address is this machine (loopback), the same destination "
            "the agent cannot reach"
        )
    from multiagentg.infrastructure.brain_health import destinos

    return destinos.motivo_de_bloqueo_web(url)


def _es_loopback_textual(anfitrion: str) -> bool:
    """True for a literal loopback address, the one `motivo_de_bloqueo_web` resolves.

    The gate resolves the name, so a name that points here is refused anyway; a
    literal that IS this machine is told apart by its text, so the reason names it
    instead of leaving it to a failed resolution.
    """
    try:
        direccion = ipaddress.ip_address(anfitrion)
    except ValueError:
        return False
    return direccion.is_loopback


def leer_globs(base: Path, patron: str) -> list[Path]:
    """The files a glob names, relative to `base`, sorted, without leaving it.

    A glob is a path pattern relative to the working directory, so it is matched
    with `fnmatch` over the files that are really under `base`: a pattern with `..`
    in it names nothing, and that is the refusal —the instruction layer has no more
    reach than the project.
    """
    if not patron or patron.startswith(("/", "\\")) or ".." in Path(patron).parts:
        return []
    try:
        todos = [p for p in base.rglob("*") if p.is_file()]
    except OSError:
        return []
    normalizado = patron.replace("\\", "/")
    return sorted(
        p for p in todos if fnmatch.fnmatch(p.relative_to(base).as_posix(), normalizado)
    )


def _texto_de_fichero(ruta: Path) -> str:
    try:
        if ruta.stat().st_size > TOPE_FICHERO:
            return f"(the instruction {ruta.name} is larger than {TOPE_FICHERO} bytes)"
        return ruta.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return f"(the instruction {ruta.name} cannot be read: {e})"


class _PuertaEnCadaSalto(urllib.request.HTTPRedirectHandler):
    """The destination gate on every address a read is sent on to, not only the
    first: whoever answers a redirect chooses where the next request goes."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        motivo = _motivo_de_destino(newurl)
        if motivo:
            fp.close()
            raise InstruccionesError(f"it redirects to a refused address: {motivo}")
        nueva = super().redirect_request(req, fp, code, msg, headers, newurl)
        if nueva is not None:
            # urllib copies it from the request before, and this hop may not go
            # through that proxy. The proxy handler adds it again when it does.
            nueva.remove_header("Proxy-authorization")
        return nueva


def _no_leida(url: str, motivo: object) -> str:
    return f"(the instruction at {url} cannot be read: {motivo})"


def _texto_de_url(url: str) -> str:
    """The answer of an address, or the reason it could not be read.

    The whole read, resolutions and redirects included, has `TIMEOUT_S` seconds
    (`web.guarded.run_within`): a server that drips does not park the start of a
    conversation.
    """
    try:
        return guarded.run_within(
            TIMEOUT_S, lambda plazo: _leer_url(url, plazo), name="instruccion"
        )
    except guarded.DeadlineReached:
        return _no_leida(url, f"deadline reached ({TIMEOUT_S:g} s)")


def _leer_url(url: str, plazo: guarded.Deadline) -> str:
    """One read of an address inside its deadline.

    No request is made to an address `motivo_de_url` refuses, to one it redirects
    to that the gate refuses, or to a refused address the name resolves to when
    connecting (`web.guarded`). The request carries no key, no cookie and no
    `Authorization` of anyone: an instruction reads a page, it does not act as the
    user anywhere.
    """
    motivo = motivo_de_url(url)
    if motivo:
        return _no_leida(url, motivo)
    peticion = urllib.request.Request(url, headers={"Accept": "text/plain, */*"})
    try:
        abridor = guarded.opener(_PuertaEnCadaSalto, deadline=plazo)
        restante = max(plazo.restante(), sonda._TIMEOUT_MINIMO_S)
        with abridor.open(peticion, timeout=restante) as respuesta:
            crudo = sonda._leer_acotado(respuesta, TOPE_RESPUESTA, plazo)
    except urllib.error.HTTPError as e:
        e.close()  # it holds the response of the server open
        return _no_leida(url, e)
    except Exception as e:  # URLError, socket.timeout, ValueError
        return _no_leida(url, e)
    texto = crudo[:TOPE_RESPUESTA].decode("utf-8", errors="replace")
    if len(crudo) > TOPE_RESPUESTA:
        texto += "\n[cut at the size cap of an instruction]"
    return texto.strip()


def texto_de(instruccion: Instruccion, base: Path) -> str:
    """What one instruction contributes to the header, as text.

    A URL is read only after `motivo_de_url` has accepted it (`_texto_de_url`); the
    refusal travels in place of the content, and it names the instruction's own
    reason so the prompt says why a block is missing instead of silently dropping
    it.
    """
    if instruccion.forma == URL:
        return _texto_de_url(instruccion.objetivo)
    if instruccion.forma != GLOB:
        return instruccion.texto
    if not instruccion.objetivo:
        return instruccion.texto
    rutas = leer_globs(base, instruccion.objetivo)
    if not rutas:
        return f"(the glob {instruccion.objetivo} names no file)"
    trozos = [_texto_de_fichero(ruta) for ruta in rutas]
    return "\n\n".join(trozos)


def encabezado(cwd: str | Path | None) -> str:
    """The instructions of a project as the header that is prepended to a prompt.

    Empty when there is nothing declared or nothing can be read. It never raises
    for a missing file, and a refusal —a URL the destination gate refuses, a path
    that is not one— travels in the text: an instruction that cannot be read is
    said, not swallowed.
    """
    base = Path(cwd) if cwd else None
    if base is None:
        return ""
    try:
        instrucciones = declaradas(cwd)
    except InstruccionesError:
        # `declaradas` translates `InstruccionInvalida` into this one, so an invalid
        # declaration arrives as a reason and not as a domain exception: there is
        # nothing else to catch here.
        return ""
    partes = []
    for instruccion in instrucciones:
        cuerpo = texto_de(instruccion, base)
        if not cuerpo.strip():
            continue
        etiqueta = instruccion.nota or instruccion.objetivo or instruccion.forma
        partes.append(f"--- instrucción {etiqueta} ---\n{cuerpo}")
    if not partes:
        return ""
    return "Instrucciones del proyecto:\n" + "\n".join(partes) + "\n\n"


def comprobar(cwd: str | Path | None) -> dict[str, Any]:
    """What the declarations say, for whoever needs to see them laid out.

    It answers the shapes, the files a glob resolves to and why a URL would be
    refused, so a project can be checked without running anything: the same reading
    `encabezado` does, laid out instead of joined.
    """
    base = Path(cwd) if cwd else None
    instrucciones = declaradas(cwd)
    filas = []
    for instruccion in instrucciones:
        fila: dict[str, Any] = {
            "forma": instruccion.forma,
            "objetivo": instruccion.objetivo,
            "nota": instruccion.nota,
        }
        if instruccion.forma == URL:
            fila["motivo"] = motivo_de_url(instruccion.objetivo)
        elif instruccion.forma == GLOB and base is not None:
            fila["ficheros"] = [str(p) for p in leer_globs(base, instruccion.objetivo)]
        filas.append(fila)
    return {"declaradas": filas, "cwd": str(base) if base else ""}
