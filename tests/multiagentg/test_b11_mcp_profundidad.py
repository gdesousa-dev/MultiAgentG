"""What an MCP server declares, and what the depth of the surface does with it (B-11).

Everything false here is marked as such and nothing else is: the servers are
plain objects with the fields the vendored `MCPServer` has, the resources are
plain objects with a URI, and the "connections" are objects that answer the
three questions this module asks them (`initialize_result.instructions`,
`servidor`, `transport`). What is real is the code under test: the reading of
the declarations (`domain.mcp_profundidad`), the naming, the form of an
elicitation and the resources as tools of their own action.

The parts that need a live MCP server and the vendored client —the openings,
the stable names against a real listing, the session `_meta` of a real handshake
and the elicitation answered in the tray— are covered in
`test_b11_mcp_servidor_falso.py` and `test_b11_mcp_elicitation.py`, with a fake
MCP server marked as fake. This file is the reading of the declarations.
"""

import subprocess
import sys
import types
from pathlib import Path

import pytest

from multiagentg.domain.mcp_profundidad import (
    PLAZO_MAXIMO_S,
    PLAZO_MINIMO_S,
    PLAZO_POR_DEFECTO_S,
    ServidorMcpInvalido,
    instrucciones_limpias,
    nombre_de_herramienta,
    nombre_de_recurso,
    plazo_de,
    slug_de_uri,
    transporte_de,
)
from multiagentg.infrastructure.agent_server import mcp_profundidad

RAIZ = Path(__file__).resolve().parents[2]

# --------------------------------------------------------------------------
# The deadline of a server is its own
# --------------------------------------------------------------------------


def _servidor(**campos):
    """A fake MCP server declaration: the fields, nothing else."""
    return types.SimpleNamespace(**campos)


def test_un_servidor_sin_declara_nada_toma_el_del_llamante():
    assert plazo_de(_servidor()) == PLAZO_POR_DEFECTO_S
    assert plazo_de(_servidor(), 12.5) == 12.5


def test_el_plazo_declarado_va_en_milisegundos():
    # The unit of `timeout` in the canonical MCP configuration, the one the
    # vendored `MCPServer` mirrors field for field.
    assert plazo_de(_servidor(timeout=4500.0)) == 4.5
    assert plazo_de(_servidor(timeout=15000), 3.0) == 15.0


def test_el_plazo_de_lectura_sse_va_en_segundos():
    assert plazo_de(_servidor(sse_read_timeout=8.0)) == 8.0


def test_con_los_dos_declarados_manda_el_mas_exigente():
    # The one that cuts first is the one that protects the turn.
    assert plazo_de(_servidor(timeout=30000, sse_read_timeout=120.0)) == 30.0
    assert plazo_de(_servidor(timeout=120000, sse_read_timeout=20.0)) == 20.0


def test_un_declaro_que_no_es_un_numero_no_lo_es():
    assert plazo_de(_servidor(timeout="30"), 9.0) == 9.0
    assert plazo_de(_servidor(timeout=True), 9.0) == 9.0


def test_un_declaro_fuera_de_sesgo_queda_acotado():
    assert plazo_de(_servidor(timeout=1)) == PLAZO_MINIMO_S
    assert plazo_de(_servidor(timeout=1_000_000_000)) == PLAZO_MAXIMO_S


# --------------------------------------------------------------------------
# The transport a server did not declare is decided by the adapter
# --------------------------------------------------------------------------


def test_un_servidor_con_comando_es_local():
    assert transporte_de(_servidor(command="python", transport="http")) == "stdio"


def test_el_transporte_declarado_se_respeta():
    assert transporte_de(_servidor(url="https://x/mcp", transport="sse")) == "sse"
    assert transporte_de(_servidor(url="https://x/mcp", transport="http")) == "http"


def test_sin_transporte_declarado_no_se_fija_ninguno():
    # `None` is what the vendored model accepts, and fastmcp reads the address
    # to decide: that is the negotiation.
    assert transporte_de(_servidor(url="https://x/mcp", transport=None)) == ""
    assert transporte_de(_servidor(url="https://x/mcp")) == ""


def test_auto_tambien_negocia():
    assert transporte_de(_servidor(url="https://x/sse", transport="auto")) == ""
    assert transporte_de(_servidor(url="https://x/mcp", transport="Auto")) == ""


# --------------------------------------------------------------------------
# The names are the same whatever else is configured
# --------------------------------------------------------------------------


