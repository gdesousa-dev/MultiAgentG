"""The harness guide says exactly what it claims (spec 039, R7 and R8).

The snippets are PARSED, not read: the TOML with `tomllib`, the JSON with
`json`, the Claude Code exports and the flat Hermes settings line by line. A
guide can look plausible while sending a harness to the wrong route or leaving
its credential undefined, and that is what these tests refuse.
"""

import json
import re
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _guia() -> str:
    return (RAIZ / "docs" / "guides" / "harnesses.md").read_text(encoding="utf-8")


def _seccion(titulo: str) -> str:
    """The text of a `## <titulo>` section, up to the next level-2 heading."""
    texto = _guia()
    encontrado = re.search(
        r"^## " + re.escape(titulo) + r"(.*?)(?=^## |\Z)",
        texto,
        re.MULTILINE | re.DOTALL,
    )
    assert encontrado, f"la guía no tiene la sección {titulo!r}"
    return encontrado.group(1)


def _bloque(texto: str, lenguaje: str) -> str:
    encontrado = re.search("```" + lenguaje + r"\n(.*?)```", texto, re.DOTALL)
    assert encontrado, f"falta el bloque {lenguaje}"
    return encontrado.group(1)


# --- R7: one exact recipe per harness -----------------------------------------


def test_claude_code_recipe_fields():
    exports = dict(
        re.findall(r"^export ([A-Z_]+)=(.*)$", _seccion("Claude Code"), re.MULTILINE)
    )
    assert exports == {
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:PORT/brain",
        "ANTHROPIC_AUTH_TOKEN": "$MAG_HARNESS_KEY",
        "CLAUDE_CODE_DISABLE_THINKING": "1",
        "DISABLE_INTERLEAVED_THINKING": "1",
    }
    # Claude Code appends /v1/messages to the base URL: that is our route.
    assert "`/brain/v1/messages`" in _seccion("Claude Code")


def test_codex_recipe_fields():
    config = tomllib.loads(_bloque(_seccion("Codex"), "toml"))
    mag = config["model_providers"]["mag"]
    assert mag["base_url"] == "http://127.0.0.1:PORT/brain/v1"
    assert mag["env_key"] == "MAG_HARNESS_KEY"
    assert mag["wire_api"] == "responses"
    assert config["model"] == "<model>"
    assert config["model_provider"] == "mag"


def test_hermes_recipe_fields():
    ajustes = dict(
        linea.split(": ", 1)
        for linea in _bloque(_seccion("Hermes"), "yaml").strip().splitlines()
    )
    assert ajustes == {
        "base_url": "http://127.0.0.1:PORT/brain/v1",
        "key_env": "MAG_HARNESS_KEY",
        "transport": "chat_completions",
        "session_affinity_header": "x-opencode-session",
    }
    assert "/model custom:mag:<model>" in _seccion("Hermes")


def test_pi_recipe_fields():
    proveedor = json.loads(_bloque(_seccion("Pi"), "json"))
    assert proveedor["id"] == "opencode"
    assert proveedor["baseUrl"] == "http://127.0.0.1:PORT/brain/v1"
    assert proveedor["api"] == "openai-completions"
    assert proveedor["authHeader"] is True
    assert proveedor["apiKey"] == "$MAG_HARNESS_KEY"
    assert proveedor["models"] == [{"id": "<model>"}]


def test_the_model_placeholder_is_the_profile_id_of_the_models_route():
    texto = _guia()
    assert "GET /brain/v1/models" in texto
    assert "`<model>`" in texto
    for seccion in ("Hermes", "Pi"):
        assert "<model>" in _seccion(seccion), seccion


def test_the_key_command_is_the_single_documented_one():
    texto = _guia()
    assert (
        "mag claves crear harness --scope restricted --ruta /brain/v1 "
        "--metodo GET --metodo POST --caduca <owner-selected-date>"
    ) in " ".join(texto.split())
    # Ningún valor real de clave se imprime: solo el marcador público o el
    # placeholder de lo que se imprimió una vez.
    assert "magpk_" not in texto
    assert "<the value printed once>" in texto


