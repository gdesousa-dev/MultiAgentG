"""External references of a conversation, without the vendored server (P-127).

Nothing here needs the vendor: the store is the conversation's own folder, the
gates it reuses are the ones the agent already runs, and the routes are mounted
on a bare app the way `test_gate_memoria.py` does —which is also how a
restarted server is simulated: a new store, or a new app, over the same
persistence. The one thing that is not here is the mount itself —the call
`_registrar_rutas_propias` makes, which only happens with the vendored server
behind it— because without it every route here answers 404 in the product and
nothing goes red: that cable is walked by `test_vendor_references.py`.

Nothing here leaves the machine either. For the URL cases the DNS of the
process is replaced (`tests.multiagentg.destinos_falsos.resolver_nombres`) and
only the connections to a public address are sent to a local HTTP server: the
destination the gate validates is a public one, the bytes come from this
machine, and the destinations the gate refuses are refused without opening a
connection (`sin_salida` proves it).

What is checked: that a reference is stored and survives a restart, that a
credential never gets in, that a URL the agent's web reader would not read is
refused with the very reason that reader gives, that a path is resolved against
the workspace the gate reads, and that the reference grants nothing: reading it
is a decision of the gate, taken with that same workspace.
"""

import contextlib
import json
import os
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_herramienta,
)
from multiagentg.domain.references import (
    FILE_NAME,
    PATH,
    URL,
    InvalidReference,
    referencia_por_nombre,
    valid_nombre,
)
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server import gate_ejecucion, references
from multiagentg.infrastructure.agent_server.references import References
from multiagentg.infrastructure.brain_health import destinos
from multiagentg.infrastructure.web.fetch import FetchError, read
from tests.multiagentg.destinos_falsos import (
    PUBLICO,
    resolver_nombres,
    sin_salida,
)

TOKEN = "t" * 32
CABECERAS = {"Authorization": f"Bearer {TOKEN}", "host": "127.0.0.1"}
CID = "3f6b1c2e4d5a4b7c8d9e0f1a2b3c4d5e"
#: Names that resolve to a public address, so a URL test resolves to the
#: internet without asking the DNS of this machine.
NOMBRES_PUBLICOS = {
    "docs.example.com": [PUBLICO],
    "a.example.com": [PUBLICO],
    "b.example.com": [PUBLICO],
}
#: A page as a server would serve it: what the reader has to bring back.
PAGE = (
    "<html><head><title>Documento</title></head><body>"
    "<h1>CONTENIDO-DE-LA-PAGINA</h1></body></html>"
)


@pytest.fixture
def dns_publico(monkeypatch: pytest.MonkeyPatch) -> None:
    """The names of the tests resolve to a public address: nothing is asked of
    the DNS of this machine and nothing leaves it."""
    resolver_nombres(monkeypatch, NOMBRES_PUBLICOS)


def conversation(tmp_path: Path, workspace: Path | None = None) -> Path:
    """The folder of one conversation, as the vendored server writes it.

    `meta.json` is the file that makes the conversation exist for the catalog,
    and it carries the `workspace.working_dir` the gate reads off the live
    state; `base_state.json` is the state, with the same workspace.
    """
    folder = tmp_path / "conversations" / CID
    (folder / "events").mkdir(parents=True)
    meta: dict = {"id": CID, "title": "la de las referencias"}
    state: dict = {"id": CID, "execution_status": "idle"}
    if workspace is not None:
        meta["workspace"] = {"working_dir": str(workspace)}
        state["workspace"] = {"working_dir": str(workspace)}
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (folder / "base_state.json").write_text(json.dumps(state), encoding="utf-8")
    return folder


def store_of(folder: Path) -> References:
    """The store of one conversation, read from its own folder."""
    return References(folder)


def app_de(conversations: Path | None) -> FastAPI:
    """A bare app with the reference routes, as the mount registers them."""
    app = FastAPI()
    references.registrar_rutas(app, TOKEN, conversations)
    return app


