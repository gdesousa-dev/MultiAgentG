"""Export and import of a conversation, without the vendored server (P-113).

The module is the persistence of the conversation —files the server writes and
reads— so its rules can be checked without one: what a file that is not of this
format gets refused with, what the round trip keeps, and that a key never
travels in either direction. The mounted server, its routes and its credentials
are covered by `test_vendor_export_import.py`.
"""

import json

import pytest

from multiagentg.domain.agent_def import OVERLAY_FIELD
from multiagentg.infrastructure.agent_server import exportacion, request_overlay
from tests.multiagentg.llamadas import as_it_leaves

ID = "3210c06baf2746868860decf109c7342"
CLAVE = "CLAVE-REAL-Q113-abcdefghijklmnopqrstuvwxyz"


def _evento(identificador: str, texto: str, padre: str | None = None) -> dict:
    return {
        "id": identificador,
        "timestamp": "2026-11-12T10:00:00.000000",
        "source": "user",
        "parent_id": padre,
        "llm_message": {
            "role": "user",
            "content": [{"cache_prompt": False, "type": "text", "text": texto}],
            "thinking_blocks": [],
        },
        "activated_skills": [],
        "extended_content": [],
        "kind": "MessageEvent",
    }


def _documento(**cambios) -> dict:
    documento = {
        "formato": exportacion.FORMATO,
        "version": exportacion.VERSION,
        "id": ID,
        "exportado": "2026-11-12T10:00:00+00:00",
        "meta": {
            "id": "3210c06b-af27-4686-8860-decf109c7342",
            "workspace": {
                "working_dir": "/tmp/espacio",
                "kind": "LocalWorkspace",
            },
            "confirmation_policy": {"kind": "AlwaysConfirm"},
            "title": "la de prueba",
            "created_at": "2026-11-12T09:59:00.000000Z",
            "updated_at": "2026-11-12T10:00:00.000000Z",
        },
        "estado": {
            "id": "3210c06b-af27-4686-8860-decf109c7342",
            "agent": {
                "llm": {"model": "openai/falso", "api_key": "**********"},
                "tools": [],
                "kind": "Agent",
            },
            "workspace": {"working_dir": "/tmp/espacio", "kind": "LocalWorkspace"},
            "persistence_dir": "/tmp/otro/conversations/" + ID,
            "execution_status": "idle",
        },
        "eventos": [
            _evento("11111111-1111-4111-8111-111111111111", "hola"),
            _evento(
                "22222222-2222-4222-8222-222222222222",
                "segundo",
                padre="11111111-1111-4111-8111-111111111111",
            ),
        ],
    }
    documento.update(cambios)
    return documento


@pytest.fixture(autouse=True)
def sin_vendido(monkeypatch):
    """The structural layer on its own: deterministic, with or without vendor."""
    monkeypatch.setattr(exportacion, "_modelos_del_vendido", lambda: None)


def _motivo(documento) -> str:
    with pytest.raises(exportacion.ErrorDeFormato) as error:
        exportacion.validar(documento)
    return str(error.value)


# --- What is refused, and with what reason ---------------------------------


def test_un_fichero_que_no_es_json_se_rechaza_con_su_motivo(tmp_path):
    fichero = tmp_path / "conversacion.json"
    fichero.write_text("esto no es json", encoding="utf-8")
    with pytest.raises(exportacion.ErrorDeFormato, match="no es JSON válido"):
        exportacion.leer_fichero(fichero)


def test_un_fichero_sin_formato_se_rechaza_con_su_motivo():
    assert "formato" in _motivo({})


def test_un_formato_de_otro_producto_se_rechaza_con_su_motivo():
    motivo = _motivo({"formato": "otra-cosa", "version": exportacion.VERSION})
    assert "no es una exportación de conversación de mag" in motivo
    assert "otra-cosa" in motivo


def test_una_version_que_esta_build_no_lee_se_rechaza_con_su_motivo():
    motivo = _motivo({"formato": exportacion.FORMATO, "version": 99})
    assert "versión de formato no soportada" in motivo
    assert "99" in motivo


def test_un_id_que_no_es_uuid_se_rechaza_con_su_motivo():
    motivo = _motivo({"formato": exportacion.FORMATO, "version": 1, "id": "hola"})
    assert "no es un UUID" in motivo