def test_credentials_are_environment_references_only():
    texto = _guia()
    assert 'env_key = "MAG_HARNESS_KEY"' in texto
    assert "key_env: MAG_HARNESS_KEY" in texto
    assert '"apiKey": "$MAG_HARNESS_KEY"' in texto
    assert "ANTHROPIC_AUTH_TOKEN=$MAG_HARNESS_KEY" in texto
    # Ningún secreto escrito en un fichero de configuración.
    for prohibido in ("sk-", "api_key =", 'apiKey": "mag'):
        assert prohibido not in texto, prohibido


def test_the_session_contract_is_documented_in_order():
    texto = _guia()
    posiciones = [
        texto.index(cabecera)
        for cabecera in (
            "`x-opencode-session`",
            "`x-claude-code-session-id`",
            "`thread-id`",
            "`session-id`",
        )
    ]
    assert posiciones == sorted(posiciones)
    assert "`x-client-request-id` is not a separate identity" in texto
    assert "8-128 ASCII" in texto
    assert "`x-litellm-session-id`" in texto


# --- R8: the stock Raycast boundary and the downstream contract ---------------


def test_the_stock_raycast_extension_is_documented_as_incompatible():
    texto = _seccion("Raycast")
    plano = " ".join(texto.split())
    assert "not** compatible" in plano or "not compatible" in plano
    assert "https://opencode.ai/console/api/config" in plano
    assert "https://opencode.ai/inference/openai/v1" in plano
    assert "https://opencode.ai/inference" in plano
    assert "raycast/extensions@ba99ef6f5764e02b1fba5952aca8c8c965cfd3d9" in plano
    assert "raycast/extensions@3f42fda80507b254e1babd171549a80dfe9afa68" in plano
    assert "Never send a MultiAgentG credential to Console" in plano


def test_the_downstream_raycast_contract_is_explicit_and_keeps_c14_open():
    plano = " ".join(_seccion("Raycast").split())
    assert "GET /brain/v1/models" in plano
    assert "--ruta /brain/v1 --metodo GET --metodo POST" in plano
    assert "x-opencode-session" in plano
    assert "C-14 stays open" in plano


# --- the captured Codex request ----------------------------------------------


def test_the_codex_capture_records_its_tested_version_and_route():
    seccion = _seccion("Codex")
    assert "Codex CLI 0.179.0" in seccion
    assert "`codex-cli 0.179.0`" in seccion
    assert "/brain/v1/responses" in seccion


def test_the_codex_capture_is_the_documented_boundary():
    seccion = _seccion("Codex")
    captura = json.loads(_bloque(seccion, "json"))
    assert sorted(captura) == [
        "client_metadata",
        "include",
        "input",
        "model",
        "parallel_tool_calls",
        "prompt_cache_key",
        "reasoning",
        "store",
        "stream",
        "tool_choice",
        "tools",
    ]
    assert captura["store"] is False
    assert captura["stream"] is True
    assert captura["tool_choice"] == "auto"
    assert captura["parallel_tool_calls"] is True
    # Sin resumen de razonamiento: el objeto reasoning queda vacío.
    assert captura["reasoning"] == {}
    # Lo que la captura trae y r1 acepta como pista, sin reenviarlo.
    assert captura["include"] == ["reasoning.encrypted_content"]
    plano = " ".join(seccion.split())
    assert "accepts them as hints and ignores them" in plano
    assert "`message_user` namespace" in plano


def test_the_claude_code_capture_fields_are_documented_as_ignored():
    plano = " ".join(_seccion("Claude Code").split())
    assert "`metadata`" in plano
    assert "`output_config`" in plano
    assert "ignored" in plano


def test_the_usage_mapping_is_documented():
    plano = " ".join(_seccion("Session affinity").split())
    assert "`prompt_tokens` becomes `input_tokens`" in plano
    assert "neither adds nor subtracts" in plano


def test_the_codex_capture_replays_readable_history_only():
    seccion = _seccion("Codex")
    plano = " ".join(seccion.split())
    for item in ("compaction", "compaction_summary", "context_compaction"):
        assert f"`{item}`" in plano
    assert "outside r1" in plano
