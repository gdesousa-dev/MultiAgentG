"""One permissioned API key: what it may do, until when, and how much (B-35).

Pure data and pure rules: no disk, no gate, no clock. The registry that holds
the keys and the gate that admits them are infrastructure's business
(`infrastructure/cerebros/claves_api` and the mount's own credential check);
what a key IS --its name, its scope, the routes it covers, its expiry, its cap
and the fingerprint a request is matched against-- is decided here, once.

The parity row this row of the audit covers is the private token channel: the
session token travels once, on a pipe, from whoever launches the server
(`infrastructure/canal_token.py`), and no client is handed a copy of it. A key
is not a second session token and never a copy of it: it is a credential of
strictly smaller scope than the session token, minted by the owner, that dies
alone --by revocation or by date-- without touching the session token, the
channel or the server that issued them.

Two scopes, one per thing the row asks for:

- ``read-only``: every route this server has, and only the methods that read.
  It cannot write anywhere, which is the whole point of it.
- ``restricted``: only the routes it names, and only the methods it names
  there. A restricted key does what its restriction says and nothing else, so
  the restriction has to be written down: a restricted key with no route
  covers nothing and cannot be created.

What is NOT here: the value of the key. The registry keeps the fingerprint
(`huella_de`, SHA-256 over the value) and nothing else, so the file that holds
the keys holds no key material, no argument ever carries one, and a request is
matched against a fingerprint in constant time. The value exists once: in the
answer that minted it, for whoever created it to hand to a client.

The cap is money per calendar month, and it is not counted here: the one
accounting is `infrastructure.agent_server.uso_v1.UsoV1`, the same one the
monthly budget of the three levels already uses (B-34, B-36). This model only
declares the number, and who the identity it bounds is --the key's name--,
which is what makes a per-key cap a per-key bucket rather than a second
account.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime

#: The mark every key of this product carries. It is public on purpose: it is
#: what lets the gate and the log filter recognise a key without holding one,
#: and what keeps a stray credential from being read as a key of this house.
PREFIJO = "magpk_"

#: The random part of a key, in bytes: 256 bits, the same order as the session
#: token this product mints (`secrets.token_urlsafe(32)`).
BYTES_DE_CLAVE = 32

#: The scope that reads everywhere and writes nowhere.
SOLO_LECTURA = "read-only"
#: The scope that does only what its own restriction names.
RESTRINGIDO = "restricted"

#: The two scopes, in the order the guide explains them.
SCOPES = (SOLO_LECTURA, RESTRINGIDO)

#: The methods that read. A read-only key admits these and nothing else.
METODOS_DE_LECTURA = frozenset({"GET", "HEAD", "OPTIONS"})

#: A key name: the shape a brain profile name has (`domain.brain.PROFILE_NAME`),
#: because a key is one more named thing in the state folder.
NOMBRE = re.compile(r"[a-z0-9_-]{1,48}")


class ClaveApiError(ValueError):
    """A key that cannot exist, or a registry that cannot be read.

    One error for the whole feature --a malformed name, a scope that does not
    exist, a restricted key with no route, a corrupt registry file-- because
    every one of them means the same thing to whoever asks: this key cannot be
    used as asked.
    """


def acunar() -> str:
    """A fresh key value. It is the only moment the value exists."""
    return PREFIJO + secrets.token_urlsafe(BYTES_DE_CLAVE)


def es_de_esta_casa(valor: object) -> bool:
    """True when `valor` carries the mark of a key of this product."""
    return isinstance(valor, str) and valor.startswith(PREFIJO)


def huella_de(valor: str) -> str:
    """The fingerprint a key is matched against: SHA-256, hex, 64 characters.

    Not a secret and not reversible: it is what the registry stores instead of
    the value, so the file with the keys holds no key material, and it is what
    a presented credential is compared against --fingerprint against
    fingerprint, so the comparison never touches the value the client sent.
    """
    return hashlib.sha256(valor.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ClaveApi:
    """One permissioned key, without its value.

    `nombre` identifies the key in the registry and in the money it spends.
    `huella` is `huella_de` of its value, the only trace of it that exists.
    `scope` is one of `SCOPES`. `rutas` are the path prefixes a restricted key
    covers --a route is covered when the path equals it or starts with it
    followed by `/`-- and `metodos` the methods admitted there, the reading
    ones by default. `monthly_usd` is the cap of the money this key may spend
    in one UTC month, or None for no cap of its own. `caduca_en` is the instant
    after which the key is dead, or None for a key that does not expire.
    `revocada` is the revocation, which takes effect on the next request: the
    registry is read per request, so there is nothing to refresh.
    """

    nombre: str
    huella: str
    scope: str = SOLO_LECTURA
    rutas: tuple[str, ...] = ()
    metodos: frozenset[str] = METODOS_DE_LECTURA
    monthly_usd: float | None = None
    caduca_en: datetime | None = None
    revocada: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.nombre, str) or NOMBRE.fullmatch(self.nombre) is None:
            raise ClaveApiError(
                f"nombre de clave no válido: {self.nombre!r} (a-z, 0-9, _ o -, máx 48)"
            )
        if not isinstance(self.huella, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.huella
        ):
            raise ClaveApiError(f"huella no válida: {self.huella!r} (SHA-256 en hex)")
        if self.scope not in SCOPES:
            raise ClaveApiError(
                f"ámbito {self.scope!r} no válido (esperado uno de {', '.join(SCOPES)})"
            )
        rutas = tuple(self.rutas) if self.rutas else ()
        if any((not isinstance(r, str) or not r.startswith("/")) for r in rutas):
            raise ClaveApiError(
                "las rutas de un ámbito restringido son prefijos de ruta que "
                f"empiezan por /: {rutas!r}"
            )
        if self.scope == RESTRINGIDO and not rutas:
            raise ClaveApiError(
                "un ámbito restringido necesita al menos una ruta: sin ellas no "
                "cubre nada, y una clave que no cubre nada no se crea"
            )
        metodos = frozenset(self.metodos) if self.metodos else METODOS_DE_LECTURA
        if any((not isinstance(m, str) or not m) for m in metodos):
            raise ClaveApiError(f"métodos no válidos: {sorted(metodos)!r}")
        if self.scope == SOLO_LECTURA:
            # Solo lectura es la regla, no una configuración: los métodos que
            # declare se ignoran en favor de los que leen.
            metodos = METODOS_DE_LECTURA
        object.__setattr__(self, "rutas", rutas)
        object.__setattr__(self, "metodos", metodos)
        if self.monthly_usd is not None:
            if isinstance(self.monthly_usd, bool) or not isinstance(
                self.monthly_usd, int | float
            ):
                raise ClaveApiError("el presupuesto de una clave es un número")
            if self.monthly_usd < 0:
                raise ClaveApiError("el presupuesto de una clave no puede ser negativo")
            object.__setattr__(self, "monthly_usd", float(self.monthly_usd))
        if self.caduca_en is not None and not isinstance(self.caduca_en, datetime):
            raise ClaveApiError(
                f"la caducidad de una clave es una fecha: {self.caduca_en!r}"
            )

    def permite(self, ruta: str, metodo: str) -> bool:
        """Does this key cover `metodo` on `ruta`?

        The one decision the scopes are made of, and the one the gate asks per
        request. A read-only key reads anywhere. A restricted key covers the
        routes it names, with the methods it names there --the reading ones
        when it names none-- and covers nothing outside them.
        """
        if self.scope == SOLO_LECTURA:
            return metodo.strip().upper() in self.metodos
        if not self._cubre(ruta):
            return False
        return metodo.strip().upper() in self.metodos

    def _cubre(self, ruta: str) -> bool:
        """Is `ruta` inside the routes this key names?"""
        ruta = (ruta or "").rstrip("/") or "/"
        return any(
            ruta == prefijo.rstrip("/") or ruta.startswith(prefijo.rstrip("/") + "/")
            for prefijo in self.rutas
        )

    def vigente(self, ahora: datetime | None = None) -> bool:
        """Is this key alive at `ahora`?

        Revocation and expiry are the same answer, and both are read at
        request time from the registry: a revoked key is dead on the next
        request, not on the next restart. A key with no `caduca_en` does not
        expire; one that has it dies at that instant, in UTC.
        """
        if self.revocada:
            return False
        if self.caduca_en is None:
            return True
        return _utc(ahora or datetime.now(UTC)) < _utc(self.caduca_en)

    def dinero_declarado(self) -> bool:
        """True when this key declares a cap of its own (None means no cap)."""
        return self.monthly_usd is not None


def _utc(instante: datetime) -> datetime:
    """`instante` as an aware UTC instant: a naive date is read as UTC."""
    return instante.replace(tzinfo=UTC) if instante.tzinfo is None else instante
