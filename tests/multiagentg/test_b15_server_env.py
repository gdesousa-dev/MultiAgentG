"""The persisted server environment: `[server]` of `prefs.toml` (B-15).

Three knobs —the variables the server runs with, the loopback name it answers
to and the extra origins the CORS policy admits— live in ONE section of the file
the product points the user at, read from the state folder and from a project's
`.mag` layer with the precedence `presupuesto.section_in_force` already gives
`[presupuesto]` (B-34) and `[websearch]` (B-41). That reader, and not
`mag_api.leer_prefs`, is the point: that function projects only the sections
`PREFS_DEFECTO` announces, and this one's keys are chosen by whoever writes
them, so announcing them would be a second meaning for the same key.

What is measured here, per row of the audit:

- a variable persists and is read back by name, from the state folder, with a
  project's layer over it for the keys it declares;
- a hostname is a loopback name or the bind's own refusal, decided by the one
  function that decides the bind (`resolve_bind_host`, ADR 0002);
- an origin is admitted by the one function that decides an Origin
  (`origin_allowed`, P-059), so the knob widens the policy to another loopback
  origin and to nothing else;
- a credential never takes: whichever file declared it, the value carries a
  provider key or a credential assignment (`domain.secretos.hallazgos`, B-09)
  and the key contributes nothing;
- a change that changes nothing writes nothing: the file is left as it was,
  which is what makes the restart that follows a change the only one there is.
"""

from pathlib import Path

import pytest

from multiagentg.domain.server_env import ServerEnv, ServerEnvError, forma_de_origen
from multiagentg.infrastructure.agent_server import entorno_servidor
from multiagentg.infrastructure.agent_server.mag_api import CARPETA_MAG

#: A variable whose name the operating system accepts and whose value is text.
VARIABLE = "MAG_MI_VARIABLE"
VALOR = "un-valor-de-texto"


@pytest.fixture
def estado(tmp_path, monkeypatch) -> Path:
    """A state folder of this test, and nothing else: `MULTIAGENTG_HOME`."""
    carpeta = tmp_path / "estado"
    carpeta.mkdir()
    monkeypatch.setenv("MULTIAGENTG_HOME", str(carpeta))
    return carpeta


# --- The shape of a value, in the domain ------------------------------------


def test_un_nombre_de_variable_es_uno_que_el_sistema_acepta():
    from multiagentg.domain.server_env import nombre_variable

    assert nombre_variable(" mag_uno ") == "mag_uno"
    assert nombre_variable("_MAYUS_9") == "_MAYUS_9"
    for nombre in ("", "9mag", "mag-uno", "mag uno", "a" * 65):
        with pytest.raises(ServerEnvError):
            nombre_variable(nombre)


def test_el_valor_vacio_y_la_credencial_se_rechazan_en_el_dominio():
    from multiagentg.domain.server_env import valor_de_variable

    with pytest.raises(ServerEnvError):
        valor_de_variable("   ")
    with pytest.raises(ServerEnvError):
        valor_de_variable("sk-" + "a" * 40)
    with pytest.raises(ServerEnvError):
        valor_de_variable("MAG_TOKEN=es-un-secreto")
    assert valor_de_variable(" un valor ") == "un valor"


def test_un_origen_tiene_forma_de_origen():
    forma_de_origen("http://127.0.0.1:5173")
    forma_de_origen("tauri://localhost")
    for origen in ("", "127.0.0.1:5173", "http://127.0.0.1/app", "origen://x"):
        with pytest.raises(ServerEnvError):
            forma_de_origen(origen)


def test_la_seccion_de_un_fichero_se_lee_sin_inventar_nada():
    from multiagentg.domain.server_env import from_dict

    vacio = from_dict({})
    assert vacio.hostname == "" and vacio.cors == () and vacio.env == {}
    leido = from_dict(
        {
            "hostname": "localhost",
            "cors": ["http://127.0.0.1:5173"],
            "env": {"B": "dos", "A": "uno"},
            "una-clave-del-futuro": 1,
        }
    )
    assert leido.hostname == "localhost"
    assert leido.cors == ("http://127.0.0.1:5173",)
    assert leido.env == {"A": "uno", "B": "dos"}


