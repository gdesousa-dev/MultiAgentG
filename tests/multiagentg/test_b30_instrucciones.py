"""The project's instructions beside `AGENTS.md`: globs, URLs and refusals (B-30).

`infrastructure/reglas.py` reads `AGENTS.md` and the `*.md` of `.mag/reglas/`: a
fixed name, from the working directory up to the git top. This is the declaration
that adds the two shapes it cannot express, and the two refusals that must hold
before anything is read: a credential (P-121, `domain.secretos`) and a destination
the agent could not reach either (P-117,
`brain_health.destinos.motivo_de_bloqueo_web`).

What is measured here is the extension and the refusals, with the real functions —
no fake destination gate and no fake secret scan— so a change in either shows up
here. The private-link refusal is the one the acceptance criterion names, and it is
measured by what was NOT asked of the network, not by the words of the answer.
"""

import contextlib
import gc
import socket
import threading
import warnings
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from multiagentg.domain.instrucciones import (
    GLOB,
    MAX_INSTRUCCIONES,
    TEXTO,
    URL,
    InstruccionInvalida,
    declaracion,
    declaraciones,
    forma_de,
    negar_secretos,
)
from multiagentg.infrastructure.agent_server.instrucciones import (
    InstruccionesError,
    declaradas,
    encabezado,
    leer_globs,
    motivo_de_url,
    texto_de,
)
from tests.multiagentg.destinos_falsos import (
    PUBLICO,
    RESPUESTAS_QUE_CAMBIAN,
    resolver_nombres,
    resolver_por_turnos,
    sin_salida,
)

#: A link that only this machine answers, the one the destination gate refuses.
LOOPBACK = [
    "http://127.0.0.1:8000/GUIDELINES.md",
    "http://localhost/GUIDELINES.md",
    "http://[::1]/GUIDELINES.md",
]
#: The addresses of the link layer, also refused: on a cloud machine that is the
#: metadata service, which hands out credentials to whoever asks.
ENLACE_LOCAL = [
    "http://169.254.169.254/GUIDELINES.md",
    "http://[fe80::1]/GUIDELINES.md",
]
#: The same destinations written so that whoever reads the text sees another one, or
#: none: urllib connects to this machine or to the metadata service all the same.
DE_OTRA_FORMA = [
    "http://%31%32%37.0.0.1/GUIDELINES.md",
    "http://127.0.0.1%3A8000/GUIDELINES.md",
    "http://127.0.0.1:+80/GUIDELINES.md",
    "http://%5B127.0.0.1%5D/GUIDELINES.md",
    "http://%31%36%39.254.169.254/GUIDELINES.md",
    "http://0.0.0.0:8000/GUIDELINES.md",
    "http://[::]/GUIDELINES.md",
]
VETADAS = [*LOOPBACK, *ENLACE_LOCAL, *DE_OTRA_FORMA]


def _declarar(**campos):
    return declaracion(campos)


@pytest.fixture
def conexiones(monkeypatch):
    """Every connection asked for, and none of them leaves."""
    resolver_nombres(monkeypatch, {"localhost": ["127.0.0.1"]})
    monkeypatch.setenv("NO_PROXY", "*")
    return sin_salida(monkeypatch)


@contextlib.contextmanager
def _servidor(rutas: dict[str, tuple[int, str]]) -> Iterator[tuple[list[str], int]]:
    """A server on this machine: `rutas` maps a path to its status and its body,
    or its `Location` for a redirect. It yields the paths asked of it and its
    port."""
    pedidas: list[str] = []

    class Pagina(BaseHTTPRequestHandler):
        def do_GET(self):
            pedidas.append(self.path)
            estado, valor = rutas[self.path]
            cuerpo = valor.encode()
            self.send_response(estado)
            if 300 <= estado < 400:
                self.send_header("Location", valor)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, format, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Pagina)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield pedidas, servidor.server_port
    finally:
        servidor.shutdown()
        servidor.server_close()


@contextlib.contextmanager
def _web(
    monkeypatch, rutas: dict[str, tuple[int, str]]
) -> Iterator[tuple[list[str], list[tuple]]]:
    """`_servidor` playing `guia.example`, a public host. It yields the paths
    asked of it and every address a connection was asked for: only the address of
    `guia.example` reaches the server, the rest does not leave."""
    conexiones: list[tuple] = []
    real = socket.create_connection
    with _servidor(rutas) as (pedidas, puerto):

        def solo_la_publica(direccion, *args, **kwargs):
            conexiones.append(direccion)
            if direccion[0] != PUBLICO:
                raise OSError("el test no deja salir nada")
            return real(("127.0.0.1", puerto), *args, **kwargs)

        resolver_nombres(
            monkeypatch, {"guia.example": [PUBLICO], "localhost": ["127.0.0.1"]}
        )
        monkeypatch.setattr(socket, "create_connection", solo_la_publica)
        monkeypatch.setenv("NO_PROXY", "*")
        yield pedidas, conexiones


