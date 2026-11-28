"""The project's instructions beside `AGENTS.md`: globs, URLs and refusals (B-30).

`infrastructure/reglas.py` reads `AGENTS.md` and the `*.md` of `.mag/reglas/`: a
fixed name, from the working directory up to the git top. This is the declaration
that adds the two shapes it cannot express, and the two refusals that must hold
before anything is read: a credential (P-121, `domain.secretos`) and a destination
the agent could not reach either (P-117,
`brain_health.destinos.motivo_de_bloqueo_web`).

What is measured here is the extension and the refusals, with the real functions —
no fake destination gate and no fake secret scan— so a change in either shows up
here. The private-link refusal is the one the acceptance criterion names.
"""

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


def _declarar(**campos):
    return declaracion(campos)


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


def test_una_direccion_de_lan_si_se_alcanza():
    """The destination gate the agent uses refuses loopback and link-local, and a
    LAN is not one of them: the instruction layer has no MORE reach than the agent."""
    assert not motivo_de_url("http://192.168.1.10/GUIDELINES.md")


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


def test_la_lectura_de_una_url_privada_no_se_intenta(tmp_path):
    """The refusal travels in place of the content: nothing is fetched."""
    texto = texto_de(_declarar(objetivo=LOOPBACK[0]), tmp_path)
    assert LOOPBACK[0] in texto and "http" not in texto.split(LOOPBACK[0], 1)[0]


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


def test_una_declaracion_invalida_se_dice_con_su_motivo(tmp_path):
    (tmp_path / ".mag").mkdir()
    (tmp_path / ".mag" / "instrucciones.toml").write_text(
        '[[instrucciones]]\nobjetivo = "http://127.0.0.1/x"\n', encoding="utf-8"
    )
    # A loopback URL is not a credential, so the declaration is valid: it is the
    # READ, not the declaration, that the destination gate refuses.
    assert len(declaradas(tmp_path)) == 1
    assert "127.0.0.1" in texto_de(declaradas(tmp_path)[0], tmp_path)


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
