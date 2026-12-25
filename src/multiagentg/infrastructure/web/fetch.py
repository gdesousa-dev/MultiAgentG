"""Reading a page from the web: URL -> text, with a deadline and a size cap (P-117).

Layer: infrastructure. This is the HTTP client of the web surface, the one the
agent's `webfetch` tool uses (`agent_server/webfetch_tool.py`). It is not a
second client of anything: it does the GET that the brain probe does, over a URL
the model chooses, and it reuses what that probe already decided:

- **where it may go**: `brain_health.destinos.motivo_de_bloqueo_web`. One place
  decides to which addresses an outgoing request may go (P-055, P-083). For the
  web the loopback is forbidden too: what listens on this machine talks to
  whoever is sitting at it, and a port left open by another application —the
  project's database— is not the web. The connection applies the same judgement
  to the address it is about to reach (`web.guarded`).
- **the deadline and the size cap**: the wall deadline of `brain_health.sonda`
  (P-081), which kills the sockets it opened. A socket timeout is per read and a
  server that drips one byte every few seconds never trips it; the deadline is
  for the whole read, resolution and connection included. The read itself is
  bounded at `max_bytes` (one byte more, which is what betrays the truncation).
  The pieces are that module's (`_Plazo`, `_leer_acotado`, `_describir`): they
  are its own, and a second copy of a deadline that has to shut sockets down is a
  second thing to keep right.
- **no credentials in the request**: no `Authorization` header, no cookie, no key
  of the environment. The tool reads pages the user pointed at; nothing of the
  product's own belongs in a request to a third party.

Redirects are not followed, as in the probe: a redirect hands the request to
whoever the destination says, and the destination was validated before, not
after.
"""

import http.client
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser

from multiagentg.infrastructure.brain_health import destinos, sonda
from multiagentg.infrastructure.web import guarded

#: The name the agent calls the tool with, and the one a rule of `permisos.toml`
#: names it by. It lives here, with the code that does the reading, so the tool
#: and the gate say the same word (P-117).
TOOL_NAME = "webfetch"

#: Wall deadline of a whole read: resolution, connection, headers and body.
TIMEOUT_S = 30.0

#: Size cap of a page. A page of 2 MiB is already a book; past that the model
#: would spend its context on markup.
MAX_BYTES = 2 * 1024 * 1024

#: What the tool answers in: the page as markdown, as plain text, or the HTML as
#: it came (for whoever wants to read the tags).
FORMATS = ("markdown", "text", "html")

#: What the request carries. Nothing that identifies anyone: no user agent with
#: the product's name, no credentials.
HEADERS = {"Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5"}

#: How long the abandoned thread is given to die once its sockets are shut down.
_THREAD_GRACE_S = 5.0

#: What the deadline is worth at the very least: with 0 or less, Python reads it
#: as "no timeout" (or refuses it).
_MIN_TIMEOUT_S = sonda._TIMEOUT_MINIMO_S

# Tags whose content is not text of the page.
_DROPPED = frozenset({"script", "style", "noscript", "template", "svg"})
# Tags that end a line.
_BLOCK = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "header",
        "footer",
        "main",
        "aside",
        "nav",
        "ul",
        "ol",
        "dl",
        "table",
        "thead",
        "tbody",
        "tr",
        "blockquote",
        "pre",
        "form",
        "figure",
        "figcaption",
        "hr",
        "address",
        "details",
        "summary",
        "title",
    }
)
# Headings, with the level that becomes the number of `#` of markdown.
_LEVELS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


class FetchError(ValueError):
    """A page could not be read: scheme, destination, network or answer."""


@dataclass(frozen=True, slots=True)
class Page:
    """What was read of a page, and what was left out of it."""

    url: str
    status: int
    content_type: str
    text: str
    truncated: bool


def _scheme(url: str) -> str:
    try:
        return urllib.parse.urlsplit(url).scheme
    except ValueError:
        return ""


def _charset(content_type: str) -> str:
    """The charset the response declares, or utf-8 when it declares none."""
    for parte in content_type.split(";")[1:]:
        clave, _, valor = parte.partition("=")
        if clave.strip().lower() == "charset" and valor.strip():
            return valor.strip().strip('"').strip("'")
    return "utf-8"


def _decode(raw: bytes, content_type: str) -> str:
    try:
        return raw.decode(_charset(content_type), errors="replace")
    except LookupError:
        # A charset that does not exist is not a reason to lose the page.
        return raw.decode("utf-8", errors="replace")


def _tidy(text: str) -> str:
    """Without the blank lines that tags leave behind."""
    lines = [line.rstrip() for line in text.splitlines()]
    out: list[str] = []
    for line in lines:
        if not line and (not out or not out[-1]):
            continue
        out.append(line)
    return "\n".join(out).strip()


