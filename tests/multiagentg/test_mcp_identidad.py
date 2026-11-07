"""The name of an MCP tool, `mcp:<server>:<tool>` (P-042).

The owner decided on 2026-11-07 that the identity of an MCP tool is
`mcp:<server>:<tool>` and that it is used in `permisos.toml`, in the execution
gate, in the UI and in the audit. The general rule behind it —one source of
truth per functionality— is what is checked here: the name is built in
`domain.risk.mcp` and nowhere else, and a name that does not fit the format
fails with a clear error instead of coming out silently broken.
"""

import pytest

from multiagentg.domain.risk.mcp import (
    NombreMcpInvalido,
    nombre_mcp,
    servidor_y_herramienta,
)


def test_el_nombre_une_prefijo_servidor_y_herramienta():
    assert nombre_mcp("uno", "alpha") == "mcp:uno:alpha"
    assert nombre_mcp("buscador-web", "buscar") == "mcp:buscador-web:buscar"


# A broken name is not detected when it is read: it is detected when it is built.


@pytest.mark.parametrize(
    ("servidor", "herramienta"),
    [
        ("", "alpha"),
        ("uno", ""),
        ("   ", "alpha"),
        ("uno", "\t"),
        ("a:b", "alpha"),
        ("uno", "al:pha"),
        ("a/b", "alpha"),
        ("uno", "al/pha"),
        ("a\\b", "alpha"),
        ("uno", "al\\pha"),
        (None, "alpha"),
        ("uno", None),
        (" uno ", "alpha"),
        ("uno", " alpha"),
    ],
)
def test_un_nombre_que_rompe_el_formato_falla_claro(servidor, herramienta):
    with pytest.raises(NombreMcpInvalido) as error:
        nombre_mcp(servidor, herramienta)
    assert "MCP name" in str(error.value)


@pytest.mark.parametrize(
    ("servidor", "herramienta"),
    [("a:b", "alpha"), ("uno", "al:pha")],
)
def test_el_error_dice_que_es_lo_que_rompe_el_formato(servidor, herramienta):
    # The colons separate the server from the tool: with them inside, the name is
    # ambiguous and no rule would know what it refers to.
    with pytest.raises(NombreMcpInvalido) as error:
        nombre_mcp(servidor, herramienta)
    assert "ambiguous" in str(error.value)


def test_el_error_nombra_la_parte_que_esta_vacia():
    with pytest.raises(NombreMcpInvalido) as error:
        nombre_mcp("uno", "")
    assert "la herramienta" in str(error.value)
    with pytest.raises(NombreMcpInvalido) as error:
        nombre_mcp("", "alpha")
    assert "el servidor" in str(error.value)


def test_es_un_error_de_valor():
    assert issubclass(NombreMcpInvalido, ValueError)


# The other way around: which server each listed name comes from.


def test_con_un_servidor_la_herramienta_se_lista_tal_cual():
    # The vendor opens a single client and with one server nothing is prefixed
    # (measured against the real vendor and fastmcp 3.4.10).
    assert servidor_y_herramienta("alpha", ["uno"]) == ("uno", "alpha")


def test_con_un_servidor_un_nombre_que_parece_prefijado_no_se_recorta():
    # The tool `fs_read` of a server `fs` is `fs_read`, not `read`.
    assert servidor_y_herramienta("fs_read", ["fs"]) == ("fs", "fs_read")


def test_con_varios_servidores_el_prefijo_dice_de_quien_es():
    assert servidor_y_herramienta("uno_alpha", ["uno", "dos"]) == ("uno", "alpha")
    assert servidor_y_herramienta("dos_beta", ["uno", "dos"]) == ("dos", "beta")


def test_un_nombre_sin_prefijo_no_se_sabe_de_quien_es():
    assert servidor_y_herramienta("alpha", ["uno", "dos"]) is None


def test_un_prefijo_que_puede_ser_de_dos_servidores_no_se_adivina():
    # Servers `a` and `a_b`: `a_b_c` can be (`a`, `b_c`) or (`a_b`, `c`).
    assert servidor_y_herramienta("a_b_c", ["a", "a_b"]) is None


def test_un_nombre_vacio_no_es_de_nadie():
    assert servidor_y_herramienta("", ["uno"]) is None
    assert servidor_y_herramienta("alpha", []) is None


def test_el_nombre_y_el_servidor_conciernen():
    # What is trimmed and what is built are the same format.
    for servidores in (["uno"], ["uno", "dos"]):
        for nombre in ("alpha", "uno_alpha", "fs_read"):
            partes = servidor_y_herramienta(nombre, servidores)
            if partes is None:
                continue
            reconstruido = nombre_mcp(*partes)
            assert reconstruido.startswith("mcp:" + partes[0] + ":")