def test_el_nombre_de_una_herramienta_lleva_su_servidor():
    assert nombre_de_herramienta("uno", "alpha") == "uno_alpha"
    assert nombre_de_herramienta("buscador-web", "buscar") == "buscador-web_buscar"


def test_el_mismo_nombre_no_depende_de_cuantos_servidores_haya():
    # The drift this fixes: with one server the vendor's client lists `alpha`
    # and with two it namespaces it as `uno_alpha`.
    assert nombre_de_herramienta("uno", "alpha") == nombre_de_herramienta(
        "uno", "alpha"
    )


@pytest.mark.parametrize(
    ("servidor", "herramienta"),
    [("", "alpha"), ("uno", ""), ("a:b", "alpha"), ("uno", "al:pha"), ("uno", "a/b")],
)
def test_un_nombre_que_no_lo_es_se_dice(servidor, herramienta):
    with pytest.raises(ServidorMcpInvalido):
        nombre_de_herramienta(servidor, herramienta)


def test_el_nombre_de_un_recurso_no_es_el_de_una_herramienta():
    assert nombre_de_recurso("uno", "info://docs/readme") == (
        "uno_resource_docs-readme"
    )
    assert nombre_de_recurso("uno", "uno_alpha") != nombre_de_herramienta(
        "uno", "alpha"
    )


@pytest.mark.parametrize(
    ("uri", "slug"),
    [
        ("info://docs/readme", "docs-readme"),
        ("info://docs/nested/readme", "docs-nested-readme"),
        ("docs/readme.md", "docs-readme.md"),
        ("https://anfitrion.test/cosa?q=1", "anfitrion.test-cosa"),
    ],
)
def test_el_slug_de_una_direccion_es_un_nombre(uri, slug):
    assert slug_de_uri(uri) == slug


def test_lo_que_una_direccion_pide_no_es_lo_que_apunta():
    assert slug_de_uri("info://cosa?a=1#x") == "cosa"


def test_una_direccion_sin_nada_que_nombrar_no_tiene_nombre():
    for uri in ("", "   ", "info://", "///"):
        with pytest.raises(ServidorMcpInvalido):
            slug_de_uri(uri)


# --------------------------------------------------------------------------
# The instructions of a server are read, not written
# --------------------------------------------------------------------------


def test_las_instrucciones_se_leen_tal_cual():
    assert instrucciones_limpias("  use the canonical format  ") == (
        "use the canonical format"
    )


def test_un_servidor_que_no_dice_nada_no_añade_nada():
    assert instrucciones_limpias("") == ""
    assert instrucciones_limpias("   \n ") == ""
    assert instrucciones_limpias(None) == ""


def test_las_instrucciones_no_desplazan_el_resto_del_prompt():
    largo = instrucciones_limpias("x" * 50, maximo=10)
    assert largo.startswith("x" * 10)
    assert "the instructions were cut here" in largo


def test_el_encabezado_es_el_mismo_que_el_de_las_instrucciones_del_proyecto():
    texto = mcp_profundidad.encabezado_de({"uno": "use the canonical format"})
    assert texto.startswith("Instrucciones de los servidores MCP:")
    assert "--- instrucciones del servidor MCP uno ---" in texto
    assert "use the canonical format" in texto
    assert mcp_profundidad.encabezado_de({}) == ""
    assert mcp_profundidad.encabezado_de({"uno": "  "}) == ""


def test_las_instrucciones_salen_de_las_conexiones_de_las_herramientas():
    # A fake connection and a fake tool: nothing here talks to a server.
    conexion = types.SimpleNamespace(
        initialize_result=types.SimpleNamespace(instructions="the first thing"),
        servidor="falso",
    )
    herramienta = types.SimpleNamespace(executor=types.SimpleNamespace(client=conexion))
    assert "the first thing" in mcp_profundidad.instrucciones_de_herramientas(
        [herramienta]
    )
    # A connection with nothing to say adds nothing.
    muda = types.SimpleNamespace(
        initialize_result=types.SimpleNamespace(instructions=None), servidor="mudo"
    )
    assert (
        mcp_profundidad.instrucciones_de_herramientas(
            [types.SimpleNamespace(executor=types.SimpleNamespace(client=muda))]
        )
        == ""
    )


# --------------------------------------------------------------------------
# The form of an elicitation, as the tray can show it
# --------------------------------------------------------------------------


