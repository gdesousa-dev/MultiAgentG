"""The registry of the permissioned keys (B-35).

Layer: infrastructure. The registry lives in `claves.toml` of the state folder
--the same folder `cuentas.toml` (B-09) lives in, with the same reader and
writer shape-- and what it holds of each key is `domain.clave_api.ClaveApi`:
its name, its scope, its routes, its cap, its expiry, its revocation and the
FINGERPRINT of its value. The value is not here, is not in any other file of
the state folder and is not in any argument or log: it exists once, in the
answer of `crear`, for whoever created the key to hand to a client.

What each operation does:

- `crear` mints a value (`domain.clave_api.acunar`), keeps its fingerprint and
  answers the value ONCE. Creating is the only operation that knows it.
- `listar` answers the keys without their values, which do not exist to answer.
- `revocar` marks a key as revoked. It is a write of one field, which is why
  revocation takes effect on the next request and not on the next restart: the
  registry is read per request (`resolver`), so there is no cached copy of the
  answer to invalidate and no restart that has to happen first.
- `resolver` answers the key a presented value belongs to, or None. It is the
  read the gate makes per request, and it compares fingerprints in constant
  time.

No second registry and no second path to the disk: the file is one, in the
state folder, and nothing here reads or writes a credential. The money a key
may spend is not counted here either --the one accounting is
`infrastructure.agent_server.uso_v1.UsoV1` (B-34, B-36)--; what this module
holds is the number the key declares and the name its money is attributed to.
"""

import logging
import secrets
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from multiagentg.domain.clave_api import (
    SOLO_LECTURA,
    ClaveApi,
    ClaveApiError,
    acunar,
    huella_de,
)
from multiagentg.infrastructure import doctor

log = logging.getLogger(__name__)

#: The registry file, in the state folder, next to `cuentas.toml`. The keys
#: live under one `[claves.<nombre>]` table each.
CLAVES_FILENAME = "claves.toml"

#: The table every key lives under.
TABLA = "claves"

#: The keys one key's table accepts. An unknown key is ignored, as the other
#: readers of the state folder's files behave.
CAMPOS = ("scope", "rutas", "metodos", "monthly_usd", "caduca_en", "revocada")


def _estado(state_dir: Path | None) -> Path:
    return Path(state_dir) if state_dir is not None else doctor.default_state_dir()


def _ruta(state_dir: Path | None) -> Path:
    return _estado(state_dir) / CLAVES_FILENAME


def crear(
    estado: Path | None,
    nombre: str,
    scope: str = SOLO_LECTURA,
    *,
    rutas: tuple[str, ...] | list[str] = (),
    metodos: tuple[str, ...] | list[str] = (),
    monthly_usd: float | None = None,
    caduca_en: datetime | str | None = None,
) -> str:
    """Create the key `nombre` and answer its value, once.

    The value never reaches the registry: what is written is its fingerprint
    (`domain.clave_api.huella_de`) with the rest of the declaration. A name
    that already exists is refused rather than replaced --replacing would kill
    the previous key silently, and a key that dies is revoked, not overwritten.
    """
    valor = acunar()
    clave = ClaveApi(
        nombre=nombre,
        huella=huella_de(valor),
        scope=scope,
        rutas=tuple(rutas),
        metodos=frozenset(str(m).upper() for m in metodos),
        monthly_usd=monthly_usd,
        caduca_en=_fecha(caduca_en),
    )
    doc = _documento(estado)
    if nombre in doc[TABLA]:
        raise ClaveApiError(
            f"la clave {nombre!r} ya existe: revócala antes de crear otra con el "
            "mismo nombre"
        )
    doc[TABLA][nombre] = _fila(clave)
    _guardar(_ruta(estado), doc)
    return valor


def revocar(estado: Path | None, nombre: str) -> bool:
    """Revoke the key `nombre`. `False` when there is no such key.

    One field written, read at request time, so the next request is refused:
    nothing has to restart and nothing has to be invalidated anywhere else.
    """
    doc = _documento(estado)
    fila = doc.get(TABLA, {}).get(nombre)
    if fila is None:
        return False
    fila["revocada"] = True
    _guardar(_ruta(estado), doc)
    return True


def listar(estado: Path | None = None) -> list[ClaveApi]:
    """The keys of this state folder, without their values.

    A registry that cannot be read answers no keys and says so in the log: a
    hand-edited file must not stop the server from starting, exactly as
    `presupuesto.section_of_file` reads its own two layers.
    """
    return list(_leer(estado).values())


def resolver(estado: Path | None, valor: str) -> ClaveApi | None:
    """The key `valor` belongs to, or None when it belongs to none.

    This is the read the gate makes per request, and it is what makes
    revocation immediate: no cache, no copy in memory of who is alive. The
    comparison is over fingerprints, in constant time, and it does not stop at
    the first difference.
    """
    if not valor:
        return None
    huella = huella_de(valor)
    for clave in _leer(estado).values():
        if _igual(clave.huella, huella):
            return clave
    return None


