"""Bóveda local: maestra (PBKDF2+Fernet) + secretos cifrados en reposo."""

import base64
import json
import os
from pathlib import Path

ITERACIONES = 600_000


class BovedaError(ValueError):
    """Maestra mala, bóveda corrupta o nombre inválido."""


def _rutas(state_dir):
    base = Path(state_dir)
    return base / "boveda.toml", base / "secretos.enc"


def _escribir_atomico(ruta: Path, datos: bytes) -> None:
    """Escribe a un temporal contiguo y lo mueve encima: sin ficheros a medias."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    try:
        temporal.write_bytes(datos)
        os.replace(temporal, ruta)
    except BaseException:
        temporal.unlink(missing_ok=True)
        raise


def existe(state_dir) -> bool:
    """Hay bóveda creada (maestra definida)."""
    meta, _datos = _rutas(state_dir)
    return meta.is_file()


def _derivar(password: str, sal: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(), length=32, salt=sal, iterations=ITERACIONES
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def _fernet(clave: bytes):
    from cryptography.fernet import Fernet

    return Fernet(clave)


def crear_maestra(state_dir, password: str) -> None:
    """Primera vez: guarda sal + testigo cifrado. No pisa si existe."""
    import tomlkit

    meta, _datos = _rutas(state_dir)
    if meta.is_file():
        raise BovedaError("la bóveda ya existe: usa rotar_clave")
    if not isinstance(password, str) or len(password) < 8:
        raise BovedaError("maestra de al menos 8 caracteres")
    sal = os.urandom(16)
    clave = _derivar(password, sal)
    doc = tomlkit.document()
    doc["sal"] = sal.hex()
    doc["testigo"] = _fernet(clave).encrypt(b"mag-boveda-ok").decode("ascii")
    _escribir_atomico(meta, tomlkit.dumps(doc).encode("utf-8"))


def desbloquear(state_dir, password: str) -> bytes:
    """Verifica la maestra y devuelve la clave (solo memoria)."""
    import tomlkit

    meta, _datos = _rutas(state_dir)
    try:
        doc = tomlkit.parse(meta.read_text(encoding="utf-8"))
        sal = bytes.fromhex(str(doc["sal"]))
        testigo = str(doc["testigo"]).encode("ascii")
    except (OSError, ValueError, KeyError) as exc:
        raise BovedaError(f"bóveda ilegible: {exc}") from exc
    clave = _derivar(password or "", sal)
    try:
        correcta = _fernet(clave).decrypt(testigo) == b"mag-boveda-ok"
    except Exception as exc:
        raise BovedaError("maestra incorrecta") from exc
    if not correcta:
        raise BovedaError("maestra incorrecta")
    return clave


def _leer_todo(state_dir, clave: bytes) -> dict:
    _meta, datos = _rutas(state_dir)
    try:
        crudo = datos.read_bytes()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise BovedaError(f"secretos ilegibles: {exc}") from exc
    try:
        decodificado = _fernet(clave).decrypt(crudo).decode("utf-8")
        valor = json.loads(decodificado)
    except Exception as exc:
        raise BovedaError(f"secretos ilegibles: {exc}") from exc
    return valor if isinstance(valor, dict) else {}


def _guardar_todo(state_dir, clave: bytes, secretos: dict) -> None:
    _meta, datos = _rutas(state_dir)
    _escribir_atomico(
        datos, _fernet(clave).encrypt(json.dumps(secretos).encode("utf-8"))
    )


def guardar(state_dir, clave: bytes, nombre: str, valor: str) -> None:
    """Guarda un secreto (el nombre viaja en claro, el valor no)."""
    if not nombre or not isinstance(nombre, str):
        raise BovedaError("nombre inválido")
    secretos = _leer_todo(state_dir, clave)
    secretos[nombre] = valor
    _guardar_todo(state_dir, clave, secretos)


def leer(state_dir, clave: bytes, nombre: str):
    return _leer_todo(state_dir, clave).get(nombre)


def nombres(state_dir, clave: bytes) -> list:
    return sorted(_leer_todo(state_dir, clave))


def borrar(state_dir, clave: bytes, nombre: str) -> None:
    secretos = _leer_todo(state_dir, clave)
    secretos.pop(nombre, None)
    _guardar_todo(state_dir, clave, secretos)


def rotar_clave(state_dir, anterior: str, nueva: str) -> bytes:
    """Cambia la maestra re-cifrando testigo y secretos."""
    clave_vieja = desbloquear(state_dir, anterior)
    secretos = _leer_todo(state_dir, clave_vieja)
    import tomlkit

    meta, _datos = _rutas(state_dir)
    if not isinstance(nueva, str) or len(nueva) < 8:
        raise BovedaError("maestra de al menos 8 caracteres")
    sal = os.urandom(16)
    clave_nueva = _derivar(nueva, sal)
    doc = tomlkit.document()
    doc["sal"] = sal.hex()
    doc["testigo"] = _fernet(clave_nueva).encrypt(b"mag-boveda-ok").decode("ascii")
    _escribir_atomico(meta, tomlkit.dumps(doc).encode("utf-8"))
    _guardar_todo(state_dir, clave_nueva, secretos)
    return clave_nueva