def test_sin_meta_se_rechaza_con_su_motivo():
    documento = _documento()
    del documento["meta"]
    assert "le falta meta" in _motivo(documento)


def test_sin_eventos_se_rechaza_con_su_motivo():
    assert "no trae eventos" in _motivo(_documento(eventos=[]))


def test_un_evento_sin_id_se_rechaza_con_su_motivo():
    suelto = _evento("33333333-3333-4333-8333-333333333333", "roto")
    del suelto["id"]
    assert "no trae un id válido" in _motivo(_documento(eventos=[suelto]))


def test_un_evento_sin_kind_se_rechaza_con_su_motivo():
    suelto = _evento("33333333-3333-4333-8333-333333333333", "roto")
    del suelto["kind"]
    assert "no trae su kind" in _motivo(_documento(eventos=[suelto]))


def test_un_padre_que_no_esta_en_el_fichero_se_rechaza_con_su_motivo():
    huerfano = _evento(
        "33333333-3333-4333-8333-333333333333",
        "solo",
        padre="99999999-9999-4999-8999-999999999999",
    )
    assert "apunta a un padre que no está en el fichero" in _motivo(
        _documento(eventos=[huerfano])
    )


def test_un_evento_repetido_se_rechaza_con_su_motivo():
    uno = _evento("33333333-3333-4333-8333-333333333333", "uno")
    assert "id de evento repetido" in _motivo(_documento(eventos=[uno, dict(uno)]))


def test_lo_que_no_es_objeto_se_rechaza_con_su_motivo():
    assert "no es un objeto JSON" in _motivo([1, 2, 3])


# --- The round trip ---------------------------------------------------------


def test_importar_escribe_lo_mismo_que_leo(tmp_path):
    documento = _documento()
    carpeta = exportacion.importar(tmp_path / "conversations", documento)
    assert carpeta == ID
    destino = tmp_path / "conversations" / ID
    assert (
        json.loads((destino / "meta.json").read_text(encoding="utf-8"))
        == (documento["meta"])
    )
    estado = json.loads((destino / "base_state.json").read_text(encoding="utf-8"))
    assert estado["persistence_dir"] == str(destino)
    assert estado["execution_status"] == "idle"
    escritos = sorted((destino / "events").glob("event-*.json"))
    assert [p.name for p in escritos] == [
        "event-00000-11111111-1111-4111-8111-111111111111.json",
        "event-00001-22222222-2222-4222-8222-222222222222.json",
    ]
    assert [json.loads(p.read_text(encoding="utf-8")) for p in escritos] == (
        documento["eventos"]
    )
    # The marker the vendor's log keeps next to its files, with its own count.
    assert (destino / "events" / ".eventlog-len-2.marker").is_file()


def test_exportar_devuelve_lo_que_importar_escribio(tmp_path):
    documento = _documento()
    exportacion.importar(tmp_path / "conversations", documento)
    exportado = exportacion.exportar(tmp_path / "conversations", ID)
    assert exportado["formato"] == exportacion.FORMATO
    assert exportado["eventos"] == documento["eventos"]
    assert exportado["meta"] == documento["meta"]
    assert exportado["estado"]["execution_status"] == "idle"


def test_una_conversacion_que_ya_esta_se_rechaza_con_su_motivo(tmp_path):
    exportacion.importar(tmp_path / "conversations", _documento())
    with pytest.raises(exportacion.ErrorDeFormato) as error:
        exportacion.importar(tmp_path / "conversations", _documento())
    motivo = str(error.value)
    assert "ya existe" in motivo
    assert "otro directorio de estado" in motivo


def test_exportar_una_conversacion_que_no_esta_da_su_motivo(tmp_path):
    with pytest.raises(exportacion.ErrorDeFormato, match="no hay ninguna conversación"):
        exportacion.exportar(tmp_path / "conversations", ID)


def test_exportar_un_id_que_no_es_uuid_da_su_motivo(tmp_path):
    with pytest.raises(exportacion.ErrorDeFormato, match="no es un id de conversación"):
        exportacion.exportar(tmp_path / "conversations", "hola")


def test_el_id_admite_guiones_y_espacio(tmp_path):
    """The canvas names it with dashes; the folder on disk, without them."""
    exportacion.importar(tmp_path / "conversations", _documento())
    exportado = exportacion.exportar(
        tmp_path / "conversations", "3210c06b-af27-4686-8860-decf109c7342"
    )
    assert exportado["id"] == ID


