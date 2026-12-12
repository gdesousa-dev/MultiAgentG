"""The configuration in JSONC reads as the same document its TOML is (F-4).

The product writes its configuration in TOML, which carries comments and never
breaks them. A user arriving from the reference product writes JSONC instead
—`//` and `/* */` comments, and a trailing comma before `}` and `]` that JSON
refuses—, and a file like that used to be unreadable here for a reason that had
nothing to do with what it declared.

These tests are that side of the reader: the same values, in the same internal
shape, whether the file was written as TOML or as JSONC; a JSONC that is not
valid is an error with its line and its reason, and never a silent empty
configuration; and nothing of the file's content —a credential, a path— travels
in a message. Here nothing is spawned and no request leaves the machine.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.agent_server.agent_server import create_app

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}

#: The same configuration in the two spellings, one line per tool of the writer.
TOML = """
[agent]
mode = "build"
definition = ""

[tool_output]
max_lines = 50
max_bytes = 4096
verbose = true
"""

JSONC = """
// The configuration in JSONC: what the user brought, not what we write.
{
  "agent": {
    "mode": "build", // a trailing comma is allowed here
    "definition": "",
  },
  /* One section per block, as the TOML spells it */
  "tool_output": {"max_lines": 50, "max_bytes": 4096, "verbose": true,},
}
"""


def _escribir(carpeta: Path, nombre: str, texto: str) -> Path:
    ruta = carpeta / nombre
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def _estado(tmp_path: Path, monkeypatch) -> Path:
    estado = tmp_path / "estado"
    estado.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado))
    return estado


# --- The same values, in the same shape (the criterion, literally) ------------


def test_a_jsonc_configuration_reads_exactly_the_same_as_the_toml_one(tmp_path: Path):
    """Both files side by side: the SAME document, not two that look alike.

    The reader has one contract, so what comes out of the JSONC is the document
    `tomlkit.parse` would have built for the TOML: the same sections, the same
    values, the same tomlkit types —equal, and not merely similar.
    """
    de_toml = _escribir(tmp_path / "toml", "prefs.toml", TOML)
    de_jsonc = _escribir(tmp_path / "jsonc", "prefs.jsonc", JSONC)

    documento = mag_api._leer_toml(de_jsonc, {})

    assert documento == mag_api._leer_toml(de_toml, {})

    # The shape, said out loud: a document of tables, with the items tomlkit
    # builds —so a reader downstream cannot tell the two apart.
    assert type(documento).__name__ == "TOMLDocument"
    assert type(documento["agent"]).__name__ == "Table"
    assert documento["agent"]["mode"] == "build"
    assert isinstance(documento["agent"]["mode"], str)
    assert documento["tool_output"]["max_lines"] == 50
    assert isinstance(documento["tool_output"]["max_lines"], int)
    assert documento["tool_output"]["verbose"] is True
    assert documento["tool_output"]["max_bytes"] == 4096
    assert tuple(documento["tool_output"]) == ("max_lines", "max_bytes", "verbose")
    # What a write does with it still works: the same document serializes back.
    assert "max_lines = 50" in _dumps(documento)


def _dumps(documento) -> str:
    import tomlkit

    return tomlkit.dumps(documento)


def test_the_jsonc_twin_is_read_when_the_toml_one_is_not_there(
    tmp_path: Path, monkeypatch
):
    """The user does not have to rename the file they brought.

    `prefs.jsonc` of the state folder is what `leer_prefs` reads, because it is
    the configuration file that exists; with the TOML one written, that is the
    one that governs, and a write keeps writing the TOML name.
    """
    estado = _estado(tmp_path, monkeypatch)
    _escribir(estado, "prefs.jsonc", JSONC)

    assert mag_api._ruta_de_lectura(estado / "prefs.toml") == estado / "prefs.jsonc"
    assert mag_api.leer_prefs()["agent"]["mode"] == "build"
    assert mag_api.leer_prefs()["tool_output"]["max_lines"] == 50

    # The TOML one wins when both are there, and the product writes it.
    _escribir(estado, "prefs.toml", "[tool_output]\nmax_lines = 7\n")
    assert mag_api._ruta_de_lectura(estado / "prefs.toml") == estado / "prefs.toml"
    assert mag_api.leer_prefs()["tool_output"]["max_lines"] == 7


def test_the_layers_of_the_configuration_read_it_the_same_way(
    tmp_path: Path, monkeypatch
):
    """The project's layer and the state's are the same reader (P-120)."""
    estado = _estado(tmp_path, monkeypatch)
    _escribir(estado, "hooks.jsonc", '{\n // one comment\n"pre_tool": "ask",\n}')
    proyecto = tmp_path / "proyecto"
    _escribir(proyecto, ".mag/prefs.jsonc", '{"tool_output": {"max_lines": 3}}')

    assert mag_api.leer_hooks(base=estado)[0] == {"name": "pre_tool", "mode": "ask"}
    assert mag_api.leer_prefs(str(proyecto))["tool_output"]["max_lines"] == 3


def test_the_route_answers_a_configuration_the_user_brought(tmp_path, monkeypatch):
    """`GET /api/prefs` is the same read: no second door for a JSONC."""
    _estado(tmp_path, monkeypatch)
    _escribir(tmp_path / "estado", "prefs.jsonc", JSONC)
    cliente = TestClient(create_app(auth_token="t"), client=("127.0.0.1", 50000))

    prefs = cliente.get("/api/prefs", headers=HEADERS).json()

    assert prefs["agent"]["mode"] == "build"
    assert prefs["tool_output"] == {"max_lines": 50, "max_bytes": 4096}


# --- What is refused, and with its line ---------------------------------------


@pytest.mark.parametrize(
    ("nombre", "texto", "razon", "linea", "eco"),
    [
        (
            "unbalanced_comment",
            '{\n  "agent": { /* nunca se cierra\n    "mode": "build" },\n}',
            "comentario sin cerrar",
            "línea 2",
            "nunca se cierra",
        ),
        (
            "trailing_garbage",
            '{"agent": {"mode": "build"}} y una palabra detrás',
            "Extra data",
            "línea 1",
            "una palabra detrás",
        ),
        ("bare_value", "42\n", "objeto JSON", "línea 1", "42"),
        (
            "unterminated_string",
            '{\n  "agent": "valor sin terminar\n}',
            "cadena sin cerrar",
            "línea 2",
            "valor sin terminar",
        ),
        (
            "value_missing",
            '{\n  "agent": \n}',
            "Expecting value",
            "línea 3",
            "agent",
        ),
    ],
)
def test_a_malformed_jsonc_fails_with_its_line_and_its_reason(
    tmp_path: Path, nombre: str, texto: str, razon: str, linea: str, eco: str
):
    """A file nobody can read must not be answered as if nobody had written it."""
    ruta = _escribir(tmp_path, "prefs.jsonc", texto)

    with pytest.raises(mag_api.MagApiError) as error:
        mag_api._leer_toml(ruta, {})

    mensaje = str(error.value)
    assert "corrupto" in mensaje
    assert razon in mensaje
    assert linea in mensaje
    # The reason says what the reader expected, and never what the file held.
    assert eco not in mensaje
    assert str(tmp_path) not in mensaje


def test_a_null_value_is_refused_because_toml_has_no_null(tmp_path: Path):
    ruta = _escribir(tmp_path, "prefs.jsonc", '{"agent": {"mode": null}}')

    with pytest.raises(mag_api.MagApiError, match="null no es un valor de TOML"):
        mag_api._leer_toml(ruta, {})


def test_a_file_above_the_bound_is_refused_before_being_scanned(tmp_path: Path):
    """A configuration is prose-sized; neither a mistake nor an attack is read."""
    ruta = _escribir(tmp_path, "prefs.jsonc", '{ "x": "' + "a" * 1_000_001 + '" }')

    with pytest.raises(mag_api.MagApiError, match="más de los 1000000"):
        mag_api._leer_toml(ruta, {})


def test_the_toml_paths_errors_are_the_ones_they_have_always_been(tmp_path: Path):
    """Nothing about the TOML reader changes, neither its words nor its sniffing."""
    ruta = _escribir(tmp_path, "prefs.toml", "[[[no es toml\n")

    with pytest.raises(mag_api.MagApiError, match=r"prefs\.toml corrupto"):
        mag_api._leer_toml(ruta, {})

    # A `.toml` that starts with `{` is still refused by TOML, with TOML's
    # reason: the JSONC reader is offered what TOML cannot begin with, and no
    # error of this path is replaced by another.
    ruta = _escribir(tmp_path, "rara.toml", '{"agent": {"mode": "build"}}')
    with pytest.raises(mag_api.MagApiError) as error:
        mag_api._leer_toml(ruta, {})
    assert "línea" not in str(error.value)


def test_a_jsonc_is_asked_for_by_its_extension_or_by_its_opening(tmp_path: Path):
    """A file the product does not write is JSONC if its content says so."""
    de_jsonc = _escribir(tmp_path / "extension", "ajustes.jsonc", '{"x": 1,}')
    de_json = _escribir(tmp_path / "opening", "ajustes", '{\n "x": 1,\n}')
    de_toml = _escribir(tmp_path / "toml", "ajustes.toml", "x = 1\n")

    assert mag_api._leer_toml(de_jsonc, {}) == mag_api._leer_toml(de_toml, {})
    assert mag_api._leer_toml(de_json, {}) == mag_api._leer_toml(de_toml, {})


# --- What no message says ----------------------------------------------------


def test_no_message_names_a_path_or_a_credential(tmp_path: Path):
    secreto = "ghp_" + "a1b2c3d4e5f6g7h8i9j0"
    ruta = _escribir(
        tmp_path,
        "prefs.jsonc",
        "{\n // el comentario que no se cierra\n"
        f'  "agent": {{"mode": "build", "patron": "token={secreto}" /* nunca\n',
    )

    with pytest.raises(mag_api.MagApiError) as error:
        mag_api._leer_toml(ruta, {})

    mensaje = str(error.value)
    assert mensaje.startswith("prefs.jsonc corrupto: línea")
    assert secreto not in mensaje
    assert str(tmp_path) not in mensaje
    assert "MULTIAGENTG_HOME" not in mensaje
