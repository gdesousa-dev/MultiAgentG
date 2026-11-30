"""The door a permissioned key comes in through (B-35).

Layer: infrastructure, and pure about what it decides: it answers from a
credential, a path, a method and two hosts, so the mount's two checks --the
ASGI middleware that runs before the body and the check inside the handler--
make the same decision without a server, and so do the tests.

What this door does NOT do is build a second family of rules. The credential
is read the way the approval credential is read (`infrastructure/api/aprobacion
.credential`), the loopback rule is the one this product already has
(`infrastructure/api/security.require_loopback_admin`, P-059), the refusal is a
`SecurityError` with the status the gate already answers, and the comparison
is over fingerprints in constant time (`domain.clave_api.huella_de`). What is
new is the question the row asks: does THIS credential cover THIS route and
THIS method, is it alive, and does it still have money -- which is not this
module's question, because the one accounting is `uso_v1.UsoV1` (B-34, B-36).

Three answers, and only three:

- ``None``: the credential does not carry the mark of a key of this product,
  so it is not this door's business and the caller keeps its own decision.
- the key: it is alive, it covers this route and this method, and the request
  goes ahead attributed to it.
- a `SecurityError`: 401 when the credential is not a live key of this product
  --unknown, revoked or expired, all the same answer, so a revoked key is
  indistinguishable from one that never existed-- and 403 when the key is alive
  but the route or the method is outside its scope, which is a refusal for
  scope and not a wrong token.

The registry is read here, at request time, once per check. That is the whole
of the "revocation takes effect at once" property: there is no cached copy of
who is alive to invalidate, no restart that has to happen first, and no second
place where a key's life is remembered.
"""

from multiagentg.domain.clave_api import ClaveApi, es_de_esta_casa
from multiagentg.infrastructure.api.security import (
    SecurityError,
    require_loopback_admin,
)
from multiagentg.infrastructure.cerebros import claves_api

#: What a key that does not cover a route or a method is answered with. It
#: names the key's own scope, never its value.
SCOPE_MESSAGE = "this key's scope does not cover this route or method"

#: What a credential that is not a live key of this product is answered with:
#: the same answer a wrong token gets, so a revoked key cannot be told apart
#: from one that never existed.
INVALIDO = "Invalid token"


def autorizar(
    cabeceras,
    cliente: str | None,
    ruta: str,
    metodo: str,
    presented: str | None,
    estado=None,
) -> ClaveApi | None:
    """The permissioned key that authorizes this request, or None.

    `cabeceras` carries the Host and Origin the loopback rule needs; `cliente`
    is the client's address; `ruta` and `metodo` are what the key is measured
    against; `presented` is the credential the request presents, already read
    by the caller. `estado` is the state folder to read the registry from, and
    None means the product's own.

    None is the interesting answer: it means "this is not one of our keys", and
    the caller then decides with the rules it already had --the session token
    and the approval credential. A `SecurityError` means the credential IS one
    of ours and the answer is a refusal.
    """
    if not es_de_esta_casa(presented):
        return None
    require_loopback_admin(
        cliente,
        cabeceras.get("host") if cabeceras is not None else None,
        cabeceras.get("origin") if cabeceras is not None else None,
    )
    clave = claves_api.resolver(estado, str(presented))
    if clave is None:
        raise SecurityError(401, INVALIDO)
    if not clave.vigente():
        raise SecurityError(401, _muerta(clave))
    if not clave.permite(ruta, metodo):
        raise SecurityError(403, SCOPE_MESSAGE)
    return clave


def _muerta(clave: ClaveApi) -> str:
    """Why a key that is not alive is not alive: revoked, or its date passed."""
    if clave.revocada:
        return f"this key was revoked ({clave.nombre!r})"
    if clave.caduca_en is not None:
        return f"this key expired ({clave.nombre!r})"
    return INVALIDO


__all__ = ["INVALIDO", "SCOPE_MESSAGE", "ClaveApi", "autorizar"]