# --- The file, and the two layers -------------------------------------------


def test_una_variable_se_guarda_y_se_lee_por_su_nombre(estado):
    entorno_servidor.fijar_variable(VARIABLE, VALOR, carpeta=estado)
    assert entorno_servidor.leer(carpeta=estado).env[VARIABLE] == VALOR
    # The file is the one the product points the user at, and only that one
    # section of it has grown.
    texto = (estado / "prefs.toml").read_text(encoding="utf-8")
    assert f"[{entorno_servidor.SECCION}.env]" in texto
    assert VARIABLE in texto and VALOR in texto


def test_quitar_una_variable_que_no_estaba_no_escribe_nada(estado):
    antes = (
        (estado / "prefs.toml").read_bytes()
        if (estado / "prefs.toml").exists()
        else b""
    )
    entorno_servidor.quitar_variable("MAG_QUE_NO_ESTA", carpeta=estado)
    despues = (
        (estado / "prefs.toml").read_bytes()
        if (estado / "prefs.toml").exists()
        else b""
    )
    assert antes == despues


def test_set_de_un_valor_ya_guardado_no_reescribe_el_fichero(estado):
    entorno_servidor.fijar_variable(VARIABLE, VALOR, carpeta=estado)
    con_marca = (estado / "prefs.toml").read_bytes()
    entorno_servidor.fijar_variable(VARIABLE, VALOR, carpeta=estado)
    assert (estado / "prefs.toml").read_bytes() == con_marca


def test_la_capa_del_proyecto_no_toca_el_servidor(tmp_path, estado):
    """The environment, the name and the origins of the server are the user's:
    a repository that set one would reach past its own folder (ADR-0086)."""
    (estado / "prefs.toml").write_text(
        '[server]\nhostname = "localhost"\n[server.env]\nA = "del-estado"\nB = "queda"\n',
        encoding="utf-8",
    )
    proyecto = tmp_path / "proyecto"
    (proyecto / CARPETA_MAG).mkdir(parents=True)
    (proyecto / CARPETA_MAG / "prefs.toml").write_text(
        '[server.env]\nA = "del-proyecto"\n', encoding="utf-8"
    )
    en_fuerza = entorno_servidor.leer(str(proyecto), carpeta=estado)
    assert en_fuerza.env == {"A": "del-estado", "B": "queda"}
    # Sin capa, el estado entero.
    assert entorno_servidor.leer(carpeta=estado).env == {
        "A": "del-estado",
        "B": "queda",
    }


def test_una_credencial_en_el_fichero_no_se_honra(estado, caplog):
    import logging

    (estado / "prefs.toml").write_text(
        '[server.env]\nMAG_CLAVE = "sk-' + "a" * 40 + '"\nMAG_SANA = "texto"\n',
        encoding="utf-8",
    )
    with caplog.at_level(logging.WARNING, logger="multiagentg.agent_server"):
        en_fuerza = entorno_servidor.leer(carpeta=estado)
    assert en_fuerza.env == {"MAG_SANA": "texto"}
    assert "MAG_CLAVE" in caplog.text
    assert "sk-" not in caplog.text


def test_una_seccion_ilegible_deja_los_valores_por_defecto(estado):
    from multiagentg.domain.server_env import ServerEnv as Vacio

    (estado / "prefs.toml").write_text("[server]\nhostname = 3\n", encoding="utf-8")
    assert entorno_servidor.leer(carpeta=estado) == Vacio()


def test_el_resto_del_fichero_sobrevive_a_una_escritura(estado):
    (estado / "prefs.toml").write_text(
        "# un comentario del usuario\n[general]\nwrap_lines = false\n", encoding="utf-8"
    )
    entorno_servidor.fijar_variable(VARIABLE, VALOR, carpeta=estado)
    texto = (estado / "prefs.toml").read_text(encoding="utf-8")
    assert "# un comentario del usuario" in texto
    assert "[general]" in texto and "wrap_lines = false" in texto


