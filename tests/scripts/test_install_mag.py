import tomllib
from pathlib import Path

import pytest

MANIFEST = Path(__file__).resolve().parents[2] / "installer" / "third_party.toml"


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


REQUIRED_TOOLS = ("git", "python", "uv", "node", "ollama")


def _manifest():
    return tomllib.loads(MANIFEST.read_text(encoding="utf-8"))


def test_manifest_exists_with_all_tools():
    data = _manifest()
    for tool in REQUIRED_TOOLS:
        assert tool in data["tool"], f"falta {tool}"


def test_every_tool_has_pinned_version_two_urls_and_hash():
    for name, spec in _manifest()["tool"].items():
        assert spec["version"], f"{name} sin version"
        assert len(spec["urls"]) >= 2, f"{name} sin espejo"
        assert all(u.startswith("https://") for u in spec["urls"]), (
            f"{name} con URL no https"
        )
        assert len(spec["sha256"]) == 64, f"{name} sin sha256"


def test_brain_defaults_have_review_date():
    brains = _manifest()["brains"]
    assert brains["revisado"]
    for profile in ("local", "openrouter", "gemini", "nvidia", "openai", "anthropic"):
        assert brains[profile]["modelo"], f"{profile} sin modelo sugerido"


# Cuerpo entre llaves de la declaración indicada (misma helper que test_installers.py).
def _braced_body(text: str, declaration: str) -> str:
    start = text.index(declaration)
    brace_start = text.index("{", start)
    depth = 0
    for index, char in enumerate(text[brace_start:], start=brace_start):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[brace_start + 1 : index]
    raise AssertionError(f"Unclosed function body for {declaration}")