def cliente_de(conversations: Path | None) -> TestClient:
    return TestClient(app_de(conversations), client=("127.0.0.1", 50000))


@contextlib.contextmanager
def pagina_publica(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[list[str], int]]:
    """A local HTTP server that plays the web, reached by a name that resolves
    to a public address: the destination the gate validates is a public one and
    the bytes come from this machine. Yields the paths asked of it and its
    port."""

    paths: list[str] = []

    class Page(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            paths.append(self.path)
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args) -> None:
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        resolver_nombres(monkeypatch, {"pagina.test": [PUBLICO]})
        real = socket.create_connection

        def hacia_la_pagina(direccion, *args, **kwargs):
            if direccion[0] == PUBLICO:
                return real(("127.0.0.1", servidor.server_port), *args, **kwargs)
            return real(direccion, *args, **kwargs)

        monkeypatch.setattr(socket, "create_connection", hacia_la_pagina)
        yield paths, servidor.server_port
    finally:
        servidor.shutdown()
        servidor.server_close()


# --- A reference is stored, and stays ----------------------------------------


def test_una_url_se_guarda_y_sobrevive_a_un_reinicio(tmp_path, dns_publico):
    folder = conversation(tmp_path)
    stored = store_of(folder).add("https://docs.example.com/guia", "la guia")
    assert stored.kind == URL
    assert stored.id == "ref-1"
    assert stored.outside is False
    assert (folder / FILE_NAME).is_file()
    # A new store over the same folder is what a restarted server opens.
    assert [r.payload() for r in store_of(folder).list()] == [stored.payload()]


def test_lo_que_se_anade_por_la_ruta_esta_despues_de_un_reinicio(tmp_path, dns_publico):
    conversations = tmp_path / "conversations"
    conversation(tmp_path)
    with cliente_de(conversations) as cliente:
        respuesta = cliente.post(
            f"/api/conversations/{CID}/references",
            json={"target": "https://docs.example.com/guia", "note": "la guia"},
            headers=CABECERAS,
        )
        assert respuesta.status_code == 201, respuesta.text
        guardada = respuesta.json()
    # Otra app sobre la misma persistión: el reinicio del servidor.
    with cliente_de(conversations) as cliente:
        respuesta = cliente.get(
            f"/api/conversations/{CID}/references", headers=CABECERAS
        )
        assert respuesta.status_code == 200, respuesta.text
        assert respuesta.json()["conversation"] == CID
        assert respuesta.json()["references"] == [guardada]


def test_una_referencia_se_quita_por_su_id(tmp_path, dns_publico):
    folder = conversation(tmp_path)
    store = store_of(folder)
    primera = store.add("https://a.example.com/1")
    segunda = store.add("https://b.example.com/2")
    assert [r.id for r in store.list()] == ["ref-1", "ref-2"]
    assert segunda.target == "https://b.example.com/2"
    store.remove(primera.id)
    assert [r.id for r in store.list()] == ["ref-2"]
    assert [r.id for r in store_of(folder).list()] == ["ref-2"]
    with pytest.raises(InvalidReference):
        store.remove("ref-99")


def test_un_registro_roto_o_de_otra_version_es_uno_vacio(tmp_path):
    folder = conversation(tmp_path)
    (folder / FILE_NAME).write_text("no soy JSON", encoding="utf-8")
    assert store_of(folder).list() == ()
    (folder / FILE_NAME).write_text(
        json.dumps({"version": 99, "references": [{"id": "ref-1"}]}),
        encoding="utf-8",
    )
    assert store_of(folder).list() == ()


def test_un_destino_vacio_no_es_una_referencia(tmp_path):
    store = store_of(conversation(tmp_path))
    for valor in ("", "   ", None, 7):
        with pytest.raises(InvalidReference):
            store.add(valor)
    assert store.list() == ()


# --- No credential gets in ----------------------------------------------------


