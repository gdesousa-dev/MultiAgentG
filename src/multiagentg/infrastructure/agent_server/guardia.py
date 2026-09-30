"""La guardia del servidor vendido: lo que `mag` exige además de lo que el vendor trae.

Capa: infrastructure (vive con el montaje del servidor vendido). No importa el
vendor, así que funciona y se prueba sin él.

El servidor vendido autentica con `clave in config.session_api_keys` en seis
sitios (las rutas /api, las /v1 que no son nuestras y los dos WebSockets de
eventos). En vez de parchear el vendor, `create_app` le entrega una lista cuyo
`in` ya es el bueno: `ClavesDeSesion`.
"""

import secrets
from collections.abc import Iterable


def _como_bytes(texto: str) -> bytes:
    # compare_digest lanza TypeError con un str no ASCII, y un JSON puede traer
    # sustitutos sueltos: se compara siempre en bytes.
    return texto.encode("utf-8", "surrogatepass")


class ClavesDeSesion(list[str]):
    """Las claves de sesión del vendor, con `in` en tiempo constante.

    Es una lista normal para el vendor (truthiness, índices, iteración); solo el
    operador `in`, que es el que usa para autenticar, cambia: recorre todas las
    claves y compara con `secrets.compare_digest`.
    """

    def __init__(self, claves: Iterable[str] = ()) -> None:
        lista = list(claves)
        if not lista or not all(isinstance(c, str) and c for c in lista):
            raise ValueError(
                "hace falta al menos una clave de sesión y ninguna puede ir vacía: "
                "con la lista vacía el servidor vendido deja pasar a todos"
            )
        super().__init__(lista)

    def __contains__(self, candidata: object, /) -> bool:
        if not isinstance(candidata, str):
            return False
        buscada = _como_bytes(candidata)
        encontrada = False
        for clave in self:
            if secrets.compare_digest(buscada, _como_bytes(clave)):
                encontrada = True
        return encontrada
