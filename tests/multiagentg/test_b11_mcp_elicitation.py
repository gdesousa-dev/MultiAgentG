"""The elicitation of an MCP server, asked in the tray and answered there (B-11).

Everything false in this file is marked as such and nothing else is: the TRAY
is a fake in memory with the same contract as the ONE tray of pending
confirmations (`gate_ejecucion.Confirmaciones`, P-044) —ask a question, answer
it with one of its options, read the answer once, reject it— and the FORM is a
plain object with the `requestedSchema` a server sends. No MCP server runs
here: the handler this module installs on the vendored client is called
directly, as the client's own event loop calls it.

What is REAL is everything else: the handler and its reading of a form
(`mcp_profundidad.handler_de_elicitation`, `campos_de_formulario`), the wait
that leaves the client's loop through `anyio.to_thread.run_sync`, the tray's
contract, and the product's own tray when the handler is installed with none of
its own. The live hand of a server asking through a real connection is covered
by `test_b11_mcp_servidor_falso.py`.

What is measured, each thing with its own assertion:

1. a form whose fields are choices is asked field by field, with the options
   the server declared and the server named in the context, and the answers go
   back as the object the schema describes;
2. a boolean field is a choice of two and its answer is a real boolean;
3. a form with a field the tray cannot offer —free text, an unbounded number—
   is declined, with nothing invented;
4. a form with no fields, and a URL the server wants opened, are declined;
5. an unanswered form expires: the question is left rejected in the tray and
   the server gets a decline;
6. installed with no tray of its own, the handler asks in the ONE tray of the
   product, the same one a bash command and a hook use.
"""

import threading
import time
from types import SimpleNamespace

import anyio
import pytest

from multiagentg.infrastructure.agent_server import mcp_profundidad

MENSAJE = "elige la rama (servidor MCP falso de la prueba, B-11)"


class BandejaFalsa:
    """FAKE tray: the contract of `gate_ejecucion.Confirmaciones`, in memory.

    It is not the tray of the product and it does not notify anybody: it
    records what was asked and answers it the way the real one does —an answer
    belongs to the question that was asked, and it is read once.
    """

    def __init__(self) -> None:
        self._pendientes: dict[str, dict] = {}
        self.pedidas: list[tuple[str, list[str], str]] = []
        self.rechazadas: list[str] = []

    def pedir_pregunta(
        self, pregunta: str, opciones, *, contexto: str = "", huella: str = ""
    ) -> str:
        self.pedidas.append((pregunta, list(opciones), contexto))
        clave = f"clave-{len(self.pedidas)}"
        self._pendientes[pregunta] = {"clave": clave, "opciones": list(opciones)}
        return clave

    def pregunta_pendiente(self, operacion: str) -> str:
        pendiente = self._pendientes.get(operacion)
        if pendiente and not pendiente.get("respuesta"):
            return pendiente["clave"]
        return ""

    def responder(self, clave: str, opcion: str) -> bool:
        for pendiente in self._pendientes.values():
            if pendiente["clave"] == clave and opcion in pendiente["opciones"]:
                pendiente["respuesta"] = opcion
                return True
        return False

    def consumir_respuesta(self, operacion: str) -> str:
        pendiente = self._pendientes.get(operacion)
        if pendiente and pendiente.get("respuesta"):
            del self._pendientes[operacion]
            return pendiente["respuesta"]
        return ""

    def rechazar(self, clave: str) -> bool:
        for pregunta, pendiente in list(self._pendientes.items()):
            if pendiente["clave"] == clave:
                del self._pendientes[pregunta]
                self.rechazadas.append(pregunta)
                return True
        return False


def _responder(
    bandeja: BandejaFalsa, opcion_por_pregunta=None, veces: int = 8
) -> threading.Thread:
    """A worker that answers what the tray asks, as the user would.

    It is not a fixed wait: it looks at what the tray REALLY has pending and
    answers it, field after field, so the test never depends on how long the
    handler takes. It stops after `veces` answers or when there is nothing left
    to answer, and it never answers the same field twice.
    """
    elegida = opcion_por_pregunta or {}

    def trabajo() -> None:
        limite = time.monotonic() + 60.0
        dadas = 0
        while dadas < veces and time.monotonic() < limite:
            respondida = False
            for pregunta, pendiente in list(bandeja._pendientes.items()):
                if pendiente.get("respuesta"):
                    continue
                clave = bandeja.pregunta_pendiente(pregunta)
                if not clave:
                    continue
                buscada = elegida.get(pregunta)
                bandeja.responder(clave, buscada or pendiente["opciones"][0])
                dadas += 1
                respondida = True
                break
            if not respondida:
                time.sleep(0.01)

    hilo = threading.Thread(target=trabajo, daemon=True)
    hilo.start()
    return hilo


async def _elicitar(handler, mensaje: str, params):
    return await handler(mensaje, None, params, None)