# --- The two shapes -----------------------------------------------------------


def test_un_glob_y_una_url_son_las_dos_formas():
    assert _declarar(objetivo="docs/*.md").forma == GLOB
    assert _declarar(objetivo="https://example.com/G.md").forma == URL


def test_la_forma_se_declara_y_una_desconocida_es_un_error():
    assert _declarar(objetivo="docs/*.md", forma="glob").forma == GLOB
    with pytest.raises(InstruccionInvalida):
        _declarar(objetivo="docs/*.md", forma="carpeta")


def test_una_ruta_windows_no_es_un_esquema():
    """`C:/Users/u` is a path, and the distinction `references.kind_of` already makes."""
    assert forma_de("C:/Users/u/doc.md") == GLOB


def test_un_campo_desconocido_no_se_admite():
    with pytest.raises(InstruccionInvalida):
        _declarar(objetivo="a.md", desconocido="x")


def test_una_instruccion_sin_objetivo_puede_ser_solo_texto():
    assert _declarar(texto="responde en inglés").forma == TEXTO
    with pytest.raises(InstruccionInvalida):
        declaracion({})


def test_el_tope_de_instrucciones_manda():
    crudas = [{"objetivo": f"a{i}.md"} for i in range(MAX_INSTRUCCIONES)]
    assert len(declaraciones(crudas)) == MAX_INSTRUCCIONES
    with pytest.raises(InstruccionInvalida):
        declaraciones([*crudas, {"objetivo": "de-mas.md"}])


# --- A credential is refused (P-121, `domain.secretos`) -----------------------


@pytest.mark.parametrize(
    "con_credencial",
    [
        "https://user:clave@example.com/G.md",
        "https://example.com/?api_key=sk-abcdefghijklmnop",
        "../../.multiagentg/.env",
        "docs/*.md",  # not this one — the note below carries it
    ],
)
def test_un_objetivo_con_credencial_no_es_una_instruccion(con_credencial):
    with pytest.raises(InstruccionInvalida):
        declaracion({"objetivo": con_credencial, "nota": "token: sk-abcdefghijklmnop"})


def test_la_nota_tambien_pasa_por_la_regla():
    with pytest.raises(InstruccionInvalida):
        declaracion({"objetivo": "a.md", "nota": "password: demasiadolarga123"})


def test_negar_secretos_nombra_lo_que_se_vio_y_no_la_credencial():
    with pytest.raises(InstruccionInvalida) as visto:
        negar_secretos("https://user:hunter2@example.com")
    assert "hunter2" not in str(visto.value)


# --- A URL is a destination: the destination gate decides (P-117) --------------


@pytest.mark.parametrize("privada", [*LOOPBACK, *ENLACE_LOCAL])
def test_una_url_que_el_agente_no_alcanza_se_veta(privada):
    assert motivo_de_url(privada)


def test_una_url_publica_no_tiene_motivo():
    assert not motivo_de_url("https://example.com/G.md")