# --- What the conversation points at travels too (P-127) ----------------------


def _referencia(**cambios) -> dict:
    referencia = {
        "id": "ref-1",
        "kind": "url",
        "target": "https://docs.example.com/guia",
        "note": "la guia",
        "created_at": "2026-11-25T10:00:00+00:00",
        "name": "",
        "path": "",
        "outside": False,
    }
    referencia.update(cambios)
    return referencia


def test_las_referencias_de_la_carpeta_se_exportan(tmp_path):
    """The record the product writes is read, not a copy of it: an added
    reference is what the export carries, with the very payload the route of
    P-127 answers."""
    from multiagentg.infrastructure.agent_server.references import References

    documento = _documento()
    documento["meta"]["workspace"] = {
        "working_dir": str(tmp_path / "espacio"),
        "kind": "LocalWorkspace",
    }
    exportacion.importar(tmp_path / "conversations", documento)
    carpeta = tmp_path / "conversations" / ID
    # A path, not a URL: nothing here resolves a name, so what is measured is
    # the record and not the destination gate (that one is `test_references.py`).
    guardada = References(carpeta).add("notas/dentro.txt", "dentro")

    exportado = exportacion.exportar(tmp_path / "conversations", ID)

    assert exportado["referencias"] == [guardada.payload()]


def test_una_importacion_con_referencias_las_deja_donde_se_leen(tmp_path):
    """Out and back in: the references travel in the document and land as the
    record the product already reads, in the conversation's own folder."""
    from multiagentg.infrastructure.agent_server.references import References

    referencia = _referencia()
    documento = _documento(referencias=[referencia])
    exportacion.importar(tmp_path / "conversations", documento)
    carpeta = tmp_path / "conversations" / ID

    registro = json.loads((carpeta / "references.json").read_text(encoding="utf-8"))
    assert registro["version"] == 1
    assert [r.payload() for r in References(carpeta).list()] == [referencia]
    # And what a fresh export of it answers is the same list: nothing is
    # rewritten in another shape on the way.
    exportado = exportacion.exportar(tmp_path / "conversations", ID)
    assert exportado["referencias"] == [referencia]


def test_un_documento_sin_referencias_no_escribe_el_registro(tmp_path):
    """No references, no file: a folder that did not have one does not gain an
    empty record, and the export of it says there are none."""
    exportacion.importar(tmp_path / "conversations", _documento())
    carpeta = tmp_path / "conversations" / ID
    assert not (carpeta / "references.json").exists()
    exportado = exportacion.exportar(tmp_path / "conversations", ID)
    assert exportado["referencias"] is None


def test_un_registro_roto_o_de_otra_version_no_viaja(tmp_path):
    """The same rule the store applies to a record it opens: what is not this
    version's shape is no references, and nothing is invented here either."""
    exportacion.importar(tmp_path / "conversations", _documento())
    carpeta = tmp_path / "conversations" / ID
    for texto in ("no soy JSON", json.dumps({"version": 99, "references": []})):
        (carpeta / "references.json").write_text(texto, encoding="utf-8")
        exportado = exportacion.exportar(tmp_path / "conversations", ID)
        assert exportado["referencias"] is None


def test_una_referencia_sin_la_forma_se_rechaza_con_su_motivo():
    documento = _documento(referencias=[{"id": "ref-1"}])
    assert "no tiene la forma de una referencia" in _motivo(documento)
    assert "referencias no es una lista" in _motivo(
        _documento(referencias={"ref-1": _referencia()})
    )


def test_una_nota_con_un_token_fernet_se_enmascara_al_exportar(tmp_path):
    """The mask that already covers the document covers the references too: a
    credential inside a note is ciphertext, and it does not travel."""
    from multiagentg.infrastructure.agent_server.references import References

    exportacion.importar(tmp_path / "conversations", _documento())
    carpeta = tmp_path / "conversations" / ID
    References(carpeta).add("notas/dentro.txt", "gAAAAA" + "A" * 60)

    exportado = exportacion.exportar(tmp_path / "conversations", ID)

    assert exportado["referencias"][0]["note"] == exportacion.MARCA
    assert "gAAAAA" not in json.dumps(exportado)