def test_una_url_con_credenciales_se_rechaza_con_su_motivo(tmp_path):
    store = store_of(conversation(tmp_path))
    with pytest.raises(InvalidReference) as error:
        store.add("https://usuario:secreto@docs.example.com/guia")
    assert "a URL with credentials inside" in str(error.value)
    assert store.list() == ()


def test_una_ruta_que_guarda_credenciales_se_rechaza_con_su_motivo(tmp_path):
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir()
    store = store_of(conversation(tmp_path, workspace=trabajo))
    with pytest.raises(InvalidReference) as error:
        store.add(str(trabajo / ".env"))
    assert "a path that holds credentials" in str(error.value)
    assert store.list() == ()


# --- The destination gate, at both ends ---------------------------------------


def test_los_destinos_que_la_puerta_web_veta_se_rechazan_con_su_motivo(
    tmp_path, monkeypatch
):
    resolver_nombres(
        monkeypatch,
        {"local.test": ["127.0.0.1"], "metadatos.test": ["169.254.169.254"]},
    )
    store = store_of(conversation(tmp_path))
    for nombre in ("local.test", "metadatos.test"):
        url = f"http://{nombre}/pagina"
        motivo = destinos.motivo_de_bloqueo_web(url)
        assert motivo, url
        with pytest.raises(InvalidReference) as error:
            store.add(url)
        assert str(error.value) == motivo
    assert store.list() == ()


def test_el_motivo_al_guardar_es_el_mismo_que_da_el_lector_del_agente(
    tmp_path, monkeypatch
):
    """The same gate decides at both ends, and it decides before connecting."""
    conexiones = sin_salida(monkeypatch)
    resolver_nombres(monkeypatch, {"local.test": ["127.0.0.1"]})
    url = "http://local.test/pagina"
    with pytest.raises(InvalidReference) as al_guardar:
        store_of(conversation(tmp_path)).add(url)
    with pytest.raises(FetchError) as al_leer:
        read(url)
    assert str(al_guardar.value) == str(al_leer.value)
    assert "loopback" in str(al_leer.value)
    assert conexiones == []


def test_la_url_que_se_guarda_es_la_que_lee_la_herramienta_del_agente(
    tmp_path, monkeypatch
):
    with pagina_publica(monkeypatch) as (paths, port):
        url = f"http://pagina.test:{port}/guia"
        stored = store_of(conversation(tmp_path)).add(url, "la guia")
        page = read(url)
    assert stored.kind == URL
    assert paths == ["/guia"]
    assert "CONTENIDO-DE-LA-PAGINA" in page.text


def test_un_esquema_que_no_es_http_se_rechaza(tmp_path):
    store = store_of(conversation(tmp_path))
    with pytest.raises(InvalidReference) as error:
        store.add("file:///etc/passwd")
    assert "unsupported scheme" in str(error.value)
    assert store.list() == ()


# --- The workspace the gate reads ---------------------------------------------


def test_una_ruta_se_resuelve_contra_el_espacio_de_la_puerta(tmp_path):
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir()
    store = store_of(conversation(tmp_path, workspace=trabajo))
    dentro = store.add("notas/dentro.txt", "dentro")
    assert dentro.kind == PATH
    assert dentro.outside is False
    assert dentro.path == os.path.realpath(str(trabajo / "notas" / "dentro.txt"))
    fuera = store.add(str(tmp_path / "fuera" / "secreto.txt"), "fuera")
    assert fuera.outside is True
    assert fuera.path == os.path.realpath(str(tmp_path / "fuera" / "secreto.txt"))


def test_una_ruta_de_windows_es_una_ruta_no_una_url():
    assert references.kind_of("C:/Users/u/proyecto/notas.txt") == PATH
    assert references.kind_of("https://docs.example.com/guia") == URL


# --- A named directory, reached by its name ---------------------------------