def test_a_lan_address_takes_the_users_list(tmp_path, monkeypatch):
    """A repository declares the address: only the user's own list opens the LAN."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    url = "http://192.168.1.10/GUIDELINES.md"
    assert "destino no permitido" in motivo_de_url(url)
    (tmp_path / "prefs.toml").write_text(
        '[web]\nprivate_destinations = ["192.168.1.10"]\n', encoding="utf-8"
    )
    assert not motivo_de_url(url)


@pytest.mark.parametrize("esquema", ["file:///etc/passwd", "ftp://example.com/x"])
def test_un_esquema_que_no_es_http_se_veta(esquema):
    assert "esquema" in motivo_de_url(esquema) or "scheme" in motivo_de_url(esquema)


def test_una_url_con_credencial_se_veta_con_su_tipo():
    assert "credentials inside" in motivo_de_url("https://user:pass@example.com/x")


# --- The glob resolves inside the project and nowhere else --------------------


def test_un_glob_resuelve_los_ficheros_que_nombra(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("A", encoding="utf-8")
    (tmp_path / "docs" / "b.md").write_text("B", encoding="utf-8")
    rutas = leer_globs(tmp_path, "docs/*.md")
    assert [r.name for r in rutas] == ["a.md", "b.md"]


def test_un_glob_que_quiere_salir_del_proyecto_no_resuelve_nada(tmp_path):
    (tmp_path / "a.md").write_text("A", encoding="utf-8")
    assert leer_globs(tmp_path, "../../a.md") == []
    assert leer_globs(tmp_path, "/a.md") == []


def test_un_glob_sin_coincidencias_se_dice_en_el_texto(tmp_path):
    assert texto_de(_declarar(objetivo="no/*.md"), tmp_path).startswith(
        "(the glob no/*.md names no file)"
    )


def test_el_texto_de_un_fichero_se_lee(tmp_path):
    (tmp_path / "a.md").write_text("contenido", encoding="utf-8")
    assert texto_de(_declarar(objetivo="*.md"), tmp_path) == "contenido"


@pytest.mark.parametrize("vetada", VETADAS)
def test_la_lectura_de_una_url_vetada_no_se_intenta(vetada, conexiones, tmp_path):
    """The refusal travels in place of the content: nothing is fetched."""
    texto = texto_de(_declarar(objetivo=vetada), tmp_path)
    assert conexiones == []
    assert texto.startswith(f"(the instruction at {vetada} cannot be read: ")


def test_el_encabezado_de_un_proyecto_no_pide_una_url_vetada(conexiones, tmp_path):
    """The path a run takes: a repository's own file names the address."""
    (tmp_path / ".mag").mkdir()
    (tmp_path / ".mag" / "instrucciones.toml").write_text(
        '[[instrucciones]]\nobjetivo = "http://169.254.169.254/latest/meta-data"\n',
        encoding="utf-8",
    )
    assert "cannot be read" in encabezado(tmp_path)
    assert conexiones == []


# --- The address connected to is the one that was checked ----------------------


@pytest.mark.parametrize("esquema", ["http", "https"])
@pytest.mark.parametrize("caso", RESPUESTAS_QUE_CAMBIAN)
def test_un_nombre_que_al_conectar_contesta_otra_cosa_no_se_alcanza(
    monkeypatch, conexiones, tmp_path, caso, esquema
):
    resolver_por_turnos(monkeypatch, *RESPUESTAS_QUE_CAMBIAN[caso])
    url = f"{esquema}://hostil.test/GUIDELINES.md"
    texto = texto_de(_declarar(objetivo=url), tmp_path)
    assert conexiones == []
    assert "cannot be read" in texto and "destino no permitido" in texto


def test_un_proxy_del_entorno_en_esta_maquina_se_sigue_usando(monkeypatch, tmp_path):
    """The proxy is the environment's and not the destination: it is not vetoed."""
    url = "http://guia.example/guia"
    resolver_nombres(monkeypatch, {"guia.example": [PUBLICO]})
    monkeypatch.delenv("NO_PROXY", raising=False)
    with _servidor({url: (200, "REGLAS")}) as (pedidas, puerto):
        monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{puerto}")
        texto = texto_de(_declarar(objetivo=url), tmp_path)
    assert texto == "REGLAS"
    assert pedidas == [url]


# --- Every address a read is sent to is a destination too ----------------------


@pytest.mark.parametrize("codigo", [302, 307, 308])
@pytest.mark.parametrize(
    "destino",
    [
        "http://127.0.0.1:8000/secreto",
        "//127.0.0.1/secreto",
        "http://localhost/secreto",
        "http://169.254.169.254/latest/meta-data",
        "http://%31%32%37.0.0.1/secreto",
        "ftp://127.0.0.1/secreto",
    ],
)
def test_una_redireccion_a_una_direccion_vetada_no_se_sigue(
    monkeypatch, tmp_path, destino, codigo
):
    with _web(monkeypatch, {"/guia": (codigo, destino)}) as (pedidas, conexiones):
        texto = texto_de(_declarar(objetivo="http://guia.example/guia"), tmp_path)
    assert conexiones == [(PUBLICO, 80)]
    assert pedidas == ["/guia"]
    assert "cannot be read: it redirects to a refused address" in texto