def test_un_formulario_con_elecciones_se_pregunta_y_se_responde():
    bandeja = BandejaFalsa()
    handler = mcp_profundidad.handler_de_elicitation(
        bandeja=bandeja, servidor="falso", espera_s=30.0
    )
    schema = {
        "type": "object",
        "properties": {
            "rama": {"type": "string", "enum": ["main", "dev"], "title": "Rama"}
        },
        "required": ["rama"],
    }
    params = SimpleNamespace(requestedSchema=schema)
    _responder(
        bandeja, {"elige la rama (servidor MCP falso de la prueba, B-11) · Rama": "dev"}
    )
    resultado = anyio.run(_elicitar, handler, MENSAJE, params)

    assert resultado.action == "accept"
    assert resultado.content == {"rama": "dev"}
    # One question per field, in the tray, with the options the server declared
    # and the server it came from named in the context.
    assert len(bandeja.pedidas) == 1
    pregunta, opciones, contexto = bandeja.pedidas[0]
    assert opciones == ["main", "dev"]
    assert "Rama" in pregunta
    assert "falso" in contexto


def test_dos_campos_se_preguntan_uno_a_uno_y_las_dos_respuestas_vuelven():
    bandeja = BandejaFalsa()
    handler = mcp_profundidad.handler_de_elicitation(
        bandeja=bandeja, servidor="falso", espera_s=30.0
    )
    schema = {
        "type": "object",
        "properties": {
            "rama": {"type": "string", "enum": ["main", "dev"]},
            "seco": {"type": "boolean"},
        },
    }
    params = SimpleNamespace(requestedSchema=schema)
    _responder(bandeja)
    resultado = anyio.run(_elicitar, handler, "elige", params)

    assert resultado.action == "accept"
    assert resultado.content == {"rama": "main", "seco": True}
    assert len(bandeja.pedidas) == 2
    assert bandeja.pedidas[1][1] == ["true", "false"]


def test_un_campo_que_la_bandeja_no_puede_ofrecer_se_rechaza():
    # The tray answers with an option that belongs to the question: a free-text
    # field has none, and the server is told so instead of an invented value.
    bandeja = BandejaFalsa()
    handler = mcp_profundidad.handler_de_elicitation(bandeja=bandeja)
    params = SimpleNamespace(
        requestedSchema={
            "type": "object",
            "properties": {"nombre": {"type": "string"}},
        }
    )
    resultado = anyio.run(_elicitar, handler, "dime tu nombre", params)

    assert resultado.action == "decline"
    assert bandeja.pedidas == []


def test_un_formulario_vacio_y_una_url_se_rechazan():
    bandeja = BandejaFalsa()
    handler = mcp_profundidad.handler_de_elicitation(bandeja=bandeja)
    vacio = SimpleNamespace(requestedSchema={"type": "object", "properties": {}})
    assert anyio.run(_elicitar, handler, "nada", vacio).action == "decline"
    # A URL the server wants opened is not a form: declined, not guessed.
    url = SimpleNamespace(url="https://ejemplo.test/autorizar")
    assert anyio.run(_elicitar, handler, "abre la url", url).action == "decline"
    assert bandeja.pedidas == []


def test_un_formulario_sin_respuesta_expira_y_la_pregunta_queda_rechazada():
    bandeja = BandejaFalsa()
    handler = mcp_profundidad.handler_de_elicitation(
        bandeja=bandeja, servidor="falso", espera_s=0.05
    )
    schema = {
        "type": "object",
        "properties": {"rama": {"type": "string", "enum": ["main", "dev"]}},
    }
    resultado = anyio.run(
        _elicitar, handler, MENSAJE, SimpleNamespace(requestedSchema=schema)
    )

    assert resultado.action == "decline"
    assert bandeja.rechazadas == [MENSAJE + " · rama"]


def test_sin_bandeja_propia_pregunta_en_la_unica_del_producto(monkeypatch):
    bandeja = BandejaFalsa()
    monkeypatch.setattr(mcp_profundidad, "_bandeja_de_confirmaciones", lambda: bandeja)
    handler = mcp_profundidad.handler_de_elicitation(servidor="falso", espera_s=30.0)
    schema = {
        "type": "object",
        "properties": {"rama": {"type": "string", "enum": ["main", "dev"]}},
    }
    _responder(bandeja)
    resultado = anyio.run(
        _elicitar, handler, MENSAJE, SimpleNamespace(requestedSchema=schema)
    )

    assert resultado.action == "accept"
    assert resultado.content == {"rama": "main"}
    assert len(bandeja.pedidas) == 1


@pytest.mark.parametrize(
    ("schema", "campo"),
    [
        (
            {
                "type": "object",
                "properties": {"rama": {"type": "string", "enum": ["main", "dev"]}},
            },
            "rama",
        ),
        ({"type": "object", "properties": {"seco": {"type": "boolean"}}}, "seco"),
    ],
)
def test_los_campos_de_un_formulario_se_leen_del_esquema(schema, campo):
    # The reading of a form, without the tray: what the server declares is what
    # the tray offers.
    campos = mcp_profundidad.campos_de_formulario(schema)
    assert len(campos) == 1
    assert campos[0]["nombre"] == campo
    assert campos[0]["opciones"]
