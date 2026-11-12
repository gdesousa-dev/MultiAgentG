"""What a memory may not carry: the rule that reads a text's credentials (P-121).

Pure rule, pure tests. The memory door (`infrastructure/engram`) and the
execution gate (`agent_server/gate_ejecucion`) both call it; this is the only
place its patterns are exercised.
"""

import pytest

from multiagentg.domain.secretos import (
    ASIGNACION_DE_SECRETO,
    CLAVE_DE_PROVEEDOR,
    RUTA_CON_CREDENCIALES,
    URL_CON_CREDENCIALES,
    contiene_secreto,
    hallazgos,
)


@pytest.mark.parametrize(
    "texto,esperado",
    [
        ("the router keeps one brain for every call", ()),
        ("read the .env file to see the shape", ()),
        ("the key is sk-abcdefghijklmnopqrst", (CLAVE_DE_PROVEEDOR,)),
        ("a PAT like github_pat_ABCDEFGHIJKLMNOPQRST", (CLAVE_DE_PROVEEDOR,)),
        ("MAG_AUTH_TOKEN=abcdefgh12345678", (ASIGNACION_DE_SECRETO,)),
        ('config: {"api_key": "abcdefgh123456"}', (ASIGNACION_DE_SECRETO,)),
        ("clone https://user:password@github.com/x", (URL_CON_CREDENCIALES,)),
        (r"C:\Users\u\.multiagentg\.env", (RUTA_CON_CREDENCIALES,)),
        ("~/.multiagentg/secretos/oh_secret_key.bin", (RUTA_CON_CREDENCIALES,)),
    ],
)
def test_what_the_text_carries(texto, esperado):
    assert hallazgos(texto) == esperado
    assert contiene_secreto(texto) is bool(esperado)


def test_the_kind_is_answered_without_repeating_the_secret():
    vistos = hallazgos("token=ghp_ABCDEFGHIJKLMNOP")
    assert CLAVE_DE_PROVEEDOR in vistos
    assert "ghp_" not in " ".join(vistos)


def test_an_empty_text_carries_nothing():
    assert hallazgos("") == ()
    assert contiene_secreto("") is False
