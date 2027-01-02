import ast
import contextlib
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
import uuid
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
        # Espejo: dos origenes como minimo, salvo que el proveedor publique uno
        # solo y el manifiesto lo declare con su comprobacion de integridad
        # documentada (ollama: un origen en GitHub releases; ollama.com/download
        # es un 307 a releases/latest/download, o sea que flota a "latest").
        if spec.get("single_origin"):
            assert len(spec["urls"]) == 1, f"{name}: single_origin con mas de un origen"
            assert str(spec.get("checksum_url", "")).startswith("https://"), (
                f"{name}: origen unico sin checksum_url documentada"
            )
        else:
            assert len(spec["urls"]) >= 2, f"{name} sin espejo"
        assert all(u.startswith("https://") for u in spec["urls"]), (
            f"{name} con URL no https"
        )
        assert len(spec["sha256"]) == 64, f"{name} sin sha256"


def test_ninguna_pieza_de_terceros_flota_a_latest(repo_root):
    """P-029 a: los origenes apuntaban a «latest»: uv con
    `releases.astral.sh/installers/uv/latest/uv-installer.ps1` y
    `astral.sh/uv/install.ps1`, y Ollama con `ollama.com/download/OllamaSetup.exe`
    (comprobado el 2026-10-27: es un 307 a `releases/latest/download`). Con el
    sha256 pineado eso no se rompe en silencio: en cuanto el proveedor publica
    una version, el hash deja de cuadrar y la instalacion falla, asi que el
    «bump por PR» se volvia obligatorio cada pocos dias. Cada origen debe llevar
    la version pineada y ninguno puede nombrar «latest». El espejo del
    instalador (lo que descargan F1-F2 de verdad) tampoco."""
    manifest = _manifest()
    for name, spec in manifest["tool"].items():
        version = str(spec["version"]).lower()
        sha256 = str(spec["sha256"]).lower()
        assert version, f"{name}: sin version pineada"
        assert len(sha256) == 64, f"{name}: sin sha256"
        assert all(c in "0123456789abcdef" for c in sha256), f"{name}: sha256 no hex"
        for url in spec["urls"]:
            low = url.lower()
            assert "latest" not in low, f"{name}: el origen flota a 'latest': {url}"
            assert version in low, (
                f"{name}: el origen no lleva la version {version} pineada: {url}"
            )
    texto = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    flotantes = [
        linea.strip()
        for linea in texto.splitlines()
        if "http" in linea.lower() and "latest" in linea.lower()
    ]
    assert flotantes == [], "install-mag.ps1 apunta a latest: " + str(flotantes)


def test_brain_defaults_have_review_date():
    brains = _manifest()["brains"]
    assert brains["revisado"]
    for profile in ("local", "openrouter", "gemini", "nvidia", "openai", "anthropic"):
        assert brains[profile]["modelo"], f"{profile} sin modelo sugerido"


# PowerShell's own parser finds where each function starts and ends, so braces
# inside strings, here-strings and comments need no rules of our own.
_REPORT_FUNCTIONS = """
param([string] $Source, [string] $Report)
$tokens = $null
$errors = $null
$tree = [System.Management.Automation.Language.Parser]::ParseFile($Source, [ref] $tokens, [ref] $errors)
$bodies = @{}
$isFunction = { param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] }
foreach ($definition in $tree.FindAll($isFunction, $true)) {
    $bodies[$definition.Name] = $definition.Body.Extent.Text
}
$answer = @{ errors = @($errors | ForEach-Object { $_.Message }); bodies = $bodies }
[System.IO.File]::WriteAllText($Report, (ConvertTo-Json -InputObject $answer -Compress))
"""