# --- No secret travels ------------------------------------------------------


def test_una_clave_en_claro_se_enmascara_al_importar(tmp_path):
    documento = _documento()
    documento["estado"]["agent"]["llm"]["api_key"] = CLAVE
    exportacion.importar(tmp_path / "conversations", documento)
    texto = (tmp_path / "conversations" / ID / "base_state.json").read_text(
        encoding="utf-8"
    )
    assert CLAVE not in texto
    assert f'"api_key": "{exportacion.MARCA}"' in texto


def test_un_cifrado_fernet_se_enmascara_al_exportar(tmp_path):
    """With `OH_SECRET_KEY` set, a key on disk is recoverable ciphertext."""
    documento = _documento()
    documento["estado"]["agent"]["llm"]["api_key"] = "gAAAAA" + "A" * 60 + "=="
    exportacion.importar(tmp_path / "conversations", documento)
    exportado = exportacion.exportar(tmp_path / "conversations", ID)
    assert exportado["estado"]["agent"]["llm"]["api_key"] == exportacion.MARCA


def _con_superposicion(**cuerpo) -> dict:
    """A conversation as the versions that stored an agent's overlay left it."""
    documento = _documento()
    documento["estado"]["agent"]["llm"] |= {
        "extra_headers": {"X-Credencial": CLAVE},
        "litellm_extra_body": {"marker": CLAVE},
        **cuerpo,
    }
    return documento


def test_la_superposicion_de_un_agente_no_sale_ni_entra(tmp_path):
    # Never opened by this version, so its folder still has the values.
    carpeta = tmp_path / ID
    (carpeta / "events").mkdir(parents=True)
    documento = _con_superposicion()
    (carpeta / "meta.json").write_text(json.dumps(documento["meta"]), "utf-8")
    (carpeta / "base_state.json").write_text(json.dumps(documento["estado"]), "utf-8")
    assert CLAVE not in json.dumps(exportacion.exportar(tmp_path, ID))

    destino = tmp_path / "otra"
    exportacion.importar(destino, documento)
    escrito = [f.read_text("utf-8") for f in destino.rglob("*.json")]
    assert len(escrito) == 4
    assert not [texto for texto in escrito if CLAVE in texto]


def test_una_referencia_de_otra_instalacion_no_vale_aqui(tmp_path):
    referencia = {"agent": "boss", "brain": "uno", "invocation": "primary", "cwd": ""}
    documento = _con_superposicion(litellm_extra_body={OVERLAY_FIELD: referencia})
    del documento["estado"]["agent"]["llm"]["extra_headers"]
    exportacion.importar(tmp_path, documento)
    llm = json.loads((tmp_path / ID / "base_state.json").read_text("utf-8"))["agent"][
        "llm"
    ]
    assert llm["litellm_extra_body"] == {OVERLAY_FIELD: request_overlay.LOST}
    with pytest.raises(request_overlay.OverlayRefused, match="no longer stored"):
        as_it_leaves({"model": "openai/x", **llm})


def _plantar(tmp_path, api_key, texto):
    """A conversation folder as the vendored server writes it on disk.

    The files are written by hand, not through `importar` (which masks on the
    way in), so what is under test is the mask of the export itself.
    """
    carpeta = tmp_path / "conversations" / ID
    (carpeta / "events").mkdir(parents=True)
    (carpeta / "meta.json").write_text(
        json.dumps({"id": "3210c06b-af27-4686-8860-decf109c7342"}), encoding="utf-8"
    )
    (carpeta / "base_state.json").write_text(
        json.dumps({"agent": {"llm": {"api_key": api_key}}}), encoding="utf-8"
    )
    evento = _evento("11111111-1111-4111-8111-111111111111", texto)
    nombre = f"event-00000-{evento['id']}.json"
    (carpeta / "events" / nombre).write_text(json.dumps(evento), encoding="utf-8")


def test_un_token_fernet_dentro_de_un_texto_se_enmascara_al_exportar(tmp_path):
    """A Fernet token is credential material wherever it sits: the export
    masks it also inside a longer string, not only as the whole value."""
    token = "gAAAAA" + "A" * 60 + "=="
    _plantar(tmp_path, token, "registro: " + token)
    exportado = exportacion.exportar(tmp_path / "conversations", ID)
    assert exportado["estado"]["agent"]["llm"]["api_key"] == exportacion.MARCA
    texto = exportado["eventos"][0]["llm_message"]["content"][0]["text"]
    assert texto == exportacion.MARCA
    assert "gAAAAA" not in json.dumps(exportado)