@pytest.mark.parametrize("codigo", [301, 302, 303, 307, 308])
@pytest.mark.parametrize(
    "destino",
    ["http://guia.example/docs/nueva", "//guia.example/docs/nueva", "nueva"],
)
def test_una_redireccion_a_una_direccion_permitida_se_sigue(
    monkeypatch, tmp_path, destino, codigo
):
    rutas = {"/docs/guia": (codigo, destino), "/docs/nueva": (200, "REGLAS")}
    with _web(monkeypatch, rutas) as (pedidas, _):
        texto = texto_de(_declarar(objetivo="http://guia.example/docs/guia"), tmp_path)
    assert texto == "REGLAS"
    assert pedidas == ["/docs/guia", "/docs/nueva"]


@pytest.mark.parametrize(
    "firma",
    [
        "X-Amz-Credential=AKIAIOSFODNN7EXAMPLE%2F20261226&X-Amz-Signature=0a1b2c3d",
        "jwt=eyJhbGciOiJub25lIn0.eyJzdWIiOiJwcnVlYmEifQ.c2luLWZpcm1h",
        "token=una-firma-de-un-solo-uso",
    ],
)
def test_una_redireccion_firmada_se_sigue(monkeypatch, tmp_path, firma):
    """The signature of a redirect is the server's, not a credential of the user:
    the same address declared in the user's file is still refused."""
    destino = f"http://guia.example/descarga?{firma}"
    assert "credential" in motivo_de_url(destino)
    rutas = {
        "/guia": (302, destino),
        f"/descarga?{firma}": (200, "REGLAS"),
    }
    with _web(monkeypatch, rutas) as (pedidas, _):
        texto = texto_de(_declarar(objetivo="http://guia.example/guia"), tmp_path)
    assert texto == "REGLAS"
    assert pedidas == ["/guia", f"/descarga?{firma}"]


def test_un_error_del_servidor_se_dice_y_no_queda_abierto(monkeypatch, tmp_path):
    with (
        _web(monkeypatch, {"/guia": (404, "no hay nada")}),
        warnings.catch_warnings(record=True) as avisos,
    ):
        warnings.simplefilter("always")
        texto = texto_de(_declarar(objetivo="http://guia.example/guia"), tmp_path)
        gc.collect()
    assert "404" in texto
    assert [str(a.message) for a in avisos if a.category is ResourceWarning] == []


# --- The header, and a project that declares nothing --------------------------


def test_el_encabezado_lleva_el_glob_y_la_nota(tmp_path):
    (tmp_path / ".mag").mkdir()
    (tmp_path / "a.md").write_text("REGLAS", encoding="utf-8")
    (tmp_path / ".mag" / "instrucciones.toml").write_text(
        '[[instrucciones]]\nobjetivo = "*.md"\nnota = "la guía"\n', encoding="utf-8"
    )
    encabezado_ = encabezado(tmp_path)
    assert "REGLAS" in encabezado_
    assert "la guía" in encabezado_


def test_sin_declaracion_no_hay_encabezado(tmp_path):
    assert encabezado(tmp_path) == ""


def test_un_toml_roto_no_se_inventa_un_encabezado(tmp_path):
    (tmp_path / ".mag").mkdir()
    (tmp_path / ".mag" / "instrucciones.toml").write_text("[[[roto", encoding="utf-8")
    assert encabezado(tmp_path) == ""
    with pytest.raises(InstruccionesError):
        declaradas(tmp_path)


def test_una_declaracion_invalida_se_dice_con_su_motivo(conexiones, tmp_path):
    (tmp_path / ".mag").mkdir()
    (tmp_path / ".mag" / "instrucciones.toml").write_text(
        '[[instrucciones]]\nobjetivo = "http://127.0.0.1/x"\n', encoding="utf-8"
    )
    # A loopback URL is not a credential, so the declaration is valid: it is the
    # READ, not the declaration, that the destination gate refuses.
    assert len(declaradas(tmp_path)) == 1
    assert "loopback" in texto_de(declaradas(tmp_path)[0], tmp_path)
    assert conexiones == []


def test_comprobar_ensena_las_formas_y_los_ficheros(tmp_path):
    (tmp_path / ".mag").mkdir()
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "g.md").write_text("G", encoding="utf-8")
    (tmp_path / ".mag" / "instrucciones.toml").write_text(
        '[[instrucciones]]\nobjetivo = "docs/*.md"\n', encoding="utf-8"
    )
    from multiagentg.infrastructure.agent_server.instrucciones import comprobar

    filas = comprobar(tmp_path)["declaradas"]
    assert filas[0]["forma"] == GLOB
    assert filas[0]["ficheros"] == [str(tmp_path / "docs" / "g.md")]
