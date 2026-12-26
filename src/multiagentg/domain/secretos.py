"""Whether a text carries a credential: the rule a memory never breaks (P-121).

Engram holds what has to survive sessions —the decisions, the discoveries, the
conventions— and the owner's rule is absolute, not a wish: a memory never
contains a token, a key or a path with credentials. The store is outside the
product and the product cannot clean it afterwards, so the text is read BEFORE
anything is written.

That rule is pure text analysis: no disk, no network, no clock. It lives here,
with the other rules that decide without touching anything, and it has exactly
two callers — the Engram adapter before saving (`infrastructure/engram`) and
the execution gate before an MCP memory write reaches the server
(`infrastructure/agent_server/gate_ejecucion`). One function in one place: a
second copy of these patterns would be a second rule, free to drift from this
one.

What counts as a credential, and why each shape is here:

- a provider key or token in its known shape (`sk-…`, `ghp_…`, `github_pat_…`,
  `AKIA…`, Slack's `xox…`, `glpat-…`, `AIza…`, a JWT): they are long, opaque and
  the ones that leak in a sentence nobody re-reads;
- an assignment (`api_key=…`, `token: …`, `password=…`): how a key travels when
  somebody pastes a command or a line of configuration into a memory;
- a URL with userinfo (`https://user:password@host`): a credential inside an
  address, which reads like an address;
- a path that carries credentials (`…/.env`, `…/.gitcredentials`,
  `…/oh_secret_key.bin`): the state folder's own secrets. Only a real path
  counts, never the bare name of a file type: «read the .env» names a kind of
  file, `~/.multiagentg/.env` points at the one that holds the token.

"""

import re

#: A provider key or an access token in a known shape.
CLAVE_DE_PROVEEDOR = "a provider key or token"
#: An assignment that puts a credential in a value.
ASIGNACION_DE_SECRETO = "a credential assignment"
#: An address with the credentials inside it.
URL_CON_CREDENCIALES = "a URL with credentials inside"
#: The path of a file that stores credentials.
RUTA_CON_CREDENCIALES = "a path that holds credentials"

_PATRONES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        CLAVE_DE_PROVEEDOR,
        re.compile(
            r"sk-[A-Za-z0-9_-]{12,}"
            r"|gh[pousr]_[A-Za-z0-9]{16,}"
            r"|github_pat_[A-Za-z0-9_]{20,}"
            r"|AKIA[0-9A-Z]{16}"
            r"|xox[baprs]-[A-Za-z0-9-]{10,}"
            r"|glpat-[A-Za-z0-9_-]{20,}"
            r"|AIza[0-9A-Za-z_-]{35}"
            r"|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
        ),
    ),
    (
        ASIGNACION_DE_SECRETO,
        re.compile(
            r"(?i)(?:api[_-]?key|token|secret|password|passwd|clave)"
            r"[a-z0-9_.-]*[\"']?\s*[:=]\s*[\"']?[^\s\"']{8,}"
        ),
    ),
    (
        URL_CON_CREDENCIALES,
        re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:@<>\"']+:[^/\s@<>\"']+@"),
    ),
    (
        RUTA_CON_CREDENCIALES,
        re.compile(
            r"(?i)(?:[a-z]:)?[^\s\"'`(),;|*]*[\\/]"
            r"(?:\.env|\.gitcredentials|gitcredentials|oh_secret_key(?:\.bin)?)"
            r"(?![a-z0-9])"
        ),
    ),
)


def hallazgos(texto: str) -> tuple[str, ...]:
    """The kinds of credential `texto` carries, in pattern order (empty if none).

    The answer is the kinds, not the matches: the reason a write is refused has
    to say what was seen without repeating the secret back into a message.
    """
    if not texto:
        return ()
    return tuple(nombre for nombre, patron in _PATRONES if patron.search(texto))


def contiene_secreto(texto: str) -> bool:
    """True if `texto` carries any of the credential shapes."""
    return bool(hallazgos(texto))


#: The same shapes narrowed to the secret itself, for what a person reads before
#: allowing it. The name of an assignment and the host of an address stay, and
#: nothing a shell would run is ever covered: a span stops at the first
#: character of one, and a value that starts like a path is left as it is. The
#: path of a file that stores credentials is not a secret and stays too.
_DE_UN_SECRETO = r"[A-Za-z0-9_\-./+=~!@#%^*,:]"
_ASIGNACION_A_TAPAR = re.compile(
    r"(?i)((?:api[_-]?key|token|secret|password|passwd|clave)"
    r"[a-z0-9_.-]*[\"']?\s*[:=]\s*[\"']?)(?![/.~])" + _DE_UN_SECRETO + "{8,}"
)
_CLAVE_DE_URL_A_TAPAR = re.compile(
    r"([a-z][a-z0-9+.-]*://[^/\s:@<>\"']+:)"
    + _DE_UN_SECRETO.replace("@", "")
    + "+(?=@)"
)
#: What takes the place of a covered secret.
TAPADO = "[redacted]"


def enmascarar_para_mostrar(texto: str) -> str:
    """`texto` with its credentials covered and the rest as it is."""
    texto = dict(_PATRONES)[CLAVE_DE_PROVEEDOR].sub(TAPADO, texto)
    texto = _ASIGNACION_A_TAPAR.sub(r"\1" + TAPADO, texto)
    return _CLAVE_DE_URL_A_TAPAR.sub(r"\1" + TAPADO, texto)