def _leer(estado: Path | None) -> dict[str, ClaveApi]:
    """The keys the registry file holds, ignoring the ones that cannot be read.

    A file that is missing, unreadable, not TOML or not a table contributes no
    keys: the product starts with no permissioned key rather than refusing to
    start, which is the same rule `presupuesto.section_of_file` follows.
    """
    ruta = _ruta(estado)
    try:
        texto = ruta.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        log.warning("%s no se puede leer (%s): no hay claves en vigor", ruta, exc)
        return {}
    try:
        documento = tomllib.loads(texto)
    except (ValueError, tomllib.TOMLDecodeError) as exc:
        log.warning("%s corrupto (%s): no hay claves en vigor", ruta, exc)
        return {}
    bloque = documento.get(TABLA)
    if bloque is None:
        return {}
    if not isinstance(bloque, dict):
        log.warning("%s: [%s] no es una tabla: no hay claves en vigor", ruta, TABLA)
        return {}
    claves: dict[str, ClaveApi] = {}
    for nombre, fila in bloque.items():
        try:
            claves[nombre] = _clave(nombre, fila)
        except ClaveApiError as exc:
            log.warning("%s: la clave %r se ignora (%s)", ruta, nombre, exc)
    return claves


def _clave(nombre: str, fila: object) -> ClaveApi:
    if not isinstance(fila, dict):
        raise ClaveApiError("la entrada no es una tabla")
    desconocidos = sorted(set(fila) - set(CAMPOS) - {"huella"})
    if desconocidos:
        log.warning(
            "%s: campos ignorados en %r: %s", CLAVES_FILENAME, nombre, desconocidos
        )
    huella = str(fila.get("huella", ""))
    if not huella:
        raise ClaveApiError("no hay huella: el valor no se guarda, su huella sí")
    return ClaveApi(
        nombre=nombre,
        huella=huella,
        scope=str(fila.get("scope", SOLO_LECTURA)),
        rutas=tuple(str(r) for r in _lista(fila.get("rutas"))),
        metodos=frozenset(str(m).upper() for m in _lista(fila.get("metodos"))),
        monthly_usd=_numero(fila.get("monthly_usd")),
        caduca_en=_fecha(fila.get("caduca_en")),
        revocada=bool(fila.get("revocada", False)),
    )


def _lista(valor: object) -> list[str]:
    if valor is None:
        return []
    if isinstance(valor, str):
        return [valor]
    if isinstance(valor, list | tuple):
        return [str(v) for v in valor]
    raise ClaveApiError(f"se esperaba una lista de rutas o métodos: {valor!r}")


def _numero(valor: object) -> float | None:
    if valor is None:
        return None
    if isinstance(valor, bool) or not isinstance(valor, int | float):
        raise ClaveApiError(f"el presupuesto de una clave es un número: {valor!r}")
    return float(valor)


def _fecha(valor: object) -> datetime | None:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor if valor.tzinfo else valor.replace(tzinfo=UTC)
    texto = str(valor).strip()
    if not texto:
        return None
    try:
        leida = datetime.fromisoformat(texto)
    except ValueError as exc:
        raise ClaveApiError(f"la caducidad no es una fecha ISO: {valor!r}") from exc
    return leida if leida.tzinfo else leida.replace(tzinfo=UTC)


def _documento(estado: Path | None):
    """The registry as a tomlkit document, or a new one when there is none."""
    import tomlkit

    ruta = _ruta(estado)
    try:
        doc = tomlkit.parse(ruta.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        doc = tomlkit.document()
    except OSError as exc:
        raise ClaveApiError(f"no se puede leer {ruta}: {exc}") from exc
    except ValueError as exc:
        raise ClaveApiError(f"{ruta} no es TOML válido: {exc}") from exc
    if TABLA not in doc:
        doc[TABLA] = tomlkit.table()
    return doc


def _guardar(ruta: Path, doc) -> None:
    import tomlkit

    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(tomlkit.dumps(doc), encoding="utf-8")
    except OSError as exc:
        raise ClaveApiError(f"no se puede escribir {ruta}: {exc}") from exc


def _fila(clave: ClaveApi) -> dict[str, Any]:
    """The registry row of one key: its declaration, never its value.

    A key that declares no cap and no date writes neither: an absent key is
    the off switch, the same rule `domain.budget` follows, and TOML has no
    null to write instead.
    """
    fila: dict[str, Any] = {
        "huella": clave.huella,
        "scope": clave.scope,
        "rutas": list(clave.rutas),
        "metodos": sorted(clave.metodos),
        "revocada": clave.revocada,
    }
    if clave.monthly_usd is not None:
        fila["monthly_usd"] = clave.monthly_usd
    if clave.caduca_en is not None:
        fila["caduca_en"] = clave.caduca_en
    return fila


def _igual(uno: str, otro: str) -> bool:
    """Constant time, in bytes, over two fingerprints of the same length."""
    return secrets.compare_digest(uno.encode(), otro.encode())


__all__ = [
    "CLAVES_FILENAME",
    "ClaveApi",
    "ClaveApiError",
    "crear",
    "listar",
    "resolver",
    "revocar",
]