def test_un_directorio_nombrado_se_busca_por_su_nombre(tmp_path):
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir()
    store = store_of(conversation(tmp_path, workspace=trabajo))
    guardada = store.add(str(trabajo / "documentacion"), "los documentos", "docs")
    assert guardada.name == "docs"
    # The name is not an identifier: the reference keeps its id.
    assert guardada.id == "ref-1"
    # The same name asked for in another case finds the same reference.
    assert referencia_por_nombre(store.list(), "DOCS") is guardada
    assert referencia_por_nombre(store.list(), "falta") is None
    # One name, one reference: a taken name is refused with its reason.
    with pytest.raises(InvalidReference) as error:
        store.add(str(trabajo / "otra"), None, "Docs")
    assert "already a reference" in str(error.value)
    assert [r.name for r in store.list()] == ["docs"]


def test_un_nombre_que_no_es_un_nombre_se_rechaza(tmp_path):
    store = store_of(conversation(tmp_path))
    for valor in ("Doc s", "docs/", "-docs", "docs!", "d" * 65, 7):
        with pytest.raises(InvalidReference):
            store.add(str(tmp_path / "x"), None, valor)
    assert store.list() == ()


def test_el_nombre_guarda_lo_escrito_en_minusculas():
    assert valid_nombre("Docs") == "docs"
    assert valid_nombre(None) == ""
    assert valid_nombre("  plantilla-web_2 ") == "plantilla-web_2"