@functools.cache
def _parsed_script(script: str) -> tuple[tuple[str, ...], dict[str, str]]:
    """Syntax errors of a script, and each function's block with its braces."""
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "source.ps1"
        # A script read as plain UTF-8 still carries its mark: one is enough.
        source.write_text(
            script.removeprefix("\ufeff"), encoding="utf-8-sig", newline=""
        )
        reporter = Path(folder) / "report.ps1"
        reporter.write_text(_REPORT_FUNCTIONS, encoding="utf-8-sig")
        report = Path(folder) / "report.json"
        subprocess.run(
            [
                _powershell_del_instalador(),
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(reporter),
                str(source),
                str(report),
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
        answer = json.loads(report.read_text(encoding="utf-8"))
    return tuple(answer["errors"]), answer["bodies"]


def _function_body(script: str, name: str) -> str:
    """What `name` holds between its outer braces, `param()` included."""
    errors, bodies = _parsed_script(script)
    if errors:
        pytest.fail(f"cannot read function {name}, the script does not parse: {errors}")
    if name not in bodies:
        pytest.fail(f"the script has no function {name}")
    return bodies[name][1:-1]


def test_function_body_ignores_braces_inside_strings_and_comments():
    body = """
    param([string] $Name)
    if ($Name) {
        Write-Output 'a } single' "a { double } } $($Name)"
        # a } line comment
        <# a { block
           } comment #>
    }
    @'
} literal here-string
'@
    @"
{ expandable } } here-string
"@
"""
    head = '\ufeffparam([string] $First = "")\n'
    script = head + "function Get-Sample {" + body + "}\nfunction Get-Other {}\n"
    assert _function_body(script, "Get-Sample") == body


@pytest.mark.parametrize(
    "script",
    ["function Get-Other { 1 }\n", "function Get-Sample { if ($true) { 1 }\n"],
)
def test_function_body_fails_naming_a_missing_or_unclosed_function(script):
    with pytest.raises(pytest.fail.Exception, match="Get-Sample"):
        _function_body(script, "Get-Sample")


#: The environment variable the session token used to travel in, and that the
#: owner's decision of 2026-11-07 closed as a transport (P-075). The server keeps
#: reading it once, only in compatibility with launchers it does not own; what
#: this sweep forbids is a launcher of ours putting it there again.
ENV_TOKEN_VAR = "MAG_AUTH_TOKEN"


def _our_launchers(repo_root: Path) -> list[Path]:
    """Our own launchers: the installer, its PowerShell helpers and verify.py."""
    scripts = repo_root / "scripts"
    return sorted([*(scripts.rglob("*.ps1")), *(scripts.rglob("*.py"))]) + sorted(
        (repo_root / "src").rglob("*.py")
    )


def _python_lines(texto: str) -> list[int]:
    """Lines that hand the session token to a child through the environment."""
    arbol = ast.parse(texto)
    lineas: list[int] = []

    def es_el_token(nodo: ast.AST) -> bool:
        return isinstance(nodo, ast.Constant) and nodo.value == ENV_TOKEN_VAR

    for nodo in ast.walk(arbol):
        # A key of an environment mapping: {"MAG_AUTH_TOKEN": ...}, and the
        # keyword form of `.update(MAG_AUTH_TOKEN=...)` too.
        if isinstance(nodo, ast.Dict):
            if any(es_el_token(clave) for clave in nodo.keys if clave is not None):
                lineas.append(nodo.lineno)
        elif isinstance(nodo, ast.keyword):
            if nodo.arg == ENV_TOKEN_VAR:
                lineas.append(nodo.lineno)
        # os.environ["MAG_AUTH_TOKEN"] = ... : writing the variable, not reading it.
        elif isinstance(nodo, ast.Assign):
            escrituras = [
                destino
                for destino in nodo.targets
                if isinstance(destino, ast.Subscript) and es_el_token(destino.slice)
            ]
            if escrituras:
                lineas.append(nodo.lineno)
    return sorted(set(lineas))


def _powershell_lines(texto: str) -> list[int]:
    """Lines that write the variable in a PowerShell environment."""
    return [
        numero
        for numero, linea in enumerate(texto.splitlines(), start=1)
        if re.match(r"\s*\$env:" + ENV_TOKEN_VAR + r"\s*=", linea)
    ]


def test_install_mag_has_single_question(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert text.count("Read-Host") <= 3, (
        "más de una pregunta: local/API/ambos + clave + nada más"
    )
    ask = _function_body(text, "Ask-BrainChoice")
    assert "local" in ask.lower() and "ambos" in ask.lower()


def test_powershell_telemetry_optout_is_offered_not_imposed(repo_root):
    """P-084 (owner, 2026-11-07): the free opt-out is offered and, if accepted,
    it sets a User environment variable; without an answer it changes nothing,
    because that variable belongs to the user."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _function_body(text, "Confirm-PowerShellTelemetry")
    assert "SetEnvironmentVariable" in body and '"User"' in body
    assert "Test-Sino" in body, (
        "the answer goes through the same yes/no reading as the brain"
    )
    assert "Test-Interactivo" in body
    # The decision says it may look recommended, never assumed: the prompt must
    # say that it is the user's persistent variable.
    assert "persistente" in body or "persistent" in body


def test_powershell_telemetry_defaults_to_not_touching(repo_root):
    """A silent install changes no persistent variable of the user: without an
    answer there is no value, and the function says so and returns."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _function_body(text, "Confirm-PowerShellTelemetry")
    assert "no se modifica tu variable" in body


def test_powershell_telemetry_runs_once_in_f0(repo_root):
    """The consent lives in F0, before anyone opens a terminal, and it is
    idempotent: re-entering F0 on resume does not ask again."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _function_body(text, "Confirm-PowerShellTelemetry")
    assert "ya está en 1" in body, "idempotent: it does not ask again"
    f0 = text[text.index('"F0" {') : text.index('"F1" {')]
    assert "Confirm-PowerShellTelemetry" in f0


def test_powershell_telemetry_answers_file_carries_the_key(repo_root):
    """The graphical wizard answers travel as name=value lines, so the
    telemetry key must be one of them and be read with Test-Sino."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert 'Test-Sino -Value $script:Answers["telemetry"]' in text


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
        "function Install-DesktopApp",
    ]
    positions = [text.index(m) for m in markers]
    assert positions == sorted(positions), "fases fuera de orden F1-F8"


def test_silent_phases_have_no_prompts(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    for fn in ("Ensure-Repo", "Ensure-PythonUv", "Invoke-UvSync"):
        body = _function_body(text, fn)
        assert "Read-Host" not in body, f"{fn} pregunta: debe ser silenciosa"
        assert "DryRun" in body, f"{fn} sin soporte -DryRun"


def test_ollama_only_runs_on_local_answer(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _function_body(text, "Ensure-Ollama")
    assert "$BrainChoice" in body or "local" in body.lower(), (
        "Ollama sin condición a la respuesta"
    )


def test_ui_build_verifies_index(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _function_body(text, "Ensure-NodeUi")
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
    wizard = _function_body(text, "Invoke-BrainWizard")
    assert "local" in wizard.lower() and "ambos" in wizard.lower()
    assert "AsSecureString" in wizard, "clave sin lectura segura"
    for line in wizard.splitlines():
        if "Write-Host" in line:
            assert "$plainKey" not in line and "$secureKey" not in line, (
                "posible volcado de secreto a log: " + line.strip()
            )


def test_el_modelo_local_se_puede_cambiar_por_entorno(repo_root):
    """La CI del humo instala con un modelo pequeno de verdad; el por defecto
    sigue siendo qwen3:8b (espejo de installer/third_party.toml)."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    wizard = _function_body(text, "Invoke-BrainWizard")
    assert "MAG_INSTALL_LOCAL_MODEL" in wizard, (
        "CI needs a pinned small model for the real-LLM smoke; "
        "the default stays qwen3:8b"
    )
    assert '"qwen3:8b"' in wizard, "el modelo por defecto dejo de ser qwen3:8b"


def test_el_token_del_humo_no_se_imprime_ni_llega_al_log(repo_root):
    """P-030: el token de usar y tirar del humo acababa en `install.log` (la
    transcripción lo recoge todo). La ventana genera el suyo en cada arranque.
    P-075: y ya no viaja por el entorno del hijo, sino por el canal privado."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    smoke = _function_body(text, "Invoke-FinalSmoke")
    imprime = [
        line
        for line in smoke.splitlines()
        if ("Write-Host" in line or "Write-Output" in line) and "$smokeToken" in line
    ]
    assert imprime == [], "el token del humo se imprime: " + str(imprime)
    # P-075: the smoke's token travels in one frame of the private channel, a
    # pipe on the child's standard input (`infrastructure/canal_token.py`), and
    # the environment is not a transport any more: any process of the same user
    # reads another's environment from the process list.
    assert "RedirectStandardInput" in smoke, (
        "el humo no le pone tuberia al hijo: sin ella el marco del canal no es marco"
    )
    assert "MAG_AUTH_TOKEN" not in smoke, (
        "el humo sigue poniendo el token en el entorno del hijo (P-075)"
    )


def test_el_humo_escribe_el_marco_en_la_entrada_del_hijo(repo_root):
    """The child is born with the pipe, the frame is written and the channel is
    closed: the ephemeral part is the close, and the server reads it once."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    smoke = _function_body(text, "Invoke-FinalSmoke")
    assert "RedirectStandardInput" in smoke, "el hijo no nace con la tuberia"
    assert "StandardInput.WriteLine" in smoke, "el marco no se escribe en el canal"
    assert "StandardInput.Close" in smoke, "el canal no se cierra: deja de ser efimero"
    # The frame's builder is its own function: the mark and the escaping of the
    # protocol live there, and the smoke only calls it.
    assert "Format-ChannelFrame" in smoke, "el humo no arma el marco del canal"
    assert "mag-canal-v1" in _function_body(text, "Format-ChannelFrame"), (
        "el marco no lleva la marca del protocolo"
    )


def test_ningun_lanzador_nuestro_pone_el_token_en_el_entorno_del_hijo(repo_root):
    """P-075 (owner, 2026-11-07): the sweep that keeps the closed transport closed.

    The owner's decision takes the session token out of the environment of every
    child of ours. The installer's smoke and `verify.py` did it; this fails, with
    the offenders listed, if a launcher puts it there again — so the return does
    not arrive silently, the way `test_nombres_hkcu.py` catches a hand-written
    HKCU name."""
    ofensores = [
        f"{ruta.relative_to(repo_root).as_posix()}:{linea}"
        for ruta in _our_launchers(repo_root)
        for linea in (
            _python_lines(ruta.read_text(encoding="utf-8"))
            if ruta.suffix == ".py"
            else _powershell_lines(ruta.read_text(encoding="utf-8"))
        )
    ]
    assert not ofensores, (
        "the session token is put in a child's environment (P-075): any process "
        "of the same user reads it from the process list. Hand it over by the "
        "private channel, a pipe on the child's standard input:\n"
        + "\n".join(ofensores)
    )


def test_el_barrido_del_token_no_es_un_barrido_vacio():
    """The sweep sees the three shapes it must, and nothing else.

    Without this self-test a sweep that matches nothing would pass forever."""
    con_token = (
        "import os\n"
        "os.environ['MAG_AUTH_TOKEN'] = 'x'\n"
        "entorno.update(MAG_AUTH_TOKEN='y', HOME='/tmp')\n"
        "entorno = {'MAG_AUTH_TOKEN': 'z'}\n"
    )
    assert _python_lines(con_token) == [2, 3, 4], _python_lines(con_token)
    assert _powershell_lines("$env:MAG_AUTH_TOKEN = $token\n") == [1]
    assert _powershell_lines("Write-Host $env:MAG_AUTH_TOKEN\n") == []
    # The compatibility read the server keeps is not a write, and is allowed.
    assert _python_lines("heredado = entorno.pop('MAG_AUTH_TOKEN', None)\n") == []
    assert _python_lines("valor = os.environ.get('MAG_AUTH_TOKEN')\n") == []


def test_el_humo_usa_un_puerto_libre_y_no_el_8082_fijo(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    smoke = _function_body(text, "Invoke-FinalSmoke")
    assert "TcpListener" in smoke and "LocalEndpoint.Port" in smoke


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
    body = _function_body(text, "Ensure-NodeUi")
    assert "package.json" in body, "sin guarda de canvas vendido"
    assert "absorb" not in body.lower(), "absorb retirado: el canvas vive en el repo"


def test_no_admin_sin_perfil_dividido(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    body = _function_body(text, "Test-F0Requirements")
    assert "PerfilDestino" in body, "F0 no resuelve el perfil real con admin"
    assert "throw" not in body or "administrador" not in body.lower(), (
        "F0 no debe rechazar admin, debe resolver el perfil"
    )


def test_unattended_answers_sin_preguntas_nuevas(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert "AnswersFile" in text, "sin canal de respuestas del asistente"
    assert "MAG_LOCAL_SOURCE" in text
    assert text.count("Read-Host") <= 3, "nueva pregunta en PowerShell"
    body = _function_body(text, "Invoke-BrainWizard")
    assert "Answers" in body, "el wizard no lee respuestas"


def test_offline_mode_sin_red_ni_preguntas(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert "MAG_OFFLINE_DEPS" in text, "sin canal offline"
    assert "Find-OfflinePiece" in text, "sin buscador offline"
    assert "OfflineEstricto" in text, "sin modo estricto"
    for fn in ("Save-VerifiedFile", "Install-GitSilently", "Ensure-Ollama"):
        body = _function_body(text, fn)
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
        "MAG_STATUS_FILE",
        "mag-phase.txt",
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
    assert "server --app" not in iss, "los accesos abren un navegador, no la ventana"
    assert "CreateDownloadPage" not in iss and "raw.githubusercontent.com" not in iss, (
        "el motor de instalación va dentro del setup, no se descarga de main (P-029)"
    )
    assert "mag://" in iss, "sin deep link"
    assert "wpFinished" in iss, "sin puerta al terminar"
    assert "F0-F7 termine" not in iss, "jerga interna visible"
    assert "AppId={{D0334E99-01AA-4BAE-A882-61C4C96FE09D}" in iss, "AppId cambiado"
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert "instalar-ok.txt" in text, "ps1 sin marcador de fin real"


def test_ps1_espeja_fase_y_marca_online(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    step = _function_body(text, "Write-Step")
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
    leer = _function_body(text, "Read-AnswersFile")
    assert "Remove-Item" not in leer, "Read-AnswersFile borra el fichero al leerlo"
    assert "function Remove-AnswersFile" in text, "nadie limpia el fichero de claves"
    fase = _function_body(text, "Invoke-Fase")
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
    body = _function_body(text, "Ensure-NodeUi")
    assert '$env:VITE_DO_NOT_TRACK = "1"' in body


def test_f8_no_compila_nada_en_la_maquina_del_usuario(repo_root):
    """P-025: F8 ejecutaba `cargo tauri build` sin `tauri-cli` ni Visual Studio
    Build Tools y copiaba el asistente NSIS como si fuera la aplicación. La
    ventana viene compilada dentro del setup."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    for prohibido in (
        "cargo tauri",
        "cargo build",
        "rustup",
        "RustInstaller",
        "Install-RustSilently",
        r"bundle\nsis",
    ):
        assert prohibido.lower() not in text.lower(), prohibido
    body = _function_body(text, "Install-DesktopApp")
    assert "MAG_APP_EXE" in body, "F8 no comprueba la ventana que trae el setup"
    assert "app.json" in body and "python" in body and "repo" in body
    assert "UTF8Encoding $false" in body, "app.json sin BOM: lo lee el shell en Rust"
    assert "setx" not in body, "las rutas del motor van en app.json, no en el entorno"


def test_ninguna_fase_persiste_variables_de_entorno_con_setx(repo_root):
    """P-030 y P-025: `setx` dejaba la clave del proveedor y las rutas del motor
    en el registro del usuario, y sobrevivían a la desinstalación."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    codigo = [
        linea
        for linea in text.splitlines()
        if not linea.strip().startswith("#") and "setx" in linea
    ]
    assert codigo == [], codigo


def test_f6_guarda_la_clave_protegida_por_la_entrada_estandar(repo_root):
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    wizard = _function_body(text, "Invoke-BrainWizard")
    assert "secreto guardar" in wizard
    assert "$plainKey | & $magExe secreto guardar" in wizard, (
        "la clave debe ir por tubería"
    )
    assert '".env"' not in wizard and "icacls" not in wizard, "ya no hay .env en claro"
    for linea in wizard.splitlines():
        if "secreto guardar" in linea and "$plainKey |" not in linea:
            assert "$plainKey" not in linea, (
                "la clave en la linea de ordenes: " + linea.strip()
            )


def test_f1_fija_la_version_y_marca_la_carpeta_que_crea(repo_root):
    """P-029 y P-036: el setup fija la versión (MAG_RELEASE_REF) y solo una
    carpeta con la marca del instalador se mueve de versión o se borra."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    assert "$env:MAG_RELEASE_REF" in text
    fijar = _function_body(text, "Set-RepoRef")
    assert "checkout" in fijar and "--detach" in fijar and "--ff-only" in fijar
    repo = _function_body(text, "Ensure-Repo")
    assert "Write-MarcaDeCarpetaPropia" in repo and "Set-RepoRef" in repo
    assert "--branch" not in repo, "el clon ya no sigue una rama a ciegas"


def test_f0_borra_las_marcas_de_instalaciones_anteriores(repo_root):
    """P-036: con marcas viejas, tras un fallo en una fase la siguiente seguía
    corriendo porque la anterior «ya estaba hecha»."""
    text = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    fase = _function_body(text, "Invoke-Fase")
    f0 = fase[fase.index('"F0"') : fase.index('"F1"')]
    assert f0.index("Clear-InstallMarks") < f0.index('Write-InstallMark -Phase "f0"')
    limpiar = _function_body(text, "Clear-InstallMarks")
    assert "*.ok" in limpiar


def _iss(repo_root: Path) -> str:
    return (repo_root / "installer" / "install-mag-online.iss").read_text(
        encoding="utf-8"
    )


def test_el_setup_lleva_la_ventana_y_el_motor_dentro(repo_root):
    """P-025 y P-029: la ventana viene compilada y el motor de instalación va
    dentro del setup (lo firmado es lo que se ejecuta), sin compilar nada en el
    equipo del usuario ni bajar un script de `main`."""
    iss = _iss(repo_root)
    assert '{#DesktopExe}"; DestDir: "{app}"; DestName: "MultiAgentG.exe"' in iss
    assert r'"..\scripts\install-mag.ps1"; DestDir: "{app}\motor"' in iss
    assert r'"third_party.toml"; DestDir: "{app}\motor"' in iss
    assert r"& '{app}\motor\install-mag.ps1'" in iss
    assert r"& '{tmp}\install-mag.ps1'" not in iss


def test_los_accesos_y_el_deep_link_abren_la_ventana(repo_root):
    iss = _iss(repo_root)
    accesos = [
        linea
        for linea in iss.splitlines()
        if linea.startswith((r'Name: "{group}\MultiAgentG"', 'Name: "{autodesktop}'))
    ]
    assert len(accesos) == 2
    for linea in accesos:
        assert r'Filename: "{app}\MultiAgentG.exe"' in linea, linea
        assert "Parameters" not in linea, "la ventana no lleva argumentos"
    assert r'ValueData: """{app}\MultiAgentG.exe"""' in iss, "mag:// no abre la ventana"


def test_cada_fase_recibe_la_ventana_y_la_version_a_instalar(repo_root):
    iss = _iss(repo_root)
    entradas = [linea for linea in iss.splitlines() if "-Phase F" in linea]
    assert len(entradas) == 9, "F0 a F8"
    for linea in entradas:
        assert r"$env:MAG_APP_EXE='{app}\MultiAgentG.exe'" in linea, linea
        assert "$env:MAG_RELEASE_REF='{#MagRef}'" in linea, linea
    assert '#define MagRef "main"' in iss, (
        "sin versión fijada se sigue la rama principal"
    )


def test_el_mutex_del_setup_es_el_de_la_ventana(repo_root):
    """Si no coinciden, el setup actualiza con la ventana abierta."""
    import re

    rust = (repo_root / "desktop-tauri" / "src" / "instancia.rs").read_text(
        encoding="utf-8"
    )
    en_rust = re.search(r'NOMBRE_MUTEX: &str = "([^"]+)"', rust)
    en_iss = re.search(r"^AppMutex=(.+?)\s*$", _iss(repo_root), re.MULTILINE)
    assert en_rust and en_iss
    # En el fuente de Rust la barra va escapada ("Local\\MultiAgentG.Desktop").
    assert en_rust.group(1).replace("\\\\", "\\") == en_iss.group(1)


def test_actualizar_no_pregunta_ni_borra_y_desinstalar_solo_borra_lo_suyo(repo_root):
    """P-036: el desinstalador anterior se llama con /UPGRADE=1 y entonces no
    toca nada; y la carpeta del programa solo se borra si la creó el instalador."""
    iss = _iss(repo_root)
    assert iss.count("/SILENT /NORESTART /UPGRADE=1") == 2
    assert "/SILENT /NORESTART'" not in iss, "un desinstalador sin /UPGRADE=1"
    assert "{param:UPGRADE|0}" in iss
    fin = iss[iss.index("procedure CurUninstallStepChanged") :]
    assert fin.index("{param:UPGRADE|0}") < fin.index("MsgBox")
    # El cuadro Sí/No no lo suprime ni /SUPPRESSMSGBOXES (medido con un
    # desinstalador de prueba con este mismo código): un desinstalador silencioso
    # se quedaba esperando una respuesta que nadie iba a dar. En silencio no
    # pregunta y no borra.
    assert fin.index("UninstallSilent") < fin.index("MsgBox")
    assert "MB_DEFBUTTON2" in fin, "por defecto, no borrar"
    assert r"'\.mag-instalado-por-el-setup'" in fin
    assert fin.index(".mag-instalado-por-el-setup") < fin.index("DelTree(Repo")


def test_ps1_e_iss_llevan_bom_para_que_los_acentos_se_lean(repo_root):
    """Sin BOM, Windows PowerShell 5.1 e Inno Setup leen el UTF-8 como ANSI."""
    for ruta in ("scripts/install-mag.ps1", "installer/install-mag-online.iss"):
        assert (repo_root / ruta).read_bytes()[:3] == b"\xef\xbb\xbf", ruta


def test_build_setup_compila_la_ventana_fija_el_commit_y_llama_a_iscc(repo_root):
    """El comando que construye el instalador: ventana compilada aquí, versión
    fijada a un commit que esté en origin (F1 lo clona de allí) e ISCC."""
    texto = (repo_root / "scripts" / "build-setup.ps1").read_text(encoding="utf-8")
    assert "cargo build --release --locked" in texto
    assert '"/DMagRef=$Ref"' in texto and '"/DDesktopExe=$ventana"' in texto
    assert "git branch -r --contains" in texto, (
        "no comprueba que el commit esté en origin"
    )
    assert "-Ref debe ser un commit completo o una etiqueta" in texto
    assert "Get-FileHash" in texto, "sin sha256 del instalador"
    assert texto.isascii(), (
        "ASCII: Windows PowerShell 5.1 lee el UTF-8 sin BOM como ANSI"
    )


def test_f1_con_fuente_local_copia_el_arbol_entero_y_lo_marca_como_suyo(
    repo_root, tmp_path
):
    """Con MAG_LOCAL_SOURCE F1 «copiaba» con `Copy-Item -LiteralPath <dir>/*`, que
    no expande el comodín: no copiaba nada y solo dejaba la marca (medido el
    2026-10-05 ejecutando las fases con un perfil falso). Se ejecuta F1 de
    verdad."""
    fuente = tmp_path / "fuente"
    (fuente / "src" / "paquete").mkdir(parents=True)
    (fuente / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    (fuente / ".python-version").write_text("3.14\n", encoding="utf-8")
    (fuente / "src" / "paquete" / "modulo.py").write_text("X = 1\n", encoding="utf-8")
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    resultado = subprocess.run(
        [
            _powershell_del_instalador(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(repo_root / "scripts" / "install-mag.ps1"),
            "-Phase",
            "F1",
        ],
        env=os.environ
        | {
            "USERPROFILE": str(perfil),
            "MAG_LOCAL_SOURCE": str(fuente),
            "POWERSHELL_TELEMETRY_OPTOUT": "1",
        },
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    destino = perfil / "MultiAgentG"
    assert (destino / "pyproject.toml").is_file(), resultado.stdout
    assert (destino / ".python-version").is_file(), "los ficheros ocultos también"
    assert (destino / "src" / "paquete" / "modulo.py").read_text() == "X = 1\n"
    assert (destino / ".mag-instalado-por-el-setup").is_file()


def _powershell_del_instalador() -> str:
    """Windows PowerShell 5.1, el que ejecuta el instalador de verdad; fuera de
    Windows no existe y se usa `pwsh` (así corre también la suite en Linux)."""
    nombre = "powershell" if os.name == "nt" else "pwsh"
    ruta = shutil.which(nombre)
    assert ruta, f"el entorno debe traer {nombre}"
    return ruta


def _ejecutar_funciones_del_instalador(
    repo_root: Path, tmp_path: Path, funciones: tuple[str, ...], cuerpo: str
) -> subprocess.CompletedProcess[str]:
    """Ejecuta las funciones indicadas de `install-mag.ps1`, tal como están
    escritas, seguidas de `cuerpo`."""
    texto = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    definiciones = "\n".join(
        f"function {nombre} {{{_function_body(texto, nombre)}}}" for nombre in funciones
    )
    guion = tmp_path / "prueba.ps1"
    guion.write_text(definiciones + "\n" + cuerpo + "\n", encoding="utf-8-sig")
    return subprocess.run(
        [
            _powershell_del_instalador(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(guion),
        ],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )


def test_brains_toml_que_escribe_f6_lo_carga_el_producto(repo_root, tmp_path):
    """En una lista con comas, el operador coma liga más que `+`:
    `@("a", 'x = "' + $v + '"', "")` partía `default_profile` en tres líneas y
    el `brains.toml` salía con un salto de línea dentro de la cadena. El
    servidor respondía 500 a todo y F7 no pasaba (medido el 2026-10-05
    ejecutando las fases con un perfil falso). Se ejecuta el código del
    instalador y el fichero lo carga el mismo lector que usa el producto."""
    from multiagentg.infrastructure.brain_profiles.profiles import (
        load_brain_profiles,
    )

    salida = tmp_path / "estado"
    salida.mkdir()
    cuerpo = (
        "$lineas = @()\n"
        "$lineas += New-BrainProfileLines -Name 'local' -Kind 'local'"
        " -BaseUrl 'http://127.0.0.1:11434/v1' -Model 'qwen3:8b' -Band 'A'"
        " -ApiKeyEnv ''\n"
        "$lineas += New-BrainProfileLines -Name 'openrouter'"
        " -Kind 'openai_compatible' -BaseUrl 'https://openrouter.ai/api/v1'"
        " -Model 'meta-llama/llama-3.3-70b-instruct:free' -Band 'B'"
        " -ApiKeyEnv 'MAG_BRAIN_OPENROUTER_API_KEY'\n"
        f"Set-Content -LiteralPath '{salida / 'brains.toml'}'"
        " -Value (ConvertTo-BrainsToml -DefaultProfile 'local'"
        " -ProfileLines $lineas) -Encoding Ascii\n"
    )
    resultado = _ejecutar_funciones_del_instalador(
        repo_root, tmp_path, ("New-BrainProfileLines", "ConvertTo-BrainsToml"), cuerpo
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    almacen = load_brain_profiles(salida)
    assert almacen.default_profile == "local"
    assert set(almacen.profiles) == {"local", "openrouter"}
    assert almacen.profiles["local"].model == "qwen3:8b"
    assert almacen.profiles["openrouter"].api_key_env == "MAG_BRAIN_OPENROUTER_API_KEY"


def test_f6_arma_el_brains_toml_con_las_funciones_probadas(repo_root):
    cuerpo = _function_body(
        (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8"),
        "Invoke-BrainWizard",
    )
    assert "ConvertTo-BrainsToml" in cuerpo and "New-BrainProfileLines" in cuerpo
    assert "'default_profile = " not in cuerpo, (
        "el brains.toml no se arma a mano en la fase: va por las funciones probadas"
    )


def _ejecutar_f3_con_uv_falso(
    repo_root: Path, tmp_path: Path, por_stderr: str, codigo: int
) -> subprocess.CompletedProcess[str]:
    """Ejecuta F3 con un `uv` que escribe `por_stderr` y sale con `codigo`."""
    bin_falso = tmp_path / "bin"
    bin_falso.mkdir()
    if os.name == "nt":
        (bin_falso / "uv.cmd").write_text(
            f"@echo off\r\necho {por_stderr} 1>&2\r\nexit /b {codigo}\r\n",
            encoding="ascii",
        )
    else:
        uv_falso = bin_falso / "uv"
        uv_falso.write_text(f'#!/bin/sh\necho "{por_stderr}" >&2\nexit {codigo}\n')
        uv_falso.chmod(0o755)
    perfil = tmp_path / "perfil"
    (perfil / "MultiAgentG").mkdir(parents=True)
    (perfil / "MultiAgentG" / "pyproject.toml").write_text("[project]\nname='x'\n")
    return subprocess.run(
        [
            _powershell_del_instalador(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(repo_root / "scripts" / "install-mag.ps1"),
            "-Phase",
            "F3",
        ],
        env=os.environ
        | {
            "USERPROFILE": str(perfil),
            "PATH": f"{bin_falso}{os.pathsep}{os.environ['PATH']}",
        },
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )


def test_f3_no_se_rompe_porque_uv_escriba_por_stderr(repo_root, tmp_path):
    """`uv sync` escribe su resumen («Checked N packages») por stderr aunque
    todo vaya bien. En Windows PowerShell 5.1, con `$ErrorActionPreference =
    "Stop"`, redirigir ese stderr con `2>` lo convertía en un error que abortaba
    F3 (medido el 2026-10-05 ejecutando las fases con un perfil falso). Se
    ejecuta F3 de verdad con un `uv` que escribe por stderr y sale con 0; el
    fallo original solo se reproduce en Windows PowerShell 5.1."""
    resultado = _ejecutar_f3_con_uv_falso(
        repo_root, tmp_path, "Checked 156 packages in 30ms", 0
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "Listo: piezas instaladas." in resultado.stdout
    assert "Checked 156 packages" in resultado.stdout, (
        "lo que dice uv debe quedar en la salida (y por tanto en install.log)"
    )
    assert (
        tmp_path / "perfil" / ".multiagentg" / ".mag-install" / "f3-sync.ok"
    ).is_file()


def test_f3_falla_diciendo_que_dijo_uv_cuando_uv_sale_con_error(repo_root, tmp_path):
    """Si `uv sync` falla de verdad, el error lleva su salida: sin ella no hay
    forma de diagnosticarlo en el equipo del usuario."""
    resultado = _ejecutar_f3_con_uv_falso(
        repo_root, tmp_path, "no se pudo resolver el lock", 2
    )
    assert resultado.returncode != 0
    salida = resultado.stdout + resultado.stderr
    assert "exit 2" in salida and "no se pudo resolver el lock" in salida, salida
    assert not (
        tmp_path / "perfil" / ".multiagentg" / ".mag-install" / "f3-sync.ok"
    ).exists()


def _programa_falso(
    carpeta: Path, nombre: str, cuerpo_cmd: str, cuerpo_sh: str
) -> None:
    """Un programa de mentira en `carpeta` (un .cmd en Windows, un script en el
    resto) para que el instalador lo encuentre en el PATH."""
    carpeta.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        (carpeta / f"{nombre}.cmd").write_text(
            "@echo off\r\n" + cuerpo_cmd.replace("\n", "\r\n") + "\r\n",
            encoding="ascii",
        )
    else:
        ruta = carpeta / nombre
        ruta.write_text("#!/bin/sh\n" + cuerpo_sh + "\n")
        ruta.chmod(0o755)


def _ejecutar_fase(
    repo_root: Path,
    perfil: Path,
    fase: str,
    entorno: dict[str, str],
    *argumentos: str,
) -> subprocess.CompletedProcess[str]:
    """Ejecuta una fase del instalador de verdad con un perfil de usuario falso."""
    return subprocess.run(
        [
            _powershell_del_instalador(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(repo_root / "scripts" / "install-mag.ps1"),
            "-Phase",
            fase,
            *argumentos,
        ],
        env=os.environ | {"USERPROFILE": str(perfil)} | entorno,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )


# --- El servicio de segundo plano (spec 028, A028-behaviour-03) --------------


def _f1_con_servicio(
    repo_root: Path,
    tmp_path: Path,
    estado: str,
    codigo: int = 0,
    parada: int = 0,
    **entorno: str,
) -> tuple[subprocess.CompletedProcess[str], list[str], Path]:
    """F1 de verdad sobre un perfil falso cuyo `mag` anota lo que le piden.

    Responde la salida, lo que se le pidio a `mag` con su carpeta de estado, y la
    carpeta del programa que F1 habria creado."""
    fuente, perfil = tmp_path / "fuente", tmp_path / "perfil"
    fuente.mkdir()
    perfil.mkdir()
    (fuente / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    notas = tmp_path / "notas.txt"
    _programa_falso(
        tmp_path / "bin",
        "mag",
        f'echo %* en %MULTIAGENTG_HOME%>>"{notas}"\n'
        f'if "%2"=="stop" (echo error: no se deja 1>&2& exit /b {parada})\n'
        f"echo {estado}{' 1>&2' if codigo else ''}\nexit /b {codigo}",
        f'echo "$* en $MULTIAGENTG_HOME" >> "{notas}"\n'
        f'if [ "$2" = stop ]; then echo "error: no se deja" >&2; exit {parada}; fi\n'
        f'echo "{estado}"{" >&2" if codigo else ""}\nexit {codigo}',
    )
    hecho = _ejecutar_fase(
        repo_root,
        perfil,
        "F1",
        {
            "MAG_LOCAL_SOURCE": str(fuente),
            "POWERSHELL_TELEMETRY_OPTOUT": "1",
            "MULTIAGENTG_HOME": "",
            "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
        }
        | entorno,
    )
    pedido = notas.read_text(encoding="utf-8").split("\n") if notas.exists() else []
    return (
        hecho,
        [linea.strip() for linea in pedido if linea.strip()],
        (perfil / "MultiAgentG"),
    )


@pytest.mark.parametrize("estado", ["running", "failed"])
def test_f1_para_el_servicio_antes_de_cambiar_el_programa(repo_root, tmp_path, estado):
    hecho, pedido, programa = _f1_con_servicio(repo_root, tmp_path, estado)
    assert hecho.returncode == 0, hecho.stdout + hecho.stderr
    carpeta = tmp_path / "perfil" / ".multiagentg"
    assert pedido == [f"service status en {carpeta}", f"service stop en {carpeta}"]
    assert "mag service start" in hecho.stdout, "no dice como volver a arrancarlo"
    assert (programa / "pyproject.toml").is_file()


def test_las_condiciones_del_preprocesador_del_setup_cierran(repo_root):
    """Un `#endif` de sobra impedia compilar el setup, y nada lo decia: ISCC
    solo corre al publicar."""
    abiertas = 0
    for numero, linea in enumerate(_iss(repo_root).splitlines(), 1):
        directiva = linea.split()[:1]
        abiertas += directiva in (["#if"], ["#ifdef"], ["#ifndef"])
        abiertas -= directiva == ["#endif"]
        assert abiertas >= 0, f"#endif sin #if en la linea {numero}"
    assert abiertas == 0


def test_el_setup_y_el_desinstalador_paran_el_servicio_antes_de_tocar_nada(repo_root):
    """A028-behaviour-08: el desinstalador borraba el estado bajo un servicio en
    marcha, que seguia sirviendo y ya no se podia parar con ninguna orden.

    El codigo se ha ejecutado de verdad en un setup de prueba que no instala nada
    (spec 028, tasks-r1); aqui se vigila que nadie quite las llamadas."""
    iss = _iss(repo_root)

    def cuerpo(cabecera: str) -> str:
        return iss[iss.index(cabecera) :].split("\nend;\n", 1)[0]

    # Inno llama a estas dos antes de copiar o de borrar el primer fichero.
    assert "PararServicio(Motivo)" in cuerpo("function PrepareToInstall(")
    desinstalar = cuerpo("function InitializeUninstall(")
    assert "Result := PararServicio(Motivo)" in desinstalar
    # En silencio y al actualizar tambien se para: solo se calla el aviso.
    assert "UPGRADE" not in desinstalar.split("Result :=", 1)[1]
    borrado = cuerpo("procedure CurUninstallStepChanged(")
    assert borrado.index("PararServicio(Motivo)") < borrado.index("DelTree(Estado")


def test_f1_para_tambien_el_servicio_de_la_carpeta_elegida(repo_root, tmp_path):
    otra = tmp_path / "otra"
    hecho, pedido, _programa = _f1_con_servicio(
        repo_root, tmp_path, "running", MULTIAGENTG_HOME=str(otra)
    )
    assert hecho.returncode == 0, hecho.stdout + hecho.stderr
    assert f"service stop en {otra}" in pedido
    assert len(pedido) == 4


@pytest.mark.parametrize(
    ("estado", "codigo", "parada", "motivo"),
    [
        ("running", 0, 1, "no se deja"),
        ("unmanaged", 0, 0, "cierralo"),
        ("error: daemon.json is not valid", 1, 0, "daemon.json is not valid"),
    ],
    ids=["no-se-para", "ventana-abierta", "estado-ilegible"],
)
def test_f1_no_cambia_nada_si_el_servicio_sigue(
    repo_root, tmp_path, estado, codigo, parada, motivo
):
    hecho, _pedido, programa = _f1_con_servicio(
        repo_root, tmp_path, estado, codigo, parada
    )
    assert hecho.returncode != 0
    # Windows PowerShell parte el mensaje segun el ancho de la consola.
    dicho = "".join((hecho.stdout + hecho.stderr).split())
    assert "".join(motivo.split()) in dicho
    assert not programa.exists()
    marcas = tmp_path / "perfil" / ".multiagentg" / ".mag-install"
    assert not (marcas / "f1-repo.ok").exists()


@pytest.mark.parametrize(
    ("estado", "codigo"),
    [("stopped", 0), ("usage: mag", 2), ("No Python at C:", 103)],
    ids=["parado", "version-sin-servicio", "programa-roto"],
)
def test_f1_sigue_si_no_hay_servicio_que_parar(repo_root, tmp_path, estado, codigo):
    hecho, pedido, programa = _f1_con_servicio(repo_root, tmp_path, estado, codigo)
    assert hecho.returncode == 0, hecho.stdout + hecho.stderr
    assert len(pedido) == 1
    assert programa.is_dir()


def test_el_humo_comprueba_el_puerto_en_el_que_prueba(repo_root, tmp_path):
    """`mag doctor` miraba el 8082, que con el servicio en marcha esta ocupado, y
    la instalacion acababa ahi. Se ejecuta F7 con un `mag` que se niega."""
    notas = tmp_path / "notas.txt"
    _programa_falso(
        tmp_path / "bin",
        "mag",
        f'echo %*>>"{notas}"\nexit /b 1',
        f'echo "$*" >> "{notas}"\nexit 1',
    )
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    entorno = {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    assert _ejecutar_fase(repo_root, perfil, "F7", entorno).returncode != 0
    [pedido] = notas.read_text(encoding="utf-8").split("\n")[:-1]
    orden, opcion, puerto = pedido.split()
    assert (orden, opcion) == ("doctor", "--port")
    assert int(puerto) != 8082


def test_f6_borra_el_fichero_de_respuestas_aunque_falle(repo_root, tmp_path):
    """El fichero de respuestas lleva la clave del proveedor en claro. Se borraba
    solo si F6 terminaba bien: si fallaba (modelo que no baja, clave que no vale),
    la clave se quedaba en `{tmp}` mientras el setup siguiera abierto."""
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    _programa_falso(tmp_path / "bin", "ollama", "exit /b 1", "exit 1")
    respuestas = tmp_path / "respuestas.txt"
    respuestas.write_text("brain=local\nkey=CLAVE-DE-PRUEBA-123\n", encoding="ascii")
    resultado = _ejecutar_fase(
        repo_root,
        perfil,
        "F6",
        {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"},
        "-AnswersFile",
        str(respuestas),
    )
    assert resultado.returncode != 0, "con ollama roto F6 debe fallar"
    assert not respuestas.exists(), "la clave se quedó en el fichero de respuestas"
    assert "CLAVE-DE-PRUEBA-123" not in resultado.stdout + resultado.stderr
    log = perfil / ".multiagentg" / "install.log"
    if log.exists():
        assert "CLAVE-DE-PRUEBA-123" not in log.read_text(errors="replace")


def test_f6_escribe_el_brains_toml_con_la_funcion_que_guarda_una_copia(repo_root):
    cuerpo = _function_body(
        (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8"),
        "Invoke-BrainWizard",
    )
    assert "Save-BrainsToml" in cuerpo
    assert "Set-Content -LiteralPath $brainsPath" not in cuerpo, (
        "F6 pisaba el brains.toml del usuario sin guardar nada"
    )


def _guardar_brains_toml(
    repo_root: Path, tmp_path: Path, lineas: str
) -> subprocess.CompletedProcess[str]:
    return _ejecutar_funciones_del_instalador(
        repo_root,
        tmp_path,
        ("Save-BrainsToml", "Format-Argument"),
        f"Save-BrainsToml -Path '{tmp_path / 'brains.toml'}' -Lines @({lineas})\n",
    )


def test_reinstalar_no_pierde_el_brains_toml_que_el_producto_o_el_usuario_cambiaron(
    repo_root, tmp_path
):
    """El producto escribe en `brains.toml` (conectar un cerebro, fijar el
    defecto) y F6 lo reescribía entero en cada instalación: actualizar encima
    borraba esos perfiles. Ahora, si el fichero existe y es distinto, se guarda
    una copia al lado antes de escribir el nuevo."""
    original = 'default_profile = "gemini"\n\n[[profiles]]\nname = "gemini"\n'
    (tmp_path / "brains.toml").write_text(original, encoding="utf-8")
    resultado = _guardar_brains_toml(
        repo_root, tmp_path, "'default_profile = \"local\"', ''"
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    copias = sorted(tmp_path.glob("brains.toml.anterior-*"))
    assert len(copias) == 1, [p.name for p in tmp_path.iterdir()]
    assert copias[0].read_text(encoding="utf-8") == original
    assert 'default_profile = "local"' in (tmp_path / "brains.toml").read_text()


def test_reinstalar_con_el_mismo_brains_toml_no_acumula_copias(repo_root, tmp_path):
    for _ in range(2):
        resultado = _guardar_brains_toml(
            repo_root, tmp_path, "'default_profile = \"local\"', ''"
        )
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert list(tmp_path.glob("brains.toml.anterior-*")) == []
    assert 'default_profile = "local"' in (tmp_path / "brains.toml").read_text()


def test_f1_sin_credenciales_falla_pronto_y_dice_que_el_repo_es_privado(
    repo_root, tmp_path
):
    """`git clone` de un repositorio privado sin credenciales pregunta el usuario
    por la terminal; dentro del setup (oculto) esa pregunta no la ve nadie y la
    fase se queda colgada para siempre. Con GIT_TERMINAL_PROMPT=0 falla en el
    acto y el mensaje dice qué hacer."""
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    vista = tmp_path / "entorno-visto.txt"
    _programa_falso(
        tmp_path / "bin",
        "git",
        'if "%1"=="--version" (echo git version 2.47.1 & exit /b 0)\n'
        f'echo [%GIT_TERMINAL_PROMPT%]> "{vista}"\n'
        "exit /b 128",
        '[ "$1" = "--version" ] && { echo "git version 2.47.1"; exit 0; }\n'
        f'echo "[$GIT_TERMINAL_PROMPT]" > "{vista}"\n'
        "exit 128",
    )
    resultado = _ejecutar_fase(
        repo_root,
        perfil,
        "F1",
        {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"},
    )
    assert resultado.returncode != 0
    assert vista.read_text().strip() == "[0]", "git pudo preguntar por la terminal"
    salida = resultado.stdout + resultado.stderr
    assert "privado" in salida, salida
    assert not (perfil / ".multiagentg" / ".mag-install" / "f1-repo.ok").exists()


def _repositorio_de_origen(tmp_path: Path) -> tuple[Path, str, str]:
    """Un repositorio con dos commits; devuelve su ruta y los dos hashes."""

    def git(cwd: Path, *argumentos: str) -> str:
        return subprocess.run(
            ["git", "-c", "user.name=prueba", "-c", "user.email=p@p", *argumentos],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        ).stdout.strip()

    origen = tmp_path / "origen"
    origen.mkdir()
    git(origen, "init", "-q")
    (origen / "pyproject.toml").write_text("[project]\nname='x'\n")
    git(origen, "add", ".")
    git(origen, "commit", "-q", "-m", "uno")
    primero = git(origen, "rev-parse", "HEAD")
    (origen / "nuevo.txt").write_text("nuevo\n")
    git(origen, "add", ".")
    git(origen, "commit", "-q", "-m", "dos")
    segundo = git(origen, "rev-parse", "HEAD")
    return origen, primero, segundo


def _cabeza(carpeta: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=carpeta,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).stdout.strip()


def test_actualizar_lleva_la_carpeta_del_instalador_a_la_version_nueva(
    repo_root, tmp_path
):
    """Actualizar el setup encima: la carpeta que creó el instalador (tiene la
    marca) se lleva, con `fetch` y `checkout --detach`, al commit con que se
    compiló el setup nuevo, sin tocar nada más."""
    origen, primero, segundo = _repositorio_de_origen(tmp_path)
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    destino = perfil / "MultiAgentG"
    subprocess.run(
        ["git", "clone", "-q", str(origen), str(destino)], check=True, timeout=60
    )
    (destino / ".mag-instalado-por-el-setup").write_text("creada por el instalador\n")
    (destino / "dato-del-usuario.txt").write_text("mío\n", encoding="utf-8")
    for version in (primero, segundo):
        resultado = _ejecutar_fase(
            repo_root, perfil, "F1", {"MAG_RELEASE_REF": version}
        )
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr
        assert _cabeza(destino) == version
    assert (destino / "dato-del-usuario.txt").read_text(encoding="utf-8") == "mío\n"
    assert (perfil / ".multiagentg" / ".mag-install" / "f1-repo.ok").is_file()


def test_una_carpeta_que_no_creo_el_instalador_solo_recibe_un_fetch(
    repo_root, tmp_path
):
    """`MultiAgentG` en el perfil puede ser el clon del propio usuario, con su
    trabajo: no se le cambia de versión."""
    origen, primero, segundo = _repositorio_de_origen(tmp_path)
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    destino = perfil / "MultiAgentG"
    subprocess.run(
        ["git", "clone", "-q", str(origen), str(destino)], check=True, timeout=60
    )
    resultado = _ejecutar_fase(repo_root, perfil, "F1", {"MAG_RELEASE_REF": primero})
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert _cabeza(destino) == segundo, "se cambió de versión una carpeta ajena"
    assert "solo se ha hecho 'git fetch'" in resultado.stdout + resultado.stderr
    assert not (destino / ".mag-instalado-por-el-setup").exists()


def test_f1_repetida_con_fuente_local_no_borra_lo_que_ya_hay(repo_root, tmp_path):
    """Reinstalar encima copia la fuente sobre la carpeta existente: lo que ya
    hay y no viene en la fuente (el venv, node_modules, un dato del usuario) se
    queda."""
    fuente = tmp_path / "fuente"
    fuente.mkdir()
    (fuente / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    entorno = {"MAG_LOCAL_SOURCE": str(fuente)}
    primera = _ejecutar_fase(repo_root, perfil, "F1", entorno)
    assert primera.returncode == 0, primera.stdout + primera.stderr
    venv = perfil / "MultiAgentG" / ".venv" / "Scripts"
    venv.mkdir(parents=True)
    (venv / "python.exe").write_text("falso")
    (fuente / "pyproject.toml").write_text("[project]\nname='y'\n", encoding="utf-8")
    segunda = _ejecutar_fase(repo_root, perfil, "F1", entorno)
    assert segunda.returncode == 0, segunda.stdout + segunda.stderr
    assert (venv / "python.exe").read_text() == "falso"
    assert "name='y'" in (perfil / "MultiAgentG" / "pyproject.toml").read_text()


def test_f0_borra_de_verdad_las_marcas_de_instalaciones_anteriores(repo_root, tmp_path):
    """Se ejecuta `Clear-InstallMarks`: quita las marcas `.ok` y nada más."""
    estado = tmp_path / "estado"
    marcas = estado / ".mag-install"
    marcas.mkdir(parents=True)
    for nombre in ("f0.ok", "f3-sync.ok", "f7-smoke.ok"):
        (marcas / nombre).write_text("ok")
    (marcas / "notas.txt").write_text("no es una marca")
    resultado = _ejecutar_funciones_del_instalador(
        repo_root,
        tmp_path,
        ("Clear-InstallMarks", "Format-Argument"),
        f"$DryRun = $false\n$script:StateDir = '{estado}'\nClear-InstallMarks\n",
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert sorted(p.name for p in marcas.iterdir()) == ["notas.txt"]


def test_el_path_se_rehace_con_el_del_registro_sin_perder_ni_reordenar_el_actual(
    repo_root, tmp_path
):
    """Git, Node, uv y Ollama se instalan en medio del setup y añaden su carpeta
    al PATH del registro; este proceso, y las fases siguientes (el setup las
    lanza heredando SU entorno, no el del registro), siguen con el PATH de
    antes: el programa recién instalado «no estaba en el PATH»."""
    cuerpo = (
        "$env:Path = 'C:\\a;C:\\b'\n"
        "Update-PathDesdeElRegistro -Maquina 'C:\\b\\;C:\\m' "
        "-Usuario 'C:\\u;C:\\A;;C:\\m'\n"
        "Write-Output ('RESULTADO=' + $env:Path)\n"
    )
    resultado = _ejecutar_funciones_del_instalador(
        repo_root, tmp_path, ("Update-PathDesdeElRegistro",), cuerpo
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    linea = next(x for x in resultado.stdout.splitlines() if x.startswith("RESULTADO="))
    rutas = linea.removeprefix("RESULTADO=").split(";")
    assert rutas[:2] == ["C:\\a", "C:\\b"], "lo que ya había no se reordena"
    assert "C:\\m" in rutas and "C:\\u" in rutas, "falta lo que añadió el registro"
    assert rutas.count("C:\\m") == 1 and rutas.count("C:\\b") == 1, "sin duplicados"
    assert not any(r.lower() == "c:\\a" for r in rutas[1:]), "sin duplicados"


def _decir_que_falta_en_el_path(lista: str) -> str:
    """PowerShell que dice qué carpetas de `lista` (una expresión con forma de PATH)
    no están en `$env:Path`, comparadas como las compara el instalador: sin la barra
    final (`-notcontains` ya ignora las mayúsculas)."""
    return (
        "    $clave = { param($ruta) $ruta.TrimEnd('\\', '/') }\n"
        f"    $esperadas = @(({lista}) -split ';' | ForEach-Object {{"
        " [Environment]::ExpandEnvironmentVariables($_.Trim()) } |"
        " Where-Object { (& $clave $_) -ne '' })\n"
        "    $presentes = @($env:Path -split ';' | ForEach-Object { & $clave $_ })\n"
        "    $faltan = @($esperadas | Where-Object { $presentes -notcontains (& $clave $_) })\n"
        "    Write-Output ('RESULTADO=' + $(if ($faltan.Count -eq 0) { 'registro-leido' }"
        " else { 'faltan ' + ($faltan -join '|') }))\n"
    )


def test_una_carpeta_escrita_dos_veces_en_el_path_no_falta(repo_root, tmp_path):
    """A machine PATH may name one folder twice, with and without the trailing slash
    (a hosted runner does, for `dotnet`): the installer adds one of the two, and the
    other is not a missing folder. A folder that is not there still is one."""
    lista = "C:\\dotnet\\;C:\\dotnet;C:\\Git/"
    cuerpo = (
        "$env:Path = 'C:\\solo-esto'\n"
        f"Update-PathDesdeElRegistro -Maquina '{lista}' -Usuario ''\n"
        + _decir_que_falta_en_el_path(f"'{lista};C:\\no-esta'")
    )
    resultado = _ejecutar_funciones_del_instalador(
        repo_root, tmp_path, ("Update-PathDesdeElRegistro",), cuerpo
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "RESULTADO=faltan C:\\no-esta" in resultado.stdout.splitlines()


def test_el_path_se_rehace_leyendo_el_registro_de_verdad(repo_root, tmp_path):
    """Sin parámetros la función lee el registro de Windows (y fuera de Windows no
    hace nada). Un `[string] $Maquina = $null` valía "" y la rama del registro no
    se ejecutaba nunca: lo vio ejecutar la función, no los tests con parámetros."""
    cuerpo = (
        "$env:Path = 'C:\\solo-esto'\n"
        "Update-PathDesdeElRegistro\n"
        "if ($env:OS -eq 'Windows_NT') {\n"
        + _decir_que_falta_en_el_path(
            "[Environment]::GetEnvironmentVariable('Path', 'Machine')"
        )
        + "}\n"
        "else {\n"
        "    Write-Output ('RESULTADO=' + $(if ($env:Path -eq 'C:\\solo-esto')"
        " { 'sin-registro' } else { 'cambio' }))\n"
        "}\n"
    )
    resultado = _ejecutar_funciones_del_instalador(
        repo_root, tmp_path, ("Update-PathDesdeElRegistro",), cuerpo
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    esperado = "registro-leido" if os.name == "nt" else "sin-registro"
    assert f"RESULTADO={esperado}" in resultado.stdout, resultado.stdout


def test_confirmar_un_programa_recien_instalado_relee_el_path_del_registro(
    repo_root, tmp_path
):
    """El instalador de Git acaba de dejar `git` en una carpeta nueva: el PATH de
    este proceso no la tiene, y sin releerlo `Confirm-Application` decía «se
    instaló, pero no está en el PATH» y la fase fallaba en un equipo limpio."""
    carpeta = tmp_path / "recien-instalado"
    _programa_falso(
        carpeta, "herramienta-falsa", "echo herramienta 1.0", 'echo "herramienta 1.0"'
    )
    cuerpo = (
        "$DryRun = $false\n$Detallado = $false\n"
        "function Update-PathDesdeElRegistro {\n"
        f"    $env:Path = $env:Path + [IO.Path]::PathSeparator + '{carpeta}'\n"
        "}\n"
        "Confirm-Application -CommandName 'herramienta-falsa' -DisplayName 'Falsa'\n"
    )
    resultado = _ejecutar_funciones_del_instalador(
        repo_root,
        tmp_path,
        (
            "Confirm-Application",
            "Get-ApplicationCommand",
            "Invoke-NativeCommand",
            "Format-Command",
            "Format-Argument",
            "Write-Detalle",
        ),
        cuerpo,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "herramienta 1.0" in resultado.stdout


def test_cada_fase_empieza_releyendo_el_path_del_registro(repo_root):
    texto = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    fase = _function_body(texto, "Invoke-Fase")
    assert "Update-PathDesdeElRegistro" in fase
    assert fase.index("Update-PathDesdeElRegistro") < fase.index("switch ($Id)")


def test_el_ultimo_paso_del_setup_no_dice_que_construye_nada(repo_root):
    """F8 ya no compila: deja la aplicación lista (P-025)."""
    iss = _iss(repo_root)
    assert "construyendo la aplicación" not in iss
    assert 'StatusMsg: "Paso 8 de 8: dejando la aplicación lista…"' in iss


def _crear_variable_de_usuario(nombre: str, valor: str) -> None:
    """Una variable en HKCU\\Environment, como las que dejaba `setx`."""
    if os.name != "nt":
        return
    import winreg

    _set_user_variable(nombre, winreg.REG_SZ, valor)


def _set_user_variable(nombre: str, tipo: int, valor: str) -> None:
    if os.name != "nt":
        return
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE
    ) as clave:
        winreg.SetValueEx(clave, nombre, 0, tipo, valor)


def _read_value_and_type(nombre: str) -> tuple[int, str] | None:
    """The value and its registry type, or `None` when the name is free."""
    if os.name != "nt":
        return None
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_QUERY_VALUE
        ) as clave:
            valor, tipo = winreg.QueryValueEx(clave, nombre)
            return tipo, valor
    except FileNotFoundError:
        return None


def _leer_variable_de_usuario(nombre: str) -> str | None:
    guardado = _read_value_and_type(nombre)
    return None if guardado is None else guardado[1]


def _nombre_de_prueba(base: str) -> str:
    """A unique name for a test user variable (P-105).

    The CI runs the suite with `pytest -n auto` and these tests write variables
    into the machine's real HKCU\\Environment. The name carries the xdist worker
    (`PYTEST_XDIST_WORKER`, absent outside `pytest -n`), the process pid and a
    random suffix per call: two workers never share a name, and neither do two
    runs, even when Windows recycles the pid - that is the leftover of a dead
    run able to poison the next one's assertion (P-105, the red run of
    2026-11-01). The caller sets the prefix: `MAG_BRAIN_` is what the installer
    cleans, plain `MAG_` is the foreign variable that must survive.
    """
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    return f"{base}_{worker}_{os.getpid()}_{uuid.uuid4().hex[:8]}"


def _borrar_variable_de_usuario(nombre: str) -> None:
    if os.name != "nt":
        return
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE
        ) as clave:
            winreg.DeleteValue(clave, nombre)
    except FileNotFoundError:
        pass


@contextlib.contextmanager
def _user_variables(**pares: str):
    """Test user variables, unique and self-cleaning (P-105).

    It gives one name per `base` (see `_nombre_de_prueba`), first deletes
    whatever had that same name - so the assertion only sees what this test
    wrote, never a leftover - and keeps it to give it back at the end. The
    `finally` deletes everything written and restores what was there: if the
    test or the installer fails halfway, the machine stays as it was.
    """
    nombres: dict[str, str] = {}
    previos: dict[str, tuple[int, str]] = {}
    for base in pares:
        nombre = _nombre_de_prueba(base)
        nombres[base] = nombre
        guardado = _read_value_and_type(nombre)
        if guardado is not None:
            previos[nombre] = guardado
        _borrar_variable_de_usuario(nombre)
    try:
        for base, valor in pares.items():
            _crear_variable_de_usuario(nombres[base], valor)
        yield nombres
    finally:
        for nombre in nombres.values():
            _borrar_variable_de_usuario(nombre)
        for nombre, (tipo, valor) in previos.items():
            _set_user_variable(nombre, tipo, valor)


@contextlib.contextmanager
def _ollama_local_de_mentira(repo_root: Path, tmp_path: Path):
    """A fake Ollama on a free port for F6 with a local brain.

    The installer names Ollama's fixed port, which a real Ollama may hold, so
    what runs is a copy of it that points at the fake one. Yields the root of
    that copy, to be passed to `_ejecutar_fase`."""

    class Manejador(http.server.BaseHTTPRequestHandler):
        # HTTP/1.1 con Content-Length: si se contesta y se cierra en
        # HTTP/1.0 sin leer el cuerpo de la petición, el cierre manda RST y
        # `Invoke-RestMethod` falla con «connection aborted».
        protocol_version = "HTTP/1.1"
        # Una conexión que el instalador ya no espera no debe quedarse
        # colgada leyendo para siempre: el tiempo de espera por lectura
        # corta y la excepción se descarta más abajo.
        timeout = 30

        def do_POST(self):
            longitud = int(self.headers.get("Content-Length", 0) or 0)
            if longitud:
                self.rfile.read(longitud)
            cuerpo = b'{"choices":[{"message":{"content":"HOLA"}}]}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, format: str, *args: object) -> None:
            pass

        def handle_one_request(self) -> None:
            # El cierre del instalador llega como OSError/TimeoutError: si no
            # se atiende aquí, el hilo muere con traza y el servidor puede
            # quedarse sin responder la siguiente conexión. Un hilo por conexión lo
            # quita de en medio.
            try:
                super().handle_one_request()
            except TimeoutError, OSError:
                self.close_connection = True

    # `ThreadingHTTPServer`: con el `HTTPServer` de un solo hilo, la conexión
    # que el instalador deja abierta en keep-alive ocupaba el único hilo y la
    # siguiente pegada se quedaba sin respuesta, con «the underlying
    # connection was closed», que es como falló la suite en la CI de `main`
    # del merge de PR #38. Un hilo por conexión loQuita de en medio.
    class Servidor(http.server.ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    servidor = Servidor(("127.0.0.1", 0), Manejador)
    script = (repo_root / "scripts" / "install-mag.ps1").read_bytes()
    fixed = b'$localBaseUrl = "http://127.0.0.1:11434/v1"'
    assert script.count(fixed) == 1
    copy = tmp_path / "installer-copy"
    (copy / "scripts").mkdir(parents=True)
    port = str(servidor.server_address[1]).encode("ascii")
    (copy / "scripts" / "install-mag.ps1").write_bytes(
        script.replace(fixed, fixed.replace(b"11434", port))
    )
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        yield copy
    finally:
        servidor.shutdown()
        servidor.server_close()
        hilo.join(timeout=10)


def test_f6_con_exito_tambien_borra_el_fichero_de_claves(repo_root, tmp_path):
    """P-030: el fichero de respuestas del asistente lleva la clave del
    proveedor en claro desde que se contesta el asistente. F6 es su último
    consumidor, así que al terminar BIEN tampoco puede quedar en `{tmp}` (ni
    copias). Se ejecuta F6 de verdad con cerebro local: `ollama` falso que
    responde y la pegada contra el Ollama de mentira."""
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    _programa_falso(tmp_path / "bin", "ollama", "exit /b 0", "exit 0")
    respuestas = tmp_path / "respuestas.txt"
    respuestas.write_text("brain=local\nkey=CLAVE-DE-PRUEBA-123\n", encoding="ascii")
    with _ollama_local_de_mentira(repo_root, tmp_path) as copia:
        resultado = _ejecutar_fase(
            copia,
            perfil,
            "F6",
            {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"},
            "-AnswersFile",
            str(respuestas),
        )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert (perfil / ".multiagentg" / ".mag-install" / "f6-wizard.ok").is_file(), (
        "F6 no dejó su marca: no es un F6 exitoso"
    )
    assert not respuestas.exists(), "la clave se quedó en el fichero de respuestas"
    assert not list(tmp_path.glob("respuestas*")), "quedan copias del fichero de claves"
    salida = resultado.stdout + resultado.stderr
    assert "CLAVE-DE-PRUEBA-123" not in salida
    log = perfil / ".multiagentg" / "install.log"
    if log.exists():
        assert "CLAVE-DE-PRUEBA-123" not in log.read_text(errors="replace")


def test_los_restos_de_claves_viejas_se_quitan_sin_tocar_lo_demas(repo_root, tmp_path):
    """P-030: las instalaciones anteriores (antes de `0aad02a2`) dejaban la clave
    en el `.env` en claro de la carpeta de estado y en variables MAG_BRAIN_* del
    usuario fijadas con `setx`. Con la clave nueva ya en el almacén protegido,
    el instalador quita esos restos y solo esos: variables de usuario que
    empiecen por MAG_BRAIN_, ni el entorno de máquina, ni el de proceso, ni
    variables ajenas."""
    perfil = tmp_path / "perfil"
    estado = perfil / ".multiagentg"
    estado.mkdir(parents=True)
    (estado / ".env").write_text(
        "MAG_BRAIN_OPENROUTER_API_KEY=CLAVE-VIEJA-456\n", encoding="utf-8"
    )
    localappdata = tmp_path / "localappdata"
    (localappdata / "MultiAgentG").mkdir(parents=True)
    (localappdata / "MultiAgentG" / ".env").write_text(
        "MAG_BRAIN_GEMINI_API_KEY=CLAVE-VIEJA-456\n", encoding="utf-8"
    )
    with _user_variables(
        MAG_BRAIN_PRUEBA_RESTOS="CLAVE-VIEJA-456",
        MAG_PRUEBA_AJENA="no es del instalador",
    ) as variables:
        resultado = _ejecutar_funciones_del_instalador(
            repo_root,
            tmp_path,
            ("Remove-LegacyBrainSecrets", "Format-Argument"),
            "$DryRun = $false\n"
            f"$script:StateDir = '{estado}'\n"
            f"$env:LOCALAPPDATA = '{localappdata}'\n"
            "$env:MAG_BRAIN_PROCESO_R2 = 'intacta'\n"
            "Remove-LegacyBrainSecrets\n"
            "Write-Output ('PROCESO=' + $(if ($env:MAG_BRAIN_PROCESO_R2 -eq 'intacta')"
            " { 'intacta' } else { 'borrada' }))\n",
        )
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr
        assert not (estado / ".env").exists(), "el .env en claro sigue en el estado"
        assert not (localappdata / "MultiAgentG" / ".env").exists(), (
            "el .env en claro de instalaciones antiguas sigue en LOCALAPPDATA"
        )
        assert "PROCESO=intacta" in resultado.stdout, (
            "la variable de proceso no es del instalador: no se toca"
        )
        salida = resultado.stdout + resultado.stderr
        assert "CLAVE-VIEJA-456" not in salida
        if os.name == "nt":
            assert (
                _leer_variable_de_usuario(variables["MAG_BRAIN_PRUEBA_RESTOS"]) is None
            ), "la variable MAG_BRAIN_* de usuario sigue en el registro"
            assert _leer_variable_de_usuario(variables["MAG_PRUEBA_AJENA"]) == (
                "no es del instalador"
            )


def test_una_instalacion_simulada_no_deja_claves_viejas_ni_respuestas(
    repo_root, tmp_path
):
    """Requisito de la revisión (P-030): tras una instalación simulada (F6 con
    cerebro local), `reg query HKCU\\Environment` no tiene MAG_BRAIN_*, el
    `.env` en claro que dejaron instalaciones anteriores está quitado y el
    fichero de respuestas del asistente, borrado."""
    perfil = tmp_path / "perfil"
    perfil.mkdir()
    estado = perfil / ".multiagentg"
    estado.mkdir(parents=True)
    (estado / ".env").write_text(
        "MAG_BRAIN_NVIDIA_API_KEY=CLAVE-VIEJA-789\n", encoding="utf-8"
    )
    localappdata = tmp_path / "localappdata"
    (localappdata / "MultiAgentG").mkdir(parents=True)
    (localappdata / "MultiAgentG" / ".env").write_text(
        "MAG_BRAIN_OPENAI_API_KEY=CLAVE-VIEJA-789\n", encoding="utf-8"
    )
    _programa_falso(tmp_path / "bin", "ollama", "exit /b 0", "exit 0")
    respuestas = tmp_path / "respuestas.txt"
    respuestas.write_text("brain=local\n", encoding="ascii")
    with _user_variables(MAG_BRAIN_PRUEBA_INSTALACION="CLAVE-VIEJA-789") as variables:
        with _ollama_local_de_mentira(repo_root, tmp_path) as copia:
            resultado = _ejecutar_fase(
                copia,
                perfil,
                "F6",
                {
                    "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
                    "LOCALAPPDATA": str(localappdata),
                },
                "-AnswersFile",
                str(respuestas),
            )
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr
        assert not respuestas.exists(), "el fichero de respuestas sigue en claro"
        assert not (estado / ".env").exists(), "el .env en claro sigue en el estado"
        assert not (localappdata / "MultiAgentG" / ".env").exists()
        salida = resultado.stdout + resultado.stderr
        assert "CLAVE-VIEJA-789" not in salida
        if os.name == "nt":
            assert (
                _leer_variable_de_usuario(variables["MAG_BRAIN_PRUEBA_INSTALACION"])
                is None
            ), "reg query HKCU\\Environment sigue teniendo MAG_BRAIN_*"


def test_las_variables_de_usuario_de_prueba_no_dejan_resto():
    """P-105: every name is unique per worker, pid and call, and what the test
    writes is deleted when it ends.

    On `main` the name was the `base` plus the pid and nothing else: with
    Windows recycling the pid, a leftover of a dead run could be named like the
    variable the next one reads. Here neither that collision nor a missing
    cleanup can happen, because the name and the deletion belong to the manager
    itself.
    """
    if os.name != "nt":
        pytest.skip("solo Windows escribe HKCU\\Environment")
    with _user_variables(MAG_PRUEBA_CICLO="valor-de-la-prueba") as variables:
        nombre = variables["MAG_PRUEBA_CICLO"]
        assert _leer_variable_de_usuario(nombre) == "valor-de-la-prueba"
        assert str(os.getpid()) in nombre
        assert os.environ.get("PYTEST_XDIST_WORKER", "main") in nombre
    assert _leer_variable_de_usuario(nombre) is None, "la variable sobrevivió al test"


def test_el_nombre_de_la_variable_es_unico_por_worker_y_por_llamada() -> None:
    """P-105: the name is never shared, so a run cannot overwrite or read
    another's - the 619a05ba regression. It only uses `_nombre_de_prueba`'s
    string logic (no HKCU access), so it runs on every platform instead of being
    skipped, and it pins what the sweep cannot see: that the name itself stays
    unique per worker, pid and call.
    """
    uno = _nombre_de_prueba("MAG_BRAIN_X")
    dos = _nombre_de_prueba("MAG_BRAIN_X")
    assert uno != dos, (
        "two calls gave the same name: a dead run's leftover can poison the "
        "next run's assertion (619a05ba)"
    )
    for nombre in (uno, dos):
        assert str(os.getpid()) in nombre, "the name does not carry the pid"
        assert os.environ.get("PYTEST_XDIST_WORKER", "main") in nombre, (
            "the name does not carry the xdist worker"
        )


# The one hand-written fixed name (P-105): it belongs to the self-containment
# proof below, which injects it into `_nombre_de_prueba` on purpose to show that
# a same-named leftover is saved, restored and deleted. Every other HKCU write in
# the suite takes its name from `_nombre_de_prueba`;
# tests/multiagentg/test_nombres_hkcu.py fails if a hand-written name reappears
# in a write.
_NOMBRE_FIJO_DEMO = "MAG_PRUEBA_FIJO_P105"


def test_un_resto_previo_con_el_mismo_nombre_se_devuelve(monkeypatch):
    """P-105: the assertion only sees what the test wrote, and whatever was
    there before under that name is given back to the registry at the end.

    It is demonstrated with a fixed name, injected into `_nombre_de_prueba`:
    without the change, the previous value is lost and the assertion can read a
    leftover that is not the test's.
    """
    if os.name != "nt":
        pytest.skip("solo Windows escribe HKCU\\Environment")
    monkeypatch.setattr(
        sys.modules[__name__],
        "_nombre_de_prueba",
        lambda base: _NOMBRE_FIJO_DEMO,
    )
    _crear_variable_de_usuario(_NOMBRE_FIJO_DEMO, "valor-previo")
    try:
        with _user_variables(MAG_PRUEBA_FIJO="valor-de-la-prueba") as variables:
            nombre = variables["MAG_PRUEBA_FIJO"]
            assert _leer_variable_de_usuario(nombre) == "valor-de-la-prueba", (
                "la aserción vio un resto anterior, no lo que escribió el test"
            )
        assert _leer_variable_de_usuario(nombre) == "valor-previo", (
            "el valor que había antes no se devolvió al registro"
        )
    finally:
        _borrar_variable_de_usuario(_NOMBRE_FIJO_DEMO)


def test_el_wizard_quita_los_restos_solo_con_la_clave_ya_protegida(repo_root):
    """P-030: los restos en claro (`.env` y variables MAG_BRAIN_* de usuario) se
    quitan cuando la clave nueva ya está en el almacén protegido, dentro del
    wizard: si F6 falla antes, la clave vieja puede ser la única copia que
    queda, así que no se borran en el camino del fallo."""
    texto = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    wizard = _function_body(texto, "Invoke-BrainWizard")
    assert "Remove-LegacyBrainSecrets" in wizard, "el wizard no limpia los restos"
    assert wizard.index("secreto guardar") < wizard.index("Remove-LegacyBrainSecrets")
    fase = _function_body(texto, "Invoke-Fase")
    assert "Remove-LegacyBrainSecrets" not in fase, (
        "los restos se limpian tras guardar la clave, no en el camino del fallo"
    )


def test_el_setup_tambien_quita_el_fichero_de_claves_al_salir(repo_root):
    """P-030: F6 borra `{tmp}\\mag-answers.txt` al consumirlo, pero si la
    instalación aborta antes de F6 (o el proceso muere) la clave del asistente
    se quedaría en claro; el setup la borra también al salir."""
    iss = _iss(repo_root)
    assert "procedure DeinitializeSetup" in iss, "el setup no limpia al salir"
    salida = iss[iss.index("procedure DeinitializeSetup") :]
    assert r"DeleteFile(ExpandConstant('{tmp}\mag-answers.txt'))" in salida


#: What the functions that start programs need around them when run alone.
_NATIVE_HELPERS = (
    "Write-Detalle",
    "Format-Argument",
    "Format-Command",
    "Invoke-NativeCommand",
    "Get-ApplicationCommand",
)

_STRICT = (
    "Set-StrictMode -Version Latest\n$ErrorActionPreference = 'Stop'\n"
    "$DryRun = $false\n$Detallado = $true\n"
)


def _run_installer_functions(
    repo_root: Path, tmp_path: Path, names: tuple[str, ...], body: str
) -> list[str]:
    """Runs `body` under strict mode with those functions; returns its output."""
    result = _ejecutar_funciones_del_instalador(
        repo_root, tmp_path, names, _STRICT + body
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.splitlines()


@pytest.mark.parametrize("target", ["phase.txt", "."])
def test_write_step_shows_the_title_and_mirrors_it(repo_root, tmp_path, target):
    """A status file that cannot be written (here, a folder) does not stop."""
    status = tmp_path / target
    if target != ".":
        status.write_text("an earlier step, much longer than the new one")
    lines = _run_installer_functions(
        repo_root,
        tmp_path,
        ("Write-Step", "Write-Detalle"),
        f"$env:MAG_STATUS_FILE = '{status}'\nWrite-Step 'Step one'\n'after'\n",
    )
    assert any("Step one" in line for line in lines) and lines[-1] == "after"
    if target != ".":
        assert status.read_bytes() == b"Step one"


def test_arguments_are_quoted_only_when_powershell_needs_it(repo_root, tmp_path):
    plain = ["git", "--id", "Git.Git", "C:\\Temp\\a_b.exe", "/S", "3.14", "a=b"]
    quoted = {"two words": "'two words'", "it's": "'it''s'", "": "''"}
    quoted |= {value: f"'{value}'" for value in ("a;b", "$x", "a&b", "(x)", "@y")}
    values = [*plain, *quoted]
    body = "".join(
        "Format-Argument '" + value.replace("'", "''") + "'\n" for value in values
    )
    body += "Format-Command -FilePath 'a b' -Arguments @('-x', 'c d')\n"
    body += "Format-Command -FilePath 'uv'\n"
    lines = _run_installer_functions(
        repo_root, tmp_path, ("Format-Argument", "Format-Command"), body
    )
    assert lines == [*plain, *quoted.values(), "'a b' -x 'c d'", "uv"]


def test_a_native_command_reports_its_own_exit_code(repo_root, tmp_path):
    _programa_falso(tmp_path / "bin", "fails", "echo from-program\nexit /b 3", "exit 3")
    _programa_falso(tmp_path / "bin", "works", "echo fine", "echo fine")
    suffix = ".cmd" if os.name == "nt" else ""
    body = (
        "$global:LASTEXITCODE = 9\n"
        "Invoke-NativeCommand -FilePath 'Write-Output' -Arguments @('script')\n"
        f"Invoke-NativeCommand -FilePath '{tmp_path / 'bin' / ('works' + suffix)}'\n"
        f"try {{ Invoke-NativeCommand -FilePath "
        f"'{tmp_path / 'bin' / ('fails' + suffix)}' -Arguments @('--flag') }}\n"
        "catch { 'CAUGHT ' + $_.Exception.Message }\n"
        "$DryRun = $true\n"
        "Invoke-NativeCommand -FilePath 'no-such-program' -Arguments @('a b')\n"
    )
    lines = _run_installer_functions(repo_root, tmp_path, _NATIVE_HELPERS, body)
    assert "script" in lines and "fine" in lines
    assert "+ no-such-program 'a b'" in lines
    caught = next(line for line in lines if line.startswith("CAUGHT "))
    assert "3" in caught and "fails" in caught and "--flag" in caught


def test_only_an_application_counts_as_one(repo_root, tmp_path):
    for folder in ("one", "two"):
        _programa_falso(tmp_path / folder, "twice", "exit /b 0", "exit 0")
    body = (
        "function shadowed { }\n"
        "Set-Alias -Name aliased -Value Get-Date\n"
        f"$env:PATH = '{tmp_path / 'one'}' + [IO.Path]::PathSeparator + "
        f"'{tmp_path / 'two'}'\n"
        "foreach ($name in 'shadowed', 'aliased', 'absent') {\n"
        "    'NONE=' + ($null -eq (Get-ApplicationCommand $name))\n}\n"
        "'FOUND=' + (Get-ApplicationCommand 'twice').Source\n"
        "'ERRORS=' + $Error.Count\n"
    )
    lines = _run_installer_functions(
        repo_root, tmp_path, ("Get-ApplicationCommand",), body
    )
    assert lines[:3] == ["NONE=True"] * 3
    assert lines[3].startswith(f"FOUND={tmp_path / 'one'}")
    assert lines[4] == "ERRORS=0"


@pytest.mark.parametrize(
    ("replies", "default", "expected"),
    [
        (("y",), False, True),
        ((" YES ",), False, True),
        (("n",), True, False),
        (("No",), True, False),
        (("",), True, True),
        (("",), False, False),
        (("maybe", "n"), True, False),
    ],
)
def test_yes_or_no_answers(repo_root, tmp_path, replies, default, expected):
    queued = ", ".join(f"'{reply}'" for reply in replies)
    body = (
        f"$script:replies = [System.Collections.Queue]::new(@({queued}))\n"
        "function Read-Host { param($Prompt) Write-Host $Prompt; "
        "$script:replies.Dequeue() }\n"
        f"'RESULT=' + (Read-YesNo -Prompt 'Go?' -DefaultYes ${default})\n"
        "'LEFT=' + $script:replies.Count\n"
    )
    lines = _run_installer_functions(repo_root, tmp_path, ("Read-YesNo",), body)
    assert f"RESULT={expected}" in lines and "LEFT=0" in lines
    hint = "[Y/n]" if default else "[y/N]"
    assert any("Go?" in line and hint in line for line in lines)


def test_confirming_a_program_that_is_still_missing_names_it(repo_root, tmp_path):
    body = (
        "function Update-PathDesdeElRegistro { 'reread' }\n"
        "$call = @{ CommandName = 'absent-program'; DisplayName = 'The Thing' }\n"
        "try { Confirm-Application @call } catch { 'CAUGHT ' + $_ }\n"
        "$DryRun = $true\nConfirm-Application @call\n"
    )
    lines = _run_installer_functions(
        repo_root, tmp_path, ("Confirm-Application", *_NATIVE_HELPERS), body
    )
    caught = next(line for line in lines if line.startswith("CAUGHT "))
    assert "absent-program" in caught and "The Thing" in caught and "PATH" in caught
    assert lines[-1] == "+ absent-program --version"


@pytest.mark.parametrize(
    ("downloaded", "runs"), [("'ran'", True), ("if (blocked", False)]
)
def test_the_uv_installer_is_parsed_run_and_removed(
    repo_root, tmp_path, downloaded, runs
):
    body = (
        "$UvInstallerUrls = @('https://example.invalid/uv.ps1')\n"
        "$UvInstallerSha256 = 'abc'\n"
        "function Save-VerifiedFile { param($Piece, $Urls, $Sha256, $Destination)\n"
        "    $script:target = $Destination\n"
        f"    Set-Content -LiteralPath $Destination -Value '{downloaded.replace(chr(39), chr(39) * 2)}'\n"
        "}\n"
        "function Invoke-NativeCommand { param($FilePath, $Arguments)\n"
        "    'RUN ' + ($Arguments -join ' ') }\n"
        "try { Install-UvSilently } catch { 'CAUGHT ' + $_ }\n"
        "'TARGET=' + $script:target\n"
        "'EXISTS=' + (Test-Path -LiteralPath $script:target)\n"
    )
    lines = _run_installer_functions(
        repo_root,
        tmp_path,
        ("Install-UvSilently", "Get-ApplicationCommand"),
        body,
    )
    target = next(line for line in lines if line.startswith("TARGET="))[7:]
    assert target.endswith(".ps1") and "EXISTS=False" in lines
    if runs:
        expected = f"RUN -NoProfile -ExecutionPolicy Bypass -File {target}"
        assert expected in lines
    else:
        assert not any(line.startswith("RUN ") for line in lines)
        assert any(line.startswith("CAUGHT ") and "proxy" in line for line in lines)


def test_a_dry_run_of_the_uv_installer_touches_nothing(repo_root, tmp_path):
    body = (
        "$DryRun = $true\n"
        "$MinUvVersion = '0.0.0'\n"
        "function Save-VerifiedFile { throw 'no download in a dry run' }\n"
        "Install-UvSilently\n"
    )
    lines = _run_installer_functions(repo_root, tmp_path, ("Install-UvSilently",), body)
    assert lines and all(line.startswith("+ ") for line in lines)


def test_a_whole_dry_run_ends_saying_nothing_changed(repo_root, tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    result = subprocess.run(
        [
            _powershell_del_instalador(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(repo_root / "scripts" / "install-mag.ps1"),
            "-DryRun",
        ],
        env=os.environ
        | {"USERPROFILE": str(profile), "LOCALAPPDATA": str(profile)}
        | {"MAG_STATUS_FILE": "", "MAG_LOCAL_SOURCE": "", "MAG_OFFLINE_DEPS": ""},
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    blank, last = result.stdout.rstrip().splitlines()[-2:]
    assert blank == "" and "no se ha cambiado nada" in last
    assert not (profile / ".multiagentg").exists()
    assert not (profile / "MultiAgentG").exists()


def test_f8_without_the_setup_window_ends_the_script_install(repo_root, tmp_path):
    """The script a user runs from a clone has no window to hand over: only the
    setup brings it (MAG_APP_EXE). The last phase says so and ends well."""
    perfil = tmp_path / "profile"
    perfil.mkdir()
    resultado = _ejecutar_fase(repo_root, perfil, "F8", {"MAG_APP_EXE": ""})
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert not (perfil / ".multiagentg" / "app.json").exists()


def test_f0_does_not_need_ping_to_reach_github(repo_root, tmp_path):
    """Many networks drop ping and serve HTTPS (GitHub's own runners do): F0 asks
    for what the install uses, a connection to port 443."""
    perfil = tmp_path / "profile"
    perfil.mkdir()
    script = repo_root / "scripts" / "install-mag.ps1"
    resultado = subprocess.run(
        [
            _powershell_del_instalador(),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            "function global:Test-Connection { $false }; "
            f"& '{script}' -Phase F0 -PowerShellTelemetry 0",
        ],
        env=os.environ | {"USERPROFILE": str(perfil)},
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr


def test_the_smoke_pipe_carries_no_byte_order_mark(repo_root):
    """Windows PowerShell 5.1 gives the child's input pipe the console's encoding.
    With a UTF-8 console a byte order mark went first, the server took the whole
    frame for a bare token and F7 got 401 until it gave up."""
    script = repo_root / "scripts" / "install-mag.ps1"
    orden = (
        f". '{script}' -Help | Out-Null; "
        "try { [Console]::InputEncoding = [Text.Encoding]::UTF8 } catch { }; "
        "$i = New-Object Diagnostics.ProcessStartInfo; "
        f"$i.FileName = '{sys.executable}'; "
        "$i.Arguments = '-c \"import sys;print(sys.stdin.buffer.read(1).hex())\"'; "
        "$i.UseShellExecute = $false; $i.RedirectStandardInput = $true; "
        "$i.RedirectStandardOutput = $true; "
        "$p = Start-ProcessWithPlainPipe -StartInfo $i; "
        "$p.StandardInput.WriteLine('m'); $p.StandardInput.Close(); "
        "Write-Output ('first=' + $p.StandardOutput.ReadToEnd().Trim())"
    )
    resultado = subprocess.run(
        [_powershell_del_instalador(), "-NoProfile", "-Command", orden],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )
    assert "first=6d" in resultado.stdout, resultado.stdout + resultado.stderr


def test_the_smoke_chats_with_the_default_profile(repo_root):
    """`model` in `/v1/chat/completions` names a profile, not a model: sending
    `qwen3:8b` answered 404 and ended a script install with the local brain."""
    texto = (repo_root / "scripts" / "install-mag.ps1").read_text(encoding="utf-8")
    smoke = _function_body(texto, "Invoke-FinalSmoke")
    assert '$chatBody["model"]' not in smoke
    assert "Start-ProcessWithPlainPipe" in smoke


def test_the_update_gets_past_the_files_the_canvas_build_rewrites(repo_root, tmp_path):
    """`npm run build` rewrites tracked locale files, and git then refused to move
    the installed folder to a version that changes them."""
    origen, _, _ = _repositorio_de_origen(tmp_path)
    locale = Path("vendor/agent-canvas/public/locales/en/openhands.json")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(origen)]
    versions = []
    for text in ("one", "two"):
        (origen / locale).parent.mkdir(parents=True, exist_ok=True)
        (origen / locale).write_text(text + "\n")
        for orden in (["add", "."], ["commit", "-q", "-m", text]):
            subprocess.run([*git, *orden], check=True, timeout=60)
        versions.append(_cabeza(origen))
    perfil = tmp_path / "profile"
    perfil.mkdir()
    destino = perfil / "MultiAgentG"
    subprocess.run(
        ["git", "clone", "-q", str(origen), str(destino)], check=True, timeout=60
    )
    (destino / ".mag-instalado-por-el-setup").write_text("x\n")
    for version in versions:
        resultado = _ejecutar_fase(
            repo_root, perfil, "F1", {"MAG_RELEASE_REF": version}
        )
        assert resultado.returncode == 0, resultado.stdout + resultado.stderr
        assert _cabeza(destino) == version
        (destino / locale).write_text("rewritten by the build\n")