def test_una_clave_que_no_es_texto_no_se_exporta(tmp_path):
    """The verification walks after the mask: a credential field that is not
    text fails the export instead of being written."""
    _plantar(tmp_path, {"valor": "gAAAAA" + "A" * 60}, "hola")
    with pytest.raises(exportacion.ErrorDeFormato, match="no puede viajar"):
        exportacion.exportar(tmp_path / "conversations", ID)


def test_un_contendor_de_secretos_se_enmascara_entero(tmp_path):
    documento = _documento()
    documento["estado"]["agent"]["mcp_config"] = {
        "mcpServers": {
            "remoto": {
                "url": "https://ejemplo.example/mcp",
                "headers": {"Authorization": "Bearer " + CLAVE},
                "env": {"TOKEN": CLAVE},
            }
        }
    }
    documento["meta"]["secrets"] = {"LLAVE": {"value": CLAVE}}
    exportacion.importar(tmp_path / "conversations", documento)
    exportado = exportacion.exportar(tmp_path / "conversations", ID)
    servidor = exportado["estado"]["agent"]["mcp_config"]["mcpServers"]["remoto"]
    assert servidor["url"] == "https://ejemplo.example/mcp"
    assert servidor["headers"] == {"Authorization": exportacion.MARCA}
    assert servidor["env"] == {"TOKEN": exportacion.MARCA}
    assert exportado["meta"]["secrets"] == {"LLAVE": {"value": exportacion.MARCA}}


# --- The CLI ---------------------------------------------------------------


def test_el_cli_exporta_y_luego_importa_la_misma_conversacion(tmp_path, capsys):
    from multiagentg.presentation.cli import main

    origen = tmp_path / "uno"
    destino = tmp_path / "dos"
    exportacion.importar(origen / "conversations", _documento())
    fichero = tmp_path / "copia.json"
    codigo = main(
        [
            "conversacion",
            "--state-dir",
            str(origen),
            "export",
            ID,
            "--salida",
            str(fichero),
        ]
    )
    assert codigo == 0
    assert f"exportada {ID}" in capsys.readouterr().out
    codigo = main(["conversacion", "--state-dir", str(destino), "import", str(fichero)])
    assert codigo == 0
    assert f"importada {ID} en {destino / 'conversations'}" in capsys.readouterr().out
    exportado = exportacion.exportar(destino / "conversations", ID)
    assert exportado["eventos"] == _documento()["eventos"]


def test_el_cli_rechaza_un_fichero_que_no_es_del_formato(tmp_path, capsys):
    from multiagentg.presentation.cli import main

    fichero = tmp_path / "copia.json"
    fichero.write_text(json.dumps({"formato": "otra-cosa"}), encoding="utf-8")
    codigo = main(
        ["conversacion", "--state-dir", str(tmp_path), "import", str(fichero)]
    )
    assert codigo == 1
    salida = capsys.readouterr().out
    assert salida.startswith("Error: ")
    assert "no es una exportación de conversación de mag" in salida
    assert not (tmp_path / "conversations").exists()


def test_el_cli_da_motivo_cuando_la_conversacion_no_esta(tmp_path, capsys):
    from multiagentg.presentation.cli import main

    codigo = main(["conversacion", "--state-dir", str(tmp_path), "export", ID])
    assert codigo == 1
    assert "no hay ninguna conversación" in capsys.readouterr().out


def test_el_cli_usa_el_directorio_de_estado_por_defecto(tmp_path, monkeypatch, capsys):
    from multiagentg.presentation import cli

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "estado"))
    exportacion.importar(cli.doctor.default_state_dir() / "conversations", _documento())
    codigo = cli.main(
        ["conversacion", "export", ID, "--salida", str(tmp_path / "copia.json")]
    )
    assert codigo == 0
    assert f"exportada {ID}" in capsys.readouterr().out
    escrito = json.loads((tmp_path / "copia.json").read_text(encoding="utf-8"))
    assert escrito["eventos"] == _documento()["eventos"]