# --- The policy whose value the product admits -------------------------------


def test_el_hostname_guardado_pasa_por_la_decision_del_bind(estado):
    entorno_servidor.fijar_hostname("localhost", carpeta=estado)
    # El nombre queda en el fichero como se escribió, y el bind devuelve el
    # loopback real: `resolve_bind_host` normaliza todo nombre aceptado a
    # 127.0.0.1, que es la única interfaz a la que este producto escucha.
    assert entorno_servidor.leer(carpeta=estado).hostname == "localhost"
    assert entorno_servidor.hostname_en_fuerza() == "127.0.0.1"
    # El comodín que la fila del informe nombra sigue rechazado, con la razón
    # que el bind da siempre (ADR 0002).
    with pytest.raises(entorno_servidor.EntornoServidorError):
        entorno_servidor.fijar_hostname("0.0.0.0", carpeta=estado)
    assert entorno_servidor.leer(carpeta=estado).hostname == "localhost"


def test_un_hostname_ilegible_a_mano_deja_el_bind_por_defecto(estado):
    (estado / "prefs.toml").write_text(
        '[server]\nhostname = "0.0.0.0"\n', encoding="utf-8"
    )
    assert entorno_servidor.hostname_en_fuerza() == ""


def test_quitar_el_hostname_devuelve_el_por_defecto_del_bind(estado):
    entorno_servidor.fijar_hostname("localhost", carpeta=estado)
    entorno_servidor.quitar_hostname(carpeta=estado)
    assert entorno_servidor.hostname_en_fuerza() == ""
    assert entorno_servidor.leer(carpeta=estado).hostname == ""


def test_los_origenes_cors_los_admite_la_decision_de_origen(estado):
    entorno_servidor.fijar_origen("http://127.0.0.1:5173", carpeta=estado)
    assert entorno_servidor.origenes_cors() == ["http://127.0.0.1:5173"]
    with pytest.raises(entorno_servidor.EntornoServidorError):
        entorno_servidor.fijar_origen("http://example.com", carpeta=estado)
    with pytest.raises(entorno_servidor.EntornoServidorError):
        entorno_servidor.fijar_origen("http://127.0.0.1:5173/app", carpeta=estado)
    cambiado, estado = entorno_servidor.quitar_origen(
        "http://127.0.0.1:5173", carpeta=estado
    )
    assert cambiado and estado.cors == ()
    assert entorno_servidor.origenes_cors() == []


def test_un_origen_que_la_decision_no_admite_queda_fuera_del_fichero(estado):
    """Escrito a mano: no se honra, y se dice por qué sin romper el arranque."""
    (estado / "prefs.toml").write_text(
        '[server]\ncors = ["http://127.0.0.1:5173", "http://no-es-mia.example"]\n',
        encoding="utf-8",
    )
    assert entorno_servidor.origenes_cors() == ["http://127.0.0.1:5173"]


def test_el_entorno_del_proceso_gana_sobre_el_fichero(estado, monkeypatch):
    entorno_servidor.fijar_variable(VARIABLE, VALOR, carpeta=estado)
    monkeypatch.setenv(VARIABLE, "del-lanzador")
    assert entorno_servidor.entorno_del_servidor()[VARIABLE] == "del-lanzador"
    monkeypatch.delenv(VARIABLE)
    assert entorno_servidor.entorno_del_servidor()[VARIABLE] == VALOR


def test_los_nombres_nunca_los_valores(estado):
    entorno_servidor.fijar_variable("MAG_OTRA", "otro-valor", carpeta=estado)
    entorno_servidor.fijar_variable(VARIABLE, VALOR, carpeta=estado)
    assert entorno_servidor.nombres_de_variables() == ("MAG_MI_VARIABLE", "MAG_OTRA")


def test_el_documento_solo_lleva_lo_que_hay():
    assert ServerEnv().documento() == {}
    assert ServerEnv(hostname="localhost").documento() == {"hostname": "localhost"}
