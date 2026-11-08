"""La clave que cifra los secretos del servidor vendido (P-030).

Capa: infrastructure, módulo suelto: no importa nada del proyecto.

El vendor guarda en sus ajustes las claves de los proveedores y, para devolverlas
a la interfaz, las cifra con `OH_SECRET_KEY`. Sin ella pasan dos cosas medidas el
2026-10-05: sus secretos quedan en claro en disco («Storing secrets without
encryption on Windows») y `GET /api/settings` responde 503 («Encryption not
available»), con lo que el canvas no puede arrancar una conversación.

Una clave que se pide en cada arranque rompe el arranque desatendido de la
ventana de escritorio, y una variable de entorno persistente (`setx`) deja la
clave en el registro. Por eso la clave se genera la primera vez y se guarda en
`<estado>/secretos/oh_secret_key.bin` protegida por el sistema:

- Windows: DPAPI con el ámbito del usuario (`CryptProtectData`) y una entropía
  propia. Solo el mismo usuario de Windows, en la misma máquina, puede abrirla;
  copiar el fichero a otro sitio no sirve de nada.
- Otros sistemas: el fichero lleva permisos 0600 y la clave en base 64 (no hay un
  equivalente del sistema sin llavero ni contraseña).

Esto no impide que un proceso del mismo usuario (como el agente) lea la clave
llamando a la misma API: protege el disco, las copias de seguridad y a otros
usuarios, no al propio usuario (P-075 sigue abierto).
"""

import base64
import logging
import os
import re
import secrets
import sys
from collections.abc import MutableMapping
from pathlib import Path

CARPETA = "secretos"
CARPETA_CLAVES = "claves"
FICHERO = "oh_secret_key.bin"
VARIABLE = "OH_SECRET_KEY"
_ENTROPIA = b"MultiAgentG/oh-secret-key/v1"
_BYTES_DE_CLAVE = 48
_NOMBRE_DE_CLAVE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")

#: The session token: the one credential this store refuses (P-075). The owner's
#: decision of 2026-11-07 takes it out of disk, and a copy here —protected by
#: the system or not— is one more copy the agent can reach with a path it
#: assembles at run time, which is the evidence of that problem. It travels by
#: the private channel instead (`infrastructure/canal_token.py`).
TOKEN_DE_SESION = "MAG_AUTH_TOKEN"

log = logging.getLogger(__name__)


class ClaveSecretosError(RuntimeError):
    """No se pudo leer ni crear la clave de los secretos."""