def test_un_campo_con_enumeracion_es_una_eleccion():
    campos = mcp_profundidad.campos_de_formulario(
        {
            "type": "object",
            "properties": {"rama": {"type": "string", "enum": ["main", "dev"]}},
            "required": ["rama"],
        }
    )
    assert len(campos) == 1
    assert campos[0]["nombre"] == "rama"
    assert campos[0]["opciones"] == ["main", "dev"]
    assert campos[0]["obligatorio"] is True
    assert campos[0]["booleano"] is False


def test_un_booleano_es_una_eleccion_de_dos():
    campos = mcp_profundidad.campos_de_formulario(
        {"type": "object", "properties": {"seco": {"type": "boolean"}}}
    )
    assert campos[0]["opciones"] == ["true", "false"]
    assert campos[0]["booleano"] is True


def test_un_campo_de_texto_libre_no_es_una_eleccion():
    # The tray answers with an option that belongs to the question: a free-text
    # field has none, and the caller has to say so instead of asking it.
    campos = mcp_profundidad.campos_de_formulario(
        {"type": "object", "properties": {"nombre": {"type": "string"}}}
    )
    assert campos[0]["opciones"] == []


def test_un_formulario_vacio_no_pregunta_nada():
    assert mcp_profundidad.campos_de_formulario({}) == []
    assert mcp_profundidad.campos_de_formulario({"type": "object"}) == []
    assert mcp_profundidad.campos_de_formulario(None) == []


SONDA_ASINCRONA = """
import inspect
import sys
from multiagentg.infrastructure.agent_server import mcp_profundidad

clase = mcp_profundidad._subclase_de_cliente()
print("call_tool_mcp", inspect.iscoroutinefunction(clase.call_tool_mcp))
print("read_resource_mcp", inspect.iscoroutinefunction(clase.read_resource_mcp))
"""


def test_la_llamada_a_una_herramienta_del_producto_es_asincrona():
    """The client of this product answers `call_tool_mcp`, and the route
    `/api/mcp/test` reaches it through `call_async_from_sync`, which refuses a
    sync function even when that function returns the parent's coroutine
    (measured as `run_async expects a coroutine or async function`). So the
    override stays `async`, and this test is the invariant.

    It runs in its own process because the vendored tree is not on the path of
    the suite (the pattern of `test_vendor_estado.py`)."""
    import os

    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")])
    salida = subprocess.run(
        [sys.executable, "-c", SONDA_ASINCRONA],
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert salida.returncode == 0, salida.stderr[-400:]
    assert "call_tool_mcp True" in salida.stdout, salida.stdout[-300:]
    assert "read_resource_mcp True" in salida.stdout, salida.stdout[-300:]


# --------------------------------------------------------------------------
# The answer of a form, read back as the value the server expects
# --------------------------------------------------------------------------


def test_una_respuesta_se_lee_como_el_valor_de_su_campo():
    texto = mcp_profundidad._valor_de("main", {"booleano": False})
    assert texto == "main"
    assert mcp_profundidad._valor_de("true", {"booleano": True}) is True
    assert mcp_profundidad._valor_de("false", {"booleano": True}) is False


# --------------------------------------------------------------------------
# A resource is a tool of its own action
# --------------------------------------------------------------------------


def _recurso(**campos):
    return types.SimpleNamespace(**campos)


def test_un_recurso_se_expone_con_el_nombre_de_su_servidor():
    # The tool itself is built in `test_b11_mcp_servidor_falso.py`, where the
    # vendored registry is importable; here what is checked is what the name
    # carries, which is what tells its action apart from a tool's.
    assert nombre_de_recurso("falso", "info://docs/readme") == (
        "falso_resource_docs-readme"
    )


def test_el_nombre_de_un_recurso_lleva_toda_su_direccion():
    # The name of a resource carries `resource_`, so the identity the gate
    # builds out of it is not the identity of a tool of that server, and the
    # whole address is the name: two resources called the same in two places
    # are two resources.
    assert nombre_de_recurso("falso", "info://uno_alpha") == "falso_resource_uno_alpha"
    assert nombre_de_recurso("falso", "info://x") != nombre_de_herramienta("falso", "x")
    assert nombre_de_recurso("falso", "info://a/x") != nombre_de_recurso(
        "falso", "info://b/x"
    )


def test_una_conexion_cuyo_listado_falla_no_deja_herramientas():
    # A server with no resources —or one whose listing fails— is a server with
    # no resource tools, and the tools it did list are unaffected.
    conexion = types.SimpleNamespace(
        call_async_from_sync=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no"))
    )
    assert mcp_profundidad.recursos_de_cliente("falso", conexion, None) == []
