"""Reading a page from the web: URL -> text, with a deadline and a size cap (P-117).

Layer: infrastructure. This is the HTTP client of the web surface, the one the
agent's `webfetch` tool uses (`agent_server/webfetch_tool.py`). It is not a
second client of anything: it does the GET that the brain probe does, over a URL
the model chooses, and it reuses what that probe already decided:

- **where it may go**: `brain_health.destinos.motivo_de_bloqueo_web`. One place
  decides to which addresses an outgoing request may go (P-055, P-083). The web
  goes to public addresses only: what listens on this machine or on the user's
  network —the project's database, the router— is not the web, and only the
  user's own list opens it. The connection applies the same judgement to the
  address it is about to reach (`web.guarded`).
- **the deadline and the size cap**: the wall deadline of `web.guarded`
  (`run_within`), which cuts the sockets it opened. A socket timeout is per read
  and a server that drips one byte every few seconds never trips it; the deadline
  is for the whole read, the gate's own resolution and the connection included.
  The read itself is bounded at `max_bytes` (one byte more, which is what betrays
  the truncation). The deadline builds on the pieces of `brain_health.sonda`
  (P-081: `_Plazo`, `_leer_acotado`, `_describir`).
- **no credentials in the request**: no `Authorization` header, no cookie, no key
  of the environment. The tool reads pages the user pointed at; nothing of the
  product's own belongs in a request to a third party.

Redirects are not followed, as in the probe: a redirect hands the request to
whoever the destination says, and the destination was validated before, not
after.
"""

import http.client
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser

from multiagentg.domain.private_destinations import NOTHING, PrivateDestinations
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


def _get(
    url: str,
    form: str,
    cap: int,
    deadline: guarded.Deadline,
    allowed: PrivateDestinations,
) -> Page:
    """The gate, the GET and what it answered, all inside the deadline."""
    motivo = destinos.motivo_de_bloqueo_web(url, allowed)
    if motivo:
        raise FetchError(motivo)
    request = urllib.request.Request(url, headers=HEADERS)
    try:
        open_with = guarded.opener(
            sonda._SinRedirecciones, deadline=deadline, allowed=allowed
        ).open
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
        cause = getattr(exc, "reason", None)
        if isinstance(cause, guarded.RefusedDestination):
            raise FetchError(str(cause)) from exc
        # `_describir` phrases a timeout in Spanish because it is the probe's
        # own message; the tool speaks English, so its reason is translated
        # here rather than reformulated in the probe.
        reason = sonda._describir(exc)
        if isinstance(exc, TimeoutError):
            reason = "deadline reached"
        elif isinstance(cause, TimeoutError):
            # urllib wraps it; with the budget spent, `run_within` says so.
            reason = "the connection timed out"
        raise FetchError(f"the page did not answer: {reason}") from exc
    return Page(
        url=url,
        status=status,
        content_type=content_type,
        text=_body(body, content_type, form, len(body) > cap),
        truncated=len(body) > cap,
    )


def read(
    url: str,
    *,
    format: str = "markdown",
    timeout_s: float = TIMEOUT_S,
    max_bytes: int = MAX_BYTES,
    allowed: PrivateDestinations = NOTHING,
) -> Page:
    """The page at `url`, or `FetchError` with why it could not be read.

    `format` is one of `FORMATS`. `timeout_s` is a wall deadline for the whole
    read and `max_bytes` the size cap: past it the answer says that it was cut.
    `allowed` is what the user opens of the private addresses
    (`agent_server.web_destinations.of_the_user`); without it none is read.
    """
    text_url = (url or "").strip()
    if not text_url:
        raise FetchError("the page URL is missing")
    scheme = _scheme(text_url)
    if scheme not in sonda.ESQUEMAS_PERMITIDOS:
        raise FetchError(
            f"unsupported scheme (only http or https): {scheme or 'no scheme'}"
        )
    form = (format or "").strip().lower() or "markdown"
    if form not in FORMATS:
        raise FetchError(
            f"unsupported format ({format!r}): use one of {', '.join(FORMATS)}"
        )
    cap = max(1, int(max_bytes))
    seconds = max(float(timeout_s), _MIN_TIMEOUT_S)
    try:
        return guarded.run_within(
            seconds,
            lambda deadline: _get(text_url, form, cap, deadline, allowed),
            name=TOOL_NAME,
        )
    except guarded.DeadlineReached:
        raise FetchError(
            f"the page did not answer: deadline reached ({seconds:g} s)"
        ) from None