def _dpapi(datos: bytes, *, proteger: bool) -> bytes:
    """`CryptProtectData` o `CryptUnprotectData` con la entropía del producto."""
    if sys.platform != "win32":
        raise ClaveSecretosError("DPAPI solo existe en Windows")
    import ctypes
    from ctypes import wintypes

    class Bloque(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    def bloque(contenido: bytes) -> tuple[Bloque, ctypes.Array]:
        memoria = ctypes.create_string_buffer(contenido, len(contenido))
        return Bloque(
            len(contenido), ctypes.cast(memoria, ctypes.POINTER(ctypes.c_char))
        ), memoria

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    funcion = crypt32.CryptProtectData if proteger else crypt32.CryptUnprotectData
    funcion.restype = wintypes.BOOL

    entrada, memoria_entrada = bloque(datos)
    entropia, memoria_entropia = bloque(_ENTROPIA)
    salida = Bloque()
    hecho = funcion(
        ctypes.byref(entrada),
        None,
        ctypes.byref(entropia),
        None,
        None,
        0x1,  # CRYPTPROTECT_UI_FORBIDDEN: nunca sacar una ventana
        ctypes.byref(salida),
    )
    del memoria_entrada, memoria_entropia
    if not hecho:
        raise ClaveSecretosError(
            f"DPAPI falló: {ctypes.WinError(ctypes.get_last_error())}"
        )
    try:
        return ctypes.string_at(salida.pbData, salida.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(salida.pbData, ctypes.c_void_p))


def proteger(datos: bytes) -> bytes:
    """Lo que se escribe en disco para `datos`."""
    if sys.platform == "win32":
        return _dpapi(datos, proteger=True)
    return base64.b64encode(datos)


def desproteger(guardado: bytes) -> bytes:
    """Lo contrario de `proteger`."""
    if sys.platform == "win32":
        return _dpapi(guardado, proteger=False)
    return base64.b64decode(guardado)


def _escribir_privado(ruta: Path, contenido: bytes) -> None:
    """Escritura atómica; en POSIX con permisos 0600 desde el primer byte."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + f".{os.getpid()}.tmp")
    descriptor = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as fichero:
            fichero.write(contenido)
        os.replace(temporal, ruta)
    except BaseException:
        temporal.unlink(missing_ok=True)
        raise


def clave_de_secretos(estado: Path) -> str:
    """La clave de los secretos de `estado`: la lee, o la crea la primera vez."""
    ruta = estado / CARPETA / FICHERO
    try:
        guardado = ruta.read_bytes()
    except FileNotFoundError:
        clave = secrets.token_urlsafe(_BYTES_DE_CLAVE)
        _escribir_privado(ruta, proteger(clave.encode("ascii")))
        return clave
    except OSError as error:
        raise ClaveSecretosError(f"no se puede leer {ruta}: {error}") from error
    try:
        return desproteger(guardado).decode("ascii")
    except (ValueError, UnicodeDecodeError, ClaveSecretosError) as error:
        raise ClaveSecretosError(
            f"{ruta} no se puede abrir (¿otro usuario o otra máquina?): "
            "borrarlo crea una clave nueva, pero los secretos ya guardados dejarán "
            "de poder leerse"
        ) from error


def asegurar_en_entorno(estado: Path, entorno: MutableMapping[str, str]) -> bool:
    """Pone `OH_SECRET_KEY` en `entorno` si falta. `True` si la puso.

    Una clave elegida por quien lanza el servidor se respeta tal cual.
    """
    if entorno.get(VARIABLE):
        return False
    entorno[VARIABLE] = clave_de_secretos(estado)
    return True


# --- Claves de los proveedores de cerebro -------------------------------------
#
# Hasta ahora el instalador las dejaba en `.env` y en el entorno persistente de
# Windows (`setx`), en claro y sobreviviendo a la desinstalación. Aquí van
# protegidas igual que la clave de los secretos, una por fichero con el nombre de
# la variable de entorno que lee `resolve_api_key`, y `mag server` las carga al
# arrancar.


def _ruta_de_clave(estado: Path, nombre: str) -> Path:
    if not _NOMBRE_DE_CLAVE.fullmatch(nombre):
        raise ClaveSecretosError(
            f"nombre de clave no válido: {nombre!r} (mayúsculas, dígitos y _, "
            "empieza por letra, 64 como mucho)"
        )
    return estado / CARPETA / CARPETA_CLAVES / f"{nombre}.bin"


def guardar_clave(estado: Path, nombre: str, valor: str) -> None:
    """Guarda o sustituye la clave `nombre`, protegida por el sistema."""
    if nombre == TOKEN_DE_SESION:
        raise ClaveSecretosError(
            f"{TOKEN_DE_SESION} es el token de sesión y no se guarda en disco "
            "(P-075): viaja por el canal privado, la tubería de la entrada "
            "estándar por la que lo entrega quien lanza el servidor"
        )
    ruta = _ruta_de_clave(estado, nombre)
    valor = valor.strip()
    if not valor:
        raise ClaveSecretosError(f"la clave {nombre} está vacía")
    _escribir_privado(ruta, proteger(valor.encode("utf-8")))


def quitar_clave(estado: Path, nombre: str) -> bool:
    """Borra la clave `nombre`. `False` si no estaba guardada."""
    ruta = _ruta_de_clave(estado, nombre)
    try:
        ruta.unlink()
    except FileNotFoundError:
        return False
    return True


def nombres_de_claves(estado: Path) -> list[str]:
    """Los nombres de las claves guardadas, ordenados. Nunca sus valores."""
    carpeta = estado / CARPETA / CARPETA_CLAVES
    if not carpeta.is_dir():
        return []
    return sorted(
        ruta.stem
        for ruta in carpeta.glob("*.bin")
        if _NOMBRE_DE_CLAVE.fullmatch(ruta.stem)
    )


def cargar_claves(estado: Path, entorno: MutableMapping[str, str]) -> list[str]:
    """Pone en `entorno` las claves guardadas que falten. Devuelve sus nombres.

    Lo que ya esté en el entorno gana (quien lanza el servidor manda). Una clave
    que no se abre (otro usuario u otra máquina) se salta con un aviso al
    registro: no impide arrancar ni cargar las demás.
    """
    cargadas: list[str] = []
    for nombre in nombres_de_claves(estado):
        if nombre == TOKEN_DE_SESION:
            # P-075: una copia vieja del token de sesión (de antes de que
            # dejara de guardarse) no se carga al entorno: el servidor ya no lo
            # acepta de ahí, y cargarla sería devolver el secreto al sitio del
            # que se está saliendo.
            continue
        if entorno.get(nombre):
            continue
        ruta = _ruta_de_clave(estado, nombre)
        try:
            entorno[nombre] = desproteger(ruta.read_bytes()).decode("utf-8")
        except (OSError, ValueError, ClaveSecretosError) as error:
            log.warning(
                "no se pudo abrir la clave %s: %s", nombre, type(error).__name__
            )
            continue
        cargadas.append(nombre)
    return cargadas