class _ToText(HTMLParser):
    """HTML to readable text: blocks become lines and headings become `#`.

    It is not a renderer and does not pretend to be: it keeps the text of the
    page in order, with the structure that matters for reading it (headings, list
    items, paragraphs, links as `[text](destination)`), and drops the tags and
    what is not text (scripts, styles).
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._dropped = 0
        self._links: list[str] = []

    @property
    def text(self) -> str:
        return _tidy("".join(self._parts))

    # The names of the parameters are the ones of `HTMLParser`: it can call them
    # by keyword, and renaming them breaks the substitution the type checker
    # verifies.
    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _DROPPED:
            self._dropped += 1
            return
        if self._dropped:
            return
        if tag in _LEVELS:
            self._parts.append("\n" + "#" * _LEVELS[tag] + " ")
        elif tag == "li":
            self._parts.append("\n- ")
        elif tag == "br" or tag in _BLOCK:
            self._parts.append("\n")
        if tag == "a":
            target = dict(attrs).get("href")
            if target:
                self._links.append(target)
                self._parts.append("[")

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROPPED:
            self._dropped = max(0, self._dropped - 1)
            return
        if self._dropped:
            return
        if tag == "a" and self._links:
            self._parts.append(f"]({self._links.pop()})")
        elif tag in _LEVELS or tag in _BLOCK or tag == "li":
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._dropped:
            return
        self._parts.append(data)


def to_text(html: str) -> str:
    """The readable text of an HTML fragment (no tags, structure kept)."""
    parser = _ToText()
    parser.feed(html)
    parser.close()
    return parser.text


def _body(raw: bytes, content_type: str, form: str, truncated: bool) -> str:
    """The body in the form asked for: raw HTML, text, or markdown of it."""
    if form == "html":
        return _decode(raw, content_type)
    text = _decode(raw, content_type)
    if truncated and ">" in text:
        # A page cut in half ends in the middle of a tag: that half is not text.
        text = text[: text.rfind(">") + 1]
    if "html" not in content_type.lower() and "<" not in text[:512]:
        return text.strip()
    return to_text(text)


def _status_reason(status: int) -> str:
    if 300 <= status < 400:
        return (
            f"the page answered {status} and redirects are not followed: "
            "give the final address"
        )
    return f"the page answered {status}: there is nothing to read"


def _get(url: str, form: str, cap: int, deadline: sonda._Plazo) -> Page:
    """The GET and what it answered, inside the deadline."""
    request = urllib.request.Request(url, headers=HEADERS)
    try:
        open_with = guarded.opener(sonda._SinRedirecciones, deadline=deadline).open
        with open_with(
            request, timeout=max(deadline.restante(), _MIN_TIMEOUT_S)
        ) as response:
            status = int(response.status)
            content_type = str(response.headers.get("Content-Type", "") or "")
            body = sonda._leer_acotado(response, cap, deadline)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise FetchError(_status_reason(int(exc.code))) from exc
    except (OSError, http.client.HTTPException, ValueError) as exc:
        refused = getattr(exc, "reason", None)
        if isinstance(refused, guarded.RefusedDestination):
            raise FetchError(str(refused)) from exc
        # `_describir` phrases a timeout in Spanish because it is the probe's
        # own message; the tool speaks English, so its reason is translated
        # here rather than reformulated in the probe.
        reason = sonda._describir(exc)
        if isinstance(exc, TimeoutError):
            reason = "deadline reached"
        raise FetchError(f"the page did not answer: {reason}") from exc
    return Page(
        url=url,
        status=status,
        content_type=content_type,
        text=_body(body, content_type, form, len(body) > cap),
        truncated=len(body) > cap,
    )


def _read(
    url: str, form: str, cap: int, seconds: float, deadline: sonda._Plazo
) -> Page:
    """The read in a thread the deadline can abandon: the resolution of a name
    has no timeout of its own and a DNS that does not answer would leave the
    agent's turn hanging (the same seam `SondaHttp.probar` uses)."""
    outcome: list[Page | Exception] = []

    def work() -> None:
        try:
            outcome.append(_get(url, form, cap, deadline))
        except Exception as exc:
            outcome.append(exc)

    thread = threading.Thread(target=work, name=TOOL_NAME, daemon=True)
    thread.start()
    thread.join(seconds + _MIN_TIMEOUT_S)
    if thread.is_alive():
        deadline.cortar()
        thread.join(_THREAD_GRACE_S)
        raise FetchError(f"the page did not answer: deadline reached ({seconds:g} s)")
    if not outcome:
        raise FetchError("the read ended without anything")
    result = outcome[0]
    if isinstance(result, Exception):
        raise result
    return result


def read(
    url: str,
    *,
    format: str = "markdown",
    timeout_s: float = TIMEOUT_S,
    max_bytes: int = MAX_BYTES,
) -> Page:
    """The page at `url`, or `FetchError` with why it could not be read.

    `format` is one of `FORMATS`. `timeout_s` is a wall deadline for the whole
    read and `max_bytes` the size cap: past it the answer says that it was cut.
    """
    text_url = (url or "").strip()
    if not text_url:
        raise FetchError("the page URL is missing")
    scheme = _scheme(text_url)
    if scheme not in sonda.ESQUEMAS_PERMITIDOS:
        raise FetchError(
            f"unsupported scheme (only http or https): {scheme or 'no scheme'}"
        )
    motivo = destinos.motivo_de_bloqueo_web(text_url)
    if motivo:
        raise FetchError(motivo)
    form = (format or "").strip().lower() or "markdown"
    if form not in FORMATS:
        raise FetchError(
            f"unsupported format ({format!r}): use one of {', '.join(FORMATS)}"
        )
    cap = max(1, int(max_bytes))
    seconds = max(float(timeout_s), _MIN_TIMEOUT_S)
    return _read(text_url, form, cap, seconds, sonda._Plazo(seconds))