def test_un_registro_sin_nombres_sigue_leyendo_sus_referencias(tmp_path):
    folder = conversation(tmp_path)
    (folder / FILE_NAME).write_text(
        json.dumps(
            {
                "version": 1,
                "references": [
                    {
                        "id": "ref-1",
                        "kind": "path",
                        "target": "notas/x.txt",
                        "note": "",
                        "created_at": "",
                        "path": "",
                        "outside": False,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    stored = store_of(folder).list()
    assert [r.id for r in stored] == ["ref-1"]
    # A name that is not one is dropped, the reference is not.
    (folder / FILE_NAME).write_text(
        json.dumps(
            {
                "version": 1,
                "references": [
                    {
                        "id": "ref-1",
                        "kind": "path",
                        "target": "notas/x.txt",
                        "name": "No Es Un Nombre",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    assert [r.name for r in store_of(folder).list()] == [""]


def test_la_tilde_y_la_variable_se_expanden_con_la_casa_de_la_puerta(
    tmp_path, monkeypatch
):
    casa = tmp_path / "casa"
    casa.mkdir()
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir()
    monkeypatch.setattr(references.Path, "home", classmethod(lambda cls: casa))
    store = store_of(conversation(tmp_path, workspace=trabajo))
    con_tilde = store.add("~/docs", "con tilde", "docs")
    con_variable = store.add("$HOME/docs", "con variable", "docs-var")
    esperada = str(casa / "docs")
    assert con_tilde.path == esperada
    assert con_variable.path == esperada
    # The home is not the workspace: both leave it, and that is what the
    # `external_directory` family decides on before anything is read.
    assert con_tilde.outside is True
    assert con_variable.outside is True


def test_sin_espacio_conocido_la_ruta_se_guarda_sin_resolver(tmp_path):
    folder = conversation(tmp_path)
    (folder / "meta.json").write_text(json.dumps({"id": CID}), encoding="utf-8")
    stored = store_of(folder).add("notas/dentro.txt")
    assert stored.kind == PATH
    assert stored.path == ""
    assert stored.outside is False


# --- The reference grants nothing: the gate decides its use --------------------


def _estado_con_espacio(trabajo: Path):
    """The state the gate reads the workspace off, with this workspace."""
    return SimpleNamespace(workspace=SimpleNamespace(working_dir=str(trabajo)))


def test_leer_una_referencia_que_sale_del_espacio_es_decision_de_la_puerta(tmp_path):
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir()
    folder = conversation(tmp_path, workspace=trabajo)
    fuera = tmp_path / "fuera" / "secreto.txt"
    stored = store_of(folder).add(str(fuera), "fuera del espacio")
    assert stored.outside is True
    # The workspace is the gate's own, read the gate's own way.
    cwd = gate_ejecucion._directorio_de_trabajo(_estado_con_espacio(trabajo))
    assert cwd == str(trabajo)
    # The path is OUTSIDE the project: the gate ASKS, whatever the rules of
    # the inside would say (`read *` in allow is the default one, and a path
    # outside the project is never allowed just because of it).
    preguntado = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=ContextoDePuerta(),
        recurso=("read", stored.path),
        cwd=cwd,
    )
    assert preguntado.accion is Accion.CONFIRMAR
    assert "fuera del proyecto" in preguntado.motivo
    # A deny rule of the inside denies it in every mode, too: the reference
    # granted nothing.
    negado = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=ContextoDePuerta(reglas=(Regla("read", "*", "deny"),)),
        recurso=("read", stored.path),
        cwd=cwd,
    )
    assert negado.accion is Accion.DENEGAR
    # Only a rule of the `external_directory` family allows a path outside the
    # project, and then the mode decides as it would inside it.
    permitido = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=ContextoDePuerta(
            reglas=(
                Regla("read", "*", "allow"),
                Regla("external_directory", stored.path, "allow"),
            )
        ),
        recurso=("read", stored.path),
        cwd=cwd,
    )
    assert permitido.accion is Accion.PERMITIR
    assert "regla" in permitido.motivo


def test_una_ruta_que_la_puerta_deniega_se_rechaza_al_guardarla(tmp_path):
    """The gate denies a `.env` read by its own default rule, and the reference
    refuses that path at add time with the credential rule: the same path is
    fenced from both ends."""
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir()
    protegido = trabajo / "credenciales" / ".env"
    store = store_of(conversation(tmp_path, workspace=trabajo))
    with pytest.raises(InvalidReference):
        store.add(str(protegido))
    decision = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=ContextoDePuerta(),
        recurso=("read", str(protegido)),
        cwd=str(trabajo),
    )
    assert decision.accion is Accion.DENEGAR
    assert "deniega" in decision.motivo


# --- The routes ----------------------------------------------------------------


def test_la_ruta_guarda_lista_y_quita(tmp_path):
    conversations = tmp_path / "conversations"
    conversation(tmp_path)
    with cliente_de(conversations) as cliente:
        respuesta = cliente.post(
            f"/api/conversations/{CID}/references",
            json={"target": "notas/dentro.txt", "note": "dentro"},
            headers=CABECERAS,
        )
        assert respuesta.status_code == 201, respuesta.text
        guardada = respuesta.json()
        assert guardada["id"] == "ref-1"
        assert guardada["kind"] == PATH
        assert guardada["outside"] is False
        listado = cliente.get(f"/api/conversations/{CID}/references", headers=CABECERAS)
        assert listado.status_code == 200
        assert listado.json()["references"] == [guardada]
        quitada = cliente.delete(
            f"/api/conversations/{CID}/references/ref-1", headers=CABECERAS
        )
        assert quitada.status_code == 200, quitada.text
        assert quitada.json() == {"removed": "ref-1"}
        listado = cliente.get(f"/api/conversations/{CID}/references", headers=CABECERAS)
        assert listado.json()["references"] == []


def test_la_ruta_resuelve_una_referencia_por_su_nombre(tmp_path):
    conversations = tmp_path / "conversations"
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir()
    conversation(tmp_path, workspace=trabajo)
    with cliente_de(conversations) as cliente:
        respuesta = cliente.post(
            f"/api/conversations/{CID}/references",
            json={
                "target": str(trabajo / "documentacion"),
                "note": "los documentos",
                "name": "Docs",
            },
            headers=CABECERAS,
        )
        assert respuesta.status_code == 201, respuesta.text
        assert respuesta.json()["name"] == "docs"
        # The named directory is reached BY NAME, and the answer is the record:
        # the path it resolved to. Reading it is the agent's action, and the
        # gate decides it.
        por_nombre = cliente.get(
            f"/api/conversations/{CID}/references/by-name/docs", headers=CABECERAS
        )
        assert por_nombre.status_code == 200, por_nombre.text
        assert por_nombre.json()["name"] == "docs"
        assert por_nombre.json()["target"] == str(trabajo / "documentacion")
        # The same name asked for in another case, and one that is not there.
        assert (
            cliente.get(
                f"/api/conversations/{CID}/references/by-name/DOCS", headers=CABECERAS
            ).status_code
            == 200
        )
        assert (
            cliente.get(
                f"/api/conversations/{CID}/references/by-name/falta", headers=CABECERAS
            ).status_code
            == 404
        )
        # A name already taken is refused with its reason.
        repetida = cliente.post(
            f"/api/conversations/{CID}/references",
            json={"target": str(trabajo / "otra"), "name": "docs"},
            headers=CABECERAS,
        )
        assert repetida.status_code == 400
        assert "already a reference" in repetida.json()["detail"]


def test_la_ruta_rechaza_un_destino_vetado_con_su_motivo(tmp_path, monkeypatch):
    resolver_nombres(monkeypatch, {"local.test": ["127.0.0.1"]})
    conversations = tmp_path / "conversations"
    conversation(tmp_path)
    with cliente_de(conversations) as cliente:
        respuesta = cliente.post(
            f"/api/conversations/{CID}/references",
            json={"target": "http://local.test/pagina"},
            headers=CABECERAS,
        )
        assert respuesta.status_code == 400
        assert "loopback" in respuesta.json()["detail"]
        assert not (conversations / CID / FILE_NAME).exists()


def test_la_ruta_exige_su_credencial(tmp_path):
    conversations = tmp_path / "conversations"
    conversation(tmp_path)
    with cliente_de(conversations) as cliente:
        for metodo, ruta in (
            ("get", f"/api/conversations/{CID}/references"),
            (
                "post",
                f"/api/conversations/{CID}/references",
            ),
            ("delete", f"/api/conversations/{CID}/references/ref-1"),
            ("get", f"/api/conversations/{CID}/references/by-name/docs"),
        ):
            respuesta = getattr(cliente, metodo)(ruta, headers={"host": "127.0.0.1"})
            assert respuesta.status_code in (401, 403), (metodo, respuesta.text)


def test_una_conversacion_que_no_esta_da_404(tmp_path):
    conversations = tmp_path / "conversations"
    conversations.mkdir()
    with cliente_de(conversations) as cliente:
        assert (
            cliente.get(
                f"/api/conversations/{CID}/references", headers=CABECERAS
            ).status_code
            == 404
        )
        assert (
            cliente.post(
                f"/api/conversations/{CID}/references",
                json={"target": "https://docs.example.com/x"},
                headers=CABECERAS,
            ).status_code
            == 404
        )
        assert (
            cliente.post(
                "/api/conversations/no-es-uuid/references",
                json={"target": "https://docs.example.com/x"},
                headers=CABECERAS,
            ).status_code
            == 404
        )


def test_un_cuerpo_que_no_es_json_da_400(tmp_path):
    conversations = tmp_path / "conversations"
    conversation(tmp_path)
    with cliente_de(conversations) as cliente:
        respuesta = cliente.post(
            f"/api/conversations/{CID}/references",
            content="no soy json",
            headers={**CABECERAS, "Content-Type": "application/json"},
        )
        assert respuesta.status_code == 400


def test_sin_directorio_de_conversaciones_no_hay_rutas(tmp_path):
    """A server that does not know where its conversations live registers
    nothing: there is no half-featured surface."""
    app = app_de(None)
    assert not [
        ruta for ruta in app.routes if "/references" in getattr(ruta, "path", "")
    ]