def test_install_mag_has_single_question(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert text.count("Read-Host") <= 3, (
        "más de una pregunta: local/API/ambos + clave + nada más"
    )
    ask = _braced_body(text, "function Ask-BrainChoice")
    assert "local" in ask.lower() and "ambos" in ask.lower()


def test_install_mag_phases_in_order(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    markers = [
        "function Ensure-Repo",
        "function Ensure-PythonUv",
        "function Invoke-UvSync",
        "function Ensure-NodeUi",
        "function Ensure-Ollama",
        "function Invoke-BrainWizard",
        "function Invoke-FinalSmoke",
    ]
    positions = [text.index(m) for m in markers]
    assert positions == sorted(positions), "fases fuera de orden F1-F7"


def test_silent_phases_have_no_prompts(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    for fn in ("Ensure-Repo", "Ensure-PythonUv", "Invoke-UvSync"):
        body = _braced_body(text, f"function {fn}")
        assert "Read-Host" not in body, f"{fn} pregunta: debe ser silenciosa"
        assert "DryRun" in body, f"{fn} sin soporte -DryRun"


def test_ollama_only_runs_on_local_answer(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _braced_body(text, "function Ensure-Ollama")
    assert "$BrainChoice" in body or "local" in body.lower(), (
        "Ollama sin condición a la respuesta"
    )


def test_ui_build_verifies_index(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _braced_body(text, "function Ensure-NodeUi")
    assert "VITE_BASE_PATH" in body and "index.html" in body


def test_installer_mirrors_manifest_pins(repo_root):
    import tomllib

    manifest = tomllib.loads(
        (repo_root / "installer" / "third_party.toml").read_text(encoding="utf-8")
    )
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    lowered = text.lower()
    for name, spec in manifest["tool"].items():
        for url in spec["urls"]:
            assert url in text, (
                f"{name}: URL del manifiesto no está en install-mag.ps1: {url}"
            )
        assert spec["sha256"].lower() in lowered, (
            f"{name}: sha256 del manifiesto no está en install-mag.ps1"
        )


def test_single_question_and_secret_hygiene(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    wizard = _braced_body(text, "function Invoke-BrainWizard")
    assert "local" in wizard.lower() and "ambos" in wizard.lower()
    assert "AsSecureString" in wizard, "clave sin lectura segura"
    for line in wizard.splitlines():
        if "Write-Host" in line:
            assert "$plainKey" not in line and "$secureKey" not in line, (
                "posible volcado de secreto a log: " + line.strip()
            )


def test_smoke_token_printed_once_unmasked(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    smoke = _braced_body(text, "function Invoke-FinalSmoke")
    prints = [
        line
        for line in smoke.splitlines()
        if "Write-Host" in line and "$smokeToken" in line
    ]
    assert len(prints) == 1, "el token del smoke debe imprimirse una sola vez"


def test_installer_mirrors_manifest_brains(repo_root):
    import tomllib

    manifest = tomllib.loads(
        (repo_root / "installer" / "third_party.toml").read_text(encoding="utf-8")
    )
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    for profile, spec in manifest["brains"].items():
        if profile == "revisado":
            continue
        assert spec["modelo"] in text, (
            f"brains.{profile}.modelo no está en install-mag.ps1"
        )
        if spec.get("base_url"):
            assert spec["base_url"] in text, (
                f"brains.{profile}.base_url no está en install-mag.ps1"
            )


def test_ui_requires_vendored_canvas(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _braced_body(text, "function Ensure-NodeUi")
    assert "package.json" in body, "sin guarda de canvas vendido"
    assert "absorb" not in body.lower(), "absorb retirado: el canvas vive en el repo"


def test_no_admin_sin_perfil_dividido(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _braced_body(text, "function Test-F0Requirements")
    assert "PerfilDestino" in body, "F0 no resuelve el perfil real con admin"
    assert "throw" not in body or "administrador" not in body.lower(), (
        "F0 no debe rechazar admin, debe resolver el perfil"
    )


def test_unattended_answers_sin_preguntas_nuevas(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert "AnswersFile" in text, "sin canal de respuestas del asistente"
    assert "MAG_LOCAL_SOURCE" in text
    assert text.count("Read-Host") <= 3, "nueva pregunta en PowerShell"
    body = _braced_body(text, "function Invoke-BrainWizard")
    assert "Answers" in body, "el wizard no lee respuestas"


def test_offline_mode_sin_red_ni_preguntas(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert "MAG_OFFLINE_DEPS" in text, "sin canal offline"
    assert "Find-OfflinePiece" in text, "sin buscador offline"
    assert "OfflineEstricto" in text, "sin modo estricto"
    for fn in ("Save-VerifiedFile", "Install-GitSilently", "Ensure-Ollama"):
        body = _braced_body(text, f"function {fn}")
        assert "Offline" in body, f"{fn} no contempla offline"
    assert text.count("Read-Host") <= 3, "el modo offline no puede preguntar"


def test_online_iss_gui_autonoma_sin_bundle(repo_root):
    iss = (repo_root / "installer" / "install-mag-online.iss").read_text(
        encoding="utf-8"
    )
    for pieza in (
        "CreateCustomPage",
        "ProgramsPage",
        "BrainPage",
        "ProviderPage",
        "KeyPage",
        "mag-answers.txt",
        "waituntilterminated",
        "ShouldSkipPage",
        "CreateDownloadPage",
        "MAG_STATUS_FILE",
        "mag-phase.txt",
        "raw.githubusercontent.com",
        "CheckF1",
        "CheckF8",
        "MarcaFase",
        "Paso 1 de 8",
        "Paso 8 de 8",
    ):
        assert pieza in iss, f"online iss sin {pieza}"
    assert "Flags: postinstall" not in iss, "el setup no delega fuera"
    assert "{app}\\bundle" not in iss and "{app}/bundle" not in iss, (
        "el online no empaqueta arbol"
    )
    assert "{tmp}\\instalar-ok.txt" in iss or "{tmp}/instalar-ok.txt" in iss, (
        "sin puerta de fin real en tmp"
    )
    assert "MultiAgentG_is1" in iss, "sin limpieza de restos viejos"
    assert "server --app" in iss, "acceso principal no abre la app"
    assert "mag://" in iss, "sin deep link"
    assert "wpFinished" in iss, "sin puerta al terminar"
    assert "F0-F7 termine" not in iss, "jerga interna visible"
    assert "AppId={{D0334E99-01AA-4BAE-A882-61C4C96FE09D}" in iss, "AppId cambiado"
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert "instalar-ok.txt" in text, "ps1 sin marcador de fin real"


def test_ps1_espeja_fase_y_marca_online(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    step = _braced_body(text, "function Write-Step")
    assert "MAG_STATUS_FILE" in step, "Write-Step no espeja fase a la GUI"
    assert text.count("$env:MAG_STATUS_FILE") >= 2, "sin marca de fin online"


def test_ps1_fases_individuales_para_online(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert "Invoke-Fase" in text, "sin despacho por fases"
    assert '"F0"' in text and '"F8"' in text, "fases incompletas"
    assert "$Phase" in text, "sin parametro -Phase"


def test_respuestas_del_asistente_sobreviven_hasta_el_ultimo_consumidor(repo_root):
    """Cada fase es un proceso distinto: leer las respuestas no puede borrarlas."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    leer = _braced_body(text, "function Read-AnswersFile")
    assert "Remove-Item" not in leer, "Read-AnswersFile borra el fichero al leerlo"
    assert "function Remove-AnswersFile" in text, "nadie limpia el fichero de claves"
    fase = _braced_body(text, "function Invoke-Fase")
    assert fase.index("Invoke-BrainWizard") < fase.index("Remove-AnswersFile"), (
        "el fichero debe borrarse despues de F6, el ultimo consumidor de la clave"
    )


def test_estado_del_instalador_es_el_que_lee_el_producto(repo_root):
    """brains.toml y .env caen donde `mag` los busca: ~/.multiagentg."""
    ps1 = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert "$stateBase = $env:USERPROFILE" in ps1
    assert '$script:StateDir = Join-Path $stateBase ".multiagentg"' in ps1
    iss = (repo_root / "installer" / "install-mag-online.iss").read_text(
        encoding="utf-8"
    )
    assert r"MultiAgentG\.mag-install" not in iss, "marcadores en otro directorio"
    assert r"{%USERPROFILE}\.multiagentg\.mag-install" in iss
    assert r"Estado := ExpandConstant('{%USERPROFILE}\.multiagentg')" in iss


def test_build_del_canvas_no_envia_telemetria(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _braced_body(text, "function Ensure-NodeUi")
    assert '$env:VITE_DO_NOT_TRACK = "1"' in body
